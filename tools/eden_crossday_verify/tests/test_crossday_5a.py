"""Offline unit, synthetic fixture, boundary equivalence, and end-to-end replay tests for 5A."""

import socket

import httpx
import pytest
from eden.core import Conflict
from eden.pilot import offline

from tools.eden_crossday_verify import __main__ as cli5a
from tools.eden_crossday_verify import (
    actions,
    boundary,
    fixtures,
    history,
    report,
    runner,
)
from tools.eden_effects_trial import control as c4c
from tools.eden_encounter_audit.history import guarded
from tools.eden_encounter_followup import control as c4e


def test_offline_cli_status_and_no_live_entry():
    st = cli5a.main([])
    assert st["stage"] == "P3.4B-2C-5A"
    assert st["mode"] == "offline_only"
    assert st["live_entry"] is None
    assert st["authorized"] is False
    assert st["dispatch"] is False
    assert st["outbound"] == 0
    assert st["key_reads"] == 0
    with pytest.raises(ValueError):
        cli5a.main(["--live"])


def test_action_taxonomy_matches_engine_symbols():
    tax = actions.verify_taxonomy()
    assert set(tax["primary_endpoint_active_contact"]["direct_invitation"]) == {
        "invite",
        "talk",
    }
    assert set(tax["primary_endpoint_active_contact"]["remote_seek"]) == {
        "knock",
        "seek",
    }
    assert tax["tracked_separately_not_active_initiation"][
        "private_out_of_scope_blocked"
    ] == ["whisper"]


