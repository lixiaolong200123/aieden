"""Cross-day boundary analyzer and extended-horizon (duration_days=2) control replay."""

import json
import random
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eden import p34a_route, p34a_run
from eden.config import Config
from eden.core import Conflict
from eden.p34a_route import ACTORS
from eden.p34b2a.engine import business, semantic
from eden.pilot import offline, require

from tools.eden_dialogue_trial import audit as audit4d
from tools.eden_dialogue_trial import branch as b4d
from tools.eden_effects_trial import ledger as disk
from tools.eden_encounter_audit.history import guarded, readonly
from tools.eden_encounter_followup import branch as b4e
from tools.eden_encounter_followup import control as c4e
from tools.eden_encounter_followup import history as h4e
from tools.eden_talk_opportunity.engine import Experiment
from tools.eden_target_branch import evidence as ev3b
from tools.eden_target_branch import world as w3b

from . import history

ORIG_ROUTE_CONFIG = p34a_route.config
EXTENDED_DURATION_DAYS = 2
EXTENDED_END = 3300

ALLOWED_STATE_DIFF_KEYS = frozenset(
    {"config_digest", "simulation_status", "world_version", "event_sequence"}
)


def make_extended_config():
    """Return a 5A-only config extending ONLY duration_days (1 -> 2, end 1860 -> 3300)."""
    c = ORIG_ROUTE_CONFIG()
    c.simulation.duration_days = EXTENDED_DURATION_DAYS
    require(c.simulation.start == 420 and c.simulation.end == EXTENDED_END)
    return Config.model_validate(c.model_dump())


def _extract_3br_choices_by_minute(log_1299):
    choices_by_min = {}
    for raw, _ in log_1299.rows:
        kind, payload = json.loads(raw)
        if kind == "commit" and payload[2]:
            choices_by_min[payload[0]] = dict(payload[2])
    return choices_by_min


def _verify_finished_state_unresumable(day):
    """Prove the finished duration_days=1 1860 state rejects advance without flipping finished."""
    require(
        day.e._state.current_time == 1860
        and day.e._state.simulation_status == "finished"
    )
    rejected_limit = False
    rejected_engine_finished = False
    try:
        day.execute("advance", target=1861)
    except (Conflict, ValueError):
        rejected_limit = True
    try:
        day.e.execute("start")
    except Conflict:
        rejected_engine_finished = True
    require(rejected_limit and rejected_engine_finished)
    require(
        day.e._state.current_time == 1860
        and day.e._state.simulation_status == "finished"
    )
    return {
        "advance_past_1860_rejected": rejected_limit,
        "engine_finished_guard_rejected": rejected_engine_finished,
        "status_remains_finished": True,
    }


def _semantic_decision_list(decisions):
    """Normalize decision list by stripping config_digest-derived execution hashes only."""
    out = []
    for row in decisions:
        clean = semantic(row)
        out.append(clean)
    return out


def _capture_authoritative_1860(day, report_4er, handoff_1301, anchors_1860):
    """Snapshot every authoritative 1860 invariant from the verified duration_days=1 replay."""
    s = day.e._state
    unresumable = _verify_finished_state_unresumable(day)
    return {
        "dump": s.model_dump(mode="json"),
        "business_digest": business(s),
        "events": list(day.events),
        "decisions_semantic": _semantic_decision_list(day.decisions),
        "windows": list(day.windows),
        "book": deepcopy(vars(day.book)),
        "ledger_signature": day.ledger.signature(),
        "private_history": day.e.store.private_history(s.run_id),
        "rng_state": repr(random.getstate()),
        "unresumable_check": unresumable,
        "handoff_1301": handoff_1301,
        "anchors_1860": anchors_1860,
    }


