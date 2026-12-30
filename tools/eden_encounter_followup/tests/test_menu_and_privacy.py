"""Tests for dynamic menu binding, V1 chat projection, and privacy/scope guards."""

import pytest
from eden.pilot import offline

from tools.eden_dialogue_trial import privacy as privacy4d
from tools.eden_encounter_followup import menu, rehearse


def test_private_payload_and_whisper_option_blocked_before_dispatch():
    with pytest.raises(menu.ScopeTruncated, match="private_episode_in_payload"):
        menu._check_no_private_payload(
            {
                "episodes": [{"minute": 1300, "kind": "heard", "channel": "whisper"}],
                "options": {"continue": [[1, {}]]},
            }
        )
    with pytest.raises(menu.ScopeTruncated, match="whisper_option_out_of_scope"):
        menu._check_no_private_payload(
            {
                "episodes": [],
                "options": {"whisper": [[1, {"peer": "abc"}]]},
            }
        )
    # Public episode and normal talk option pass
    menu._check_no_private_payload(
        {
            "episodes": [{"minute": 1300, "kind": "heard", "channel": "public"}],
            "options": {"continue": [[1, {}]], "talk": [[2, {"peer": "abc"}]]},
        }
    )


def test_privacy_4dr_seven_probes_and_synthetic_scope_guards():
    with offline():
        assert privacy4d.whisper_in_public() is False
        probe = privacy4d.probe()
        assert len(probe) == 7
        assert all(probe.values())

        syn = rehearse.synthetic_fixtures()
        assert syn["private_scope_truncation"]["passed"] is True
        assert syn["memory_visibility_probes"]["passed"] is True
        assert syn["memory_visibility_probes"]["retrieved_but_trimmed"] is True
        assert syn["memory_visibility_probes"]["episodes_only_no_m_people"] is True
        assert syn["memory_visibility_probes"]["m_people_only_no_episodes"] is True
        assert (
            syn["memory_visibility_probes"]["same_content_different_source_public_only"]
            is True
        )
        assert syn["co_present_no_talk"]["passed"] is True
        assert syn["invitation_unreceived_or_expired"]["passed"] is True
        assert syn["a01_intervention_and_three_way_batch"]["passed"] is True
