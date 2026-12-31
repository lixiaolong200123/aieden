"""Exhaustive Cartesian product verification (19 x 20 = 380 combinations) for 2105 first batch."""

from eden.projection import digest

from . import executor

EXPECTED_COUNTS = {
    "a01_menu_count": 19,
    "a02_menu_count": 20,
    "total": 380,
    "only_a01_whisper": 19,
    "only_a02_whisper": 18,
    "both_whisper": 1,
    "total_whisper_stops": 38,
    "non_whisper_total": 342,
}


def _compact_cell(p1, p2, validation, rec):
    d1 = validation["per_actor"]["A01"]["decoded"][p1]
    d2 = validation["per_actor"]["A02"]["decoded"][p2]
    cell = {
        "p1": p1,
        "p2": p2,
        "a01_choice": d1["choice"],
        "a01_target": d1["target"],
        "a01_activity": d1["activity"],
        "a01_room": d1["room"],
        "a02_choice": d2["choice"],
        "a02_target": d2["target"],
        "a02_activity": d2["activity"],
        "a02_room": d2["room"],
        "disposition": rec["disposition"],
        "valid_choices": rec["valid_choices"],
        "world_adopted": rec["world_adopted"],
        "propose_calls": rec.get("propose_calls", 0),
        "resolve_calls": rec.get("resolve_calls", 0),
    }
    if rec["disposition"] == "private_intent_stop":
        cell["whisper_actors"] = rec["whisper_actors"]
        cell["halted_non_whisper_actors"] = rec["halted_non_whisper_actors"]
        cell["rollback_verified"] = rec["rollback_verified"]
    elif rec["world_adopted"]:
        ex = rec["execution"]
        cell["a01_effect"] = ex["per_actor"]["A01"]["effect_kind"]
        cell["a01_engine_result"] = ex["per_actor"]["A01"]["engine_result"]
        cell["a02_effect"] = ex["per_actor"]["A02"]["effect_kind"]
        cell["a02_engine_result"] = ex["per_actor"]["A02"]["engine_result"]
        cell["has_native_conflict"] = ex["has_native_conflict"]
        cell["conflict_reasons"] = ex["conflict_reasons"]
        cell["pending_proposals_count"] = ex["pending_proposals_count_after"]
        cell["chats_opened"] = ex["chats_opened_at_2105"]
        cell["point_2105"] = ex["point_2105"]
    else:
        cell["reason"] = rec.get("reason")
        cell["detail"] = rec.get("detail")
    return cell


