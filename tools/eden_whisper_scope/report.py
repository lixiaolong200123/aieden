"""Dynamic evidence-driven 5C runner, two-process replay check, and sanitized report writer."""

import json
import os
import subprocess
import sys
from pathlib import Path

from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_crossday_verify import history as history5a
from tools.eden_crossday_verify import report as report5a
from tools.eden_crossday_window import audit as audit5b

from . import executor, fixtures, handoff, matrix

OUT = history5a.ROOT / "reports/p34b2c5c"


def _write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    report5a.assert_sanitized(text, str(path.name))
    path.write_text(text, encoding="utf-8")
    return path


def run_historical_2105_verification(
    *, root=history5a.ROOT, run_isolated_checkout=True
):
    """Run full 5C verification on the verified 2104 -> 2105 historical first batch."""
    with handoff.verified_2104_handoff(
        root=root, run_isolated_checkout=run_isolated_checkout
    ) as (day, reset_2104, answers, meta):
        handoff_1301 = meta["handoff_1301"]
        raw_before_5c = meta["raw_wire_bytes_before_5c"]

        # 1. Freeze & validate 2105 batch under 5C validator (zero-byte diff vs old raw)
        validation, prechoice, state_2104 = executor.freeze_validated_2105(
            day,
            reset_2104,
            handoff_1301,
            expected_raw_wire_bytes=raw_before_5c,
            anchor_verified=True,
        )

        # 2. Exhaustive 19 x 20 = 380 Cartesian product verification
        mat = matrix.run_exhaustive_380_matrix(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
        )

        # 3. Pick representative pairs for hook-off, order-reversal, repeat, fault, and duplicate-commit checks
        dec1 = validation["per_actor"]["A01"]["decoded"]
        dec2 = validation["per_actor"]["A02"]["decoded"]

        def _pick(dec, choice, target=None):
            return next(
                p
                for p in sorted(dec)
                if dec[p]["choice"] == choice
                and (target is None or dec[p]["target"] == target)
            )

        p1_whisper = _pick(dec1, "whisper", "A02")
        p2_whisper = _pick(dec2, "whisper", "A01")
        p1_talk = _pick(dec1, "talk", "A02")
        p2_talk = _pick(dec2, "talk", "A01")
        p1_knock = _pick(dec1, "knock", "A03")
        p2_seek = _pick(dec2, "seek", "A03")
        p2_knock = _pick(dec2, "knock", "A03")
        p1_cont = _pick(dec1, "continue")
        p2_cont = _pick(dec2, "continue")

        hook_off_parity = executor.verify_hook_off_non_whisper_parity(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
            [
                (p1_talk, p2_talk),
                (p1_knock, p2_seek),
                (p1_knock, p2_knock),
                (p1_cont, p2_cont),
            ],
        )

        order_repeat_parity = executor.verify_order_and_repeat_invariance(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
            [
                (p1_whisper, p2_seek),
                (p1_knock, p2_whisper),
                (p1_whisper, p2_whisper),
                (p1_knock, p2_knock),
                (p1_talk, p2_talk),
            ],
        )

        # 4. Fault before whisper gate, fault after whisper detection, half-batch invalid, & duplicate-commit guard on REAL 2104 snapshot
        r1_w = executor.make_simulated_response(
            validation, "A01", p1_whisper, state_2104=state_2104
        )
        r2_s = executor.make_simulated_response(
            validation, "A02", p2_seek, state_2104=state_2104
        )
        r1_c = executor.make_simulated_response(
            validation, "A01", p1_cont, state_2104=state_2104
        )
        r2_c = executor.make_simulated_response(
            validation, "A02", p2_cont, state_2104=state_2104
        )

        fault_before = executor.evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
            {"A01": r1_w, "A02": r2_s},
            pre_whisper_fault=lambda: RuntimeError("injected_pre_whisper_fault"),
        )
        fault_after = executor.evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
            {"A01": r1_w, "A02": r2_s},
            post_whisper_fault=lambda: RuntimeError("injected_post_whisper_fault"),
        )
        half_batch_real = executor.evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
            {"A01": r1_c, "A02": {**r2_c, "pick": True}},
        )
        tokens = set()
        first_commit = executor.evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
            {"A01": r1_c, "A02": r2_c},
            used_commit_tokens=tokens,
            commit_token="tok_2105_once",
        )
        dup_commit = executor.evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            validation,
            state_2104,
            {"A01": r1_c, "A02": r2_c},
            used_commit_tokens=tokens,
            commit_token="tok_2105_once",
        )
        fault_and_rollback_checks = {
            "fault_before_whisper_is_anomaly_and_rolled_back": (
                fault_before["disposition"] == "anomaly"
                and fault_before["rollback_verified"] is True
                and fault_before["propose_calls"] == 0
                and fault_before["resolve_calls"] == 0
            ),
            "fault_after_whisper_is_anomaly_and_rolled_back": (
                fault_after["disposition"] == "anomaly"
                and fault_after["rollback_verified"] is True
                and fault_after["propose_calls"] == 0
                and fault_after["resolve_calls"] == 0
            ),
            "half_batch_bool_rejected_and_rolled_back": (
                half_batch_real["disposition"] == "rejected"
                and half_batch_real["reason"] == "invalid_pick_type_or_range"
                and half_batch_real["rollback_verified"] is True
                and half_batch_real["propose_calls"] == 0
            ),
            "duplicate_commit_blocked": (
                first_commit["world_adopted"] is True
                and dup_commit["disposition"] == "rejected"
                and dup_commit["reason"] == "duplicate_commit_blocked"
                and dup_commit["world_adopted"] is False
            ),
            "all_passed": False,
        }
        fault_and_rollback_checks["all_passed"] = all(
            v for k, v in fault_and_rollback_checks.items() if k != "all_passed"
        )

        # Strip raw wire bytes before serializing (never publish full request bodies!)
        meta_sanitized = {
            k: v for k, v in meta.items() if k != "raw_wire_bytes_before_5c"
        }

        return {
            "stage": "P3.4B-2C-5C",
            "handoff": meta_sanitized,
            "validation": validation,
            "prechoice": prechoice,
            "matrix": mat,
            "hook_off_parity": hook_off_parity,
            "order_repeat_parity": order_repeat_parity,
            "fault_and_rollback_checks": fault_and_rollback_checks,
            "full_digest": digest(
                [
                    meta_sanitized["point_2104"],
                    validation["batch_signature"],
                    validation["wire_sha256"],
                    mat["normalized_matrix_digest"],
                    hook_off_parity["all_matched"],
                    order_repeat_parity["all_equal"],
                ]
            ),
        }


