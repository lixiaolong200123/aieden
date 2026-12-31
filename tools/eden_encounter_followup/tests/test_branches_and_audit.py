"""Tests for 7-branch offline matrix, full trajectories, opportunities, and memory audit."""

import pytest
from eden.pilot import offline

from tools.eden_encounter_followup import history, rehearse


def _host_available():
    try:
        with history.host_evidence_lock():
            return True
    except (history.Incomplete, PermissionError, OSError):
        return False


HOST_AVAILABLE = _host_available()


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_seven_branches_and_full_trajectories():
    with offline():

        def _run(day, reset, answers, meta):
            hm = meta["handoff"]
            seven = rehearse.seven_branches(day, reset, answers, hm)
            trajs = rehearse.full_trajectories(day, reset, answers, hm)
            return seven, trajs

        seven, trajs = history.handoff(_run, verify=False)

        # Verify all 7 branches
        branches = seven["branches"]
        assert len(branches) == 7
        assert [b["pick"] for b in branches] == [1, 2, 3, 4, 5, 6, 7]
        # Picks 1, 3, 5, 6, 7: no re-encounter, no talk option, natural 1860
        for p in (1, 3, 5, 6, 7):
            row = branches[p - 1]
            assert row["re_encounter"] is False
            assert row["direct_talk_option_a02_to_a03"] is False
            assert row["stop_status"] == "complete"
            assert row["next_boundary_minute"] is None
        # Picks 2 and 4: re-encounter at 1305 in LIVING_ROOM with arrival_review talk A03
        for p, exp_bytes, exp_cost in ((2, 3353, 17508), (4, 3265, 17156)):
            row = branches[p - 1]
            assert row["moved"] is True
            assert row["destination"] == "LIVING_ROOM"
            assert row["re_encounter"] is True
            assert row["re_encounter_minute"] == 1305
            assert row["re_encounter_room"] == "LIVING_ROOM"
            assert row["direct_talk_option_a02_to_a03"] is True
            assert row["direct_talk_source"] == "arrival_review_supplement"
            assert row["next_boundary_minute"] == 1305
            assert row["next_actors"] == ["A02"]
            assert row["next_quotes"]["A02"]["wire_bytes"] == exp_bytes
            assert row["next_quotes"]["A02"]["estimated_cost"] == exp_cost
        assert branches[3]["real_target"] == "A01"

        # Verify trajectories
        t_p3 = trajs["pick3_continue_reading"]
        assert t_p3["status"] == "complete"
        assert t_p3["re_encounter"]["achieved"] is False
        assert (
            t_p3["memory_visibility"]["A02"]["first_legal_decision"][
                "in_final_episodes"
            ]
            is True
        )
        assert (
            t_p3["memory_visibility"]["A03"]["first_legal_decision"]["status"] == "N/A"
        )
        assert t_p3["a01_p2_private_leak"] is False

        t_p2c = trajs["pick2_living_room_continue"]
        assert t_p2c["status"] == "complete"
        assert t_p2c["re_encounter"]["achieved"] is True
        assert t_p2c["re_encounter"]["first_kind"] == "sustained"
        assert t_p2c["re_encounter"]["settled_minutes"] == 20
        assert t_p2c["secondary_endpoints"]["A02->A03"]["talk_option_denominator"] == 1
        assert t_p2c["secondary_endpoints"]["A02->A03"]["talk_chosen_count"] == 0
        assert t_p2c["secondary_endpoints"]["A03->A02"]["talk_option_denominator"] == 0

        t_p4t = trajs["pick4_seek_a01_transient"]
        assert t_p4t["status"] == "complete"
        assert t_p4t["re_encounter"]["achieved"] is True
        assert t_p4t["re_encounter"]["first_kind"] == "instant"
        assert t_p4t["re_encounter"]["settled_minutes"] == 0
        assert t_p4t["re_encounter"]["instant_count"] == 1

        t_dec = trajs["pick2_talk_decline"]
        assert t_dec["status"] == "complete"
        assert t_dec["secondary_endpoints"]["A02->A03"]["receiver_declined_count"] == 1
        assert (
            t_dec["memory_visibility"]["A03"]["first_legal_decision"][
                "in_final_episodes"
            ]
            is True
        )

        t_sil = trajs["pick2_talk_silent_expire"]
        assert t_sil["status"] == "complete"
        assert t_sil["secondary_endpoints"]["A02->A03"]["proposals_expired_count"] == 1

        t_uni = trajs["pick2_talk_unilateral_bye"]
        assert t_uni["status"] == "complete"
        assert t_uni["first_new_conversation"]["strict_bilateral"] is False
        assert t_uni["first_new_conversation"]["ordinary_bilateral"] is False

        t_bi3 = trajs["pick2_talk_bilateral_3turn_bye"]
        assert t_bi3["status"] == "complete"
        assert t_bi3["attempts"] == 10
        assert t_bi3["first_new_conversation"]["strict_bilateral"] is True
        assert t_bi3["first_new_conversation"]["ordinary_bilateral"] is True

        t_cap10 = trajs["pick2_talk_bilateral_4turn_counterfactual_cap10"]
        assert t_cap10["status"] == "dispatch_cap"
        assert t_cap10["attempts"] == 10
        assert t_cap10["last_committed_minute"] == 1309
        assert t_cap10["first_new_conversation"]["strict_bilateral"] is None
        assert t_cap10["first_new_conversation"]["ordinary_bilateral"] is None

        t_cap12 = trajs["pick2_talk_bilateral_4turn_default_cap12"]
        assert t_cap12["status"] == "complete"
        assert t_cap12["max_dispatches"] == 12
        assert t_cap12["batches"] == 7
        assert t_cap12["attempts"] == 12
        assert t_cap12["last_committed_minute"] == 1860
        assert t_cap12["first_new_conversation"]["strict_bilateral"] is True
        assert t_cap12["first_new_conversation"]["ordinary_bilateral"] is True

        t_rel = trajs["pick2_talk_relay_1300_goodbye"]
        assert t_rel["status"] == "complete"
        assert t_rel["first_new_conversation"]["strict_bilateral"] is True
        assert t_rel["first_new_conversation"]["ordinary_bilateral"] is False

        for v in trajs.values():
            assert v["a01_p2_private_leak"] is False
            assert v["replay"]["checked"] is True
