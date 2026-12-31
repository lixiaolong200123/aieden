"""Verified 2104 handoff from sealed 4E-R (1860), 5A (1980), and 5B (2104) with old-gate reproduction."""

import json
import random
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eden.memory import MemoryRetriever, compact
from eden.p34a_route import ACTORS, targets
from eden.p34b1 import parallel
from eden.p34b2b.budget import estimate
from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_crossday_verify import audit as audit5a
from tools.eden_crossday_verify import boundary as boundary5a
from tools.eden_crossday_verify import history as history5a
from tools.eden_crossday_window import handoff as handoff5b
from tools.eden_crossday_window import runner as runner5b
from tools.eden_dialogue_trial import branch as b4d
from tools.eden_effects_trial import ledger as disk
from tools.eden_encounter_audit.history import guarded, readonly
from tools.eden_encounter_followup import control as c4e
from tools.eden_encounter_followup import history as h4e
from tools.eden_encounter_followup import menu as menu4e
from tools.eden_talk_opportunity.state import mutual
from tools.eden_target_branch import world as w3b

ROOT = history5a.ROOT

REPORT_5B = "c36a9c29eaf5c72856f0cb1300555a436fefb0dd"
REPORT_5A = handoff5b.REPORT_5A
REPORT_4ER = handoff5b.REPORT_4ER
RELEASE_4ER = handoff5b.RELEASE_4ER
BASE_4E = handoff5b.BASE_4E

EXPECTED_POINT_1860_EXT = handoff5b.EXPECTED_POINT_1860_EXT
EXPECTED_POINT_1980 = handoff5b.EXPECTED_POINT_1980
EXPECTED_POINT_2104 = "22479019e4845e7174f6f14e6474189a4bd7252d265afb3d43299f3e708cee0f"

TARGET_MINUTE = 2105
COMMITTED_BASE_MINUTE = 2104
WINDOW_OPEN_MINUTE = 2100

ALLOWED_5C_PREFIXES = (
    "tools/eden_whisper_scope/",
    "reports/p34b2c5c/",
)

Blocked = history5a.Blocked


def allowed_5c_path(rel):
    if any(rel.startswith(prefix) for prefix in ALLOWED_5C_PREFIXES):
        return True
    return rel.startswith("docs/P3_4B2C5C_") and rel.endswith(".md")


def verify_5c_git_lineage(root=ROOT):
    """Verify git lineage BASE_4E -> RELEASE_4ER -> REPORT_4ER -> REPORT_5A -> REPORT_5B -> HEAD."""
    head = history5a.git("rev-parse", "HEAD", cwd=root)
    require(
        history5a.git("rev-parse", REPORT_5B + "^", cwd=root) == REPORT_5A
        and history5a.git("rev-parse", REPORT_5A + "^", cwd=root) == REPORT_4ER
        and history5a.git("rev-parse", REPORT_4ER + "^", cwd=root) == RELEASE_4ER
        and history5a.git("rev-parse", RELEASE_4ER + "^", cwd=root) == BASE_4E
        and history5a.git("merge-base", REPORT_5B, head, cwd=root) == REPORT_5B
    )
    committed_5a = [
        line
        for line in history5a.git(
            "diff", "--name-only", REPORT_4ER, REPORT_5A, "--", ".", cwd=root
        ).splitlines()
        if line
    ]
    if not committed_5a or not all(history5a.allowed_5a_path(p) for p in committed_5a):
        bad = [p for p in committed_5a if not history5a.allowed_5a_path(p)]
        raise Blocked(f"disallowed_paths_in_5a_baseline:{bad}", missing=bad)

    committed_5b = [
        line
        for line in history5a.git(
            "diff", "--name-only", REPORT_5A, REPORT_5B, "--", ".", cwd=root
        ).splitlines()
        if line
    ]
    if not committed_5b or not all(handoff5b.allowed_5b_path(p) for p in committed_5b):
        bad = [p for p in committed_5b if not handoff5b.allowed_5b_path(p)]
        raise Blocked(f"disallowed_paths_in_5b_baseline:{bad}", missing=bad)

    committed_5c = [
        line
        for line in history5a.git(
            "diff", "--name-only", REPORT_5B, head, "--", ".", cwd=root
        ).splitlines()
        if line
    ]
    if not all(allowed_5c_path(p) for p in committed_5c):
        bad = [p for p in committed_5c if not allowed_5c_path(p)]
        raise Blocked(f"disallowed_paths_since_5b_baseline:{bad}", missing=bad)

    return {
        "head": head,
        "report_5b": REPORT_5B,
        "report_5a": REPORT_5A,
        "report_4er": REPORT_4ER,
        "release_4er": RELEASE_4ER,
        "base_4e": BASE_4E,
        "committed_5c_paths": committed_5c,
        "protected_prior_code_and_reports_unchanged": True,
    }


