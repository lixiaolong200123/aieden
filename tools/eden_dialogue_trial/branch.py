from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eden.decisions import bind
from eden.memory import MemoryRetriever
from eden.p34b1 import parallel
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest
from eden.social import verify_relay_source

from tools.eden_effects_trial import plan

from . import baseline, menu

h = plan.h
world = h.world
actors = h.ACTORS
HANDOFF = {}


class Boundary(Exception):
    pass


def prefix_only(folder):
    """The independent historical audit scans the old chain, this reader stops at 1299."""
    import sqlite3
    from contextlib import closing
    from json import loads

    from tools.eden_target_live.runner import Chain

    j = h.audit.j
    identity = j.identity(folder)
    uri = (folder / "audit.sqlite3").as_uri() + "?mode=ro&immutable=1"
    rows = []
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("pragma query_only=on")
        for raw, head in db.execute("SELECT body,hash FROM journal ORDER BY rowid"):
            kind, payload = loads(raw)
            rows.append((raw, head))
            if kind == "commit" and payload[0] == 1299:
                return Chain(None, identity, rows)
    raise j.Incomplete("prefix")


def history(work, *, handoff=None):
    """Verify historical 3B-R/4A/4B/4C on baseline 77079c5, then rebuild 1299 in current engine."""
    audit = h.audit
    if (
        audit.recovery.control.fresh()
        or not audit.PROOF.is_file()
        or not audit.recovery.control.directory().is_dir()
    ):
        raise audit.j.Incomplete("local proof unavailable")
    if handoff is None:
        try:
            handoff = baseline.baseline_handoff(plan.ROOT)
        except FileNotFoundError as exc:
            raise audit.j.Incomplete("baseline historical input unavailable") from exc
    with audit.j.locked() as (folder, inv_3br):
        require(inv_3br == handoff["inventory_3br"])
        log = prefix_only(folder)
    with TemporaryDirectory() as tmp, world.runtime():
        answers = {}
        day = h.replay.prefix(Path(tmp) / "world", log, answers)
        require(
            not answers
            and log.cursor == len(log.rows)
            and day.e._state.current_time == 1299
            and world.point(day) == handoff["point_1299"]
        )
        with h.replay.snapshot(day) as reset:
            return work(day, reset, answers)


