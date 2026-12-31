"""Frozen (1980, 2220] offline runner, 8-layer evaluation hook, sensitivity, and parity checks for 5B."""

import json
import os
import subprocess
import sys
from itertools import combinations
from unittest.mock import patch

from eden.decisions import bind
from eden.memory import MemoryRetriever
from eden.p34a2_route import Windows
from eden.p34a_route import ACTORS, targets
from eden.p34b1 import parallel
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest
from eden.social import CONTACT, FREE, verify_relay_source

from tools.eden_crossday_verify import actions
from tools.eden_crossday_verify import audit as audit5a
from tools.eden_crossday_verify import history as history5a
from tools.eden_dialogue_trial import branch as b4d
from tools.eden_encounter_followup import menu as menu4e
from tools.eden_talk_opportunity.state import mutual
from tools.eden_target_branch import world as w3b

from . import audit, handoff

WINDOW_START = audit.WINDOW_START  # 1980
WINDOW_OPEN_MINUTE = audit.WINDOW_OPEN_MINUTE  # 2100
WINDOW_END = audit.WINDOW_END  # 2220
MAX_MODEL_SLOTS = 12
MAX_SENSITIVITY_TRAJECTORIES = 12


class Boundary(Exception):
    pass


def batch_signature(packet):
    return digest(
        [
            [a, r.execution, estimate(r.body), decoded, relay_bound, mode]
            for a, (r, decoded, relay_bound, mode) in packet.items()
        ]
    )


def first_legal_display_pick_policy(_minute, packet):
    """Frozen actor-agnostic offline policy: pick display option 1 in original menu order.

    Position bias note: always selects display pick 1 after deterministic menu projection;
    strictly an offline counterfactual policy, never a resident's real choice.
    """
    return {a: min(packet[a][1]) for a in sorted(packet)}


def _next_event_minute(day, target_end):
    s = day.e._state
    return min([target_end] + [q.scheduled_minute for q in s.pending_events])


def _classify_observed_layer(ev, final_route, model_menu_built, rejected_reason=None):
    """Strictly evidence-driven 8-layer classification for one actor evaluation."""
    if rejected_reason is not None:
        return "request_rejected"
    if model_menu_built:
        return "complete_legal_model_menu"
    if final_route in ("local", "rule"):
        return "local_decision_only"
    if ev["busy_before_prepare"] or not ev["open_social_slots"]:
        return "no_trigger_condition"
    if not (ev["free_start"] or ev["new_peers"] or ev["joinable"]):
        return "no_trigger_condition"
    if ev["window_filter_called"]:
        if ev["window_filter_reason"].startswith("spent_"):
            return "window_spent"
        if ev["window_filter_reason"] == "empty":
            return "empty_candidates"
        if not ev["filtered_contact_candidates"] and ev["raw_contact_candidates"]:
            return "candidate_filtered"
    if not ev["raw_contact_candidates"]:
        return "empty_candidates"
    return "unknown"