def verify_4er_sealed_evidence_for_5c(
    *, root=ROOT, folder_4er=None, run_isolated_checkout=True
):
    """Verify sealed 4E-R originals under offline+readonly+project_lock and extract 1860 snapshot."""
    lineage = verify_5c_git_lineage(root)
    f4e = Path(folder_4er) if folder_4er is not None else c4e.directory()

    with offline(), guarded(), history5a.key_sentinel() as key_calls:
        with readonly([f4e, disk.marker(f4e)]), h4e.project_lock() as lease:
            m4e, events4e, manifest_digest, proof = (
                history5a._check_4er_folder_and_seal(f4e)
            )
            inv_4er_before = history5a._private_inventory(f4e)
            try:
                host_before = h4e.verify_host_evidence_under_lock(lease, root)
            except Exception as exc:
                raise Blocked(
                    f"host_evidence_inventory_mismatch:{type(exc).__name__}",
                    missing=["host_evidence_pin"],
                ) from exc

            def _replay_4er(day, reset_1301, answers, meta):
                from tools.eden_encounter_followup import journal as j4e

                trial = j4e.Trial(f4e, m4e, lambda: None, replay=True)
                report_4er = j4e.execute(
                    trial, day, reset_1301, answers, meta["handoff"]
                )
                require(j4e.read(f4e, sealed=True) == (m4e, events4e))
                anchors_1860 = history5a._verify_1860_anchors(
                    day, report_4er, meta["handoff"]
                )
                orig_snap = boundary5a._capture_authoritative_1860(
                    day, report_4er, meta["handoff"], anchors_1860
                )
                handoff_clean = {
                    k: v for k, v in meta["handoff"].items() if k != "rng_digest"
                }
                extracted = {
                    "lineage": lineage,
                    "manifest_digest": manifest_digest,
                    "proof": proof,
                    "event_count": len(events4e),
                    "stop_result_digest": events4e[-1]["result"],
                    "report_4er_digest": digest(report_4er),
                    "point_1301": meta["point_1301"],
                    "handoff_1301": handoff_clean,
                    "anchors_1860": anchors_1860,
                    "past_scope": "recovered_unsealed",
                    "original_seal_status": "missing",
                    "original_seal_verified": False,
                    "official_replay_passed": False,
                    "key_reads": len(key_calls),
                }
                return extracted, report_4er, orig_snap

            extracted, report_4er, orig_snap = h4e.handoff(
                _replay_4er, verify=False, root=root, lease=lease
            )
            inv_4er_after = history5a._private_inventory(f4e)
            host_after = h4e.verify_host_evidence_under_lock(lease, root)
            require(
                inv_4er_before == inv_4er_after
                and host_before["host_inventory_digest"]
                == host_after["host_inventory_digest"]
            )
            extracted["inventory_4er_digest"] = inv_4er_after
            extracted["inventory_4er_unchanged"] = True
            extracted["host_inventory_digest"] = host_after["host_inventory_digest"]
            extracted["host_inventory_unchanged"] = True

        if run_isolated_checkout:
            iso_report = history5a.verify_4er_isolated_checkout(root)
            require(iso_report == report_4er)
            extracted["isolated_4er_verify_passed"] = True
            extracted["isolated_4er_verify_matches_inproc"] = True
        else:
            extracted["isolated_4er_verify_passed"] = None
            extracted["isolated_4er_verify_matches_inproc"] = None

        require(not key_calls)
        return extracted, orig_snap