def run(day, reset, answers, exchange, commit):
    reset()
    require(not answers and day.e._state.current_time == 1299)
    invoke = world.Gateway.invoke_batch
    prepare = parallel.Batch.chat_options
    batches = {}
    timeline = []
    key = None
    observations = {}
    previous = world.point(day)
    retrieve = MemoryRetriever.retrieve
    close = parallel.Batch.end_chat
    resolve = parallel.Batch.resolve_chats
    after = parallel.Batch.after

    def trace_memory(store, a, *args, **kwargs):
        views = retrieve(store, a, *args, **kwargs)
        observations.setdefault("retrieved", {})[a] = views
        return views

    def closed(batch, h, reason):
        observations["closing"] = [reason, h.finish, observations["stage"]]
        return close(batch, h, reason)

    def resolving(batch, order):
        observations["stage"] = "resolve"
        result = resolve(batch, order)
        observations["middle"] = [x.finish for x in batch.z.chats.values()]
        return result

    def checked(batch, *args):
        observations["stage"] = "after"
        return after(batch, *args)

    def capture(b, a, chat):
        batches[a] = b
        return prepare(b, a, chat)

    def step(t, choices=None, expected=None):
        nonlocal key
        batches.clear()
        observations.clear()
        observations.update(stage="boundary", retrieved={})
        pending = {}
        frozen = {}
        original = day.g.prepare

        def prepare_v1(s, a, c, k, *args):
            r = original(s, a, c, k, *args)
            if (
                r.body
                and t < 1304
                and a in actors
                and a in batches
                and len(s.social.chats) == 1
                and set(s.social.chats[menu.batch_key(s)].members) == set(actors)
            ):
                try:
                    frozen[a] = menu.freeze(day, s, a, c, r, batches[a], t == 1300)
                except Exception as exc:
                    raise menu.p.Unsupported from exc
                return frozen[a][0]
            return r

        def ask(g, s, c, k, r, *args):
            nonlocal key
            ids = sorted(a for a in r if r[a].body)
            if not ids:
                return invoke(g, s, c, k, r, *args)
            if (
                t >= 1304
                or not s.social.chats
                or not set(ids) <= set(actors)
                or len(s.social.chats) != 1
            ):
                raise Boundary("minute_cap" if t >= 1304 else "scope")
            chat = s.social.chats[menu.batch_key(s)]
            if set(chat.members) != set(actors) or not set(ids) <= set(batches):
                raise Boundary("members")
            if key is None:
                require(
                    t == 1300
                    and ids == list(actors)
                    and chat.members == list(reversed(actors))
                    and chat.speaker == actors[1]
                    and not chat.private
                    and chat.turns == 0
                )
                key = chat.key
            require(
                key == chat.key
                and not chat.finish
                and s.current_time == t
                and args[-1]()
                and not pending
            )
            packet = {}
            require(all(a in frozen for a in ids))
            for a in ids:
                v, options, sources = frozen[a]
                packet[a] = (v, options, sources)
            pending.update(packet)
            if choices is None:
                error = Boundary("freeze")
                error.packet = packet
                raise error
            require(
                expected == signature(packet)
                and list(choices) == ids
                and all(
                    type(choices[a]) is int and choices[a] in packet[a][1] for a in ids
                )
            )
            for a, (v, options, bound_sources) in packet.items():
                pick_idx = v.original(v.execution, choices[a])["pick"] - 1
                opt = c[a].options[pick_idx]
                require(opt.choice == options[choices[a]][0])
                if opt.choice == "relay":
                    require(
                        choices[a] in bound_sources
                        and batches[a].sources.get(opt.option_id)
                        == bound_sources[choices[a]][2]
                        and batches[a].requests.get(opt.option_id) == chat.key
                    )
                    check = verify_relay_source(
                        batches[a].d,
                        a,
                        batches[a].sources[opt.option_id],
                        max_minute=t,
                        strict_past=True,
                        expected_origin=opt.origin,
                    )
                    require(check.allowed and not check.corrupt)
                r[a] = v
                answers[a] = v.original(v.execution, choices[a])
            result = invoke(g, s, c, k, r, *args)
            for a, (v, options, bound_sources) in packet.items():
                chosen = bind(c[a], result[a][0])
                require(
                    chosen is not None
                    and chosen.option_id
                    == v.view.ids[v.original(v.execution, choices[a])["pick"] - 1]
                )
                if chosen.choice == "relay":
                    require(
                        choices[a] in bound_sources
                        and batches[a].sources.get(chosen.option_id)
                        == bound_sources[choices[a]][2]
                    )
            require(not answers)
            return result

        with (
            patch.object(MemoryRetriever, "retrieve", trace_memory),
            patch.object(parallel.Batch, "end_chat", closed),
            patch.object(parallel.Batch, "resolve_chats", resolving),
            patch.object(parallel.Batch, "after", checked),
            patch.object(day.g, "prepare", prepare_v1),
            patch.object(world.Gateway, "invoke_batch", ask),
            patch.object(parallel.Batch, "chat_options", capture),
        ):
            day.execute("advance", target=t)
        require(bool(pending) == bool(choices))

    for minute in range(1300, 1305):
        with h.replay.snapshot(day) as restore:
            try:
                step(minute)
            except menu.p.Unsupported:
                restore()
                return timeline, "menu_rejected"
            except Boundary as error:
                restore()
                if str(error) != "freeze":
                    if timeline:
                        timeline[-1]["next_boundary"] = [
                            minute,
                            str(error),
                            observations.get("closing"),
                        ]
                    return timeline, "observation_incomplete"
                packet = error.packet
                sig = signature(packet)
                require(world.point(day) == previous)
                require(not day.e.lock._is_owned())
                choices = exchange(minute, packet)
                try:
                    step(minute, choices, sig)
                except Exception:
                    restore()
                    answers.clear()
                    raise
            else:
                choices = {}
                packet = {}
        s = day.e._state
        chat = s.social.chats.get(key)
        row = {
            "minute": minute,
            "choices": choices,
            "menus": {
                a: {n: x[:2] for n, x in v[1].items()} for a, v in packet.items()
            },
            "speaker": chat.speaker if chat else None,
            "turns": chat.turns if chat else None,
            "finish": chat.finish if chat else None,
        }
        row["closing"] = observations.get("closing")
        row["next_role_if_open"] = chat.speaker if chat and not chat.finish else None
        row["roles"] = {
            a: (
                "speaker"
                if a == (timeline[-1]["speaker"] if timeline else actors[1])
                else "listener"
            )
            for a in packet
        }
        row["wire_quotes"] = {
            a: [
                estimate(v[0].body)["wire_bytes"],
                estimate(v[0].body)["estimated_cost"],
            ]
            for a, v in packet.items()
        }
        row["pre_after"] = observations.get("middle")
        row["_retrieved"] = observations["retrieved"]
        commit(row, day, packet, key)
        previous = world.point(day)
        timeline.append(row)
        if not chat:
            require(len(row["end"]) == 1)
            return timeline, "complete"
        if set(chat.members) != set(actors):
            return timeline, "scope_changed"
    return timeline, "observation_incomplete"


def signature(packet):
    return digest(
        [[a, r.execution, estimate(r.body), m, b] for a, (r, m, b) in packet.items()]
    )
