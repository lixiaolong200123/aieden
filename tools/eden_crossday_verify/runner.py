"""Frozen (1860, 1980] offline runner, deterministic prefix, sensitivity, and parity checks."""

import json
import os
import subprocess
import sys
from itertools import combinations
from unittest.mock import patch

from eden.decisions import bind
from eden.memory import MemoryRetriever
from eden.p34a_route import ACTORS, targets
from eden.p34b1 import parallel
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest
from eden.social import verify_relay_source

from tools.eden_dialogue_trial import branch as b4d
from tools.eden_encounter_followup import menu as menu4e
from tools.eden_talk_opportunity.state import mutual
from tools.eden_target_branch import world as w3b

from . import actions, audit, boundary, history

WINDOW_START = 1860
WINDOW_END = 1980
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


def run_trajectory(
    day,
    reset_1860,
    answers,
    handoff_1301,
    *,
    policy=first_legal_display_pick_policy,
    first_batch_override=None,
    source_label="offline_deterministic_policy:first_legal_display_pick",
    max_slots=MAX_MODEL_SLOTS,
    target_end=WINDOW_END,
    minute_by_minute=False,
    stop_at_first_model_batch=False,
):
    """Execute one isolated offline trajectory over (1860, target_end] with atomic batch commits."""
    reset_1860()
    require(not answers and day.e._state.current_time == WINDOW_START)
    require(WINDOW_START < target_end <= WINDOW_END)

    invoke = b4d.world.Gateway.invoke_batch
    orig_prepare_batch = parallel.Batch.prepare
    orig_chat_options = parallel.Batch.chat_options
    orig_retrieve = MemoryRetriever.retrieve

    observer = audit.CrossDayAudit(day, handoff_1301, source_label=source_label)
    previous = w3b.point(day)
    batches = {}
    observations = {}
    slot_count = 0
    holds = []
    first_batch_seen = False
    first_batch_frozen = None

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
        batches.clear()
        observations.clear()
        observations.update(
            retrieved={}, sightings=[], local_decisions=[], contexts_info={}
        )
        pending = {}
        frozen = {}
        orig_g_prepare = day.g.prepare

        def prepare_5a(s, a, c, k, *args):
            r = orig_g_prepare(s, a, c, k, *args)
            if r.body is not None and k == "decide":
                if t >= WINDOW_END or t <= WINDOW_START:
                    raise Boundary("minute_cap")
                frozen[a] = menu4e.freeze_request(day, s, a, c, r, batches.get(a))
                return frozen[a][0]
            return r

        def ask(g, s, c, k, r, *args):
            for u, v in combinations(ACTORS, 2):
                if mutual(s, u, v):
                    observations["sightings"].append(
                        [s.current_time, [u, v], s.position(u).location_id]
                    )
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
                err.retrieved = dict(observations["retrieved"])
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
            patch.object(parallel.Batch, "chat_options", cap_chat_opts),
            patch.object(day.g, "prepare", prepare_5a),
            patch.object(b4d.world.Gateway, "invoke_batch", ask),
        ):
            day.execute("advance", target=t)
        require(bool(pending) == bool(choices))

    while day.e._state.current_time < target_end:
        minute = (
            day.e._state.current_time + 1
            if minute_by_minute
            else _next_event_minute(day, target_end)
        )
        require(minute > day.e._state.current_time and minute <= target_end)

        with b4d.h.replay.snapshot(day) as restore:
            try:
                step(minute)
            except menu4e.ScopeTruncated as exc:
                restore()
                return (
                    observer.summarize(
                        day,
                        "scope_truncated",
                        trigger={"minute": minute, "detail": str(exc)},
                        slot_count=slot_count,
                        holds=holds,
                    ),
                    w3b.point(day),
                    first_batch_frozen,
                )
            except menu4e.MenuRejected as exc:
                restore()
                return (
                    observer.summarize(
                        day,
                        "menu_rejected",
                        trigger={"minute": minute, "detail": str(exc)},
                        slot_count=slot_count,
                        holds=holds,
                    ),
                    w3b.point(day),
                    first_batch_frozen,
                )
            except Boundary as err:
                restore()
                if str(err) != "freeze":
                    return (
                        observer.summarize(
                            day,
                            str(err),
                            trigger={"minute": minute, "detail": str(err)},
                            slot_count=slot_count,
                            holds=holds,
                        ),
                        w3b.point(day),
                        first_batch_frozen,
                    )

                packet = err.packet
                sig = batch_signature(packet)
                require(w3b.point(day) == previous)
                if not first_batch_seen:
                    first_batch_seen = True
                    first_batch_frozen = {
                        "minute": minute,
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
                    }
                    if stop_at_first_model_batch:
                        return (
                            observer.summarize(
                                day,
                                "first_model_batch_frozen",
                                trigger={"minute": minute, "actors": sorted(packet)},
                                slot_count=slot_count,
                                holds=holds,
                            ),
                            w3b.point(day),
                            first_batch_frozen,
                        )

                # Whole-batch slot cap check BEFORE dispatch
                if slot_count + len(packet) > max_slots:
                    return (
                        observer.summarize(
                            day,
                            "dispatch_cap",
                            trigger={
                                "minute": minute,
                                "used_slots": slot_count,
                                "batch_size": len(packet),
                                "max_slots": max_slots,
                            },
                            slot_count=slot_count,
                            holds=holds,
                        ),
                        w3b.point(day),
                        first_batch_frozen,
                    )

                if first_batch_override is not None and slot_count == 0:
                    choices = dict(first_batch_override)
                else:
                    choices = policy(minute, packet)

                quotes = [estimate(packet[a][0].body) for a in sorted(packet)]
                holds.append(
                    [
                        minute,
                        sorted(packet),
                        [q["wire_bytes"] for q in quotes],
                        sum(q["estimated_cost"] for q in quotes),
                    ]
                )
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
        previous = w3b.point(day)

    return (
        observer.summarize(
            day, "complete", trigger=None, slot_count=slot_count, holds=holds
        ),
        w3b.point(day),
        first_batch_frozen,
    )