def snapshot_world_state(day, handoff_1301):
    """Capture complete auditable invariants of a committed world state (e.g. 2104)."""
    s = day.e._state
    t = s.current_time
    mem_t = audit5a.storage_memory_status(day, handoff_1301, t)
    actors = {}
    for a in ACTORS:
        r = s.routines[a]
        p = s.residents[a]
        act = r.activity
        actors[a] = {
            "location_id": p.physical.location_id,
            "destination_id": p.physical.destination_id,
            "current_activity": p.physical.current_activity,
            "available_at": p.runtime.available_at,
            "remaining_activity_minutes": (act.end - t) if act else 0,
            "activity_interruptible": act.interruptible if act else None,
            "reasons": list(r.reasons),
            "last_decision": r.last_decision,
            "cooldown": dict(r.cooldown),
        }
    return {
        "point": w3b.point(day),
        "current_time": t,
        "simulation_status": s.simulation_status,
        "world_version": s.world_version,
        "event_sequence": s.event_sequence,
        "audit_sequence": s.audit_sequence,
        "private_history_count": len(day.e.store.private_history(s.run_id)),
        "random_states_digest": digest(s.random_states),
        "pending_events": [
            {
                "minute": e.scheduled_minute,
                "type": e.event_type,
                "actor": e.actor_id,
                "target": e.target_id,
                "location": e.location_id,
                "priority": e.priority,
            }
            for e in s.pending_events
        ],
        "social": {
            "used": dict(s.social.used),
            "window_state": deepcopy(s.social.window_state),
            "known": deepcopy(s.social.known),
            "seen": deepcopy(s.social.seen),
            "seeking": dict(s.social.seeking),
            "pending_count": len(s.social.pending),
            "pending_keys": sorted(s.social.pending),
            "meetings_count": len(s.social.meetings),
            "chats_count": len(s.social.chats),
            "cooldown": dict(s.social.cooldown),
            "agenda": deepcopy(s.social.agenda),
        },
        "actors": actors,
        "mutual": {
            "A01/A02": mutual(s, "A01", "A02"),
            "A01/A03": mutual(s, "A01", "A03"),
            "A02/A03": mutual(s, "A02", "A03"),
        },
        "farewell_storage": mem_t,
        "ledger_signature": day.ledger.signature(),
        "book_digest": digest(vars(day.book)),
    }


def _cross_check_5b_evidence(root, point_2104):
    """Cross-check live in-memory 2104 rollback point against committed 5B summary (never build from JSON)."""
    s5b = json.loads((root / "reports/p34b2c5b/summary.json").read_bytes())
    exp_pt = s5b["privacy_and_audit"]["parity_checks"]["expected_point"]
    if (
        point_2104 != EXPECTED_POINT_2104
        or point_2104 != exp_pt
        or s5b["scientific_observation"]["baseline_status"] != "scope_truncated"
        or s5b["scientific_observation"]["window_2100_had_scheduled_event"] is not False
        or s5b["scientific_observation"]["first_natural_evaluation_at_or_after_2100"]
        != COMMITTED_BASE_MINUTE
    ):
        raise Blocked("5b_anchor_mismatch", missing=["point_2104_5b"])
    return {
        "matched_committed_5b": True,
        "point_2104": point_2104,
        "committed_5b_status": s5b["scientific_observation"]["baseline_status"],
        "committed_5b_window_2100_had_event": False,
        "committed_5b_first_eval_after_2100": COMMITTED_BASE_MINUTE,
    }


class _PreChoiceFreeze(Exception):
    def __init__(self, payload):
        super().__init__("pre_choice_freeze")
        self.payload = payload


