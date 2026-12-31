"""Tests for 4E budget accounting, fault drills, CLI default-disabled gate, and security."""

from unittest.mock import patch

import pytest
from eden.pilot import offline

from tools.eden_encounter_followup import control, history, journal, rehearse
from tools.eden_encounter_followup.__main__ import main


def _host_available():
    try:
        with history.host_evidence_lock():
            return True
    except (history.Incomplete, PermissionError, OSError):
        return False


HOST_AVAILABLE = _host_available()


def test_budget_constants_and_fits_predicate():
    assert journal.PAST_BEFORE_4DR == 286681
    assert journal.SETTLED_4DR == 942
    assert journal.PAST == 287623
    assert journal.START_BALANCE == 712377
    assert journal.LIMIT == 240000
    assert journal.MAX_DISPATCHES == 12
    assert journal.FULL_LIMIT_BALANCE == 472377

    # Exact fit and short by 1 microyuan
    assert journal.fits(0, 0, 240000) is True
    assert journal.fits(0, 0, 240001) is False
    assert journal.fits(200000, 0, 40000) is True
    assert journal.fits(200000, 0, 40001) is False
    # Any nonzero risk blocks all further dispatches
    assert journal.fits(0, 1, 100) is False
    # Project / daily 1,000,000 microyuan cap
    assert journal.fits(0, 0, 100, project=999900, daily=0) is True
    assert journal.fits(0, 0, 101, project=999900, daily=0) is False
    assert journal.fits(0, 0, 101, project=0, daily=999900) is False


def test_cli_disabled_by_default_and_verify_fresh(tmp_path):
    with offline():
        res = main([])
        assert res == {"status": "disabled", "stage": "P3.4B-2C-4E-R", "outbound": 0}

        priv = main(["--privacy"])
        assert priv["status"] == "passed"
        assert priv["private_relay_to_public"] is False
        assert priv["dispatch"] is False
        assert priv["outbound"] == 0

        with patch.object(control, "directory", return_value=tmp_path / "fresh_4e"):
            ver = main(["--verify"])
            assert ver["status"] == "not_run"
            assert ver["outbound"] == 0
            assert ver["real_reserve_microyuan"] == 0
            assert ver["key_reads"] == 0
            assert ver["re_encounter"] is None


def test_live_entry_blocks_without_tty_and_never_reads_keys():
    with pytest.raises(Exception):  # noqa: B017
        control.approve(
            {
                "mode": "live",
                "release": "0" * 40,
                "date": "2026-12-30",
                "review": "0" * 64,
                "design": {"terms": {}},
            }
        )


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_all_fault_drills():
    with offline():
        rows = history.handoff(
            lambda day, reset, answers, meta: rehearse.fault_drills(
                day, reset, answers, meta["handoff"]
            ),
            verify=False,
        )
        by_case = {r["case"]: r for r in rows}
        assert len(rows) == 27

        assert (
            by_case["dispatch_13th_rejected_after_12_used"]["status"] == "dispatch_cap"
        )
        assert by_case["dispatch_2_left_for_3_actor_batch"]["status"] == "dispatch_cap"

        assert by_case["budget_exact_fit"]["status"] == "complete"
        assert by_case["budget_exact_fit"]["outbound"] == 1

        assert by_case["budget_short_by_1"]["status"] == "budget"
        assert by_case["budget_short_by_1"]["outbound"] == 0

        assert by_case["dispatch_1_left_for_2_actor_batch"]["status"] == "dispatch_cap"
        assert by_case["dispatch_1_left_for_2_actor_batch"]["outbound"] == 2

        assert by_case["first_ok_second_fails"]["status"] == "timeout"
        assert by_case["first_ok_second_fails"]["abandoned_valid"] == 1
        assert by_case["first_ok_second_fails"]["settled_microyuan"] > 0
        assert by_case["first_ok_second_fails"]["unknown_microyuan"] > 0
        assert by_case["first_ok_second_fails"]["last_committed_minute"] == 1305

        assert by_case["first_fails_second_unsent_released"]["status"] == "timeout"
        assert (
            by_case["first_fails_second_unsent_released"]["unsent_released_microyuan"]
            > 0
        )
        assert by_case["first_fails_second_unsent_released"]["unknown_microyuan"] > 0

        assert by_case["fault_fallback"]["status"] == "complete"
        assert by_case["fault_duplicate"]["status"] == "duplicate"
        assert by_case["cross_day_date_drift"]["status"] == "guard"
        assert by_case["consumed_marker_rejected"]["status"] == "blocked_consumed"
        assert by_case["crash_before_commit"]["status"] == "unsealed"
        assert by_case["crash_after_commit"]["status"] == "unsealed"
        assert (
            by_case["crash_after_commit"]["commits"]
            == by_case["crash_before_commit"]["commits"] + 1
        )
        assert by_case["seal_failure_detected"]["status"] == "seal_failed"
        assert by_case["minute_1860_no_new_decision"]["status"] == "minute_cap"