def verify_two_process_5c_replay(*, root=history5a.ROOT):
    """Run 5C historical verification in two independent Python subprocesses and verify identical digests."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    code = (
        "import json; from tools.eden_whisper_scope import report; "
        "r = report.run_historical_2105_verification(run_isolated_checkout=False); "
        "print(json.dumps({"
        "'point_2104': r['handoff']['point_2104'], "
        "'batch_signature': r['validation']['batch_signature'], "
        "'wire_sha256': r['validation']['wire_sha256'], "
        "'normalized_matrix_digest': r['matrix']['normalized_matrix_digest'], "
        "'counts': r['matrix']['counts'], "
        "'full_digest': r['full_digest']"
        "}, sort_keys=True))"
    )
    out1 = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    out2 = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    d1 = json.loads(out1.stdout)
    d2 = json.loads(out2.stdout)
    return {
        "process_1": d1,
        "process_2": d2,
        "exact_match": d1 == d2,
        "point_2104": d1["point_2104"],
        "batch_signature": d1["batch_signature"],
        "wire_sha256": d1["wire_sha256"],
        "normalized_matrix_digest": d1["normalized_matrix_digest"],
        "full_digest": d1["full_digest"],
    }


def generate_all(*, root=history5a.ROOT, out_dir=OUT, run_isolated_checkout=True):
    """Run full 5C historical verification, two-process replay, and synthetic fixtures; write reports."""
    with offline(), history5a.key_sentinel() as key_calls:
        fix = fixtures.run_all_synthetic_fixtures()
        try:
            obs = run_historical_2105_verification(
                root=root, run_isolated_checkout=run_isolated_checkout
            )
            two_proc = verify_two_process_5c_replay(root=root)
        except handoff.Blocked as exc:
            gates = {
                "git_lineage_and_protected_files_ok": True,
                "verified_4er_seal_and_isolated_checkout": False,
                "handoff_1860_1980_2104_continuity_ok": False,
                "old_5b_gate_reproduces_rejection": False,
                "request_parity_minute_jump_and_process_ok": False,
                "zero_byte_request_diff_and_anchors_ok": False,
                "matrix_380_exhaustive_and_counts_ok": False,
                "order_repeat_and_hook_off_parity_ok": False,
                "synthetic_counterexamples_all_passed": (
                    fix["all_passed"] is True
                    and fix["cases"]["privacy_4dr_7probes"]["passed"] is True
                ),
                "httpx_socks_proxy_isolation_passed": (
                    fix["cases"]["httpx_socks_proxy_isolation"]["passed"] is True
                ),
                "zero_real_spend_and_zero_key_reads": len(key_calls) == 0,
            }
            eng = audit5b.derive_engineering_status(gates)
            blocked_summary = {
                "stage": "P3.4B-2C-5C",
                "engineering_status": eng["engineering_status"],
                "blocked_reason": exc.reason,
                "missing_evidence": exc.missing,
                "engineering_gates": eng,
                "scientific_status": {
                    "real_resident_choice_2105": "not_run",
                    "a01_real_choice": "not_run",
                    "a02_real_choice": "not_run",
                    "a03_model_request_at_2105": "N/A",
                    "historical_re_verification_status": "blocked_pending_host_pin_ruling",
                },
                "mode": "offline_rehearsal_only",
                "authorized": False,
                "dispatch": False,
                "real_outbound": 0,
                "real_key_reads": 0,
                "new_real_cost_microyuan": 0,
                "new_real_reserve_microyuan": 0,
                "baseline_commits": {
                    "report_5b": handoff.REPORT_5B,
                    "report_5a": handoff.REPORT_5A,
                    "report_4er": handoff.REPORT_4ER,
                    "release_4er": handoff.RELEASE_4ER,
                    "base_4e": handoff.BASE_4E,
                },
                "synthetic_fixtures_summary": {
                    "passed": fix["passed"],
                    "total": fix["total"],
                    "all_passed": fix["all_passed"],
                    "privacy_4dr_7probes_passed": fix["cases"]["privacy_4dr_7probes"][
                        "passed"
                    ],
                    "httpx_socks_proxy_isolation_passed": fix["cases"][
                        "httpx_socks_proxy_isolation"
                    ]["passed"],
                },
                "prior_pre_incident_artifacts_note": (
                    "Other JSON files in reports/p34b2c5c/ (gate_comparison.json, menu_binding_proof.json, "
                    "matrix_380.json, rollback_and_cost.json) were generated immediately prior to the isolated-5B "
                    "os.link st_ctime_ns side-effect on observation.json and are preserved for chief-designer inspection; "
                    "current host re-verification is BLOCKED until a ruling on the st_ctime_ns pin is issued."
                ),
                "reproduction_commands": [
                    ".venv/bin/python -m tools.eden_whisper_scope --verify-start",
                    ".venv/bin/python -m tools.eden_whisper_scope --compare-gates",
                    ".venv/bin/python -m tools.eden_whisper_scope --matrix",
                    ".venv/bin/python -m tools.eden_whisper_scope --fixtures",
                    ".venv/bin/python -m tools.eden_whisper_scope --privacy",
                    ".venv/bin/python -m tools.eden_whisper_scope --replay",
                ],
            }
            _write_json(out_dir / "summary.json", blocked_summary)
            _write_json(out_dir / "fixtures_and_privacy.json", fix)
            require(not key_calls)
            return {
                "written": [
                    "reports/p34b2c5c/summary.json",
                    "reports/p34b2c5c/fixtures_and_privacy.json",
                ],
                "engineering_status": eng["engineering_status"],
                "blocked_reason": exc.reason,
                "failed_gates": eng["failed_gates"],
                "synthetic_fixtures_passed": f"{fix['passed']}/{fix['total']}",
                "real_outbound": 0,
                "key_reads": 0,
            }

        ho = obs["handoff"]
        val = obs["validation"]
        pre = obs["prechoice"]
        mat = obs["matrix"]
        anchors = pre["independent_anchor_checks"]
        old_repro = ho["old_5b_reproduction"]
        mbm_parity = ho["minute_vs_jump_parity"]

        # Dynamic engineering gates (NEVER hardcoded PASS)
        gates = {
            "git_lineage_and_protected_files_ok": (
                ho["verified_4er"]["lineage"][
                    "protected_prior_code_and_reports_unchanged"
                ]
                is True
            ),
            "verified_4er_seal_and_isolated_checkout": (
                ho["verified_4er"]["manifest_digest"] == history5a.MANIFEST_4ER
                and ho["verified_4er"]["inventory_4er_unchanged"] is True
                and ho["verified_4er"]["host_inventory_unchanged"] is True
                and (
                    ho["verified_4er"]["isolated_4er_verify_passed"] is True
                    if run_isolated_checkout
                    else True
                )
            ),
            "handoff_1860_1980_2104_continuity_ok": (
                ho["equivalence_1860"]["equivalent_through_1860"] is True
                and ho["cross_check_5a"]["matched_committed_5a"] is True
                and ho["continuity_1980_ok"] is True
                and ho["cross_check_5b"]["matched_committed_5b"] is True
            ),
            "old_5b_gate_reproduces_rejection": (
                old_repro["status"] == "scope_truncated"
                and old_repro["last_committed_minute"] == 2104
                and old_repro["trigger"]["minute"] == 2105
                and old_repro["trigger"]["detail"] == "whisper_option_out_of_scope"
                and old_repro["point_after_rollback"] == handoff.EXPECTED_POINT_2104
                and old_repro["prechoice_rollback_exact_match"] is True
                and all(
                    v["rejected"] and v["reason"] == "whisper_option_out_of_scope"
                    for v in old_repro["old_gate_per_actor"].values()
                )
            ),
            "request_parity_minute_jump_and_process_ok": (
                mbm_parity["business_state_2104_equal"] is True
                and mbm_parity["raw_wire_sha256_equal"] is True
                and mbm_parity["logical_equal"] is True
                and mbm_parity["context_equal"] is True
                and mbm_parity["old_gate_results_equal"] is True
                and two_proc["exact_match"] is True
                and two_proc["wire_sha256"] == val["wire_sha256"]
                and two_proc["batch_signature"] == val["batch_signature"]
            ),
            "zero_byte_request_diff_and_anchors_ok": (
                anchors["all_anchors_matched"] is True
                and val["per_actor"]["A01"]["zero_byte_diff_vs_old_raw"] is True
                and val["per_actor"]["A02"]["zero_byte_diff_vs_old_raw"] is True
                and pre["prepare_actors_once"] is True
            ),
            "matrix_380_exhaustive_and_counts_ok": (
                mat["counts_match_expected"] is True
                and mat["counts"]["total_evaluated"] == 380
                and mat["counts"]["total_whisper_stops"] == 38
                and mat["counts"]["non_whisper_total"] == 342
                and mat["counts"]["non_whisper_anomaly"] == 0
                and mat["counts"]["extra_batch_at_2105_count"] == 0
            ),
            "order_repeat_and_hook_off_parity_ok": (
                obs["hook_off_parity"]["all_matched"] is True
                and obs["order_repeat_parity"]["all_equal"] is True
                and obs["fault_and_rollback_checks"]["all_passed"] is True
                and two_proc["normalized_matrix_digest"]
                == mat["normalized_matrix_digest"]
            ),
            "synthetic_counterexamples_all_passed": (
                fix["all_passed"] is True
                and fix["cases"]["privacy_4dr_7probes"]["passed"] is True
            ),
            "httpx_socks_proxy_isolation_passed": (
                fix["cases"]["httpx_socks_proxy_isolation"]["passed"] is True
            ),
            "zero_real_spend_and_zero_key_reads": len(key_calls) == 0,
        }
        eng = audit5b.derive_engineering_status(gates)

        # Cost & next-stage accounting (Section 7)
        batch_reserve = val["batch_estimated_cost_microyuan"]
        cost_accounting = {
            "offline_menu_inspection_real_requests": 0,
            "offline_menu_inspection_cost_microyuan": 0,
            "future_first_batch_real_requests_required": 2,
            "future_first_batch_actors_atomic": ["A01", "A02"],
            "cannot_dispatch_a02_alone": True,
            "per_actor_estimate": {
                a: {
                    "wire_bytes": val["per_actor"][a]["wire_bytes"],
                    "input_estimate": val["per_actor"][a]["quote"]["input_estimate"],
                    "conservative_reserve_microyuan": val["per_actor"][a]["quote"][
                        "estimated_cost"
                    ],
                }
                for a in ("A01", "A02")
            },
            "batch_conservative_reserve_microyuan": batch_reserve,
            "batch_conservative_reserve_yuan": round(batch_reserve / 1_000_000, 6),
            "reference_batch_reserve_microyuan": 49064,
            "matches_reference_batch_reserve": batch_reserve == 49064,
            "is_supplier_actual_debit": False,
            "supplier_debit": None,
            "verified_upper_bound": None,
            "hard_bound_verified": False,
            "prior_project_peak_estimate_microyuan": history5a.PRIOR_5A_PROJECT_PEAK,
            "project_limit_microyuan": history5a.PROJECT_LIMIT,
            "project_estimated_remaining_microyuan": history5a.PROJECT_REMAINING,
            "beijing_daily_separate_from_project": True,
            "simulated_crossday_resets_real_budget": False,
            "whisper_billing_vs_adoption_note": (
                "If a future approved live stage receives both responses and either actor chooses whisper, "
                "the supplier may still bill those 2 requests; the world does NOT adopt the batch and consumed "
                "usage cannot be refunded. Requests sent, valid responses, private_intent_stop, and world_committed "
                "must always be reported separately."
            ),
            "next_stage_recommendation": (
                "Recommend submitting an independent chief-designer review for a single-batch (2105, 2-request) "
                "live-enablement protocol that binds this exact 5C whisper-intent stop rule before any real dispatch. "
                "No live command, confirmation string, or authorization is generated in 5C."
                if eng["engineering_status"] == "PASS"
                else "BLOCKED: resolve failed engineering gates before considering any live-enablement proposal."
            ),
        }

        summary = {
            "stage": "P3.4B-2C-5C",
            "engineering_status": eng["engineering_status"],
            "engineering_gates": eng,
            "scientific_status": {
                "real_resident_choice_2105": "not_run",
                "a01_real_choice": "not_run",
                "a02_real_choice": "not_run",
                "a03_model_request_at_2105": "N/A",
                "interpretation_boundary": (
                    "Strictly offline technical executability & scope-gate verification. "
                    "No model preference, resident willingness, relationship change, or probability (38/380 is NOT a whisper probability)."
                ),
            },
            "mode": "offline_rehearsal_only",
            "authorized": False,
            "dispatch": False,
            "real_outbound": 0,
            "real_key_reads": 0,
            "new_real_cost_microyuan": 0,
            "new_real_reserve_microyuan": 0,
            "baseline_commits": {
                "report_5b": handoff.REPORT_5B,
                "report_5a": handoff.REPORT_5A,
                "report_4er": handoff.REPORT_4ER,
                "release_4er": handoff.RELEASE_4ER,
                "base_4e": handoff.BASE_4E,
            },
            "evidence_hierarchy": ho["evidence_hierarchy"],
            "gate_comparison_summary": {
                "old_5b_status": old_repro["status"],
                "old_5b_last_committed_minute": old_repro["last_committed_minute"],
                "old_5b_trigger": old_repro["trigger"],
                "new_5c_scope_allowed": val["scope_allowed"],
                "zero_byte_request_diff": {
                    a: val["per_actor"][a]["zero_byte_diff_vs_old_raw"]
                    for a in ("A01", "A02")
                },
                "wire_sha256": val["wire_sha256"],
                "batch_signature": val["batch_signature"],
                "all_independent_anchors_matched": anchors["all_anchors_matched"],
            },
            "a02_visibility_and_memory_2105": {
                "has_talk_a01": anchors["per_actor"]["A02"]["target_counts"]["A01"][
                    "observed"
                ]["talk"]
                == 1,
                "has_invite_a01_count": anchors["per_actor"]["A02"]["target_counts"][
                    "A01"
                ]["observed"]["invite"],
                "has_whisper_a01": anchors["per_actor"]["A02"]["target_counts"]["A01"][
                    "observed"
                ]["whisper"]
                == 1,
                "has_seek_a03_study": anchors["per_actor"]["A02"][
                    "seek_a03_room_match"
                ],
                "has_knock_a03_bedroom": anchors["per_actor"]["A02"][
                    "knock_a03_room_match"
                ],
                "farewell_1300_in_final_episodes": pre["a02_farewell_audit"][
                    "in_final_episodes"
                ],
                "farewell_1300_age_min": pre["a02_farewell_audit"][
                    "request_age_min_at_t"
                ],
                "people_field_present": pre["a02_farewell_audit"][
                    "people_field_present"
                ],
                "a03_storage_only_present": pre["a03_storage_only_audit"][
                    "storage_memory"
                ]["raw_episode_present"],
            },
            "matrix_380_summary": {
                "counts": mat["counts"],
                "counts_match_expected": mat["counts_match_expected"],
                "normalized_matrix_digest": mat["normalized_matrix_digest"],
                "native_conflicts_count": len(mat["native_conflicts"]),
                "anomalies_count": len(mat["anomalies"]),
                "effect_pairs_histogram": mat["effect_pairs_histogram"],
            },
            "parity_and_verification": {
                "minute_vs_jump_parity": mbm_parity,
                "hook_off_parity": obs["hook_off_parity"],
                "order_repeat_parity": obs["order_repeat_parity"],
                "fault_and_rollback_checks": obs["fault_and_rollback_checks"],
                "two_process_replay_match": two_proc["exact_match"],
                "two_process_full_digest": two_proc["full_digest"],
                "synthetic_fixtures_passed": f"{fix['passed']}/{fix['total']}",
            },
            "cost_and_next_stage": cost_accounting,
            "reproduction_commands": [
                ".venv/bin/python -m tools.eden_whisper_scope --verify-start",
                ".venv/bin/python -m tools.eden_whisper_scope --compare-gates",
                ".venv/bin/python -m tools.eden_whisper_scope --matrix",
                ".venv/bin/python -m tools.eden_whisper_scope --fixtures",
                ".venv/bin/python -m tools.eden_whisper_scope --privacy",
                ".venv/bin/python -m tools.eden_whisper_scope --replay",
            ],
        }

        gate_comparison = {
            "stage": "P3.4B-2C-5C",
            "verified_4er": ho["verified_4er"],
            "equivalence_1860": ho["equivalence_1860"],
            "cross_check_5a": ho["cross_check_5a"],
            "cross_check_5b": ho["cross_check_5b"],
            "continuity_1980_ok": ho["continuity_1980_ok"],
            "point_2104": ho["point_2104"],
            "state_2104": ho["state_2104"],
            "old_5b_reproduction": old_repro,
            "minute_vs_jump_parity": mbm_parity,
            "new_5c_gate_summary": {
                "protocol_version": val["protocol_version"],
                "scope_allowed": val["scope_allowed"],
                "batch_signature": val["batch_signature"],
                "wire_sha256": val["wire_sha256"],
                "whisper_minimal_schema": val["whisper_minimal_schema"],
                "zero_byte_diff_vs_old_raw": {
                    a: val["per_actor"][a]["zero_byte_diff_vs_old_raw"]
                    for a in ("A01", "A02")
                },
                "old_5b_gate_still_rejects": {
                    a: val["per_actor"][a]["old_5b_gate_still_rejects"]
                    for a in ("A01", "A02")
                },
                "prepare_actors_once": pre["prepare_actors_once"],
            },
            "independent_anchor_checks": anchors,
            "a02_farewell_audit": pre["a02_farewell_audit"],
            "a03_storage_only_audit": pre["a03_storage_only_audit"],
        }

        menu_binding_proof = {
            "stage": "P3.4B-2C-5C",
            "minute": 2105,
            "batch_signature": val["batch_signature"],
            "whisper_minimal_schema": val["whisper_minimal_schema"],
            "per_actor": {
                a: {
                    "actor": a,
                    "room": val["per_actor"][a]["room"],
                    "reasons": val["per_actor"][a]["reasons"],
                    "visible_peers": val["per_actor"][a]["visible_peers"],
                    "menu_count": val["per_actor"][a]["menu_count"],
                    "wire_bytes": val["per_actor"][a]["wire_bytes"],
                    "wire_sha256": val["per_actor"][a]["wire_sha256"],
                    "quote": val["per_actor"][a]["quote"],
                    "zero_byte_diff_vs_old_raw": val["per_actor"][a][
                        "zero_byte_diff_vs_old_raw"
                    ],
                    "whisper_options": val["per_actor"][a]["whisper_options"],
                    "option_kinds": val["per_actor"][a]["option_kinds"],
                    "active_options_by_peer": val["per_actor"][a][
                        "active_options_by_peer"
                    ],
                    "provenance_audit": val["per_actor"][a]["provenance_audit"],
                    "binding_rows": val["per_actor"][a]["binding_rows"],
                }
                for a in ("A01", "A02")
            },
        }

        matrix_report = {
            "stage": "P3.4B-2C-5C",
            "minute": 2105,
            "base_point_2104": ho["point_2104"],
            "batch_signature": val["batch_signature"],
            **mat,
        }

        rollback_and_cost = {
            "stage": "P3.4B-2C-5C",
            "cost_and_next_stage": cost_accounting,
            "hook_off_parity": obs["hook_off_parity"],
            "order_repeat_parity": obs["order_repeat_parity"],
            "fault_and_rollback_checks": obs["fault_and_rollback_checks"],
            "two_process_replay": two_proc,
        }

        _write_json(out_dir / "summary.json", summary)
        _write_json(out_dir / "gate_comparison.json", gate_comparison)
        _write_json(out_dir / "menu_binding_proof.json", menu_binding_proof)
        _write_json(out_dir / "matrix_380.json", matrix_report)
        _write_json(out_dir / "fixtures_and_privacy.json", fix)
        _write_json(out_dir / "rollback_and_cost.json", rollback_and_cost)
        require(not key_calls)

        return {
            "written": [
                "reports/p34b2c5c/summary.json",
                "reports/p34b2c5c/gate_comparison.json",
                "reports/p34b2c5c/menu_binding_proof.json",
                "reports/p34b2c5c/matrix_380.json",
                "reports/p34b2c5c/fixtures_and_privacy.json",
                "reports/p34b2c5c/rollback_and_cost.json",
            ],
            "engineering_status": eng["engineering_status"],
            "failed_gates": eng["failed_gates"],
            "counts": mat["counts"],
            "native_conflicts_count": len(mat["native_conflicts"]),
            "anomalies_count": len(mat["anomalies"]),
            "batch_reserve_microyuan": batch_reserve,
            "two_process_full_digest": two_proc["full_digest"],
            "real_outbound": 0,
            "key_reads": 0,
        }