def capture_2105_prechoice(day, reset_2104, handoff_1301):
    """From committed 2104 snapshot, step once into 2105 pre-choice state and roll back cleanly.

    Proves activity-end, move-arrival, mutual visibility, and scheduling execute strictly once,
    and captures raw unmodified request wire bytes alongside old-5B rejection behavior.
    """
    reset_2104()
    require(day.e._state.current_time == COMMITTED_BASE_MINUTE)
    before_2104 = snapshot_world_state(day, handoff_1301)

    orig_prepare_batch = parallel.Batch.prepare
    orig_retrieve = MemoryRetriever.retrieve

    prepare_calls = []
    retrieved = {}
    batches = {}
    invoke_calls = 0

    def cap_prepare(b, a):
        batches[a] = b
        prepare_calls.append(
            {
                "minute": b.t,
                "actor": a,
                "room": b.room(a),
                "moving": bool(b.s.position(a).destination_id),
                "activity": b.s.position(a).current_activity,
            }
        )
        return orig_prepare_batch(b, a)

    def cap_retrieve(store, a, *args, **kwargs):
        views = orig_retrieve(store, a, *args, **kwargs)
        retrieved[a] = views
        return views

    def freeze_invoke(g, s, c, k, r, *args):
        nonlocal invoke_calls
        invoke_calls += 1
        require(s.current_time == TARGET_MINUTE and k == "decide")
        paid_actors = sorted(a for a in r if r[a].body is not None)

        # Verify old 5B gate STILL rejects the exact unmodified requests BEFORE any answer
        old_gate_results = {}
        for a in paid_actors:
            try:
                menu4e.freeze_request(day, s, a, c[a], r[a], batches.get(a))
                old_gate_results[a] = {"rejected": False, "error": None, "reason": None}
            except (menu4e.ScopeTruncated, menu4e.MenuRejected) as exc:
                old_gate_results[a] = {
                    "rejected": True,
                    "error": type(exc).__name__,
                    "reason": str(exc),
                }

        raw_wire_bytes = {}
        raw_wire_sha256 = {}
        raw_quotes = {}
        prechoice_actors = {}
        for a in paid_actors:
            wire_bytes = compact(r[a].body).encode("utf-8")
            raw_wire_bytes[a] = wire_bytes
            raw_wire_sha256[a] = sha256(wire_bytes).hexdigest()
            raw_quotes[a] = estimate(r[a].body)
            refs = targets(c[a])
            decoded, _, payload = menu4e.decode_options(c[a], r[a])
            fw = (
                audit5a.inspect_farewell_in_request(
                    day,
                    s,
                    a,
                    s.current_time,
                    r[a],
                    payload,
                    retrieved.get(a, []),
                    {},
                    handoff_1301["farewell_memories"][a],
                )
                if a in ("A02", "A03")
                else None
            )
            prechoice_actors[a] = {
                "minute": s.current_time,
                "room": s.position(a).location_id,
                "activity": s.position(a).current_activity,
                "reasons": list(c[a].reasons),
                "visible_peers": sorted(refs[x.ref] for x in c[a].observation.peers),
                "logical": r[a].logical,
                "context": r[a].context,
                "execution": r[a].execution,
                "wire_sha256": raw_wire_sha256[a],
                "wire_bytes": len(wire_bytes),
                "quote": raw_quotes[a],
                "menu_count": len(decoded),
                "decoded": decoded,
                "farewell_memory": fw,
            }

        # Check A03 storage-only status at 2105 pre-choice transient state
        a03_pos = s.position("A03")
        transient_meta = {
            "minute": s.current_time,
            "world_version_transient": s.world_version,
            "paid_actors": paid_actors,
            "all_context_actors": sorted(c),
            "mutual_a01_a02": mutual(s, "A01", "A02"),
            "mutual_a01_a03": mutual(s, "A01", "A03"),
            "mutual_a02_a03": mutual(s, "A02", "A03"),
            "a03_transient_state": {
                "location_id": a03_pos.location_id,
                "destination_id": a03_pos.destination_id,
                "current_activity": a03_pos.current_activity,
                "in_model_batch": "A03" in paid_actors,
                "model_request_status": "N/A",
                "farewell_storage_only": audit5a.storage_memory_status(
                    day, handoff_1301, TARGET_MINUTE
                )["A03"],
            },
            "chats_count": len(s.social.chats),
            "pending_proposals_count": len(s.social.pending),
            "window_state_prechoice": deepcopy(s.social.window_state),
            "social_cooldown_prechoice": dict(s.social.cooldown),
            "prepare_calls": list(prepare_calls),
            "prepare_actor_order": [x["actor"] for x in prepare_calls],
            "prepare_called_once_per_actor": sorted(x["actor"] for x in prepare_calls)
            == list(ACTORS),
            "invoke_calls": invoke_calls,
            "old_gate_results": old_gate_results,
            "actors": prechoice_actors,
            "raw_wire_sha256": raw_wire_sha256,
            "raw_wire_bytes": raw_wire_bytes,
            # Keep live references ONLY inside the freeze payload for synchronous inspection before rollback
            "live_state": s,
            "live_contexts": c,
            "live_requests": r,
            "live_batches": dict(batches),
            "live_retrieved": dict(retrieved),
        }
        raise _PreChoiceFreeze(transient_meta)

    with b4d.h.replay.snapshot(day) as restore:
        try:
            with (
                patch.object(parallel.Batch, "prepare", cap_prepare),
                patch.object(MemoryRetriever, "retrieve", cap_retrieve),
                patch.object(b4d.world.Gateway, "invoke_batch", freeze_invoke),
            ):
                day.execute("advance", target=TARGET_MINUTE)
            raise RuntimeError("expected 2105 pre-choice model batch did not trigger")
        except _PreChoiceFreeze as exc:
            captured = exc.payload
            # Run synchronous inspection callback? Callers can inspect live objects if needed,
            # or use capture_and_validate_2105(). Here we drop live references before restoring.
            restore()

    after_2104 = snapshot_world_state(day, handoff_1301)
    require(after_2104 == before_2104)
    # Strip live references after rollback so callers cannot confuse transient state with committed state
    for k in (
        "live_state",
        "live_contexts",
        "live_requests",
        "live_batches",
        "live_retrieved",
    ):
        captured.pop(k, None)
    captured["rollback_to_2104_exact_match"] = True
    captured["committed_2104_point"] = before_2104["point"]
    return captured, before_2104