def run_exhaustive_380_matrix(
    day,
    reset_2104,
    answers,
    handoff_1301,
    frozen_validation,
    state_2104,
):
    """Exhaustively evaluate every (pick_A01, pick_A02) pair in the 2105 first-batch Cartesian product."""
    dec1 = frozen_validation["per_actor"]["A01"]["decoded"]
    dec2 = frozen_validation["per_actor"]["A02"]["decoded"]
    picks1 = sorted(dec1)
    picks2 = sorted(dec2)
    n1 = len(picks1)
    n2 = len(picks2)

    cells = []
    counts = {
        "a01_menu_count": n1,
        "a02_menu_count": n2,
        "total_evaluated": 0,
        "only_a01_whisper": 0,
        "only_a02_whisper": 0,
        "both_whisper": 0,
        "total_whisper_stops": 0,
        "whisper_all_zero_propose_and_resolve": True,
        "whisper_all_rollback_verified": True,
        "non_whisper_total": 0,
        "non_whisper_legal_executed": 0,
        "non_whisper_legal_native_conflict": 0,
        "non_whisper_anomaly": 0,
        "rejected_count": 0,
        "extra_batch_at_2105_count": 0,
    }
    anomalies = []
    native_conflicts = []

    for p1 in picks1:
        r1 = executor.make_simulated_response(
            frozen_validation, "A01", p1, state_2104=state_2104
        )
        for p2 in picks2:
            r2 = executor.make_simulated_response(
                frozen_validation, "A02", p2, state_2104=state_2104
            )
            rec = executor.evaluate_joint_selection(
                day,
                reset_2104,
                answers,
                handoff_1301,
                frozen_validation,
                state_2104,
                {"A01": r1, "A02": r2},
                verify_old_gate=True,
            )
            counts["total_evaluated"] += 1
            if rec.get("extra_batch_at_2105"):
                counts["extra_batch_at_2105_count"] += 1

            w1 = dec1[p1]["choice"] == "whisper"
            w2 = dec2[p2]["choice"] == "whisper"
            cell = _compact_cell(p1, p2, frozen_validation, rec)
            cells.append(cell)

            if w1 or w2:
                if w1 and w2:
                    counts["both_whisper"] += 1
                elif w1:
                    counts["only_a01_whisper"] += 1
                else:
                    counts["only_a02_whisper"] += 1

                if rec["disposition"] == "private_intent_stop":
                    counts["total_whisper_stops"] += 1
                    if rec["propose_calls"] != 0 or rec["resolve_calls"] != 0:
                        counts["whisper_all_zero_propose_and_resolve"] = False
                    if not rec["rollback_verified"]:
                        counts["whisper_all_rollback_verified"] = False
                else:
                    counts["non_whisper_anomaly"] += 1
                    anomalies.append(cell)
            else:
                counts["non_whisper_total"] += 1
                if rec["disposition"] == "legal_executed":
                    counts["non_whisper_legal_executed"] += 1
                elif rec["disposition"] == "legal_native_conflict":
                    counts["non_whisper_legal_native_conflict"] += 1
                    native_conflicts.append(cell)
                elif rec["disposition"] == "rejected":
                    counts["rejected_count"] += 1
                    anomalies.append(cell)
                else:
                    counts["non_whisper_anomaly"] += 1
                    anomalies.append(cell)

    # Dynamic count comparison against independent expectation
    mismatches = {}
    for k, exp in EXPECTED_COUNTS.items():
        obs = counts["total_evaluated"] if k == "total" else counts[k]
        if obs != exp:
            mismatches[k] = {"observed": obs, "expected": exp}

    counts_match_expected = (
        not mismatches
        and counts["whisper_all_zero_propose_and_resolve"]
        and counts["whisper_all_rollback_verified"]
        and counts["non_whisper_anomaly"] == 0
        and counts["rejected_count"] == 0
        and counts["extra_batch_at_2105_count"] == 0
        and (
            counts["non_whisper_legal_executed"]
            + counts["non_whisper_legal_native_conflict"]
            == counts["non_whisper_total"]
        )
    )

    # Dedicated cross-tables required by Section 6:
    # 1) A02 = seek A03 x all 19 choices of A01
    seek_a03_picks = [
        p for p in picks2 if dec2[p]["choice"] == "seek" and dec2[p]["target"] == "A03"
    ]
    knock_a03_picks = [
        p for p in picks2 if dec2[p]["choice"] == "knock" and dec2[p]["target"] == "A03"
    ]
    a02_seek_a03_cross = [c for c in cells if c["p2"] in seek_a03_picks]
    a02_knock_a03_cross = [c for c in cells if c["p2"] in knock_a03_picks]

    # Representative face-to-face talk, invite, mutual, and personal activity cases
    def _first_pick(dec, choice, target=None, activity=None):
        for p in sorted(dec):
            d = dec[p]
            if (
                d["choice"] == choice
                and (target is None or d["target"] == target)
                and (activity is None or d["activity"] == activity)
            ):
                return p
        return None

    cell_by_pair = {(c["p1"], c["p2"]): c for c in cells}
    rep_specs = [
        (
            "mutual_talk_a01_a02",
            _first_pick(dec1, "talk", "A02"),
            _first_pick(dec2, "talk", "A01"),
        ),
        (
            "a01_talk_a02_continue",
            _first_pick(dec1, "talk", "A02"),
            _first_pick(dec2, "continue"),
        ),
        (
            "a01_continue_a02_talk",
            _first_pick(dec1, "continue"),
            _first_pick(dec2, "talk", "A01"),
        ),
        (
            "mutual_invite_walk",
            _first_pick(dec1, "invite", "A02", "walk"),
            _first_pick(dec2, "invite", "A01", "walk"),
        ),
        (
            "a01_invite_eat_a02_read",
            _first_pick(dec1, "invite", "A02", "eat"),
            _first_pick(dec2, "invite", "A01", "read"),
        ),
        (
            "both_knock_a03",
            _first_pick(dec1, "knock", "A03"),
            _first_pick(dec2, "knock", "A03"),
        ),
        (
            "a01_knock_a03_a02_seek_a03",
            _first_pick(dec1, "knock", "A03"),
            _first_pick(dec2, "seek", "A03"),
        ),
        (
            "a01_whisper_halts_a02_seek_a03",
            _first_pick(dec1, "whisper", "A02"),
            _first_pick(dec2, "seek", "A03"),
        ),
        (
            "a01_whisper_halts_a02_knock_a03",
            _first_pick(dec1, "whisper", "A02"),
            _first_pick(dec2, "knock", "A03"),
        ),
        (
            "a01_knock_a03_halted_by_a02_whisper",
            _first_pick(dec1, "knock", "A03"),
            _first_pick(dec2, "whisper", "A01"),
        ),
        (
            "both_whisper_stop",
            _first_pick(dec1, "whisper", "A02"),
            _first_pick(dec2, "whisper", "A01"),
        ),
        (
            "both_continue_personal",
            _first_pick(dec1, "continue"),
            _first_pick(dec2, "continue"),
        ),
        ("both_solitude", _first_pick(dec1, "solitude"), _first_pick(dec2, "solitude")),
        ("both_quiet", _first_pick(dec1, "quiet"), _first_pick(dec2, "quiet")),
        ("both_wait", _first_pick(dec1, "wait"), _first_pick(dec2, "wait")),
    ]
    representative_cases = []
    for label, p1, p2 in rep_specs:
        if p1 is not None and p2 is not None and (p1, p2) in cell_by_pair:
            representative_cases.append({"case": label, **cell_by_pair[(p1, p2)]})

    # Breakdown of non-whisper effect combinations
    effect_pairs_hist = {}
    for c in cells:
        if c["world_adopted"]:
            key = f"{c['a01_effect']} + {c['a02_effect']}"
            effect_pairs_hist[key] = effect_pairs_hist.get(key, 0) + 1

    normalized_matrix_digest = digest(
        [
            [
                c["p1"],
                c["p2"],
                c["a01_choice"],
                c["a01_target"],
                c["a02_choice"],
                c["a02_target"],
                c["disposition"],
                c["valid_choices"],
                c["world_adopted"],
                c["propose_calls"],
                c["resolve_calls"],
                c.get("point_2105"),
                c.get("rollback_verified"),
                c.get("has_native_conflict"),
            ]
            for c in cells
        ]
    )

    return {
        "note": "Exhaustive offline software verification over the 2105 first-batch Cartesian product. NOT 380 real resident samples; 38/380 is NEVER a whisper probability.",
        "counts": counts,
        "expected_counts": dict(EXPECTED_COUNTS),
        "mismatches": mismatches,
        "counts_match_expected": counts_match_expected,
        "normalized_matrix_digest": normalized_matrix_digest,
        "native_conflicts": native_conflicts,
        "anomalies": anomalies,
        "effect_pairs_histogram": dict(sorted(effect_pairs_hist.items())),
        "a02_seek_a03_cross_19": a02_seek_a03_cross,
        "a02_knock_a03_cross_19": a02_knock_a03_cross,
        "representative_cases": representative_cases,
        "cells": cells,
    }
