"""Verified 1980 handoff from sealed 4E-R (1860) and deterministic 5A (1980) with continuity proofs."""

import json
import random
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.p34a_route import ACTORS
from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_crossday_verify import audit as audit5a
from tools.eden_crossday_verify import boundary as boundary5a
from tools.eden_crossday_verify import history as history5a
from tools.eden_dialogue_trial import branch as b4d
from tools.eden_effects_trial import ledger as disk
from tools.eden_encounter_audit.history import guarded, readonly
from tools.eden_encounter_followup import control as c4e
from tools.eden_encounter_followup import history as h4e
from tools.eden_talk_opportunity.state import mutual
from tools.eden_target_branch import world as w3b

ROOT = history5a.ROOT

REPORT_5A = "b88c81d18a95ec9b185aedcb20a52a72b5a71440"
REPORT_4ER = history5a.REPORT_4ER
RELEASE_4ER = history5a.RELEASE_4ER
BASE_4E = history5a.BASE_4E

EXPECTED_POINT_1860_EXT = (
    "8f38a2b576e293876e196fffdaa5817d1eea4db965f983c256cb382ace99e374"
)
EXPECTED_POINT_1980 = "d1a507e44d934c9aca7578b8355533b52c89bdd6ba325ee0c91d7513f3b6d0ab"

ALLOWED_5B_PREFIXES = (
    "tools/eden_crossday_window/",
    "reports/p34b2c5b/",
)
ALLOWED_5A_MINIMAL_TEST_FIX = "tools/eden_crossday_verify/tests/test_crossday_5a.py"

Blocked = history5a.Blocked


def allowed_5b_path(rel):
    if rel == ALLOWED_5A_MINIMAL_TEST_FIX:
        return True
    if any(rel.startswith(prefix) for prefix in ALLOWED_5B_PREFIXES):
        return True
    return rel.startswith("docs/P3_4B2C5B_") and rel.endswith(".md")


def verify_5b_git_lineage(root=ROOT):
    """Verify git lineage through 4E-R -> 5A -> HEAD without weakening 5A/4E-R gates."""
    head = history5a.git("rev-parse", "HEAD", cwd=root)
    require(
        history5a.git("rev-parse", REPORT_5A + "^", cwd=root) == REPORT_4ER
        and history5a.git("rev-parse", REPORT_4ER + "^", cwd=root) == RELEASE_4ER
        and history5a.git("rev-parse", RELEASE_4ER + "^", cwd=root) == BASE_4E
        and history5a.git("merge-base", REPORT_5A, head, cwd=root) == REPORT_5A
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
            "diff", "--name-only", REPORT_5A, head, "--", ".", cwd=root
        ).splitlines()
        if line
    ]
    if not all(allowed_5b_path(p) for p in committed_5b):
        bad = [p for p in committed_5b if not allowed_5b_path(p)]
        raise Blocked(f"disallowed_paths_since_5a_baseline:{bad}", missing=bad)

    return {
        "head": head,
        "report_5a": REPORT_5A,
        "report_4er": REPORT_4ER,
        "release_4er": RELEASE_4ER,
        "base_4e": BASE_4E,
        "committed_5b_paths": committed_5b,
        "minimal_5a_test_fix_included": ALLOWED_5A_MINIMAL_TEST_FIX in committed_5b,
        "protected_4er_and_5a_reports_unchanged": True,
    }


def verify_4er_sealed_evidence_for_5b(
    *, root=ROOT, folder_4er=None, run_isolated_checkout=True
):
    """Verify sealed 4E-R originals under offline+readonly+project_lock and extract 1860 snapshot."""
    lineage = verify_5b_git_lineage(root)
    f4e = Path(folder_4er) if folder_4er is not None else c4e.directory()

    with offline(), guarded(), history5a.key_sentinel() as key_calls:
        with readonly([f4e, disk.marker(f4e)]), h4e.project_lock() as lease:
            m4e, events4e, manifest_digest, proof = (
                history5a._check_4er_folder_and_seal(f4e)
            )
            inv_4er_before = history5a._private_inventory(f4e)
            host_before = h4e.verify_host_evidence_under_lock(lease, root)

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