@contextmanager
def verified_2104_handoff(*, root=ROOT, folder_4er=None, run_isolated_checkout=True):
    """Verify 4E-R (1860) -> 5A (1980) -> 5B old rejection -> 2104 rollbackable snapshot."""
    f4e = Path(folder_4er) if folder_4er is not None else c4e.directory()
    extracted, orig_snap = verify_4er_sealed_evidence_for_5c(
        root=root, folder_4er=f4e, run_isolated_checkout=run_isolated_checkout
    )

    with (
        offline(),
        guarded(),
        history5a.key_sentinel() as key_calls,
        readonly([f4e, disk.marker(f4e)]),
        TemporaryDirectory() as tmp,
        b4d.world.runtime(),
    ):
        with h4e.host_evidence_lock() as host:
            log_1299 = b4d.prefix_only(host["f3b"])
        answers = {}
        ext_day, prefix_ok = boundary5a._build_extended_1860(
            Path(tmp), log_1299, answers
        )
        equiv_1860 = boundary5a.compare_1860_equivalence(orig_snap, ext_day)
        equiv_1860["prefix_1218_semantic_equal"] = prefix_ok
        equiv_1860["unresumable_finished_check"] = orig_snap["unresumable_check"]
        point_1860_ext = w3b.point(ext_day)

        with b4d.h.replay.snapshot(ext_day) as reset_1860:
            while ext_day.e._state.current_time < 1980:
                nxt = min(
                    [1980]
                    + [q.scheduled_minute for q in ext_day.e._state.pending_events]
                )
                ext_day.execute("advance", target=nxt)
            require(not answers and ext_day.e._state.current_time == 1980)
            point_1980 = w3b.point(ext_day)
            cross_5a = handoff5b._cross_check_5a_evidence(
                root,
                point_1860_ext,
                point_1980,
                ext_day,
                orig_snap["handoff_1301"],
            )
            state_1980 = handoff5b._snapshot_1980_state(
                ext_day, orig_snap["handoff_1301"]
            )
            require(not state_1980["due_events_at_1980"])

            # Prove 1980 segmented == continuous (to first post-1980 event)
            probe_target = min(
                2010, state_1980["earliest_post_1980_event_minute"] or 2010
            )
            with b4d.h.replay.snapshot(ext_day) as reset_1980_probe:
                ext_day.execute("advance", target=probe_target)
                seg_biz = digest(
                    ext_day.e._state.model_dump(
                        exclude={
                            "world_version",
                            "event_sequence",
                            "run_id",
                            "world_id",
                            "branch_id",
                        }
                    )
                )
                seg_events = list(ext_day.events)
                seg_decs = list(ext_day.decisions)
                reset_1980_probe()

            reset_1860()
            ext_day.execute("advance", target=probe_target)
            cont_biz = digest(
                ext_day.e._state.model_dump(
                    exclude={
                        "world_version",
                        "event_sequence",
                        "run_id",
                        "world_id",
                        "branch_id",
                    }
                )
            )
            cont_events = list(ext_day.events)
            cont_decs = list(ext_day.decisions)
            continuity_1980_ok = (
                seg_biz == cont_biz
                and seg_events == cont_events
                and seg_decs == cont_decs
            )
            if not continuity_1980_ok:
                raise Blocked(
                    "segmented_1980_vs_continuous_divergence",
                    missing=["1980_continuity"],
                )

            # Rebuild clean 1980 snapshot
            reset_1860()
            while ext_day.e._state.current_time < 1980:
                nxt = min(
                    [1980]
                    + [q.scheduled_minute for q in ext_day.e._state.pending_events]
                )
                ext_day.execute("advance", target=nxt)
            require(w3b.point(ext_day) == point_1980)

            with b4d.h.replay.snapshot(ext_day) as reset_1980:
                # 1) Reproduce original 5B runner (event-jump) -> proves 2100 no event, 2104 first eval, 2105 rejected
                old_5b_sum, old_5b_point, _, _ = runner5b.run_trajectory(
                    ext_day,
                    reset_1980,
                    answers,
                    orig_snap["handoff_1301"],
                    trajectory_id="old_5b_repro_event_jump",
                    source_label="old_5b_gate_reproduction",
                    minute_by_minute=False,
                )
                cross_5b = _cross_check_5b_evidence(root, old_5b_point)
                state_2104_event_jump = snapshot_world_state(
                    ext_day, orig_snap["handoff_1301"]
                )
                require(
                    old_5b_sum["status"] == "scope_truncated"
                    and old_5b_sum["last_committed_minute"] == COMMITTED_BASE_MINUTE
                    and old_5b_sum["trigger"]["minute"] == TARGET_MINUTE
                    and old_5b_sum["trigger"]["detail"] == "whisper_option_out_of_scope"
                    and old_5b_sum["window_2100_analysis"][
                        "minute_2100_had_scheduled_event"
                    ]
                    is False
                    and old_5b_sum["window_2100_analysis"][
                        "first_natural_evaluation_at_or_after_2100"
                    ]
                    == COMMITTED_BASE_MINUTE
                )
                # Capture 2105 raw wire digests from event-jump 2104 state
                with b4d.h.replay.snapshot(ext_day) as reset_2104_ej:
                    cap_ej, _ = capture_2105_prechoice(
                        ext_day, reset_2104_ej, orig_snap["handoff_1301"]
                    )

                # 2) Reproduce minute-by-minute (1981..2105) and compare 2104 business state + 2105 request digests
                ej_biz_2104 = digest(
                    ext_day.e._state.model_dump(
                        exclude={
                            "world_version",
                            "event_sequence",
                            "run_id",
                            "world_id",
                            "branch_id",
                        }
                    )
                )
                ej_wv_2104 = ext_day.e._state.world_version
                old_5b_min_sum, _old_5b_min_point, _, _ = runner5b.run_trajectory(
                    ext_day,
                    reset_1980,
                    answers,
                    orig_snap["handoff_1301"],
                    trajectory_id="old_5b_repro_minute_by_minute",
                    source_label="old_5b_gate_reproduction_minute_by_minute",
                    minute_by_minute=True,
                )
                mbm_biz_2104 = digest(
                    ext_day.e._state.model_dump(
                        exclude={
                            "world_version",
                            "event_sequence",
                            "run_id",
                            "world_id",
                            "branch_id",
                        }
                    )
                )
                mbm_wv_2104 = ext_day.e._state.world_version
                require(
                    mbm_biz_2104 == ej_biz_2104
                    and old_5b_min_sum["status"] == "scope_truncated"
                    and old_5b_min_sum["last_committed_minute"] == COMMITTED_BASE_MINUTE
                    and old_5b_min_sum["trigger"] == old_5b_sum["trigger"]
                )
                with b4d.h.replay.snapshot(ext_day) as reset_2104_mbm:
                    cap_mbm, _ = capture_2105_prechoice(
                        ext_day, reset_2104_mbm, orig_snap["handoff_1301"]
                    )

                parity_mbm_vs_jump = {
                    "business_state_2104_equal": mbm_biz_2104 == ej_biz_2104,
                    "raw_wire_sha256_equal": cap_mbm["raw_wire_sha256"]
                    == cap_ej["raw_wire_sha256"],
                    "logical_equal": {
                        a: cap_mbm["actors"][a]["logical"] for a in cap_mbm["actors"]
                    }
                    == {a: cap_ej["actors"][a]["logical"] for a in cap_ej["actors"]},
                    "context_equal": {
                        a: cap_mbm["actors"][a]["context"] for a in cap_mbm["actors"]
                    }
                    == {a: cap_ej["actors"][a]["context"] for a in cap_ej["actors"]},
                    "old_gate_results_equal": cap_mbm["old_gate_results"]
                    == cap_ej["old_gate_results"],
                    "world_version_delta_from_control_ticks_only": mbm_wv_2104
                    - ej_wv_2104,
                }
                require(
                    parity_mbm_vs_jump["business_state_2104_equal"]
                    and parity_mbm_vs_jump["raw_wire_sha256_equal"]
                    and parity_mbm_vs_jump["logical_equal"]
                    and parity_mbm_vs_jump["context_equal"]
                    and parity_mbm_vs_jump["old_gate_results_equal"]
                )

                # 3) Establish the single clean 2104 rollbackable snapshot (via event-jump from 1980)
                reset_1980()
                while ext_day.e._state.current_time < COMMITTED_BASE_MINUTE:
                    nxt = min(
                        [COMMITTED_BASE_MINUTE]
                        + [q.scheduled_minute for q in ext_day.e._state.pending_events]
                    )
                    ext_day.execute("advance", target=nxt)
                require(
                    ext_day.e._state.current_time == COMMITTED_BASE_MINUTE
                    and w3b.point(ext_day) == EXPECTED_POINT_2104
                    and snapshot_world_state(ext_day, orig_snap["handoff_1301"])
                    == state_2104_event_jump
                )

                rng_before = repr(random.getstate())
                with b4d.h.replay.snapshot(ext_day) as reset_2104:
                    meta = {
                        "verified_4er": extracted,
                        "equivalence_1860": equiv_1860,
                        "cross_check_5a": cross_5a,
                        "cross_check_5b": cross_5b,
                        "continuity_1980_ok": continuity_1980_ok,
                        "point_1860_extended": point_1860_ext,
                        "point_1980": point_1980,
                        "point_2104": EXPECTED_POINT_2104,
                        "state_2104": state_2104_event_jump,
                        "handoff_1301": orig_snap["handoff_1301"],
                        "old_5b_reproduction": {
                            "status": old_5b_sum["status"],
                            "last_committed_minute": old_5b_sum[
                                "last_committed_minute"
                            ],
                            "trigger": old_5b_sum["trigger"],
                            "point_after_rollback": old_5b_point,
                            "window_2100_had_scheduled_event": old_5b_sum[
                                "window_2100_analysis"
                            ]["minute_2100_had_scheduled_event"],
                            "first_natural_evaluation_at_or_after_2100": old_5b_sum[
                                "window_2100_analysis"
                            ]["first_natural_evaluation_at_or_after_2100"],
                            "post_1100_evaluations": old_5b_sum["window_2100_analysis"][
                                "post_1100_evaluations"
                            ],
                            "old_gate_per_actor": cap_ej["old_gate_results"],
                            "prechoice_prepare_called_once_per_actor": cap_ej[
                                "prepare_called_once_per_actor"
                            ],
                            "prechoice_rollback_exact_match": cap_ej[
                                "rollback_to_2104_exact_match"
                            ],
                            "raw_wire_sha256": cap_ej["raw_wire_sha256"],
                            "raw_wire_bytes_len": {
                                a: len(b) for a, b in cap_ej["raw_wire_bytes"].items()
                            },
                        },
                        "minute_vs_jump_parity": parity_mbm_vs_jump,
                        "raw_wire_bytes_before_5c": cap_ej["raw_wire_bytes"],
                        "evidence_hierarchy": {
                            "last_real_sealed_point_minute": 1860,
                            "minute_1980_provenance": "deterministic_offline_continuation_5A",
                            "minute_2104_provenance": "deterministic_offline_continuation_5B_rollback_point",
                            "minute_2105_candidate_is_committed": False,
                            "historical_B_scope": "recovered_unsealed",
                        },
                    }
                    yield ext_day, reset_2104, answers, meta
                    require(repr(random.getstate()) == rng_before)
        require(not key_calls)
