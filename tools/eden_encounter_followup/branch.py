"""Dynamic single-trajectory runner from 1301 committed end state through 1860."""

from itertools import combinations
from unittest.mock import patch

from eden.decisions import bind
from eden.memory import MemoryRetriever
from eden.p34a_route import ACTORS, targets
from eden.p34b1 import parallel
from eden.p34b2a import review
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest
from eden.social import verify_relay_source

from tools.eden_dialogue_trial import branch as b4d
from tools.eden_talk_opportunity.state import mutual

from . import menu

WINDOW_START = 1302
WINDOW_END = 1860


class Boundary(Exception):
    pass


def signature(packet):
    """Canonical batch signature binding requests, execution IDs, quotes, menus, and relays."""
    return digest(
        [
            [a, r.execution, estimate(r.body), decoded, relay_bound, mode]
            for a, (r, decoded, relay_bound, mode) in packet.items()
        ]
    )


def _next_event_minute(day, target_end):
    s = day.e._state
    t = min([target_end] + [q.scheduled_minute for q in s.pending_events])
    if day.level:
        t = min([t] + [v for v in review.SLOTS if s.current_time < v])
    return t


def run(
    day,
    reset_1301,
    answers,
    exchange,
    commit,
    *,
    handoff_meta=None,
    target_end=WINDOW_END,
    stop_after_minute=None,
    first_anchor_check=True,
):
    """Advance naturally from 1301 through [1302, target_end] with atomic batch commits."""
    reset_1301()
    require(not answers and day.e._state.current_time == 1301)
    require(WINDOW_START <= target_end <= WINDOW_END)

    invoke = b4d.world.Gateway.invoke_batch
    orig_prepare_batch = parallel.Batch.prepare
    orig_chat_options = parallel.Batch.chat_options
    orig_retrieve = MemoryRetriever.retrieve
    timeline = []
    previous = b4d.world.point(day)
    first_batch_checked = False
    trigger_info = None
    batches = {}
    observations = {}

    def trace_memory(store, a, *args, **kwargs):
        views = orig_retrieve(store, a, *args, **kwargs)
        observations.setdefault("retrieved", {})[a] = views
        return views

    def cap_prepare(b, a):
        batches[a] = b
        return orig_prepare_batch(b, a)

    def cap_chat_opts(b, a, chat):
        batches[a] = b
        return orig_chat_options(b, a, chat)

    def step(t, choices=None, expected=None):
        nonlocal first_batch_checked
        batches.clear()
        observations.clear()
        observations.update(
            retrieved={}, sightings=[], local_decisions=[], contexts_info={}
        )
        pending = {}
        frozen = {}
        orig_g_prepare = day.g.prepare

        def prepare_4e(s, a, c, k, *args):
            r = orig_g_prepare(s, a, c, k, *args)
            if r.body is not None and k == "decide":
                if t >= WINDOW_END or t < WINDOW_START:
                    raise Boundary("minute_cap")
                frozen[a] = menu.freeze_request(day, s, a, c, r, batches.get(a))
                return frozen[a][0]
            return r

        def ask(g, s, c, k, r, *args):
            nonlocal first_batch_checked
            # Record mutual public sightings at this decision boundary
            for u, v in combinations(ACTORS, 2):
                if mutual(s, u, v):
                    observations["sightings"].append(
                        [s.current_time, [u, v], s.position(u).location_id]
                    )

            # Record local/rule decisions separately from model decisions
            for a in sorted(r):
                if r[a].body is None and k == "decide":
                    observations["local_decisions"].append(
                        {
                            "minute": s.current_time,
                            "actor": a,
                            "route": g.describe(a, c[a], k, r[a])["route"],
                            "reasons": list(c[a].reasons),
                        }
                    )

            ids = sorted(a for a in r if r[a].body is not None)
            if not ids:
                return invoke(g, s, c, k, r, *args)
            if t >= WINDOW_END or t < WINDOW_START:
                raise Boundary("minute_cap")
            require(
                s.current_time == t
                and args[-1]()
                and not pending
                and all(a in frozen for a in ids)
            )

            packet = {}
            for a in ids:
                packet[a] = frozen[a]
                refs = targets(c[a])
                observations["contexts_info"][a] = {
                    "reasons": list(c[a].reasons),
                    "visible_peers": [refs[x.ref] for x in c[a].observation.peers],
                }
            if (
                first_anchor_check
                and not first_batch_checked
                and handoff_meta is not None
                and t == 1304
            ):
                menu.verify_first_1304_anchors(day, s, c, packet, handoff_meta)

            pending.update(packet)
            if choices is None:
                err = Boundary("freeze")
                err.packet = packet
                err.contexts_info = dict(observations["contexts_info"])
                raise err

            require(
                expected == signature(packet)
                and list(choices) == ids
                and all(
                    type(choices[a]) is int and choices[a] in packet[a][1] for a in ids
                )
            )
            for a, (req, decoded, relay_bound, _mode) in packet.items():
                pick_idx = req.original(req.execution, choices[a])["pick"] - 1
                opt = c[a].options[pick_idx]
                require(opt.choice == decoded[choices[a]]["choice"])
                if opt.choice == "relay":
                    require(
                        choices[a] in relay_bound
                        and batches[a].sources.get(opt.option_id)
                        == relay_bound[choices[a]][2]
                    )
                    chk = verify_relay_source(
                        batches[a].d,
                        a,
                        batches[a].sources[opt.option_id],
                        max_minute=t,
                        strict_past=True,
                        expected_origin=opt.origin,
                    )
                    require(chk.allowed and not chk.corrupt)
                r[a] = req
                answers[a] = req.original(req.execution, choices[a])

            result = invoke(g, s, c, k, r, *args)
            for a, (req, decoded, relay_bound, _mode) in packet.items():
                chosen = bind(c[a], result[a][0])
                require(
                    chosen is not None
                    and chosen.option_id
                    == req.view.ids[req.original(req.execution, choices[a])["pick"] - 1]
                )
                if chosen.choice == "relay":
                    require(
                        choices[a] in relay_bound
                        and batches[a].sources.get(chosen.option_id)
                        == relay_bound[choices[a]][2]
                    )
            require(not answers)
            first_batch_checked = True
            return result

        with (
            patch.object(MemoryRetriever, "retrieve", trace_memory),
            patch.object(parallel.Batch, "prepare", cap_prepare),
            patch.object(parallel.Batch, "chat_options", cap_chat_opts),
            patch.object(day.g, "prepare", prepare_4e),
            patch.object(b4d.world.Gateway, "invoke_batch", ask),
        ):
            day.execute("advance", target=t)
        require(bool(pending) == bool(choices))

    while day.e._state.current_time < target_end:
        minute = _next_event_minute(day, target_end)
        require(minute > day.e._state.current_time and minute <= target_end)

        with b4d.h.replay.snapshot(day) as restore:
            try:
                step(minute)
            except menu.ScopeTruncated as exc:
                restore()
                trigger_info = {"minute": minute, "detail": str(exc)}
                return timeline, "scope_truncated", trigger_info
            except menu.MenuRejected as exc:
                restore()
                trigger_info = {"minute": minute, "detail": str(exc)}
                return timeline, "menu_rejected", trigger_info
            except Boundary as err:
                restore()
                if str(err) != "freeze":
                    trigger_info = {"minute": minute, "detail": str(err)}
                    return timeline, str(err), trigger_info
                packet = err.packet
                sig = signature(packet)
                require(b4d.world.point(day) == previous)
                require(not day.e.lock._is_owned())
                if stop_after_minute is not None and minute > stop_after_minute:
                    trigger_info = {
                        "minute": minute,
                        "actors": list(packet),
                        "reasons": {a: err.contexts_info[a]["reasons"] for a in packet},
                        "quotes": {a: estimate(packet[a][0].body) for a in packet},
                        "menus": {a: packet[a][1] for a in packet},
                        "modes": {a: packet[a][3] for a in packet},
                        "signature": sig,
                    }
                    return timeline, "next_boundary", trigger_info
                try:
                    choices = exchange(minute, packet)
                except Exception:
                    restore()
                    answers.clear()
                    raise
                try:
                    step(minute, choices, sig)
                except Exception:
                    restore()
                    answers.clear()
                    raise
            else:
                choices = {}
                packet = {}

        row = {
            "minute": minute,
            "choices": choices,
            "actors": list(packet),
            "modes": {a: v[3] for a, v in packet.items()},
            "selected": {a: packet[a][1][choices[a]]["choice"] for a in packet},
            "targets": {a: packet[a][1][choices[a]]["target"] for a in packet},
            "wire_quotes": {
                a: [
                    estimate(v[0].body)["wire_bytes"],
                    estimate(v[0].body)["estimated_cost"],
                ]
                for a, v in packet.items()
            },
        }
        if commit is not None:
            commit(row, day, packet, observations)
        previous = b4d.world.point(day)
        timeline.append(row)

    return timeline, "complete", None


