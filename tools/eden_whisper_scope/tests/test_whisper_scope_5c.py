"""Dedicated offline test suite for P3.4B-2C-5C."""

import httpx
import pytest
from eden.core import Conflict
from eden.pilot import offline

from tools.eden_crossday_verify import history as history5a
from tools.eden_crossday_window import audit as audit5b
from tools.eden_encounter_followup import menu as menu4e
from tools.eden_whisper_scope import (
    __main__ as cli5c,
)
from tools.eden_whisper_scope import (
    fixtures,
    handoff,
    report,
)


def test_01_cli_offline_only_and_refuses_live_flags():
    res = cli5c.main(["--status"])
    assert res["stage"] == "P3.4B-2C-5C"
    assert res["live_entry"] is None
    assert res["authorized"] is False
    assert res["dispatch"] is False
    assert res["outbound"] == 0
    assert res["key_reads"] == 0
    with pytest.raises(ValueError):
        cli5c.main(["--live"])


def test_02_global_4e_5b_constants_untouched():
    assert menu4e.PRIVATE_BLOCKED_CHOICES == {"whisper"}
    assert "whisper" not in menu4e.SUPPORTED_NON_CHAT


def test_03_all_synthetic_counterexamples_privacy_and_socks_isolation():
    fix = fixtures.run_all_synthetic_fixtures()
    assert fix["all_passed"] is True
    assert fix["passed"] == fix["total"]
    assert fix["key_reads"] == 0
    assert fix["cases"]["privacy_4dr_7probes"]["passed"] is True
    assert fix["cases"]["privacy_4dr_7probes"]["private_relay_to_public"] is False
    assert fix["cases"]["httpx_socks_proxy_isolation"]["passed"] is True


def test_04_dynamic_engineering_status_never_hardcodes_pass():
    ok = audit5b.derive_engineering_status({"a": True, "b": True})
    assert ok["engineering_status"] == "PASS"
    bad = audit5b.derive_engineering_status({"a": True, "b": False})
    assert bad["engineering_status"] == "BLOCKED"
    assert bad["failed_gates"] == ["b"]
    missing = audit5b.derive_engineering_status({"a": True, "b": None})
    assert missing["engineering_status"] == "BLOCKED"


def test_05_network_and_key_sentinels_fail_closed_with_socks_proxy(monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:1080")
    with (
        pytest.raises(Conflict),
        offline(),
        history5a.key_sentinel() as calls,
    ):
        with (
            httpx.Client(trust_env=False) as client,
            pytest.raises(RuntimeError, match="offline"),
        ):
            client.get("https://api.deepseek.com/models")
        assert not calls


def test_06_historical_2105_old_vs_new_gate_and_full_380_matrix():
    obs = report.run_historical_2105_verification(run_isolated_checkout=False)

    # Old 5B reproduction & minute-by-minute parity
    old_repro = obs["handoff"]["old_5b_reproduction"]
    assert old_repro["status"] == "scope_truncated"
    assert old_repro["last_committed_minute"] == 2104
    assert old_repro["trigger"]["minute"] == 2105
    assert old_repro["trigger"]["detail"] == "whisper_option_out_of_scope"
    assert old_repro["point_after_rollback"] == handoff.EXPECTED_POINT_2104
    assert old_repro["window_2100_had_scheduled_event"] is False
    assert old_repro["first_natural_evaluation_at_or_after_2100"] == 2104
    mbm = obs["handoff"]["minute_vs_jump_parity"]
    assert mbm["business_state_2104_equal"] is True
    assert mbm["raw_wire_sha256_equal"] is True
    assert mbm["logical_equal"] is True
    assert mbm["context_equal"] is True
    assert mbm["old_gate_results_equal"] is True

    # 5C validation, zero-byte diff, independent anchors, and farewell memory
    val = obs["validation"]
    assert val["scope_allowed"] is True
    assert val["per_actor"]["A01"]["zero_byte_diff_vs_old_raw"] is True
    assert val["per_actor"]["A02"]["zero_byte_diff_vs_old_raw"] is True
    assert val["batch_estimated_cost_microyuan"] == 49064
    assert obs["prechoice"]["prepare_actors_once"] is True
    assert obs["prechoice"]["independent_anchor_checks"]["all_anchors_matched"] is True
    fw = obs["prechoice"]["a02_farewell_audit"]
    assert fw["in_final_episodes"] is True
    assert fw["request_age_min_at_t"] == 805
    assert fw["people_field_present"] is False
    assert obs["prechoice"]["a03_storage_only_audit"]["model_request"] == "N/A"
    assert (
        obs["prechoice"]["a03_storage_only_audit"]["storage_memory"][
            "raw_episode_present"
        ]
        is True
    )

    # Exhaustive 380-combination matrix
    mat = obs["matrix"]
    assert mat["counts_match_expected"] is True
    assert mat["counts"]["total_evaluated"] == 380
    assert mat["counts"]["only_a01_whisper"] == 19
    assert mat["counts"]["only_a02_whisper"] == 18
    assert mat["counts"]["both_whisper"] == 1
    assert mat["counts"]["total_whisper_stops"] == 38
    assert mat["counts"]["whisper_all_zero_propose_and_resolve"] is True
    assert mat["counts"]["whisper_all_rollback_verified"] is True
    assert mat["counts"]["non_whisper_total"] == 342
    assert mat["counts"]["non_whisper_anomaly"] == 0
    assert mat["counts"]["extra_batch_at_2105_count"] == 0
    assert len(mat["a02_seek_a03_cross_19"]) == 19
    assert len(mat["a02_knock_a03_cross_19"]) == 19

    # Hook-off, order/repeat invariance, and real-snapshot fault/rollback checks
    assert obs["hook_off_parity"]["all_matched"] is True
    assert obs["order_repeat_parity"]["all_equal"] is True
    assert obs["fault_and_rollback_checks"]["all_passed"] is True


def test_07_two_process_5c_replay_exact_match():
    res = report.verify_two_process_5c_replay()
    assert res["exact_match"] is True
    assert res["point_2104"] == handoff.EXPECTED_POINT_2104
    assert res["process_1"]["counts"]["total_evaluated"] == 380
    assert res["process_1"]["counts"]["total_whisper_stops"] == 38
    assert res["process_1"]["counts"]["non_whisper_total"] == 342


def test_08_missing_host_ledger_blocks_history_but_allows_synthetic_tests(tmp_path):
    missing_dir = tmp_path / "nonexistent_4er"
    with pytest.raises(handoff.Blocked):
        handoff.verify_4er_sealed_evidence_for_5c(
            folder_4er=missing_dir, run_isolated_checkout=False
        )
    # Synthetic fixtures still pass independently
    fix = fixtures.run_all_synthetic_fixtures()
    assert fix["all_passed"] is True