def _snapshot_1980_state(day, handoff_1301):
    """Capture complete auditable 1980 world state invariants."""
    s = day.e._state
    mem_1980 = audit5a.storage_memory_status(day, handoff_1301, 1980)
    actors = {}
    for a in ACTORS:
        r = s.routines[a]
        p = s.residents[a]
        act = r.activity
        actors[a] = {
            "location_id": p.physical.location_id,
            "destination_id": p.physical.destination_id,
            "current_activity": p.physical.current_activity,
            "energy": round(p.physical.energy, 4),
            "hunger": round(p.physical.hunger, 4),
            "available_at": p.runtime.available_at,
            "remaining_activity_minutes": (act.end - 1980) if act else 0,
            "activity_interruptible": act.interruptible if act else None,
            "plan_version": r.plan.version if r.plan else None,
            "plan_remaining_items": len(r.plan.items) if r.plan else 0,
            "reasons": list(r.reasons),
            "last_decision": r.last_decision,
            "cooldown": dict(r.cooldown),
            "armed": dict(r.armed),
        }
    return {
        "current_time": s.current_time,
        "simulation_status": s.simulation_status,
        "world_version": s.world_version,
        "event_sequence": s.event_sequence,
        "audit_sequence": s.audit_sequence,
        "next_save": s.next_save,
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
        "due_events_at_1980": [
            e.scheduled_minute for e in s.pending_events if e.scheduled_minute <= 1980
        ],
        "earliest_post_1980_event_minute": min(
            (e.scheduled_minute for e in s.pending_events), default=None
        ),
        "social": {
            "used": dict(s.social.used),
            "window_state": deepcopy(s.social.window_state),
            "known": deepcopy(s.social.known),
            "seen": deepcopy(s.social.seen),
            "seeking": dict(s.social.seeking),
            "pending_count": len(s.social.pending),
            "meetings_count": len(s.social.meetings),
            "chats_count": len(s.social.chats),
            "cooldown": dict(s.social.cooldown),
            "agenda": deepcopy(s.social.agenda),
        },
        "actors": actors,
        "co_present_at_1980": {
            "A02/A03": mutual(s, "A02", "A03"),
            "A01/A02": mutual(s, "A01", "A02"),
            "A01/A03": mutual(s, "A01", "A03"),
            "rooms": {a: s.position(a).location_id for a in ACTORS},
        },
        "farewell_storage_1980": mem_1980,
        "ledger_signature": day.ledger.signature(),
        "book_digest": digest(vars(day.book)),
    }


def _cross_check_5a_evidence(root, point_1860_ext, point_1980, day_1980, handoff_1301):
    """Cross-check live in-memory 1980 replay against committed 5A reports (never build from JSON)."""
    s5a = json.loads((root / "reports/p34b2c5a/summary.json").read_bytes())
    b5a = json.loads((root / "reports/p34b2c5a/boundary_proof.json").read_bytes())
    if (
        point_1860_ext != EXPECTED_POINT_1860_EXT
        or point_1860_ext != b5a["point_1860_extended"]
    ):
        raise Blocked("point_1860_extended_mismatch", missing=["point_1860_extended"])
    if (
        point_1980 != EXPECTED_POINT_1980
        or point_1980 != s5a["privacy_and_audit"]["parity_checks"]["baseline_point"]
    ):
        raise Blocked("point_1980_mismatch_with_5a", missing=["point_1980"])

    # Verify 5A observed invariants: 2 sustained intervals = 51 min, 0 model/local decisions, farewells in store
    re5a = s5a["scientific_observation"]["re_encounter"]
    if not (
        re5a["achieved"] is True
        and re5a["sustained_count"] == 2
        and re5a["settled_minutes"] == 51
        and s5a["scientific_observation"]["funnel_counts"]["model_decisions_count"] == 0
        and s5a["scientific_observation"]["funnel_counts"]["local_decisions_count"] == 0
        and s5a["scientific_observation"]["primary_endpoint"]["A02->A03"] is False
        and s5a["scientific_observation"]["primary_endpoint"]["A03->A02"] is False
    ):
        raise Blocked("5a_summary_anchor_mismatch", missing=["5a_summary"])

    # Verify in-memory 1980 state matches 5A's 51-min re-encounter & 0 new decisions after 1860
    ivs, mins = audit5a._compute_settled_intervals(day_1980, ("A02", "A03"), 1860, 1980)
    decs_5a = [d for d in day_1980.decisions if 1860 < d["minute"] <= 1980]
    mem_1980 = audit5a.storage_memory_status(day_1980, handoff_1301, 1980)
    if not (
        len(ivs) == 2
        and mins == 51
        and ivs == re5a["sustained_intervals"]
        and not decs_5a
        and mem_1980["A02"]["raw_episode_present"]
        and mem_1980["A02"]["in_recent_8"]
        and mem_1980["A03"]["raw_episode_present"]
        and mem_1980["A03"]["in_recent_8"]
    ):
        raise Blocked("in_memory_1980_diverged_from_5a", missing=["1980_in_memory"])

    return {
        "matched_committed_5a": True,
        "point_1860_extended": point_1860_ext,
        "point_1980": point_1980,
        "intervals_1860_to_1980": ivs,
        "settled_minutes_1860_to_1980": mins,
        "decisions_1860_to_1980": 0,
        "farewells_in_store_at_1980": True,
        "evidence_distinction": {
            "last_real_sealed_point_minute": 1860,
            "minute_1980_provenance": "deterministic_offline_continuation_from_5A_never_paid_seal",
        },
    }