def test_network_and_key_sentinels_fail_closed(monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:1080")
    with (
        pytest.raises(Conflict),
        offline(),
        guarded(),
        history.key_sentinel() as calls,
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


def test_all_14_synthetic_fixtures_pass():
    res = fixtures.run_all_fixtures()
    assert res["total"] == 14
    assert res["passed"] == 14
    assert res["outbound"] == 0
    assert res["key_reads"] == 0
    expected = {
        "no_opportunity",
        "only_seek_a01",
        "co_present_no_menu",
        "different_rooms_seekable",
        "active_talk_invitation",
        "passive_response_excluded",
        "local_decision_only",
        "memory_in_store_not_in_request",
        "memory_in_request_no_target",
        "truncation_before_and_after_opportunity",
        "multi_actor_batch_slot_shortfall",
        "privacy_scope_exceeded",
        "corrupted_history_evidence",
        "unresumable_terminal_state",
    }
    assert set(res["cases"]) == expected
    assert all(res["cases"][k]["passed"] for k in expected)


def test_report_redaction_guard():
    report.assert_sanitized('{"ok": true, "stage": "P3.4B-2C-5A"}', "clean")
    for bad in (
        "/Users/mac/secret",
        "sk-1234567890abcdef",
        "Bearer abc",
        ".aieden-encounter-followup-4e-v1",
        "DEEPSEEK_API_KEY=x",
    ):
        with pytest.raises(ValueError):
            report.assert_sanitized(bad, "bad")


def test_corrupted_temp_ledger_returns_blocked(tmp_path):
    empty_dir = tmp_path / "missing_4er"
    with pytest.raises(history.Blocked) as exc:
        history.verify_and_extract_1860(
            folder_4er=empty_dir, run_isolated_checkout=False
        )
    assert "4er_private_dir" in exc.value.missing


def test_verified_4er_handoff_and_1860_boundary_equivalence():
    if not c4e.directory().is_dir():
        pytest.skip("host 4E-R sealed ledger not accessible in this environment")
    with boundary.verified_extended_1860(run_isolated_checkout=True) as (
        ext_day,
        _reset,
        _ans,
        meta,
    ):
        v4 = meta["verified_4er"]
        eq = meta["boundary_equivalence"]
        assert v4["manifest_digest"] == history.MANIFEST_4ER
        assert v4["event_count"] == 23
        assert v4["inventory_4er_unchanged"] is True
        assert v4["host_inventory_unchanged"] is True
        assert v4["isolated_4er_verify_passed"] is True
        assert v4["isolated_4er_verify_matches_inproc"] is True
        assert eq["equivalent_through_1860"] is True
        assert eq["unexpected_diff_keys"] == []
        assert eq["world_version_delta"] == 1
        assert eq["event_sequence_delta"] == 1
        assert eq["events_equal_to_1860"] is True
        assert eq["private_history_equal_to_1860"] is True
        assert eq["decisions_semantic_equal_to_1860"] is True
        assert eq["due_events_at_1860"] == []
        assert eq["earliest_post_1860_event_minute"] == 1883
        assert eq["unresumable_finished_check"]["advance_past_1860_rejected"] is True
        assert ext_day.e._state.current_time == 1860
        assert ext_day.e._state.simulation_status == "running"


def test_frozen_1860_1980_observation_parity_and_bottleneck():
    if not c4e.directory().is_dir():
        pytest.skip("host 4E-R sealed ledger not accessible in this environment")
    res = runner.run_full_observation(run_isolated_checkout=False)
    base = res["conditional_trajectories"]["baseline"]["summary"]
    assert base["status"] == "complete"
    assert base["last_committed_minute"] == 1980
    assert base["complete_window"] is True
    assert base["observation_incomplete"] is False
    # Re-encounter DOES happen in morning (1885 KITCHEN_DINING, 1930-1980 STUDY)
    assert base["re_encounter"]["achieved"] is True
    assert base["re_encounter"]["first_minute"] == 1885
    assert base["re_encounter"]["room"] == "KITCHEN_DINING"
    assert base["re_encounter"]["instant_count"] == 0
    assert base["re_encounter"]["sustained_count"] == 2
    assert base["re_encounter"]["settled_minutes"] == 51
    # Yet 0 active contact opportunities & 0 model batches due to social window gate (< 11:00)
    assert base["primary_endpoint"]["any_direction"] is False
    assert base["primary_endpoint"]["A02->A03"] is False
    assert base["primary_endpoint"]["A03->A02"] is False
    assert res["deterministic_prefix"]["first_model_batch"] is None
    assert base["funnel_counts"]["model_decisions_count"] == 0
    assert base["funnel_counts"]["local_decisions_count"] == 0
    assert res["conditional_trajectories"]["sensitivity"]["theoretical_count"] == 1
    assert res["conditional_trajectories"]["sensitivity"]["covered_count"] == 1
    assert res["conditional_trajectories"]["sensitivity"]["omitted_count"] == 0
    # 1300 farewell memories persist intact in storage at both 1860 and 1980
    for actor in ("A02", "A03"):
        ma = base["memory_audit_1300_farewell"][actor]
        assert ma["storage_at_1860"]["raw_episode_present"] is True
        assert ma["storage_at_1860"]["provenance_verified"] is True
        assert ma["storage_at_1860"]["in_recent_8"] is True
        assert ma["storage_at_end"]["raw_episode_present"] is True
        assert ma["storage_at_end"]["in_recent_8"] is True
        assert ma["first_model_decision"]["status"] == "N/A"
        assert ma["first_active_opportunity"]["status"] == "N/A"
    # Parity and privacy invariants
    p = res["parity_checks"]
    assert p["minute_by_minute_business_equal"] is True
    assert p["minute_by_minute_events_equal"] is True
    assert p["hooks_on_vs_off_point_identical"] is True
    assert base["privacy_audit"] == {
        "a01_p2_private_leak": False,
        "invisible_location_leaked": False,
        "unauthorized_relay": False,
    }


def test_two_process_5a_replay_identical():
    if not c4e.directory().is_dir():
        pytest.skip("host 4E-R sealed ledger not accessible in this environment")
    rep = runner.verify_two_process_replay()
    assert rep["processes"] == 2
    assert rep["exact_match"] is True
    assert rep["primary_endpoint"]["any_direction"] is False
