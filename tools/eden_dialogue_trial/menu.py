"""Extend the audited renderer in a single-threaded disposable interpreter."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from eden.decisions import reference
from eden.deepseek import strict
from eden.memory import MemoryStore, compact
from eden.pilot import require
from eden.projection import digest
from eden.social import verify_relay_source

from tools.eden_action_effects import projection as p
from tools.eden_effects_trial.plan import PRICES, estimate, h

FIRST_HASHES = {}
_PRIVATE_REASONS = {"private_channel", "private_ancestor"}


def relay_sources(actor, recent, minute, *, draft=None):
    """Derive allowed public relay sources; skip legitimate private records, fail closed on corruption."""
    result = {}
    for ordinal, v in recent:
        if v["kind"] != "heard":
            continue
        if draft is not None:
            check = verify_relay_source(
                draft, actor, ordinal, v, max_minute=minute, strict_past=True
            )
            if check.corrupt:
                require(False)
            if not check.allowed:
                require(check.reason in _PRIVATE_REASONS)
                continue
        else:
            require(
                type(v.get("minute")) is int
                and v["minute"] < minute
                and v.get("channel") in ("public", "whisper")
                and v.get("role") in ("listener", "bystander")
                and v.get("knowledge") in ("direct", "reported")
            )
            if v["channel"] == "whisper":
                continue
        require(
            v["minute"] < minute
            and v["channel"] == "public"
            and v["role"] in ("listener", "bystander")
            and v.get("knowledge") in ("direct", "reported")
        )
        key = reference(actor, (v["episode"], v["minute"], v["peer"]))
        require(key not in result)
        result[key] = (ordinal, v)
    return result


def rows(options):
    base = p.CHAT | p.PLAN | {"relay"}
    out = {}
    for k, items in options.items():
        require(k in base and items)
        for n, f in items:
            require(type(n) is int and n not in out and isinstance(f, dict))
            out[n] = (k, f)
    require(sorted(out) == list(range(1, len(out) + 1)))
    return out


def render(menu, me, grouped):
    plain = {i: x for i, x in menu.items() if x[0] != "relay"}
    out = p.render(plain, me, grouped)
    ids = [i for i in sorted(menu) if menu[i][0] == "relay"]
    if ids:
        for group in [ids] if grouped else [[n] for n in ids]:
            out[",".join(map(str, group))] = (
                "轮到且会话和目标仍有效才尝试转述本人听过的内容，可能未发出或未被听见。"
            )
    return out


def project(body, me=None, *, enabled=True, grouped=True):
    if not enabled or me is None:
        return body
    v = deepcopy(body)
    message = v["messages"][1]
    d = strict(message["content"])
    require("effects" not in d)
    d["effects"] = render(rows(d["options"]), me, grouped)
    message["content"] = compact(d)
    return v


def freeze(day, s, a, c, r, batch, first):
    d = strict(r.body["messages"][1]["content"])
    options = rows(d["options"])
    chat = s.social.chats[batch_key(s)]
    # Fail closed if the engine detected any ledger/provenance corruption for this actor.
    require(
        not any(
            corrupt
            for _, _, corrupt in getattr(batch, "relay_diagnostics", {}).get(a, ())
        )
    )
    sources = (
        relay_sources(a, batch.d.memory.recent(a, c.minute), c.minute, draft=batch.d)
        if a == chat.speaker
        else {}
    )
    require(
        chat.speaker in chat.members
        and not chat.private
        and not chat.finish
        and chat.turns < 4
        and a in chat.members
    )
    bound = {}
    for n, (k, f) in options.items():
        o = c.options[r.original(r.execution, n)["pick"] - 1]
        require(o.choice == k and not o.listen)
        if k in {"say", "bye", "pass", "share", "relay"}:
            require(chat.speaker == a)
        if k == "stay":
            require(chat.speaker != a)
        if o.peer:
            require(
                batch.bindings[o.option_id] == h.targets(c)[o.peer]
                and batch.requests[o.option_id] == chat.key
            )
        if k == "relay":
            ordinal, v = sources.pop(o.origin)
            require(
                a == chat.speaker
                and f
                == {
                    "content": v["content"],
                    "peer": o.peer,
                    "request": o.request,
                    "origin": o.origin,
                }
                and batch.sources[o.option_id] == ordinal
            )
            bound[n] = [v["minute"], v["knowledge"], ordinal]
    require(not sources)
    if bound:
        committed = MemoryStore(day.e.store, day.e._state)
        committed_draft = SimpleNamespace(s=day.e._state, audit=(), memory=committed)
        recent = {seq: v for seq, v in committed.recent(a, c.minute - 1)}
        for n, (minute, knowledge, seq) in bound.items():
            v = recent[seq]
            check = verify_relay_source(
                committed_draft,
                a,
                seq,
                v,
                max_minute=c.minute - 1,
                strict_past=False,
                expected_origin=options[n][1]["origin"],
            )
            require(
                check.allowed
                and not check.corrupt
                and v["kind"] == "heard"
                and v["minute"] == minute
                and v["knowledge"] == knowledge
                and v["channel"] == "public"
                and options[n][1]["origin"]
                == reference(a, (v["episode"], v["minute"], v["peer"]))
                and v["content"] == options[n][1]["content"]
            )
    routine = s.routines[a]
    act = routine.activity
    chats = [h for h in s.social.chats.values() if a in h.members]

    require(len(chats) == 1)
    chat = chats[0]
    me = p.Own(
        c.minute,
        c.observation.room,
        c.physical.current_activity or "idle",
        act.end - c.minute if act else 0,
        tuple(x.model_copy(deep=True) for x in c.plan.items),
        {
            k: routine.cooldown[k]
            for x in c.plan.items
            for k in (x.room, x.resource)
            if k and k in routine.cooldown
        },
        day.e._default.simulation.physiology.cooldown,
        not chat.private,
        bool(act and act.planned),
    )
    with patch.object(h, "rows", rows), patch.object(p, "rows", rows):
        menu = h.bind_menu(s, a, c, r)
        body = project(r.body, me)
        expected = {
            int(n): label
            for n, label in strict(
                project(r.body, me, grouped=False)["messages"][1]["content"]
            )["effects"].items()
        }
        p.validate(r.body, body, expected)
    wire = compact(body)
    content = body["messages"][1]["content"]
    require(
        max(
            len(content),
            len(r.view.payload) + len(content) - len(r.body["messages"][1]["content"]),
        )
        <= r.limits[0]
    )
    if not bound:
        require(body == p.project(r.body, me))
    q = estimate(body)
    require(q["estimated_cost"] == 4 * len(wire.encode()) + 4096)
    if first:
        require(
            len(menu) == (11 if a == "A02" else 8)
            and q["wire_bytes"] == PRICES[a][1][0]
            and q["estimated_cost"] == PRICES[a][1][2]
        )
        require(wire == h.freeze(day, s, a, c, r)[3])
        if FIRST_HASHES:
            require(FIRST_HASHES[a] == q["sha256"])
    context = digest([r.context, q])
    request = replace(
        r, body=body, context=context, execution=digest(["4D", r.execution, context])
    )
    return request, menu, bound


def batch_key(s):
    (key,) = s.social.chats
    return key