@contextmanager
def verified_1980_handoff(*, root=ROOT, folder_4er=None, run_isolated_checkout=True):
    """Verify 4E-R (1860), prove 1860 equivalence, advance & verify 1980, and yield 1980 snapshot."""
    f4e = Path(folder_4er) if folder_4er is not None else c4e.directory()
    extracted, orig_snap = verify_4er_sealed_evidence_for_5b(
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

        # Snapshot 1860 so we can prove continuous (1860->2010) == segmented (1860->1980->2010)!
        with b4d.h.replay.snapshot(ext_day) as reset_1860:
            # Advance 1860 -> 1980 using identical event-jump progression as 5A
            while ext_day.e._state.current_time < 1980:
                nxt = min(
                    [1980]
                    + [q.scheduled_minute for q in ext_day.e._state.pending_events]
                )
                ext_day.execute("advance", target=nxt)
            require(not answers and ext_day.e._state.current_time == 1980)
            point_1980 = w3b.point(ext_day)
            cross_5a = _cross_check_5a_evidence(
                root,
                point_1860_ext,
                point_1980,
                ext_day,
                orig_snap["handoff_1301"],
            )
            state_1980 = _snapshot_1980_state(ext_day, orig_snap["handoff_1301"])
            require(not state_1980["due_events_at_1980"])

            # Prove continuous (1860->first post-1980 event) == segmented (1860->1980->first post-1980 event)
            probe_target = min(
                2010, state_1980["earliest_post_1980_event_minute"] or 2010
            )
            with b4d.h.replay.snapshot(ext_day) as reset_1980_probe:
                ext_day.execute("advance", target=probe_target)
                seg_s = ext_day.e._state
                seg_biz = digest(
                    seg_s.model_dump(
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
                seg_book = deepcopy(vars(ext_day.book))
                seg_ledger = ext_day.ledger.signature()
                seg_priv = ext_day.e.store.private_history(seg_s.run_id)
                reset_1980_probe()

            # Continuous advance from 1860 straight to probe_target without stopping at 1980
            reset_1860()
            ext_day.execute("advance", target=probe_target)
            cont_s = ext_day.e._state
            cont_biz = digest(
                cont_s.model_dump(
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
            cont_book = deepcopy(vars(ext_day.book))
            cont_ledger = ext_day.ledger.signature()
            cont_priv = ext_day.e.store.private_history(cont_s.run_id)

            def _priv_business(rows):
                return [
                    {k: v for k, v in row.items() if k != "source_sequence"}
                    for row in rows
                ]

            priv_business_equal = _priv_business(seg_priv) == _priv_business(cont_priv)
            source_seq_deltas = sorted(
                {
                    a["source_sequence"] - b["source_sequence"]
                    for a, b in zip(seg_priv, cont_priv, strict=True)
                    if a["source_sequence"] != b["source_sequence"]
                }
            )
            priv_seq_delta_valid = source_seq_deltas in ([], [1])

            continuity_ok = (
                seg_biz == cont_biz
                and seg_events == cont_events
                and seg_decs == cont_decs
                and seg_book == cont_book
                and seg_ledger == cont_ledger
                and priv_business_equal
                and priv_seq_delta_valid
            )
            if not continuity_ok:
                raise Blocked(
                    "segmented_1980_vs_continuous_divergence",
                    missing=["1980_continuity"],
                )

            # Rebuild clean 1980 snapshot for all 5B trajectories
            reset_1860()
            while ext_day.e._state.current_time < 1980:
                nxt = min(
                    [1980]
                    + [q.scheduled_minute for q in ext_day.e._state.pending_events]
                )
                ext_day.execute("advance", target=nxt)
            require(w3b.point(ext_day) == point_1980)

            rng_before = repr(random.getstate())
            with b4d.h.replay.snapshot(ext_day) as reset_1980:
                meta = {
                    "verified_4er": extracted,
                    "equivalence_1860": equiv_1860,
                    "cross_check_5a": cross_5a,
                    "state_1980": state_1980,
                    "handoff_1301": orig_snap["handoff_1301"],
                    "continuity_check": {
                        "probe_target_minute": probe_target,
                        "segmented_1980_equals_continuous": continuity_ok,
                        "business_state_equal": seg_biz == cont_biz,
                        "events_equal": seg_events == cont_events,
                        "decisions_equal": seg_decs == cont_decs,
                        "book_equal": seg_book == cont_book,
                        "ledger_equal": seg_ledger == cont_ledger,
                        "private_history_business_equal": priv_business_equal,
                        "private_history_source_sequence_deltas": source_seq_deltas,
                        "due_events_at_1980": state_1980["due_events_at_1980"],
                    },
                    "point_1860_extended": point_1860_ext,
                    "point_1980": point_1980,
                    "rng_preserved": True,
                }
                yield ext_day, reset_1980, answers, meta
                require(repr(random.getstate()) == rng_before)
        require(not key_calls)