def capture_first_boundary(day, reset_1301, answers, handoff_meta):
    """Verify minute-by-minute (1302->1303->1304) and native advance match at 1304."""

    def _run_mode(minute_by_minute):
        reset_1301()
        require(not answers and day.e._state.current_time == 1301)
        captured = {}
        states = {}

        class Frozen(Exception):
            pass

        orig_prepare = day.g.prepare
        orig_invoke = b4d.world.Gateway.invoke_batch

        def prep(s, a, c, k, *args):
            r = orig_prepare(s, a, c, k, *args)
            if r.body is not None and k == "decide":
                fr = menu.freeze_request(day, s, a, c, r, None)
                captured[a] = fr
                return fr[0]
            return r

        def ask(g, s, c, k, r, *args):
            paid = sorted(a for a in r if r[a].body is not None)
            if paid:
                pkt = {a: captured[a] for a in paid}
                anchor = menu.verify_first_1304_anchors(day, s, c, pkt, handoff_meta)
                exc = Frozen()
                exc.minute = s.current_time
                exc.world_version = s.world_version
                exc.signature = signature(pkt)
                exc.semantic_signature = digest(
                    [
                        [a, r.context, estimate(r.body), decoded, relay_bound, mode]
                        for a, (r, decoded, relay_bound, mode) in pkt.items()
                    ]
                )
                exc.anchor = anchor
                raise exc
            return orig_invoke(g, s, c, k, r, *args)

        with (
            patch.object(day.g, "prepare", prep),
            patch.object(b4d.world.Gateway, "invoke_batch", ask),
        ):
            try:
                if minute_by_minute:
                    for t in (1302, 1303, 1304):
                        day.execute("advance", target=t)
                        s = day.e._state
                        states[t] = {
                            "positions": {
                                a: {
                                    "location_id": s.position(a).location_id,
                                    "destination_id": s.position(a).destination_id,
                                    "current_activity": s.position(a).current_activity,
                                }
                                for a in ACTORS
                            },
                            "mutual_a02_a03": mutual(s, "A02", "A03"),
                        }
                else:
                    day.execute("advance", target=WINDOW_END)
            except Frozen as exc:
                return (
                    exc.minute,
                    exc.world_version,
                    exc.signature,
                    exc.semantic_signature,
                    exc.anchor,
                    states,
                )
        raise RuntimeError("first boundary at 1304 did not trigger")

    m1, wv1, _sig1, sem1, anc1, states1 = _run_mode(True)
    m2, wv2, sig2, sem2, anc2, _ = _run_mode(False)
    require(m1 == m2 == 1304 and sem1 == sem2 and anc1 == anc2)
    # Verify 1302 and 1303 anchors
    require(
        states1[1302]["positions"]["A03"]["location_id"] == "LIVING_ROOM"
        and states1[1302]["positions"]["A03"]["current_activity"] == "alone"
        and states1[1302]["positions"]["A02"]["location_id"] == "GARDEN"
        and states1[1302]["positions"]["A02"]["current_activity"] == "read"
        and not states1[1302]["mutual_a02_a03"]
        and not states1[1303]["mutual_a02_a03"]
    )
    reset_1301()
    return {
        "minute": 1304,
        "signature": sig2,
        "semantic_signature": sem2,
        "world_version_native": wv2,
        "world_version_minute_by_minute": wv1,
        "native_matches_minute_by_minute": True,
        "minute_1302": states1[1302],
        "minute_1303": states1[1303],
        **anc2,
    }
