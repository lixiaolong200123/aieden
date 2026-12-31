"""Tests for 4E-R independent historical verifier, version locks, lease, and 1301 handoff."""

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from eden.p33br_budget import exclusive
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


def test_allowed_4er_paths_strict():
    assert history.allowed_4er_path("tools/eden_encounter_followup/history.py")
    assert history.allowed_4er_path("reports/p34b2c4e-r/design.json")
    assert history.allowed_4er_path("docs/P3_4B2C4E_R_PROTOCOL.md")
    assert history.allowed_4er_path("docs/P3_4B2C4E_R_VALIDATION.md")
    # Original 4E docs/reports and protected areas must NEVER be allowed in 4E-R
    assert not history.allowed_4er_path("docs/P3_4B2C4E_PROTOCOL.md")
    assert not history.allowed_4er_path("docs/P3_4B2C4E_VALIDATION.md")
    assert not history.allowed_4er_path("reports/p34b2c4e/design.json")
    assert not history.allowed_4er_path("eden-server/src/eden/social.py")
    assert not history.allowed_4er_path("tools/eden_dialogue_trial/control.py")
    assert not history.allowed_4er_path("reports/p34b2c4d-r/live_summary.json")
    assert not history.allowed_4er_path("docs/P3_4B2C4D_R_LIVE_REPORT.md")
    assert not history.allowed_4er_path("configs/default.yaml")


def test_temp_lock_reproduction_and_lease_rejection(tmp_path):
    """Prove real OS flock fails on nested open, succeeds after release, and lease fails closed."""
    first = tmp_path / "stage"
    init_file = first.with_suffix(".initialized")
    init_file.write_text("temp-lock-fixture\n")
    os.chmod(init_file, 0o600)
    fake_prefix = SimpleNamespace(first=first, unchanged=lambda: True)

    with exclusive(fake_prefix) as handle:
        assert not handle.closed
        with pytest.raises(BlockingIOError), exclusive(fake_prefix):
            pass

    # After release, re-acquire succeeds
    with exclusive(fake_prefix) as handle2:
        assert not handle2.closed

    # Forged token or non-lease object rejected
    with pytest.raises(Exception):  # noqa: B017
        history.ProjectLockLease(object(), fake_prefix, None, init_file, (0, 0))
    with pytest.raises(Exception), history.read_host_evidence(True):  # noqa: B017
        pass
    with pytest.raises(Exception), history.read_host_evidence(None):  # noqa: B017
        pass

    # Scope exit invalidates lease; replaced lock file inode invalidates lease
    with patch.object(history.pilot_local, "directory", return_value=first):
        with history.project_lock(fake_prefix) as lease:
            assert lease.verify() is True
            # Wrong PID fails
            saved_pid = lease.owner_pid
            lease.owner_pid = saved_pid + 999999
            with pytest.raises(Exception):  # noqa: B017
                lease.verify()
            lease.owner_pid = saved_pid

            # Drifted prefix fails
            fake_prefix.unchanged = lambda: False
            with pytest.raises(Exception):  # noqa: B017
                lease.verify()
            fake_prefix.unchanged = lambda: True

            # Replaced lock file (new inode) fails
            replacement = tmp_path / "replacement"
            replacement.write_text("new-inode\n")
            os.chmod(replacement, 0o600)
            os.replace(replacement, init_file)
            with pytest.raises(Exception):  # noqa: B017
                lease.verify()

        # Exited scope always fails
        assert lease.active is False
        with pytest.raises(Exception):  # noqa: B017
            lease.verify()


def test_git_lineage_and_isolated_4dr_code():
    with offline():
        lin = history.verify_git_lineage()
        assert lin["base_4e"] == history.BASE_4E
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
    fake_first = tmp_path / "stage"
    init_file = fake_first.with_suffix(".initialized")
    init_file.write_text("lock\n")
    os.chmod(init_file, 0o600)
    fake_prefix = SimpleNamespace(first=fake_first, unchanged=lambda: True)
    with (
        patch.object(history.pilot_local, "directory", return_value=fake_first),
        patch.object(history, "Prefix", return_value=fake_prefix),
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

        two_proc = history.verify_two_process_handoff()
        assert two_proc["exact_match"] is True
        assert two_proc["point_1301"] == runs[0]["point_1301"]
        assert two_proc["first_1304_digest"] == first["signature"]
