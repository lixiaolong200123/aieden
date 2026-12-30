"""Dynamic menu binding, V1 public-chat effects, and fail-closed privacy/scope guard."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from eden.decisions import reference
from eden.deepseek import strict
from eden.memory import MemoryStore, compact, local
from eden.p34a_route import ACTORS, targets
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import ITEM, digest
from eden.social import verify_relay_source

from tools.eden_action_effects import projection as p
from tools.eden_dialogue_trial import menu as menu4d
from tools.eden_encounter_audit.probe import wire
from tools.eden_talk_opportunity.state import mutual

SUPPORTED_NON_CHAT = {
    "continue",
    "postpone",
    "replace",
    "abandon",
    "wait",
    "quiet",
    "solitude",
    "talk",
    "invite",
    "seek",
    "knock",
    "accept",
    "decline",
    "silent",
    "counter",
    "withdraw",
    "go",
    "cancel",
    "skip",
    "defer",
    "allow",
    "enter",
    "revoke",
    "leave",
    "visit_stay",
    "join",
}
SUPPORTED_CHAT = p.CHAT | p.PLAN | {"relay"}
PRIVATE_BLOCKED_CHOICES = {"whisper"}

FIRST_1304_EXPECTED = {
    "minute": 1304,
    "actor": "A02",
    "reasons": ["schedule_review"],
    "wire_bytes": 3796,
    "input_estimate": 8616,
    "estimated_cost": 19280,
    "menu_count": 7,
}


class ScopeTruncated(ValueError):
    """Raised before dispatch when a batch exceeds reviewed privacy or menu scope."""


class MenuRejected(ValueError):
    """Raised before dispatch when dynamic menu binding or provenance checks fail."""


def decode_options(c, r):
    """Decode every display pick via r.original() and cross-check against c.options."""
    data = strict(r.body["messages"][1]["content"])
    raw_opts = data.get("options")
    require(isinstance(raw_opts, dict) and raw_opts)
    refs = targets(c)
    bindings = {o.option_id: refs[o.peer] for o in c.options if o.peer}
    wire_rows = sorted(wire(c, r, bindings))
    by_pick = {}
    for kind, items in raw_opts.items():
        require(isinstance(items, list) and items)
        for pair in items:
            require(isinstance(pair, list) and len(pair) == 2)
            n, fields = pair
            require(type(n) is int and n not in by_pick and isinstance(fields, dict))
            by_pick[n] = (kind, fields)
    require(sorted(by_pick) == list(range(1, len(c.options) + 1)))
    require(len(set(r.shuffle["picks"])) == len(by_pick))

    decoded = {}
    for n in sorted(by_pick):
        kind, fields = by_pick[n]
        orig = r.original(r.execution, n)
        idx = orig["pick"] - 1
        opt = c.options[idx]
        require(
            r.shuffle["picks"][idx] == n
            and opt.choice == kind
            and opt.option_id == r.view.ids[idx]
            and not opt.listen
        )
        require(r.view.decode(c, orig).option_id == opt.option_id)
        require(
            fields.get("content") == opt.content
            and fields.get("peer") == opt.peer
            and fields.get("request") == opt.request
        )
        if opt.item:
            expected_item = [getattr(opt.item, k) for k in ITEM.split(",")]
            if expected_item[1] == r.view.home:
                expected_item[1] = "home"
            require(fields["item"] == expected_item)
        target_actor = refs[opt.peer] if opt.peer else None
        decoded[n] = {
            "pick": n,
            "choice": kind,
            "target": target_actor,
            "peer_ref": opt.peer,
            "content": opt.content,
            "goal": opt.item.goal if opt.item else None,
            "room": opt.item.room if opt.item else opt.room,
            "activity": opt.activity,
            "request": opt.request,
            "origin": opt.origin,
            "option_id": opt.option_id,
            "attempt": bool(opt.attempt),
        }
    require(len(wire_rows) == len(decoded))
    return decoded, by_pick, data


def _check_no_private_payload(data):
    """Fail closed before dispatch if unreviewed private-chat content enters payload."""
    for ep in data.get("episodes", ()):
        if ep.get("channel") == "whisper":
            raise ScopeTruncated("private_episode_in_payload")
    for kind in data.get("options", ()):
        if kind in PRIVATE_BLOCKED_CHOICES:
            raise ScopeTruncated("whisper_option_out_of_scope")


def _bind_chat_menu(s, a, c, r, chat):
    """Generalized public-chat menu verification for any actor, role, and member count."""
    decoded, by_pick, data = decode_options(c, r)
    routine = s.routines[a]
    require(
        len(decoded) == len(c.options)
        and c.plan == routine.plan
        and not chat.finish
        and not chat.private
        and chat.turns < 4
        and a in chat.members
        and chat.speaker in chat.members
        and chat.room == c.observation.room
        and len(chat.members) >= 2
        and len(set(chat.members)) == len(chat.members)
    )
    refs = targets(c)
    for n, info in decoded.items():
        kind = info["choice"]
        fields = by_pick[n][1]
        if kind not in SUPPORTED_CHAT:
            raise ScopeTruncated(f"unsupported_chat_option:{kind}")
        if kind in {"say", "bye", "pass", "share", "relay"}:
            require(a == chat.speaker)
        if kind == "stay":
            require(a != chat.speaker)
        if info["peer_ref"]:
            other = refs[info["peer_ref"]]
            expected = (
                chat.speaker
                if kind == "stay"
                else chat.members[(chat.members.index(a) + 1) % len(chat.members)]
            )
            require(
                other == expected
                and other in chat.members
                and other != a
                and fields["peer"] == info["peer_ref"]
                and fields["request"] == info["request"] == local(a, chat.key)
            )
        if kind == "share":
            (fact,) = [
                x
                for x in routine.recent
                if reference(a, (x.kind, x.minute, x.detail)) == info["origin"]
            ]
            require(
                fact.detail == info["content"]
                and fields["origin"] == info["origin"]
                and [fact.minute, fact.kind, fact.detail] in data["recent"]
            )
    return decoded, by_pick, data


def freeze_request(day, s, a, c, r, batch=None):
    """Freeze one model request with dynamic chat/non-chat handling and privacy gates.

    Returns (frozen_request, decoded_menu, relay_bounds, mode) where mode is
    'non_chat_original' or 'public_chat_v1'.
    """
    require(
        a in ACTORS
        and r.body is not None
        and c.actor_id == a
        and c.minute == s.current_time
    )
    decoded, by_pick, data = decode_options(c, r)
    _check_no_private_payload(data)

    # Check if actor is currently in any conversation
    chats = [h for h in s.social.chats.values() if a in h.members]
    if len(chats) > 1:
        raise ScopeTruncated("multiple_chats")

    opt_kinds = set(data["options"])
    in_chat = len(chats) == 1
    has_chat_opts = bool(opt_kinds & (p.CHAT | {"relay"}))

    if in_chat:
        chat = chats[0]
        if chat.private:
            raise ScopeTruncated("private_chat_out_of_scope")
        if not has_chat_opts:
            raise ScopeTruncated("chat_without_chat_options")
        if batch is None:
            raise MenuRejected("missing_chat_batch")
        # Fail closed on any engine-detected relay corruption for this actor
        if any(
            corrupt
            for _, _, corrupt in getattr(batch, "relay_diagnostics", {}).get(a, ())
        ):
            raise MenuRejected("corrupt_relay_diagnostic")

        try:
            decoded, by_pick, data = _bind_chat_menu(s, a, c, r, chat)
        except ScopeTruncated:
            raise
        except Exception as exc:
            raise MenuRejected(f"chat_bind_failed:{exc}") from exc

        # Verify relay sources strictly via 4D-R provenance rules
        try:
            sources = (
                menu4d.relay_sources(
                    a, batch.d.memory.recent(a, c.minute), c.minute, draft=batch.d
                )
                if a == chat.speaker
                else {}
            )
        except Exception as exc:
            raise MenuRejected(f"relay_sources_rejected:{exc}") from exc

        bound = {}
        try:
            for n, (kind, fields) in by_pick.items():
                opt = c.options[r.original(r.execution, n)["pick"] - 1]
                if opt.peer:
                    require(
                        batch.bindings[opt.option_id] == targets(c)[opt.peer]
                        and batch.requests[opt.option_id] == chat.key
                    )
                if kind == "relay":
                    ordinal, v = sources.pop(opt.origin)
                    require(
                        a == chat.speaker
                        and fields
                        == {
                            "content": v["content"],
                            "peer": opt.peer,
                            "request": opt.request,
                            "origin": opt.origin,
                        }
                        and batch.sources[opt.option_id] == ordinal
                    )
                    bound[n] = [v["minute"], v["knowledge"], ordinal]
            require(not sources)
            if bound:
                committed = MemoryStore(day.e.store, day.e._state)
                committed_draft = SimpleNamespace(
                    s=day.e._state, audit=(), memory=committed
                )
                recent_map = {seq: v for seq, v in committed.recent(a, c.minute - 1)}
                for n, (minute, knowledge, seq) in bound.items():
                    v = recent_map[seq]
                    check = verify_relay_source(
                        committed_draft,
                        a,
                        seq,
                        v,
                        max_minute=c.minute - 1,
                        strict_past=False,
                        expected_origin=by_pick[n][1]["origin"],
                    )
                    require(
                        check.allowed
                        and not check.corrupt
                        and v["kind"] == "heard"
                        and v["minute"] == minute
                        and v["knowledge"] == knowledge
                        and v["channel"] == "public"
                        and by_pick[n][1]["origin"]
                        == reference(a, (v["episode"], v["minute"], v["peer"]))
                        and v["content"] == by_pick[n][1]["content"]
                    )
        except Exception as exc:
            raise MenuRejected(f"relay_binding_failed:{exc}") from exc

        routine = s.routines[a]
        act = routine.activity
        activity_name = c.physical.current_activity or "idle"
        if activity_name not in p.ACTIVITY:
            raise ScopeTruncated(f"unsupported_chat_activity:{activity_name}")
        me = p.Own(
            c.minute,
            c.observation.room,
            activity_name,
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
        try:
            with patch.object(p, "rows", menu4d.rows):
                body = menu4d.project(r.body, me)
                expected = {
                    int(n): label
                    for n, label in strict(
                        menu4d.project(r.body, me, grouped=False)["messages"][1][
                            "content"
                        ]
                    )["effects"].items()
                }
                p.validate(r.body, body, expected)
        except Exception as exc:
            raise ScopeTruncated(f"v1_projection_failed:{exc}") from exc

        content = body["messages"][1]["content"]
        require(
            max(
                len(content),
                len(r.view.payload)
                + len(content)
                - len(r.body["messages"][1]["content"]),
            )
            <= r.limits[0]
        )
        q = estimate(body)
        require(q["estimated_cost"] == 4 * len(compact(body).encode()) + 4096)
        context = digest([r.context, q])
        frozen_req = replace(
            r,
            body=body,
            context=context,
            execution=digest(["4E", r.execution, context]),
        )
        return frozen_req, decoded, bound, "public_chat_v1"

    # Non-conversation request: keep original M-routed menu WITHOUT effects
    if has_chat_opts:
        raise ScopeTruncated("chat_options_outside_chat")
    unsupported = opt_kinds - SUPPORTED_NON_CHAT
    if unsupported:
        raise ScopeTruncated(f"unsupported_non_chat_options:{sorted(unsupported)}")
    require("effects" not in data)

    # Verify M people field only reflects actual seek/knock options
    seek_knock_peers = []
    for n in sorted(decoded):
        info = decoded[n]
        if (
            info["choice"] in ("seek", "knock")
            and info["peer_ref"]
            and info["peer_ref"] not in seek_knock_peers
        ):
            seek_knock_peers.append(info["peer_ref"])
    if "people" in data:
        people_refs = [x["peer"] for x in data["people"]]
        require(people_refs == seek_knock_peers)
    else:
        require(not seek_knock_peers or c.reasons != ["schedule_review"])

    q = estimate(r.body)
    require(q["estimated_cost"] == 4 * len(compact(r.body).encode()) + 4096)
    context = digest([r.context, q])
    frozen_req = replace(
        r,
        context=context,
        execution=digest(["4E", r.execution, context]),
    )
    return frozen_req, decoded, {}, "non_chat_original"


def verify_first_1304_anchors(day, s, contexts, packet, handoff_meta):
    """Verify every Section 3 acceptance anchor on the real 1304 first model batch."""
    require(
        s.current_time == 1304
        and list(packet) == ["A02"]
        and not s.social.chats
        and not mutual(s, "A02", "A03")
    )
    # A03 in LIVING_ROOM alone, A02 in GARDEN reading
    p2, p3 = s.position("A02"), s.position("A03")
    require(
        p2.location_id == "GARDEN"
        and p2.current_activity == "read"
        and p3.location_id == "LIVING_ROOM"
        and p3.current_activity == "alone"
    )
    req, decoded, bound, mode = packet["A02"]
    c = contexts["A02"]
    require(
        mode == "non_chat_original" and not bound and c.reasons == ["schedule_review"]
    )
    data = strict(req.body["messages"][1]["content"])
    require("effects" not in data)

    # Check episodes contain 1300 heard/direct, 1234 deadline, 1299 response
    eps = data["episodes"]
    fw = handoff_meta["farewell_memories"]["A02"]
    matched_fw = [
        e
        for e in eps
        if e["minute"] == 1300
        and e["kind"] == "heard"
        and e["knowledge"] == "direct"
        and e["episode"] == fw["episode"]
        and e["peer"] == fw["peer"]
    ]
    require(len(matched_fw) == 1)
    # Prove provenance against committed P2 utterance by ordinal + local ref (not text/time)
    store = MemoryStore(day.e.store, day.e._state)
    raw_ep = strict(store.entry(fw["ordinal"])["body"])
    raw_utt = strict(store.entry(fw["source_utterance"])["body"])
    require(
        raw_ep["source"] == fw["source_utterance"]
        and raw_ep["key"] == fw["key"] == raw_utt["key"]
        and store.entry(fw["source_utterance"])["owner_id"] == "A03"
        and raw_utt["form"] == "bye"
        and raw_ep["view"] == matched_fw[0]
    )
    require(any(e["minute"] == 1234 and e["kind"] == "deadline" for e in eps))
    require(any(e["minute"] == 1299 and e["kind"] == "response" for e in eps))

    # Verify the 7 display picks via decoded original mapping (never list index)
    expected_7 = {
        1: ("postpone", None, "alone", "KITCHEN_DINING"),
        2: ("postpone", None, "alone", "LIVING_ROOM"),
        3: ("continue", None, "read", "GARDEN"),
        4: ("seek", "A01", None, "LIVING_ROOM"),
        5: ("postpone", None, "alone", "BALCONY"),
        6: ("postpone", None, "alone", "GARDEN"),
        7: ("postpone", None, "alone", "STUDY"),
    }
    require(len(decoded) == 7)
    for n, (ch, tgt, goal, room) in expected_7.items():
        d = decoded[n]
        require(
            d["choice"] == ch
            and d["target"] == tgt
            and d["goal"] == goal
            and d["room"] == room
        )
    # No seek A03; M people only has A01
    require(
        not any(
            d["choice"] == "seek" and d["target"] == "A03" for d in decoded.values()
        )
    )
    people = data.get("people", [])
    require(
        len(people) == 1
        and people[0]["peer"] == reference("A02", "A01")
        and all(p_item["peer"] != reference("A02", "A03") for p_item in people)
    )

    q = estimate(req.body)
    require(
        q["wire_bytes"] == FIRST_1304_EXPECTED["wire_bytes"]
        and q["input_estimate"] == FIRST_1304_EXPECTED["input_estimate"]
        and q["estimated_cost"] == FIRST_1304_EXPECTED["estimated_cost"]
    )
    return {
        "minute": 1304,
        "actor": "A02",
        "reasons": list(c.reasons),
        "mode": mode,
        "effects_added": False,
        "quote": q,
        "episodes_summary": [
            {
                "minute": e["minute"],
                "kind": e["kind"],
                "knowledge": e.get("knowledge"),
                "role": e.get("role"),
                "is_p2_farewell": e["episode"] == fw["episode"] and e["minute"] == 1300,
            }
            for e in eps
        ],
        "p2_farewell_provenance_verified": True,
        "people_targets": [targets(c)[p_item["peer"]] for p_item in people],
        "menu": [
            {
                "pick": n,
                "choice": decoded[n]["choice"],
                "target": decoded[n]["target"],
                "goal": decoded[n]["goal"],
                "room": decoded[n]["room"],
            }
            for n in sorted(decoded)
        ],
    }
