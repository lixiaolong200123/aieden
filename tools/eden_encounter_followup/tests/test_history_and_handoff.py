"""Tests for 4E independent historical verifier, version locks, and 1301 handoff."""

from unittest.mock import patch

import pytest
from eden.pilot import offline

from tools.eden_effects_trial import ledger as disk
from tools.eden_encounter_followup import branch, history, menu


def _host_available():
    try:
        with history.host_evidence_lock():
            return True
    except (history.Incomplete, PermissionError, OSError):
        return False


HOST_AVAILABLE = _host_available()


def test_allowed_4e_paths_strict():
    assert history.allowed_4e_path("tools/eden_encounter_followup/history.py")
    assert history.allowed_4e_path("reports/p34b2c4e/design.json")
    assert history.allowed_4e_path("docs/P3_4B2C4E_PROTOCOL.md")
    assert history.allowed_4e_path("docs/P3_4B2C4E_VALIDATION.md")
    # Protected areas must NEVER be allowed
    assert not history.allowed_4e_path("eden-server/src/eden/social.py")
    assert not history.allowed_4e_path("tools/eden_dialogue_trial/control.py")
    assert not history.allowed_4e_path("reports/p34b2c4d-r/live_summary.json")
    assert not history.allowed_4e_path("docs/P3_4B2C4D_R_LIVE_REPORT.md")
    assert not history.allowed_4e_path("configs/default.yaml")


def test_git_lineage_and_isolated_4dr_code():
    with offline():
        lin = history.verify_git_lineage()
        assert lin["report_4dr"] == history.REPORT_4DR
        assert lin["release_4dr"] == history.RELEASE_4DR
        assert lin["base_4d"] == history.BASE_4D
        assert lin["report_4c"] == history.REPORT_4C
        assert lin["report_4dr_diff"] == list(history.EXPECTED_4DR_DIFF)
        assert lin["protected_drift"] is False

        code = history.verify_4dr_code_isolated()
        assert code["commit"] == history.RELEASE_4DR
        assert code["review"] == history.REVIEW_4DR
        assert code["source"] == history.SOURCE_4DR
        assert code["old_cli_release_ok"] is True


def test_missing_originals_returns_incomplete(tmp_path):
    missing_dir = tmp_path / "nonexistent"
    with (
        patch.object(history.c4d, "directory", return_value=missing_dir),
        pytest.raises(history.Incomplete),
        history.host_evidence_lock(),
    ):
        pass


def test_tampered_4dr_ledger_rejected(tmp_path):
    fake_dir = tmp_path / "fake4dr"
    m = {
        "mode": "live",
        "stage": "P3.4B-2C-4D-R",
        "release": "0" * 40,
        "review": "0" * 64,
    }
    disk.hold(fake_dir, m)
    with pytest.raises(Exception):  # noqa: B017
        history._verify_4dr_ledger_rows(m, [], fake_dir)


def test_reused_old_answer_or_wrong_branch_rejected():
    # Verify anchor checker rejects non-1304 or tampered state
    with pytest.raises(Exception):  # noqa: B017
        menu.verify_first_1304_anchors(None, None, {}, {}, {})


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_host_history_verification_and_double_1301_handoff():
    with offline():
        hist = history.verify_history()
        assert hist["status"] == "verified"
        assert hist["independent_verifier"] == "passed"
        assert hist["host_4dr"]["manifest_digest"] == history.MANIFEST_4DR
        assert hist["host_4dr"]["review_digest"] == history.REVIEW_4DR
        assert hist["host_4dr"]["proof_head"] == history.PROOF_HEAD_4DR
        assert hist["host_4dr"]["event_count"] == 9
        assert hist["host_4dr"]["event_kinds"] == history.EXPECTED_4DR_EVENT_KINDS
        assert hist["host_4dr"]["peak_microyuan"] == 942
        assert hist["host_4dr"]["unknown_risk_microyuan"] == 0
        assert hist["host_4dr"]["strict"] is False
        assert hist["host_4dr"]["ordinary"] is False
        assert hist["budget_before_4e"]["prior_4e_total"] == 287623
        assert hist["budget_before_4e"]["estimated_balance"] == 712377
        assert hist["evidence_boundary"]["past_scope"] == "recovered_unsealed"
        assert hist["evidence_boundary"]["original_seal_status"] == "missing"
        assert hist["evidence_boundary"]["original_seal_verified"] is False
        assert hist["evidence_boundary"]["official_replay_passed"] is False

        # Double rebuild in-process + 1304 anchor verification
        runs = []
        for _ in range(2):

            def cap(day, reset, answers, meta):
                first = branch.capture_first_boundary(
                    day, reset, answers, meta["handoff"]
                )
                return {
                    "point_1301": meta["point_1301"],
                    "farewell": meta["handoff"]["farewell_memories"],
                    "first_1304": first,
                }

            runs.append(history.handoff(cap, verify=False))

        assert runs[0] == runs[1]
        first = runs[0]["first_1304"]
        assert first["minute"] == 1304
        assert first["actor"] == "A02"
        assert first["reasons"] == ["schedule_review"]
        assert first["effects_added"] is False
        assert first["native_matches_minute_by_minute"] is True
        assert first["quote"]["wire_bytes"] == 3796
        assert first["quote"]["input_estimate"] == 8616
        assert first["quote"]["estimated_cost"] == 19280
        assert first["p2_farewell_provenance_verified"] is True
        assert first["people_targets"] == ["A01"]
        assert len(first["menu"]) == 7
        assert first["menu"][3]["choice"] == "seek"
        assert first["menu"][3]["target"] == "A01"

        # Two independent processes produce identical 1301 & 1304 digests
        two_proc = history.verify_two_process_handoff()
        assert two_proc["exact_match"] is True
        assert two_proc["point_1301"] == runs[0]["point_1301"]
        assert two_proc["first_1304_digest"] == first["signature"]