def run_without_hooks(day, reset_1860, answers, target_end=WINDOW_END):
    """Run (1860, target_end] with ZERO observation hooks installed to prove hook invariance."""
    reset_1860()
    require(not answers and day.e._state.current_time == WINDOW_START)
    day.execute("advance", target=target_end)
    return (
        w3b.point(day),
        day.e._state.current_time,
        len(day.events),
        len(day.decisions),
    )


def run_full_observation(*, root=history.ROOT, run_isolated_checkout=True):
    """Execute full 5A observation: verified 1860 handoff, prefix, baseline, sensitivity, parity."""
    taxonomy = actions.verify_taxonomy()
    with boundary.verified_extended_1860(
        root=root, run_isolated_checkout=run_isolated_checkout
    ) as (ext_day, reset_1860, answers, meta):
        handoff_1301 = meta["handoff_1301"]

        # 1. Deterministic prefix up to first model batch (or full 1980 if 0 model batches)
        prefix_summary, prefix_point, first_batch = run_trajectory(
            ext_day,
            reset_1860,
            answers,
            handoff_1301,
            source_label="deterministic_from_verified_1860",
            stop_at_first_model_batch=True,
        )

        # 2. Baseline trajectory with frozen actor-agnostic policy
        baseline_summary, baseline_point, _ = run_trajectory(
            ext_day,
            reset_1860,
            answers,
            handoff_1301,
            source_label=(
                "deterministic_from_verified_1860_no_model_batch"
                if first_batch is None
                else "offline_deterministic_policy:first_legal_display_pick"
            ),
            stop_at_first_model_batch=False,
        )

        # 3. Minute-by-minute advance vs event-jump advance parity check
        mbm_summary, _mbm_point, mbm_first = run_trajectory(
            ext_day,
            reset_1860,
            answers,
            handoff_1301,
            source_label="minute_by_minute_parity_check",
            minute_by_minute=True,
            stop_at_first_model_batch=False,
        )
        require(mbm_first == first_batch)
        require(
            mbm_summary["re_encounter"] == baseline_summary["re_encounter"]
            and mbm_summary["primary_endpoint"] == baseline_summary["primary_endpoint"]
            and mbm_summary["directions"] == baseline_summary["directions"]
            and mbm_summary["memory_audit_1300_farewell"]
            == baseline_summary["memory_audit_1300_farewell"]
            and mbm_summary["funnel_counts"] == baseline_summary["funnel_counts"]
        )
        # Note: world_version increments per advance command, so compare business state + events!
        reset_1860()
        ext_day.execute("advance", target=WINDOW_END)
        s_jump = ext_day.e._state
        jump_biz = digest(
            s_jump.model_dump(
                exclude={
                    "world_version",
                    "event_sequence",
                    "run_id",
                    "world_id",
                    "branch_id",
                }
            )
        )
        jump_events = list(ext_day.events)

        reset_1860()
        for t in range(WINDOW_START + 1, WINDOW_END + 1):
            ext_day.execute("advance", target=t)
        s_mbm = ext_day.e._state
        mbm_biz = digest(
            s_mbm.model_dump(
                exclude={
                    "world_version",
                    "event_sequence",
                    "run_id",
                    "world_id",
                    "branch_id",
                }
            )
        )
        mbm_events = list(ext_day.events)
        require(jump_biz == mbm_biz and jump_events == mbm_events)

        # 4. Read-only hook invariance check (hooks ON vs hooks OFF)
        no_hook_point, no_hook_end, no_hook_events, _no_hook_decs = run_without_hooks(
            ext_day, reset_1860, answers, WINDOW_END
        )
        hooks_on_vs_off_identical = (
            no_hook_point == baseline_point
            and no_hook_end == baseline_summary["last_committed_minute"]
            and no_hook_events == len(jump_events)
        )
        require(hooks_on_vs_off_identical)

        # 5. Limited first-batch sensitivity analysis (up to 12 deduplicated trajectories)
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
                        variants.append((a, opt["pick"], cand))
            theoretical_count = 1 + len(variants)
            to_run = variants[: MAX_SENSITIVITY_TRAJECTORIES - 1]
            for actor_v, pick_v, override in to_run:
                s_rep, s_pt, _ = run_trajectory(
                    ext_day,
                    reset_1860,
                    answers,
                    handoff_1301,
                    first_batch_override=override,
                    source_label=f"offline_sensitivity:{actor_v}_pick_{pick_v}",
                )
                sensitivity_runs.append(
                    {
                        "id": f"first_batch_{actor_v}_pick_{pick_v}",
                        "varied_actor": actor_v,
                        "varied_pick": pick_v,
                        "point_end": s_pt,
                        "summary": s_rep,
                    }
                )
            covered_count = 1 + len(sensitivity_runs)
            omitted_count = theoretical_count - covered_count
            omitted_note = (
                "none"
                if omitted_count == 0
                else f"capped_at_{MAX_SENSITIVITY_TRAJECTORIES}"
            )

        reset_1860()
        return {
            "stage": "P3.4B-2C-5A",
            "taxonomy": taxonomy,
            "verified_4er": meta["verified_4er"],
            "boundary_equivalence": meta["boundary_equivalence"],
            "point_1860_extended": meta["point_1860_extended"],
            "deterministic_prefix": {
                "first_model_batch": first_batch,
                "point_end": prefix_point,
                "summary": prefix_summary,
            },
            "conditional_trajectories": {
                "policy_name": "first_legal_display_pick",
                "policy_rule": "Select display option 1 in original menu order (actor-agnostic; position bias noted; never real resident choice).",
                "max_slots_per_trajectory": MAX_MODEL_SLOTS,
                "baseline": {
                    "id": "baseline_1860_to_1980",
                    "point_end": baseline_point,
                    "summary": baseline_summary,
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
                "minute_by_minute_business_equal": jump_biz == mbm_biz,
                "minute_by_minute_events_equal": jump_events == mbm_events,
                "minute_by_minute_endpoints_equal": True,
                "hooks_on_vs_off_point_identical": hooks_on_vs_off_identical,
                "no_hook_point": no_hook_point,
                "baseline_point": baseline_point,
                "events_in_window_1860_1980": (
                    len(jump_events)
                    - meta["boundary_equivalence"]["business_events_count_to_1860"]
                ),
            },
        }


def verify_two_process_replay(root=history.ROOT):
    """Spawn two independent offline Python processes and verify identical 5A output digests."""
    script = """
import json
from eden.pilot import offline
from eden.projection import digest
from tools.eden_crossday_verify import runner

with offline():
    res = runner.run_full_observation(run_isolated_checkout=False)
    print(json.dumps({
        "point_1860_extended": res["point_1860_extended"],
        "prefix_point": res["deterministic_prefix"]["point_end"],
        "baseline_point": res["conditional_trajectories"]["baseline"]["point_end"],
        "first_model_batch": res["deterministic_prefix"]["first_model_batch"],
        "primary_endpoint": res["conditional_trajectories"]["baseline"]["summary"]["primary_endpoint"],
        "re_encounter": res["conditional_trajectories"]["baseline"]["summary"]["re_encounter"],
        "memory_audit": res["conditional_trajectories"]["baseline"]["summary"]["memory_audit_1300_farewell"],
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
            raise RuntimeError(f"5A replay subprocess failed: {proc.stderr.strip()}")
        outputs.append(json.loads(proc.stdout))
    require(outputs[0] == outputs[1])
    return {
        "processes": 2,
        "exact_match": True,
        **outputs[0],
    }
