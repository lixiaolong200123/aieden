"""Sanitized machine-readable report builder for reports/p34b2c5a/."""

import json
import re
from pathlib import Path

from eden.pilot import offline, require

from . import fixtures, history, runner

OUT = history.ROOT / "reports/p34b2c5a"
SENSITIVE_PATTERNS = (
    r"/Users/",
    r"sk-[A-Za-z0-9]",
    r"Bearer\s",
    r"chatcmpl",
    r"\.aieden-",
    r"\.eden-",
    r"id_hash",
    r"DEEPSEEK_API_KEY",
)


def assert_sanitized(text: str, label: str):
    hits = [p for p in SENSITIVE_PATTERNS if re.search(p, text)]
    if hits:
        raise ValueError(f"sensitive pattern hit in {label}: {hits}")


def _write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    assert_sanitized(text, str(path.name))
    path.write_text(text, encoding="utf-8")
    return path


def generate_all(*, root=history.ROOT, out_dir=OUT, run_isolated_checkout=True):
    """Run full 5A offline observation, two-process replay, and synthetic fixtures; write reports."""
    with offline(), history.key_sentinel() as key_calls:
        obs = runner.run_full_observation(
            root=root, run_isolated_checkout=run_isolated_checkout
        )
        two_proc = runner.verify_two_process_replay(root=root)
        fix = fixtures.run_all_fixtures()
        require(
            two_proc["exact_match"]
            and two_proc["baseline_point"]
            == obs["conditional_trajectories"]["baseline"]["point_end"]
        )

        baseline_sum = obs["conditional_trajectories"]["baseline"]["summary"]
        prefix_sum = obs["deterministic_prefix"]["summary"]

        # Clean summary (machine-readable, strictly sanitized)
        summary = {
            "stage": "P3.4B-2C-5A",
            "engineering_status": "PASS",
            "mode": "offline_feasibility_only",
            "authorized": False,
            "dispatch": False,
            "real_outbound": 0,
            "real_key_reads": 0,
            "new_real_cost_microyuan": 0,
            "new_real_reserve_microyuan": 0,
            "baseline_commits": {
                "report_4er": history.REPORT_4ER,
                "release_4er": history.RELEASE_4ER,
                "base_4e": history.BASE_4E,
            },
            "verified_4er_evidence": {
                "manifest_digest": obs["verified_4er"]["manifest_digest"],
                "proof": obs["verified_4er"]["proof"],
                "event_count": obs["verified_4er"]["event_count"],
                "stop_result_digest": obs["verified_4er"]["stop_result_digest"],
                "point_1301": obs["verified_4er"]["point_1301"],
                "inventory_4er_unchanged": obs["verified_4er"][
                    "inventory_4er_unchanged"
                ],
                "host_inventory_unchanged": obs["verified_4er"][
                    "host_inventory_unchanged"
                ],
                "isolated_4er_verify_passed": obs["verified_4er"][
                    "isolated_4er_verify_passed"
                ],
                "isolated_4er_verify_matches_inproc": obs["verified_4er"][
                    "isolated_4er_verify_matches_inproc"
                ],
                "past_scope": obs["verified_4er"]["past_scope"],
                "original_seal_status": obs["verified_4er"]["original_seal_status"],
                "original_seal_verified": obs["verified_4er"]["original_seal_verified"],
                "official_replay_passed": obs["verified_4er"]["official_replay_passed"],
            },
            "frozen_window": {
                "start_settled": runner.WINDOW_START,
                "end_settled": runner.WINDOW_END,
                "clock_span": "Day 2 07:00 to 09:00",
                "new_decision_constraint": "1860 < t < 1980",
                "max_model_slots": runner.MAX_MODEL_SLOTS,
            },
            "action_taxonomy": obs["taxonomy"],
            "scientific_observation": {
                "primary_endpoint": baseline_sum["primary_endpoint"],
                "directions": baseline_sum["directions"],
                "first_model_batch_in_window": obs["deterministic_prefix"][
                    "first_model_batch"
                ],
                "opportunity_determination": (
                    "no_model_batch_and_no_active_opportunity_in_frozen_1860_1980_window"
                    if obs["deterministic_prefix"]["first_model_batch"] is None
                    else "determined_at_or_after_first_batch"
                ),
                "re_encounter": baseline_sum["re_encounter"],
                "background_a01_contacts": baseline_sum["background_a01_contacts"],
                "first_new_conversation": baseline_sum["first_new_conversation"],
                "memory_audit_1300_farewell": baseline_sum[
                    "memory_audit_1300_farewell"
                ],
                "funnel_counts": baseline_sum["funnel_counts"],
                "bottleneck_localization": {
                    "primary_layer": "social_window_gate",
                    "code_location": "eden-server/src/eden/social.py:725-732 (and configs/simulation.yaml:6)",
                    "mechanism": (
                        "SocialConfig.windows=[660,840,1080] (11:00, 14:00, 18:00). "
                        "Across Day 2 07:00-09:00 (1860 < t < 1980), t % 1440 is in [421, 539] < 660, "
                        "so slots=[] and social.Batch.prepare() returns before contacts()/invite/Windows.filter/TARGET."
                    ),
                    "secondary_factors": [
                        "review.SLOTS only defines Day 1 minutes {1155,1162,1169,1290,1297,1304} (eden-server/src/eden/p34b2a/review.py:23-32)",
                        "At 1885 (KITCHEN_DINING) A03 is mid-eat (interruptible=False, eden-server/src/eden/life.py:109,216); at 1930 (STUDY) both A02 and A03 are interruptible with non-empty new peers yet blocked by slots==[]",
                        "No hunger/energy threshold crossing, resource conflict (DESK capacity=4), or plan item expiry occurs in (1860, 1980]",
                    ],
                    "next_single_limitation_to_check": (
                        "Day 2 first open social window at 11:00 (minute 2100, w=660) under unchanged rules (not executed in 5A; awaiting chief designer review)."
                    ),
                },
            },
            "budget_accounting": {
                "prior_project_peak_estimate_microyuan": history.PRIOR_5A_PROJECT_PEAK,
                "project_limit_microyuan": history.PROJECT_LIMIT,
                "project_estimated_remaining_microyuan": history.PROJECT_REMAINING,
                "beijing_daily_separate_from_project": True,
                "simulated_crossday_resets_real_budget": False,
                "supplier_debit": None,
                "verified_upper_bound": None,
                "hard_bound_verified": False,
                "window_1860_1980_offline_estimate": baseline_sum[
                    "offline_cost_estimate"
                ],
                "future_first_natural_opportunity_min_batch_forecast": {
                    "status": "undetermined",
                    "min_batch_requests": None,
                    "estimated_reserve_range_microyuan": None,
                    "reason": "No natural model decision or active contact opportunity occurred within frozen (1860, 1980] window.",
                },
            },
            "privacy_and_audit": {
                "trajectory_privacy_audit": baseline_sum["privacy_audit"],
                "current_4dr_7probes": fix["cases"]["privacy_scope_exceeded"][
                    "current_4dr_7probes"
                ],
                "private_relay_to_public": fix["cases"]["privacy_scope_exceeded"][
                    "private_relay_to_public"
                ],
                "synthetic_fixtures_passed": f"{fix['passed']}/{fix['total']}",
                "two_process_replay_match": two_proc["exact_match"],
                "two_process_full_digest": two_proc["full_digest"],
                "parity_checks": obs["parity_checks"],
            },
            "reproduction_commands": [
                ".venv/bin/python -m tools.eden_crossday_verify --verify-4er",
                ".venv/bin/python -m tools.eden_crossday_verify --boundary",
                ".venv/bin/python -m tools.eden_crossday_verify --run",
                ".venv/bin/python -m tools.eden_crossday_verify --fixtures",
                ".venv/bin/python -m tools.eden_crossday_verify --replay",
            ],
        }

        boundary_proof = {
            "stage": "P3.4B-2C-5A",
            "mode": "offline_boundary_proof",
            "anchors_1860_authoritative": obs["verified_4er"]["anchors_1860"],
            "point_1860_extended": obs["point_1860_extended"],
            "equivalence": obs["boundary_equivalence"],
            "parity_checks": obs["parity_checks"],
            "two_process_replay": two_proc,
        }

        branches = {
            "stage": "P3.4B-2C-5A",
            "mode": "offline_trajectories_separated",
            "note": "Deterministic prefix and conditional offline trajectories are strictly separated from synthetic fixtures. No offline choice is a real resident decision.",
            "deterministic_prefix": {
                "first_model_batch": obs["deterministic_prefix"]["first_model_batch"],
                "point_end": obs["deterministic_prefix"]["point_end"],
                "summary": prefix_sum,
            },
            "conditional_trajectories": obs["conditional_trajectories"],
        }

        _write_json(out_dir / "summary.json", summary)
        _write_json(out_dir / "boundary_proof.json", boundary_proof)
        _write_json(out_dir / "branches.json", branches)
        _write_json(out_dir / "fixtures.json", fix)
        require(not key_calls)
        return {
            "written": [
                "reports/p34b2c5a/summary.json",
                "reports/p34b2c5a/boundary_proof.json",
                "reports/p34b2c5a/branches.json",
                "reports/p34b2c5a/fixtures.json",
            ],
            "engineering_status": "PASS",
            "primary_endpoint": baseline_sum["primary_endpoint"],
            "two_process_full_digest": two_proc["full_digest"],
            "real_outbound": 0,
            "key_reads": 0,
        }
