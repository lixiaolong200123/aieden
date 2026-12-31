"""Offline tests for P3.4B-2C-5B: 16 synthetic fixtures, 4 counterexamples, SOCKS proxy, 1980 handoff, (1980,2220]."""

import socket

import httpx
import pytest
from eden.core import Conflict
from eden.pilot import offline

from tools.eden_crossday_verify import history as history5a
from tools.eden_crossday_verify import report as report5a
from tools.eden_crossday_window import __main__ as cli5b
from tools.eden_crossday_window import fixtures, handoff, runner
from tools.eden_effects_trial import control as c4c
from tools.eden_encounter_audit.history import guarded
from tools.eden_encounter_followup import control as c4e


def test_5b_cli_offline_only_no_live_entry():
    st = cli5b.main([])
    assert st["stage"] == "P3.4B-2C-5B"
    assert st["mode"] == "offline_only"
    assert st["live_entry"] is None
    assert st["authorized"] is False
    assert st["dispatch"] is False
    assert st["outbound"] == 0
    assert st["key_reads"] == 0
    with pytest.raises(ValueError):
        cli5b.main(["--live"])


def test_5b_network_and_key_sentinels_under_dummy_socks_proxy(monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.setenv("HTTP_PROXY", "socks5://127.0.0.1:1080")
    with (
        pytest.raises(Conflict),
        offline(),
        guarded(),
        history5a.key_sentinel() as calls,
    ):
        with pytest.raises(Conflict):
            socket.create_connection(("api.deepseek.com", 443), timeout=1)
        with (
            httpx.Client(trust_env=False) as client,
            pytest.raises(RuntimeError, match="offline"),
        ):
            client.get("https://api.deepseek.com/chat/completions")
        with pytest.raises(PermissionError):
            c4c.key()
    assert calls == ["c4c.key"]


def test_5b_all_16_synthetic_fixtures_and_4_counterexamples():
    res = fixtures.run_all_fixtures()
    assert res["total"] == 16
    assert res["passed"] == 16
    assert res["outbound"] == 0
    assert res["key_reads"] == 0
    assert res["counterexamples"]["all_passed"] is True
    assert res["httpx_socks_proxy_isolation"]["passed"] is True
    expected = {
        "carry_in_continuous_co_presence",
        "minute_2100_no_scheduled_event",
        "window_just_opened_can_initiate",
        "already_co_present_no_new_trigger",
        "window_already_spent",
        "a01_gets_opportunity_first",
        "bilateral_simultaneous_opportunity",
        "local_options_only",
        "target_lost_after_serialization",
        "memory_in_store_not_in_request",
        "first_batch_already_has_opportunity",
        "opportunity_depends_on_prior_choice",
        "whole_batch_slot_shortfall",
        "truncation_before_and_after_opportunity",
        "privacy_scope_exceeded",
        "corrupted_history_evidence",
    }
    assert set(res["cases"]) == expected
    assert all(res["cases"][k]["passed"] for k in expected)


def test_5b_corrupted_temp_ledger_returns_blocked(tmp_path):
    empty_dir = tmp_path / "missing_4er"
    with pytest.raises(handoff.Blocked) as exc:
        handoff.verify_4er_sealed_evidence_for_5b(
            folder_4er=empty_dir, run_isolated_checkout=False
        )
    assert "4er_private_dir" in exc.value.missing


def test_5b_redaction_guard():
    report5a.assert_sanitized('{"stage": "P3.4B-2C-5B"}', "ok")
    for bad in ("/Users/mac/x", "sk-abcdef1234", ".aieden-x", "DEEPSEEK_API_KEY"):
        with pytest.raises(ValueError):
            report5a.assert_sanitized(bad, "bad")


def test_5b_verified_1980_handoff_and_continuity():
    if not c4e.directory().is_dir():
        pytest.skip("host 4E-R sealed ledger not accessible in this environment")
    with handoff.verified_1980_handoff(run_isolated_checkout=True) as (
        day,
        _reset,
        _ans,
        meta,
    ):
        assert meta["verified_4er"]["isolated_4er_verify_passed"] is True
        assert meta["verified_4er"]["inventory_4er_unchanged"] is True
        assert meta["verified_4er"]["host_inventory_unchanged"] is True
        assert meta["equivalence_1860"]["equivalent_through_1860"] is True
        assert meta["cross_check_5a"]["matched_committed_5a"] is True
        assert meta["point_1980"] == handoff.EXPECTED_POINT_1980
        assert meta["continuity_check"]["segmented_1980_equals_continuous"] is True
        assert meta["continuity_check"]["due_events_at_1980"] == []
        assert day.e._state.current_time == 1980


def test_5b_full_observation_parity_and_hook_off():
    if not c4e.directory().is_dir():
        pytest.skip("host 4E-R sealed ledger not accessible in this environment")
    res = runner.run_full_5b_observation(run_isolated_checkout=False)
    base = res["conditional_trajectories"]["baseline"]["summary"]
    parity = res["parity_checks"]
    assert parity["minute_by_minute_equals_event_jump"] is True
    assert parity["hook_off_batches_match"] is True
    assert parity["hook_off_point_match"] is True
    assert base["privacy_audit"] == {
        "a01_p2_private_leak": False,
        "invisible_location_leaked": False,
        "unauthorized_relay": False,
    }
    # Carry-in at 1980 in STUDY must not be counted as a new encounter
    a23_ivs = base["co_presence"]["A02/A03"]["sustained_intervals"]
    if a23_ivs and a23_ivs[0]["start"] == 1980:
        assert a23_ivs[0]["carry_in"] is True
        assert a23_ivs[0]["counts_as_new_encounter"] is False


def test_5b_two_process_replay_identical():
    if not c4e.directory().is_dir():
        pytest.skip("host 4E-R sealed ledger not accessible in this environment")
    rep = runner.verify_two_process_5b_replay()
    assert rep["processes"] == 2
    assert rep["exact_match"] is True