def _build_extended_1860(tmp_dir: Path, log_1299, answers: dict):
    """Replay identical historical inputs under duration_days=2 through 1860."""
    cp = ev3b.prefix()
    with (
        patch.object(p34a_route, "config", make_extended_config),
        patch.object(p34a_run, "config", make_extended_config),
    ):
        day = Experiment(
            tmp_dir / "world_ext",
            cp,
            cp["scope"],
            level=2,
            mode="M",
            policy="TARGET",
            cut=ev3b.CUT,
            strategy=lambda c, r: answers.pop(c.actor_id),
        )
        for cmd, kw in cp["commands"][2:]:
            day.execute(cmd, **kw)
        day.finish()
        require(day.e._state.current_time == 1218)
        prefix_1218_semantic_equal = _semantic_decision_list(
            day.decisions
        ) == _semantic_decision_list(cp["decisions"])
        require(prefix_1218_semantic_equal)

        orig_invoke = w3b.Gateway.invoke_batch
        choices_3b = _extract_3br_choices_by_minute(log_1299)

        def ask_3b(g, s, c, k, r, *args):
            rows = w3b.rows_for(s, c, r, k)
            if rows:
                picks = choices_3b[s.current_time]
                for a in sorted(picks):
                    answers[a] = r[a].original(r[a].execution, picks[a])
            return orig_invoke(g, s, c, k, r, *args)

        with patch.object(w3b.Gateway, "invoke_batch", ask_3b):
            day.execute("advance", target=1299)
        require(not answers and day.e._state.current_time == 1299)

        # Replay 1299->1301 via real 4D-R branch runner (V1 effects) with sealed picks A02=6, A03=5
        with b4d.h.replay.snapshot(day) as reset_1299:
            a4d = audit4d.Audit()
            b4d.run(
                day,
                reset_1299,
                answers,
                exchange=lambda t, _pkt: {"A02": 6, "A03": 5} if t == 1300 else {},
                commit=a4d.commit,
            )
        require(not answers and day.e._state.current_time == 1301)

        # Replay 1301->1860 via real 4E-R branch runner (freeze_request) with sealed pick A02=3
        with b4d.h.replay.snapshot(day) as reset_1301:
            b4e.run(
                day,
                reset_1301,
                answers,
                exchange=lambda t, _pkt: {"A02": 3} if t == 1304 else {},
                commit=lambda *_a: None,
                first_anchor_check=False,
            )
        require(not answers and day.e._state.current_time == 1860)
        return day, prefix_1218_semantic_equal