def run_trajectory(
    day,
    reset_1980,
    answers,
    handoff_1301,
    *,
    policy=first_legal_display_pick_policy,
    first_batch_override=None,
    trajectory_id="baseline",
    source_label="offline_deterministic_policy:first_legal_display_pick",
    depends_on_prior_choices=False,
    max_slots=MAX_MODEL_SLOTS,
    target_end=WINDOW_END,
    minute_by_minute=False,
    stop_at_first_model_batch=False,
    fixed_choices_by_minute=None,
):
    """Execute one isolated offline trajectory over (1980, target_end] with atomic batch commits."""
    reset_1980()
    require(not answers and day.e._state.current_time == WINDOW_START)
    require(WINDOW_START < target_end <= WINDOW_END)

    invoke = b4d.world.Gateway.invoke_batch
    orig_prepare_batch = parallel.Batch.prepare
    orig_chat_options = parallel.Batch.chat_options
    orig_retrieve = MemoryRetriever.retrieve
    orig_win_filter = Windows.filter

    observer = audit.WindowAudit(
        day,
        handoff_1301,
        trajectory_id=trajectory_id,
        source_label=source_label,
        depends_on_prior_choices=depends_on_prior_choices,
    )
    previous = w3b.point(day)
    batches = {}
    observations = {}
    slot_count = 0
    first_batch_seen = False
    first_batch_frozen = None
    recorded_choices_by_minute = {}

    def trace_memory(store, a, *args, **kwargs):
        views = orig_retrieve(store, a, *args, **kwargs)
        observations.setdefault("retrieved", {})[a] = views
        return views

    def cap_prepare(b, a):
        batches[a] = b
        s = b.s
        t = b.t
        r = s.routines[a]
        room = b.room(a)
        peers = sorted(
            x
            for x in s.rooms[room].occupants
            if x != a and x in s.routines and b.together(a, x)
        )
        prev_seen = sorted(b.z.seen.get(a, []))
        new_peers = sorted(set(peers) - set(prev_seen))
        x_item = r.plan.items[0] if r.plan and r.plan.items else None
        free_start = bool(
            not r.activity
            and x_item is not None
            and x_item.goal in FREE
            and x_item.room == room
            and x_item.earliest <= t
        )
        joinable = any(
            not h.private and h.room == room and h.turns == 0
            for h in b.z.chats.values()
        )
        slots = [t // 1440 * 1440 + w for w in b.cfg.windows if w <= t % 1440]
        cur_w = slots[-1] if slots else None
        win_before = (
            (b.z.window_state or {}).get(a, {}).get(str(cur_w), "open")
            if cur_w is not None
            else None
        )
        busy_before = a in b.busy
        act = r.activity
        ev_rec = {
            "minute": t,
            "actor": a,
            "room": room,
            "moving": bool(s.position(a).destination_id),
            "activity": s.position(a).current_activity,
            "interruptible": act.interruptible if act else None,
            "busy_before_prepare": busy_before,
            "in_chat": any(a in h.members for h in b.z.chats.values()),
            "free_start": free_start,
            "peers": peers,
            "previously_seen": prev_seen,
            "new_peers": new_peers,
            "joinable": joinable,
            "open_social_slots": slots,
            "active_window_id": cur_w,
            "window_before": win_before,
            "window_after": None,
            "window_filter_called": False,
            "window_filter_reason": None,
            "raw_contact_candidates": [],
            "filtered_contact_candidates": [],
            "route": "none",
            "model_menu_built": False,
            "observed_layer": "unknown",
        }
        observations.setdefault("eval_by_actor", {})[a] = ev_rec
        res = orig_prepare_batch(b, a)
        ev_rec["window_after"] = (
            (b.z.window_state or {}).get(a, {}).get(str(cur_w), "open")
            if cur_w is not None
            else None
        )
        ev_rec["filtered_contact_candidates"] = sorted(
            {f"{k}:{tgt}" for k, tgt, _ in b.extra.get(a, ()) if k in CONTACT}
        )
        return res

    def cap_win_filter(win, b, a, w, visible, reasons):
        raw_contacts = sorted(
            {f"{k}:{tgt}" for k, tgt, _ in b.extra.get(a, ()) if k in CONTACT}
        )
        ok = orig_win_filter(win, b, a, w, visible, reasons)
        ev_rec = observations.get("eval_by_actor", {}).get(a)
        if ev_rec is not None:
            ev_rec["window_filter_called"] = True
            ev_rec["raw_contact_candidates"] = raw_contacts
            if win.pending:
                ev_rec["window_filter_reason"] = win.pending[-1]["reason"]
        return ok

    def cap_chat_opts(b, a, chat):
        batches[a] = b
        return orig_chat_options(b, a, chat)

    def step(t, choices=None, expected=None):
        batches.clear()
        observations.clear()
        observations.update(
            retrieved={},
            sightings=[],
            local_decisions=[],
            contexts_info={},
            eval_by_actor={},
            evaluations=[],
            rejected={},
        )
        pending = {}
        frozen = {}
        orig_g_prepare = day.g.prepare

        def prepare_5b(s, a, c, k, *args):
            r = orig_g_prepare(s, a, c, k, *args)
            if r.body is not None and k == "decide":
                if t >= WINDOW_END or t <= WINDOW_START:
                    raise Boundary("minute_cap")
                try:
                    frozen[a] = menu4e.freeze_request(day, s, a, c, r, batches.get(a))
                    return frozen[a][0]
                except (menu4e.ScopeTruncated, menu4e.MenuRejected) as exc:
                    observations["rejected"][a] = (type(exc), str(exc))
                    return r
            return r

        def ask(g, s, c, k, r, *args):
            for u, v in combinations(ACTORS, 2):
                if mutual(s, u, v):
                    observations["sightings"].append(
                        [s.current_time, [u, v], s.position(u).location_id]
                    )
            for a in sorted(r):
                desc = g.describe(a, c[a], k, r[a])
                ev_rec = observations.get("eval_by_actor", {}).get(a)
                if ev_rec is not None:
                    ev_rec["route"] = desc["route"]
                    ev_rec["model_menu_built"] = (
                        r[a].body is not None and a not in observations["rejected"]
                    )
                if r[a].body is None and k == "decide":
                    observations["local_decisions"].append(
                        {
                            "minute": s.current_time,
                            "actor": a,
                            "route": desc["route"],
                            "reasons": list(c[a].reasons),
                        }
                    )

            # Fail closed immediately if any actor in this atomic batch hit ScopeTruncated / MenuRejected
            if observations["rejected"]:
                raw_info = {}
                for a in sorted(r):
                    if r[a].body is None:
                        continue
                    refs = targets(c[a])
                    payload = json.loads(r[a].body["messages"][1]["content"])
                    decoded_raw, _, _ = menu4e.decode_options(c[a], r[a])
                    rej_cls, rej_msg = observations["rejected"].get(a, (None, None))
                    fw_check = None
                    if a in audit.PAIR:
                        fw_check = audit5a.inspect_farewell_in_request(
                            day,
                            s,
                            a,
                            s.current_time,
                            r[a],
                            payload,
                            observations.get("retrieved", {}).get(a, []),
                            {},
                            handoff_1301["farewell_memories"][a],
                        )
                    raw_info[a] = {
                        "room": s.position(a).location_id,
                        "reasons": list(c[a].reasons),
                        "visible_peers": sorted(
                            refs[x.ref] for x in c[a].observation.peers
                        ),
                        "option_kinds": sorted(payload.get("options", ())),
                        "menu_count": len(decoded_raw),
                        "rejected": rej_cls is not None,
                        "rejected_reason": rej_msg,
                        "raw_quote": estimate(r[a].body),
                        "pre_rejection_active_options_by_peer": {
                            b: actions.classify_active_options(decoded_raw, b)
                            for b in ACTORS
                            if b != a
                        },
                        "pre_rejection_farewell_memory": fw_check,
                    }
                evals_rej = []
                for a in sorted(observations["eval_by_actor"]):
                    ev = dict(observations["eval_by_actor"][a])
                    rej_msg = (
                        observations["rejected"][a][1]
                        if a in observations["rejected"]
                        else None
                    )
                    ev["observed_layer"] = _classify_observed_layer(
                        ev, ev["route"], ev["model_menu_built"], rejected_reason=rej_msg
                    )
                    ev["rejected_reason"] = rej_msg
                    evals_rej.append(ev)
                first_a = min(observations["rejected"])
                exc_cls, exc_msg = observations["rejected"][first_a]
                err = exc_cls(exc_msg)
                err.rejected_evals = evals_rej
                err.rejected_raw_info = raw_info
                raise err

            ids = sorted(a for a in r if r[a].body is not None)
            if not ids:
                return invoke(g, s, c, k, r, *args)
            if t >= WINDOW_END or t <= WINDOW_START:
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
            pending.update(packet)
            if choices is None:
                err = Boundary("freeze")
                err.packet = packet
                err.contexts_info = dict(observations["contexts_info"])
                raise err

            require(
                expected == batch_signature(packet)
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
            for a, (req, _decoded, _relay_bound, _mode) in packet.items():
                chosen = bind(c[a], result[a][0])
                require(
                    chosen is not None
                    and chosen.option_id
                    == req.view.ids[req.original(req.execution, choices[a])["pick"] - 1]
                )
            require(not answers)
            return result

        with (
            patch.object(MemoryRetriever, "retrieve", trace_memory),
            patch.object(parallel.Batch, "prepare", cap_prepare),
            patch.object(Windows, "filter", cap_win_filter),
            patch.object(parallel.Batch, "chat_options", cap_chat_opts),
            patch.object(day.g, "prepare", prepare_5b),
            patch.object(b4d.world.Gateway, "invoke_batch", ask),
        ):
            day.execute("advance", target=t)
        require(bool(pending) == bool(choices))

        # Finalize per-actor evaluation records for this committed minute
        evals_out = []
        for a in sorted(observations["eval_by_actor"]):
            ev = observations["eval_by_actor"][a]
            ev["observed_layer"] = _classify_observed_layer(
                ev, ev["route"], ev["model_menu_built"]
            )
            evals_out.append(ev)
        observations["evaluations"] = evals_out

    while day.e._state.current_time < target_end:
        before_t = day.e._state.current_time
        before_pending_mins = {q.scheduled_minute for q in day.e._state.pending_events}
        minute = (
            before_t + 1 if minute_by_minute else _next_event_minute(day, target_end)
        )
        require(minute > before_t and minute <= target_end)

        # Record whether 2100 had a native scheduled event if this step crosses or lands on 2100
        if (
            before_t < WINDOW_OPEN_MINUTE <= minute
            and observer.minute_2100_had_scheduled_event is None
        ):
            observer.minute_2100_had_scheduled_event = (
                WINDOW_OPEN_MINUTE in before_pending_mins
            )

        with b4d.h.replay.snapshot(day) as restore:
            try:
                step(minute)
            except menu4e.ScopeTruncated as exc:
                restore()
                observer.record_rejected_batch(
                    minute,
                    "scope_truncated",
                    str(exc),
                    getattr(exc, "rejected_evals", []),
                    getattr(exc, "rejected_raw_info", {}),
                )
                return (
                    observer.summarize(
                        day,
                        "scope_truncated",
                        trigger={
                            "minute": minute,
                            "reason": "scope_truncated",
                            "detail": str(exc),
                        },
                        slot_count=slot_count,
                    ),
                    w3b.point(day),
                    first_batch_frozen,
                    recorded_choices_by_minute,
                )
            except menu4e.MenuRejected as exc:
                restore()
                observer.record_rejected_batch(
                    minute,
                    "menu_rejected",
                    str(exc),
                    getattr(exc, "rejected_evals", []),
                    getattr(exc, "rejected_raw_info", {}),
                )
                return (
                    observer.summarize(
                        day,
                        "menu_rejected",
                        trigger={
                            "minute": minute,
                            "reason": "menu_rejected",
                            "detail": str(exc),
                        },
                        slot_count=slot_count,
                    ),
                    w3b.point(day),
                    first_batch_frozen,
                    recorded_choices_by_minute,
                )
            except Boundary as err:
                restore()
                if str(err) != "freeze":
                    return (
                        observer.summarize(
                            day,
                            str(err),
                            trigger={
                                "minute": minute,
                                "reason": str(err),
                                "detail": str(err),
                            },
                            slot_count=slot_count,
                        ),
                        w3b.point(day),
                        first_batch_frozen,
                        recorded_choices_by_minute,
                    )

                packet = err.packet
                sig = batch_signature(packet)
                require(w3b.point(day) == previous)
                if not first_batch_seen:
                    first_batch_seen = True
                    first_batch_frozen = {
                        "minute": minute,
                        "sub_interval": audit.sub_interval_for(minute),
                        "actors": sorted(packet),
                        "signature": sig,
                        "reasons": {
                            a: err.contexts_info[a]["reasons"] for a in sorted(packet)
                        },
                        "modes": {a: packet[a][3] for a in sorted(packet)},
                        "quotes": {
                            a: estimate(packet[a][0].body) for a in sorted(packet)
                        },
                        "menus": {
                            a: [
                                {
                                    "pick": n,
                                    "choice": d["choice"],
                                    "target": d["target"],
                                    "goal": d["goal"],
                                    "room": d["room"],
                                }
                                for n, d in sorted(packet[a][1].items())
                            ]
                            for a in sorted(packet)
                        },
                        "active_options": {
                            a: {
                                b: actions.classify_active_options(packet[a][1], b)
                                for b in ACTORS
                                if b != a
                            }
                            for a in sorted(packet)
                        },
                    }
                    if stop_at_first_model_batch:
                        return (
                            observer.summarize(
                                day,
                                "first_model_batch_frozen",
                                trigger={
                                    "minute": minute,
                                    "reason": "first_model_batch_frozen",
                                    "actors": sorted(packet),
                                },
                                slot_count=slot_count,
                            ),
                            w3b.point(day),
                            first_batch_frozen,
                            recorded_choices_by_minute,
                        )

                # Whole-batch slot cap check BEFORE dispatch
                if slot_count + len(packet) > max_slots:
                    observer.record_unexecuted_candidate(minute, "dispatch_cap", packet)
                    return (
                        observer.summarize(
                            day,
                            "dispatch_cap",
                            trigger={
                                "minute": minute,
                                "reason": "dispatch_cap",
                                "used_slots": slot_count,
                                "batch_size": len(packet),
                                "max_slots": max_slots,
                            },
                            slot_count=slot_count,
                        ),
                        w3b.point(day),
                        first_batch_frozen,
                        recorded_choices_by_minute,
                    )

                if fixed_choices_by_minute is not None:
                    choices = dict(fixed_choices_by_minute[minute])
                elif first_batch_override is not None and slot_count == 0:
                    choices = dict(first_batch_override)
                else:
                    choices = policy(minute, packet)

                recorded_choices_by_minute[minute] = dict(choices)
                slot_count += len(packet)
                step(minute, choices, sig)
            else:
                choices = {}
                packet = {}

        row = {
            "minute": minute,
            "choices": choices,
            "actors": sorted(packet),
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
        observer.commit(row, day, packet, observations)
        if minute in (2099, 2100, 2101, 2220):
            observer.record_key_checkpoint(
                day, minute, had_scheduled_event=(minute in before_pending_mins)
            )
        previous = w3b.point(day)

    return (
        observer.summarize(day, "complete", trigger=None, slot_count=slot_count),
        w3b.point(day),
        first_batch_frozen,
        recorded_choices_by_minute,
    )


def verify_hook_off_with_model_batches(
    day,
    reset_1980,
    answers,
    choices_by_minute,
    expected_summary,
    expected_point,
    *,
    target_end=WINDOW_END,
):
    """Replay with ALL observation hooks OFF, feeding identical offline answers; compare batch-by-batch."""
    reset_1980()
    require(not answers and day.e._state.current_time == WINDOW_START)
    orig_invoke = b4d.world.Gateway.invoke_batch
    orig_prepare = day.g.prepare
    orig_chat_prepare = parallel.Batch.prepare
    orig_chat_opts = parallel.Batch.chat_options

    batches_ctx = {}
    hook_off_batches = []
    frozen = {}

    def cap_p(b, a):
        batches_ctx[a] = b
        return orig_chat_prepare(b, a)

    def cap_c(b, a, chat):
        batches_ctx[a] = b
        return orig_chat_opts(b, a, chat)

    def prep(s, a, c, k, *args):
        r = orig_prepare(s, a, c, k, *args)
        if r.body is not None and k == "decide":
            frozen[a] = menu4e.freeze_request(day, s, a, c, r, batches_ctx.get(a))
            return frozen[a][0]
        return r

    def ask(g, s, c, k, r, *args):
        ids = sorted(a for a in r if r[a].body is not None)
        if ids:
            t = s.current_time
            picks = choices_by_minute[t]
            require(sorted(picks) == ids)
            pkt = {a: frozen[a] for a in ids}
            for a in ids:
                req = pkt[a][0]
                r[a] = req
                answers[a] = req.original(req.execution, picks[a])
            hook_off_batches.append(
                {
                    "minute": t,
                    "actors": ids,
                    "quotes": {a: estimate(pkt[a][0].body) for a in ids},
                    "choices": dict(picks),
                    "selected": {a: pkt[a][1][picks[a]]["choice"] for a in ids},
                    "targets": {a: pkt[a][1][picks[a]]["target"] for a in ids},
                }
            )
        return orig_invoke(g, s, c, k, r, *args)

    stop_t = expected_summary["last_committed_minute"]
    with (
        patch.object(parallel.Batch, "prepare", cap_p),
        patch.object(parallel.Batch, "chat_options", cap_c),
        patch.object(day.g, "prepare", prep),
        patch.object(b4d.world.Gateway, "invoke_batch", ask),
    ):
        while day.e._state.current_time < stop_t:
            nxt = _next_event_minute(day, stop_t)
            batches_ctx.clear()
            frozen.clear()
            day.execute("advance", target=nxt)

    # If the expected trajectory stopped on scope_truncated/menu_rejected, verify hooks-OFF hits the exact same stop!
    hook_off_same_stop = True
    if expected_summary["status"] in ("scope_truncated", "menu_rejected"):
        trig_min = expected_summary["trigger"]["minute"]
        trig_detail = expected_summary["trigger"]["detail"]
        hook_off_same_stop = False
        with (
            b4d.h.replay.snapshot(day) as restore_stop,
            patch.object(parallel.Batch, "prepare", cap_p),
            patch.object(parallel.Batch, "chat_options", cap_c),
            patch.object(day.g, "prepare", prep),
            patch.object(b4d.world.Gateway, "invoke_batch", ask),
        ):
            try:
                day.execute("advance", target=trig_min)
            except (menu4e.ScopeTruncated, menu4e.MenuRejected) as exc:
                restore_stop()
                hook_off_same_stop = str(exc) == trig_detail

    off_point = w3b.point(day)
    exp_batches = [
        {
            "minute": b["minute"],
            "actors": b["actors"],
            "quotes": b["quotes"],
            "choices": b["choices"],
            "selected": b["selected"],
            "targets": b["targets"],
        }
        for b in expected_summary["batch_ledger"]
    ]
    batches_match = hook_off_batches == exp_batches
    point_match = off_point == expected_point
    require(batches_match and point_match and hook_off_same_stop)
    return {
        "hook_off_batches_checked": len(hook_off_batches),
        "hook_off_batches_match": batches_match,
        "hook_off_point_match": point_match,
        "hook_off_same_stop": hook_off_same_stop,
        "hook_off_point": off_point,
        "expected_point": expected_point,
    }


def run_full_5b_observation(*, root=history5a.ROOT, run_isolated_checkout=True):
    """Execute complete 5B offline observation over (1980, 2220] from verified 1980 snapshot."""
    taxonomy = actions.verify_taxonomy()
    with handoff.verified_1980_handoff(
        root=root, run_isolated_checkout=run_isolated_checkout
    ) as (day, reset_1980, answers, meta):
        handoff_1301 = meta["handoff_1301"]

        # 1. Deterministic prefix up to first pending model batch (or complete at 2220)
        prefix_sum, prefix_pt, first_batch, _ = run_trajectory(
            day,
            reset_1980,
            answers,
            handoff_1301,
            trajectory_id="deterministic_prefix",
            source_label="deterministic_prefix_from_verified_1980",
            depends_on_prior_choices=False,
            stop_at_first_model_batch=True,
        )

        # 2. Baseline trajectory with frozen first_legal_display_pick policy
        base_sum, base_pt, _, base_choices = run_trajectory(
            day,
            reset_1980,
            answers,
            handoff_1301,
            trajectory_id="baseline",
            source_label=(
                "deterministic_from_verified_1980_no_model_batch"
                if first_batch is None
                else "offline_deterministic_policy:first_legal_display_pick"
            ),
            depends_on_prior_choices=(
                first_batch is not None
                and (prefix_sum["first_target_pair_opportunity_post_1100"] is None)
            ),
            stop_at_first_model_batch=False,
        )
        # Recompute depends_on_prior_choices cleanly: True only if first target batch k > 1
        base_k = base_sum["future_cost_for_first_target_opportunity"][
            "first_target_batch_index_k"
        ]
        if base_k == 1:
            base_sum["depends_on_prior_choices"] = False
            base_sum["future_cost_for_first_target_opportunity"] = (
                audit.compute_future_cost_quantities(
                    base_sum["batch_ledger"],
                    1,
                    trajectory_id="baseline",
                    depends_on_prior_choices=False,
                )
            )
        elif base_k is not None and base_k > 1:
            base_sum["depends_on_prior_choices"] = True
            base_sum["future_cost_for_first_target_opportunity"] = (
                audit.compute_future_cost_quantities(
                    base_sum["batch_ledger"],
                    base_k,
                    trajectory_id="baseline",
                    depends_on_prior_choices=True,
                )
            )

        # 3. Minute-by-minute advance (capturing 2099, 2100, 2101, 2220 checkpoints) vs native event-jump
        mbm_sum, _mbm_pt, mbm_first, mbm_choices = run_trajectory(
            day,
            reset_1980,
            answers,
            handoff_1301,
            trajectory_id="minute_by_minute_parity",
            source_label="minute_by_minute_parity_check",
            minute_by_minute=True,
            stop_at_first_model_batch=False,
            fixed_choices_by_minute=base_choices if base_choices else None,
            target_end=WINDOW_END,
        )
        mbm_business_equal = (
            mbm_first == first_batch
            and mbm_choices == base_choices
            and mbm_sum["status"] == base_sum["status"]
            and mbm_sum["trigger"] == base_sum["trigger"]
            and mbm_sum["last_committed_minute"] == base_sum["last_committed_minute"]
            and mbm_sum["primary_endpoint"] == base_sum["primary_endpoint"]
            and mbm_sum["batch_ledger"] == base_sum["batch_ledger"]
            and mbm_sum["co_presence"] == base_sum["co_presence"]
            and mbm_sum["opportunities_pre_1100"] == base_sum["opportunities_pre_1100"]
            and mbm_sum["opportunities_post_1100"]
            == base_sum["opportunities_post_1100"]
            and mbm_sum["window_2100_analysis"][
                "first_natural_evaluation_at_or_after_2100"
            ]
            == base_sum["window_2100_analysis"][
                "first_natural_evaluation_at_or_after_2100"
            ]
        )
        # Attach read-only 2099/2100/2101/2220 checkpoints captured cleanly during minute-by-minute check
        key_checkpoints = mbm_sum["window_2100_analysis"]["key_minute_checkpoints"]
        if (
            base_sum["window_2100_analysis"]["minute_2100_checkpoint"] is None
            and "2100" in key_checkpoints
        ):
            base_sum["window_2100_analysis"]["minute_2100_checkpoint"] = (
                key_checkpoints["2100"]
            )
            base_sum["window_2100_analysis"]["key_minute_checkpoints"] = key_checkpoints
            for a in ("A02", "A03"):
                base_sum["memory_audit_1300_farewell"][a]["storage_at_2100"] = mbm_sum[
                    "memory_audit_1300_farewell"
                ][a]["storage_at_2100"]

        # 4. Hook-OFF equivalence check WITH model batches (under identical offline answers)
        hook_off = verify_hook_off_with_model_batches(
            day,
            reset_1980,
            answers,
            base_choices,
            base_sum,
            base_pt,
            target_end=base_sum["last_committed_minute"],
        )

        # 5. Limited first-batch sensitivity analysis (up to 12 deduplicated trajectories including baseline)
        sensitivity_runs = []
        if first_batch is None:
            theoretical_count = 1
            covered_count = 1
            omitted_count = 0
            omitted_note = "no_model_batch_in_frozen_window_baseline_only"
        else:
            base_picks = {
                a: first_batch["menus"][a][0]["pick"] for a in first_batch["actors"]
            }
            variants = []
            for a in first_batch["actors"]:
                for opt in first_batch["menus"][a]:
                    if opt["pick"] != base_picks[a]:
                        cand = dict(base_picks)
                        cand[a] = opt["pick"]
                        variants.append(
                            (a, opt["pick"], opt["choice"], opt["target"], cand)
                        )
            theoretical_count = 1 + len(variants)
            to_run = variants[: MAX_SENSITIVITY_TRAJECTORIES - 1]
            for actor_v, pick_v, choice_v, target_v, override in to_run:
                tid = f"first_batch_{actor_v}_pick_{pick_v}"
                s_rep, s_pt, _, _ = run_trajectory(
                    day,
                    reset_1980,
                    answers,
                    handoff_1301,
                    first_batch_override=override,
                    trajectory_id=tid,
                    source_label=f"offline_sensitivity:{actor_v}_pick_{pick_v}",
                    depends_on_prior_choices=True,
                )
                sk = s_rep["future_cost_for_first_target_opportunity"][
                    "first_target_batch_index_k"
                ]
                if sk == 1:
                    s_rep["depends_on_prior_choices"] = False
                    s_rep["future_cost_for_first_target_opportunity"] = (
                        audit.compute_future_cost_quantities(
                            s_rep["batch_ledger"],
                            1,
                            trajectory_id=tid,
                            depends_on_prior_choices=False,
                        )
                    )
                sensitivity_runs.append(
                    {
                        "id": tid,
                        "varied_actor": actor_v,
                        "varied_pick": pick_v,
                        "varied_choice": choice_v,
                        "varied_target": target_v,
                        "point_end": s_pt,
                        "summary": s_rep,
                    }
                )
            covered_count = 1 + len(sensitivity_runs)
            omitted_count = theoretical_count - covered_count
            omitted_note = (
                "none"
                if omitted_count == 0
                else f"capped_at_{MAX_SENSITIVITY_TRAJECTORIES}_by_protocol"
            )

        reset_1980()
        return {
            "stage": "P3.4B-2C-5B",
            "taxonomy": taxonomy,
            "verified_4er": meta["verified_4er"],
            "equivalence_1860": meta["equivalence_1860"],
            "cross_check_5a": meta["cross_check_5a"],
            "state_1980": meta["state_1980"],
            "continuity_check": meta["continuity_check"],
            "point_1860_extended": meta["point_1860_extended"],
            "point_1980": meta["point_1980"],
            "deterministic_prefix": {
                "first_model_batch": first_batch,
                "point_end": prefix_pt,
                "summary": prefix_sum,
            },
            "conditional_trajectories": {
                "policy_name": "first_legal_display_pick",
                "policy_rule": "Select display option 1 in original menu order (actor-agnostic; position bias noted; never real resident choice).",
                "max_slots_per_trajectory": MAX_MODEL_SLOTS,
                "baseline": {
                    "id": "baseline",
                    "point_end": base_pt,
                    "summary": base_sum,
                },
                "sensitivity": {
                    "theoretical_count": theoretical_count,
                    "covered_count": covered_count,
                    "omitted_count": omitted_count,
                    "omitted_note": omitted_note,
                    "trajectories": sensitivity_runs,
                },
            },
            "parity_checks": {
                "minute_by_minute_equals_event_jump": mbm_business_equal,
                "minute_by_minute_first_batch_equal": mbm_first == first_batch,
                "minute_by_minute_choices_equal": mbm_choices == base_choices,
                "key_minute_checkpoints": key_checkpoints,
                **hook_off,
            },
        }


def verify_two_process_5b_replay(root=history5a.ROOT):
    """Spawn two independent offline Python processes and verify identical 5B digests."""
    script = """
import json
from eden.pilot import offline
from eden.projection import digest
from tools.eden_crossday_window import runner

with offline():
    res = runner.run_full_5b_observation(run_isolated_checkout=False)
    base = res["conditional_trajectories"]["baseline"]
    print(json.dumps({
        "point_1980": res["point_1980"],
        "prefix_point": res["deterministic_prefix"]["point_end"],
        "baseline_point": base["point_end"],
        "first_model_batch": res["deterministic_prefix"]["first_model_batch"],
        "primary_endpoint": base["summary"]["primary_endpoint"],
        "co_presence": base["summary"]["co_presence"],
        "memory_audit": base["summary"]["memory_audit_1300_farewell"],
        "sensitivity_points": [t["point_end"] for t in res["conditional_trajectories"]["sensitivity"]["trajectories"]],
        "full_digest": digest(res),
    }, ensure_ascii=False))
"""
    env = {
        "PATH": os.defpath,
        "PYTHONPATH": f"{root / 'eden-server/src'}:{root}",
        "HOME": os.environ.get("HOME", ""),
        "USER": os.environ.get("USER", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    outputs = []
    for _ in range(2):
        proc = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"5B replay subprocess failed: {proc.stderr.strip()}")
        outputs.append(json.loads(proc.stdout))
    require(outputs[0] == outputs[1])
    return {
        "processes": 2,
        "exact_match": True,
        **outputs[0],
    }
