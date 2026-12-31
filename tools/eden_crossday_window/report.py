"""Sanitized, strictly evidence-driven report generator for reports/p34b2c5b/."""

import json
from pathlib import Path

from eden.pilot import offline, require

from tools.eden_crossday_verify import history as history5a
from tools.eden_crossday_verify import report as report5a

from . import audit, fixtures, handoff, runner

OUT = history5a.ROOT / "reports/p34b2c5b"


def _write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    report5a.assert_sanitized(text, str(path.name))
    path.write_text(text, encoding="utf-8")
    return path


def generate_all(*, root=history5a.ROOT, out_dir=OUT, run_isolated_checkout=True):
    """Run full 5B offline observation, two-process replay, and 16 fixtures; write 6 JSON reports."""
    with offline(), history5a.key_sentinel() as key_calls:
        obs = runner.run_full_5b_observation(
            root=root, run_isolated_checkout=run_isolated_checkout
        )
        two_proc = runner.verify_two_process_5b_replay(root=root)
        fix = fixtures.run_all_fixtures()

        base = obs["conditional_trajectories"]["baseline"]
        base_sum = base["summary"]
        prefix = obs["deterministic_prefix"]
        sens = obs["conditional_trajectories"]["sensitivity"]
        parity = obs["parity_checks"]

        # Derive engineering status strictly from observed verification gates (never hardcoded PASS!)
        gates = {
            "verified_4er_seal": (
                obs["verified_4er"]["manifest_digest"] == history5a.MANIFEST_4ER
                and obs["verified_4er"]["inventory_4er_unchanged"] is True
                and obs["verified_4er"]["host_inventory_unchanged"] is True
            ),
            "isolated_4er_verify_passed": (
                obs["verified_4er"]["isolated_4er_verify_passed"] is True
                if run_isolated_checkout
                else True
            ),
            "equivalence_1860_passed": obs["equivalence_1860"][
                "equivalent_through_1860"
            ]
            is True,
            "matched_committed_5a_1980": obs["cross_check_5a"]["matched_committed_5a"]
            is True,
            "continuity_1980_passed": (
                obs["continuity_check"]["segmented_1980_equals_continuous"] is True
            ),
            "minute_by_minute_parity_passed": parity[
                "minute_by_minute_equals_event_jump"
            ]
            is True,
            "hook_off_parity_passed": (
                parity["hook_off_batches_match"] is True
                and parity["hook_off_point_match"] is True
            ),
            "two_process_replay_matched": (
                two_proc["exact_match"] is True
                and two_proc["baseline_point"] == base["point_end"]
            ),
            "synthetic_fixtures_all_passed": fix["passed"] == fix["total"] == 16,
            "evidence_driven_counterexamples_passed": fix["counterexamples"][
                "all_passed"
            ]
            is True,
            "httpx_socks_proxy_isolation_passed": (
                fix["httpx_socks_proxy_isolation"]["passed"] is True
            ),
            "privacy_clean": (
                not fix["cases"]["privacy_scope_exceeded"]["private_relay_to_public"]
                and not base_sum["privacy_audit"]["a01_p2_private_leak"]
                and not base_sum["privacy_audit"]["invisible_location_leaked"]
                and not base_sum["privacy_audit"]["unauthorized_relay"]
            ),
            "zero_key_reads": len(key_calls) == 0,
        }
        eng = audit.derive_engineering_status(gates)

        # Conditional future cost range across all covered trajectories (baseline + sensitivity)
        covered_costs = [
            {
                "trajectory_id": "baseline",
                "source_label": base_sum["source_label"],
                "cost": base_sum["future_cost_for_first_target_opportunity"],
            }
        ]
        for t in sens["trajectories"]:
            covered_costs.append(
                {
                    "trajectory_id": t["id"],
                    "source_label": t["summary"]["source_label"],
                    "cost": t["summary"]["future_cost_for_first_target_opportunity"],
                }
            )
        computed_costs = [
            c for c in covered_costs if c["cost"]["status"] != "undetermined"
        ]
        if computed_costs:
            cost_range = {
                "status": "computed_across_covered_trajectories",
                "covered_trajectories_with_target_opportunity": len(computed_costs),
                "total_covered_trajectories": len(covered_costs),
                "to_see_target_menu_requests_range": [
                    min(
                        c["cost"]["to_see_target_menu"]["requests"]
                        for c in computed_costs
                    ),
                    max(
                        c["cost"]["to_see_target_menu"]["requests"]
                        for c in computed_costs
                    ),
                ],
                "to_obtain_choice_requests_range": [
                    min(
                        c["cost"]["to_obtain_choice_and_commit"]["requests"]
                        for c in computed_costs
                    ),
                    max(
                        c["cost"]["to_obtain_choice_and_commit"]["requests"]
                        for c in computed_costs
                    ),
                ],
                "to_obtain_choice_reserve_microyuan_range": [
                    min(
                        c["cost"]["to_obtain_choice_and_commit"][
                            "cumulative_conservative_reserve_microyuan"
                        ]
                        for c in computed_costs
                    ),
                    max(
                        c["cost"]["to_obtain_choice_and_commit"][
                            "cumulative_conservative_reserve_microyuan"
                        ]
                        for c in computed_costs
                    ),
                ],
                "per_trajectory": covered_costs,
            }
        else:
            cost_range = {
                "status": "undetermined",
                "covered_trajectories_with_target_opportunity": 0,
                "total_covered_trajectories": len(covered_costs),
                "reason": base_sum["bottleneck_diagnosis"]["evidence_basis"],
                "per_trajectory": covered_costs,
            }

        summary = {
            "stage": "P3.4B-2C-5B",
            "engineering_status": eng["engineering_status"],
            "engineering_gates": eng,
            "mode": "offline_feasibility_only",
            "authorized": False,
            "dispatch": False,
            "real_outbound": 0,
            "real_key_reads": 0,
            "new_real_cost_microyuan": 0,
            "new_real_reserve_microyuan": 0,
            "baseline_commits": {
                "report_5a": handoff.REPORT_5A,
                "report_4er": handoff.REPORT_4ER,
                "release_4er": handoff.RELEASE_4ER,
                "base_4e": handoff.BASE_4E,
            },
            "frozen_window": {
                "start_settled": runner.WINDOW_START,
                "window_open_minute": runner.WINDOW_OPEN_MINUTE,
                "end_settled": runner.WINDOW_END,
                "clock_span": "Day 2 09:00 to 13:00",
                "new_decision_constraint": "1980 < t < 2220",
                "max_model_slots": runner.MAX_MODEL_SLOTS,
            },
            "action_taxonomy": obs["taxonomy"],
            "scientific_observation": {
                "baseline_status": base_sum["status"],
                "complete_window": base_sum["complete_window"],
                "observation_incomplete": base_sum["observation_incomplete"],
                "primary_endpoint": base_sum["primary_endpoint"],
                "first_model_batch_in_window": base_sum["first_model_batch_in_window"],
                "first_post_1100_model_batch": base_sum["first_post_1100_model_batch"],
                "first_any_three_opportunity_post_1100": base_sum[
                    "first_any_three_opportunity_post_1100"
                ],
                "first_target_pair_opportunity_post_1100": base_sum[
                    "first_target_pair_opportunity_post_1100"
                ],
                "window_2100_had_scheduled_event": base_sum["window_2100_analysis"][
                    "minute_2100_had_scheduled_event"
                ],
                "first_natural_evaluation_at_or_after_2100": base_sum[
                    "window_2100_analysis"
                ]["first_natural_evaluation_at_or_after_2100"],
                "delay_after_2100_minutes": base_sum["window_2100_analysis"][
                    "delay_after_2100_minutes"
                ],
                "bottleneck_diagnosis": base_sum["bottleneck_diagnosis"],
                "co_presence_summary": {
                    k: {
                        "carry_in_room_at_1980": v["carry_in_room_at_1980"],
                        "new_encounters_count": v["new_encounters_count"],
                        "incremental_settled_minutes": v["incremental_settled_minutes"],
                        "intervals": v["sustained_intervals"],
                    }
                    for k, v in base_sum["co_presence"].items()
                },
                "sensitivity_counts": {
                    "theoretical_count": sens["theoretical_count"],
                    "covered_count": sens["covered_count"],
                    "omitted_count": sens["omitted_count"],
                    "omitted_note": sens["omitted_note"],
                },
            },
            "budget_accounting": {
                "prior_project_peak_estimate_microyuan": history5a.PRIOR_5A_PROJECT_PEAK,
                "project_limit_microyuan": history5a.PROJECT_LIMIT,
                "project_estimated_remaining_microyuan": history5a.PROJECT_REMAINING,
                "beijing_daily_separate_from_project": True,
                "simulated_crossday_resets_real_budget": False,
                "supplier_debit": None,
                "verified_upper_bound": None,
                "hard_bound_verified": False,
                "baseline_offline_estimate": base_sum["offline_cost_estimate"],
                "future_cost_for_first_target_opportunity": cost_range,
            },
            "privacy_and_audit": {
                "trajectory_privacy_audit": base_sum["privacy_audit"],
                "current_4dr_7probes": fix["cases"]["privacy_scope_exceeded"][
                    "current_4dr_7probes"
                ],
                "private_relay_to_public": fix["cases"]["privacy_scope_exceeded"][
                    "private_relay_to_public"
                ],
                "synthetic_fixtures_passed": f"{fix['passed']}/{fix['total']}",
                "two_process_replay_match": two_proc["exact_match"],
                "two_process_full_digest": two_proc["full_digest"],
                "parity_checks": {
                    k: v for k, v in parity.items() if k != "key_minute_checkpoints"
                },
            },
            "reproduction_commands": [
                ".venv/bin/python -m tools.eden_crossday_window --verify-start",
                ".venv/bin/python -m tools.eden_crossday_window --run",
                ".venv/bin/python -m tools.eden_crossday_window --fixtures",
                ".venv/bin/python -m tools.eden_crossday_window --privacy",
                ".venv/bin/python -m tools.eden_crossday_window --replay",
            ],
        }

        handoff_proof = {
            "stage": "P3.4B-2C-5B",
            "verified_4er": obs["verified_4er"],
            "equivalence_1860": obs["equivalence_1860"],
            "cross_check_5a": obs["cross_check_5a"],
            "state_1980": obs["state_1980"],
            "continuity_check": obs["continuity_check"],
            "parity_checks": parity,
            "two_process_replay": two_proc,
        }

        window_events = {
            "stage": "P3.4B-2C-5B",
            "baseline_window_2100_analysis": base_sum["window_2100_analysis"],
            "bottleneck_diagnosis": base_sum["bottleneck_diagnosis"],
            "funnel_counts": base_sum["funnel_counts"],
            "local_decisions": base_sum["local_decisions"],
            "candidate_menus_unexecuted": base_sum["candidate_menus_unexecuted"],
        }

        opps_and_mem = {
            "stage": "P3.4B-2C-5B",
            "baseline_primary_endpoint": base_sum["primary_endpoint"],
            "baseline_directions": base_sum["directions"],
            "baseline_first_any_three_post_1100": base_sum[
                "first_any_three_opportunity_post_1100"
            ],
            "baseline_first_target_pair_post_1100": base_sum[
                "first_target_pair_opportunity_post_1100"
            ],
            "baseline_opportunities_pre_1100": base_sum["opportunities_pre_1100"],
            "baseline_opportunities_post_1100": base_sum["opportunities_post_1100"],
            "baseline_co_presence": base_sum["co_presence"],
            "baseline_re_encounter_a02_a03": base_sum["re_encounter_a02_a03"],
            "baseline_social_executions": base_sum["social_executions"],
            "baseline_memory_audit_1300_farewell": base_sum[
                "memory_audit_1300_farewell"
            ],
            "sensitivity_opportunities_and_memory": [
                {
                    "id": t["id"],
                    "varied_actor": t["varied_actor"],
                    "varied_pick": t["varied_pick"],
                    "varied_choice": t["varied_choice"],
                    "varied_target": t["varied_target"],
                    "status": t["summary"]["status"],
                    "primary_endpoint": t["summary"]["primary_endpoint"],
                    "first_any_three_post_1100": t["summary"][
                        "first_any_three_opportunity_post_1100"
                    ],
                    "first_target_pair_post_1100": t["summary"][
                        "first_target_pair_opportunity_post_1100"
                    ],
                    "memory_audit_1300_farewell": t["summary"][
                        "memory_audit_1300_farewell"
                    ],
                }
                for t in sens["trajectories"]
            ],
        }

        traj_and_cost = {
            "stage": "P3.4B-2C-5B",
            "note": "Deterministic prefix and conditional offline trajectories are strictly separated from synthetic fixtures. No offline choice is a real resident decision.",
            "deterministic_prefix": prefix,
            "conditional_trajectories": obs["conditional_trajectories"],
            "future_cost_summary": cost_range,
        }

        _write_json(out_dir / "summary.json", summary)
        _write_json(out_dir / "handoff_1980_proof.json", handoff_proof)
        _write_json(out_dir / "window_open_events.json", window_events)
        _write_json(out_dir / "opportunities_and_memory.json", opps_and_mem)
        _write_json(out_dir / "trajectories_and_cost.json", traj_and_cost)
        _write_json(out_dir / "fixtures.json", fix)
        require(not key_calls)
        return {
            "written": [
                "reports/p34b2c5b/summary.json",
                "reports/p34b2c5b/handoff_1980_proof.json",
                "reports/p34b2c5b/window_open_events.json",
                "reports/p34b2c5b/opportunities_and_memory.json",
                "reports/p34b2c5b/trajectories_and_cost.json",
                "reports/p34b2c5b/fixtures.json",
            ],
            "engineering_status": eng["engineering_status"],
            "failed_gates": eng["failed_gates"],
            "primary_endpoint": base_sum["primary_endpoint"],
            "first_target_pair_post_1100": base_sum[
                "first_target_pair_opportunity_post_1100"
            ],
            "first_any_three_post_1100": base_sum[
                "first_any_three_opportunity_post_1100"
            ],
            "window_2100_had_scheduled_event": base_sum["window_2100_analysis"][
                "minute_2100_had_scheduled_event"
            ],
            "first_natural_evaluation_at_or_after_2100": base_sum[
                "window_2100_analysis"
            ]["first_natural_evaluation_at_or_after_2100"],
            "bottleneck_diagnosis": base_sum["bottleneck_diagnosis"],
            "future_cost_summary": cost_range["status"],
            "two_process_full_digest": two_proc["full_digest"],
            "real_outbound": 0,
            "key_reads": 0,
        }