def compare_1860_equivalence(orig_snap, ext_day):
    """Compare authoritative duration_days=1 1860 state against duration_days=2 control replay."""
    ext_s = ext_day.e._state
    ext_dump = ext_s.model_dump(mode="json")
    orig_dump = orig_snap["dump"]

    diffs = {}
    for key in sorted(set(orig_dump) | set(ext_dump)):
        if orig_dump.get(key) != ext_dump.get(key):
            diffs[key] = {
                "orig_duration_1": orig_dump.get(key),
                "ext_duration_2": ext_dump.get(key),
            }

    unexpected_keys = sorted(set(diffs) - ALLOWED_STATE_DIFF_KEYS)
    require(not unexpected_keys)
    require(
        diffs["simulation_status"]
        == {"orig_duration_1": "finished", "ext_duration_2": "running"}
        and diffs["world_version"]["orig_duration_1"]
        - diffs["world_version"]["ext_duration_2"]
        == 1
        and diffs["event_sequence"]["orig_duration_1"]
        - diffs["event_sequence"]["ext_duration_2"]
        == 1
    )

    events_equal = ext_day.events == orig_snap["events"]
    windows_equal = ext_day.windows == orig_snap["windows"]
    decisions_semantic_equal = (
        _semantic_decision_list(ext_day.decisions) == orig_snap["decisions_semantic"]
    )
    book_equal = vars(ext_day.book) == orig_snap["book"]
    ledger_equal = ext_day.ledger.signature() == orig_snap["ledger_signature"]
    priv_equal = (
        ext_day.e.store.private_history(ext_s.run_id) == orig_snap["private_history"]
    )
    pending_equal = orig_dump["pending_events"] == ext_dump["pending_events"]
    due_at_1860 = [e for e in ext_s.pending_events if e.scheduled_minute <= 1860]

    require(
        events_equal
        and windows_equal
        and decisions_semantic_equal
        and book_equal
        and ledger_equal
        and priv_equal
        and pending_equal
        and not due_at_1860
    )

    return {
        "equivalent_through_1860": True,
        "allowed_diff_keys": sorted(ALLOWED_STATE_DIFF_KEYS),
        "actual_diff_keys": sorted(diffs),
        "unexpected_diff_keys": unexpected_keys,
        "allowed_diffs_detail": diffs,
        "world_version_delta": (
            diffs["world_version"]["orig_duration_1"]
            - diffs["world_version"]["ext_duration_2"]
        ),
        "event_sequence_delta": (
            diffs["event_sequence"]["orig_duration_1"]
            - diffs["event_sequence"]["ext_duration_2"]
        ),
        "world_finished_control_event_only": True,
        "events_equal_to_1860": events_equal,
        "business_events_count_to_1860": len(ext_day.events),
        "windows_equal_to_1860": windows_equal,
        "decisions_semantic_equal_to_1860": decisions_semantic_equal,
        "book_equal_to_1860": book_equal,
        "ledger_equal_to_1860": ledger_equal,
        "private_history_equal_to_1860": priv_equal,
        "private_history_rows_to_1860": len(orig_snap["private_history"]),
        "pending_events_equal_at_1860": pending_equal,
        "due_events_at_1860": due_at_1860,
        "earliest_post_1860_event_minute": min(
            e.scheduled_minute for e in ext_s.pending_events
        ),
        "day2_plans_already_generated_before_1860": {
            a: {
                "plan_version": ext_s.routines[a].plan.version,
                "activity_start": ext_s.routines[a].activity.start,
                "activity_end": ext_s.routines[a].activity.end,
                "activity_goal": ext_s.routines[a].activity.item.goal,
            }
            for a in ACTORS
        },
        "world_day_vs_quota_day": {
            "simulation_start": 420,
            "simulation_end_4er": 1860,
            "simulation_end_5a_extended": EXTENDED_END,
            "minute_1860_world_day_index": (1860 - 420) // 1440,
            "minute_1860_clock": "Day 2 07:00",
            "minute_1980_clock": "Day 2 09:00",
            "social_windows_minute_of_day": list(
                ext_day.e._config.simulation.social.windows
            ),
            "day2_first_social_window_minute": 1440
            + min(ext_day.e._config.simulation.social.windows),
            "quota_day_is_beijing_wall_clock": True,
            "simulated_crossday_resets_real_budget": False,
        },
    }


@contextmanager
def verified_extended_1860(*, root=history.ROOT, run_isolated_checkout=True):
    """Verify 4E-R sealed originals, prove 1860 equivalence, and yield extended-horizon Day."""
    f4e = c4e.directory()
    extracted = history.verify_and_extract_1860(
        work=_capture_authoritative_1860,
        root=root,
        folder_4er=f4e,
        run_isolated_checkout=run_isolated_checkout,
    )
    orig_snap = extracted.pop("work_result")

    with (
        offline(),
        guarded(),
        history.key_sentinel() as key_calls,
        readonly([f4e, disk.marker(f4e)]),
        TemporaryDirectory() as tmp,
        b4d.world.runtime(),
    ):
        with h4e.host_evidence_lock() as host:
            log_1299 = b4d.prefix_only(host["f3b"])
        answers = {}
        ext_day, prefix_ok = _build_extended_1860(Path(tmp), log_1299, answers)
        equiv = compare_1860_equivalence(orig_snap, ext_day)
        equiv["prefix_1218_semantic_equal"] = prefix_ok
        equiv["unresumable_finished_check"] = orig_snap["unresumable_check"]

        with b4d.h.replay.snapshot(ext_day) as reset_1860:
            meta = {
                "verified_4er": extracted,
                "boundary_equivalence": equiv,
                "handoff_1301": orig_snap["handoff_1301"],
                "anchors_1860": orig_snap["anchors_1860"],
                "point_1860_extended": w3b.point(ext_day),
            }
            yield ext_day, reset_1860, answers, meta
        require(not key_calls)
