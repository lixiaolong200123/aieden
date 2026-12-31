"""Pure offline CLI entry for P3.4B-2C-5C. Zero live/paid entry, zero key reads, zero network."""

import json
import logging
import os
import sys

from eden.pilot import offline, require

from tools.eden_crossday_verify import history as history5a

from . import executor, fixtures, handoff, matrix, report


def main(args):
    require(not sys.flags.optimize)
    with offline(), history5a.key_sentinel() as key_calls:
        if not args or args == ["--status"]:
            return {
                "stage": "P3.4B-2C-5C",
                "mode": "offline_rehearsal_only",
                "live_entry": None,
                "authorized": False,
                "dispatch": False,
                "outbound": 0,
                "key_reads": len(key_calls),
            }
        if args == ["--verify-start"]:
            with handoff.verified_2104_handoff(run_isolated_checkout=True) as (
                _day,
                _reset,
                _ans,
                meta,
            ):
                return {
                    "stage": "P3.4B-2C-5C",
                    "verified_4er": meta["verified_4er"],
                    "cross_check_5a": meta["cross_check_5a"],
                    "cross_check_5b": meta["cross_check_5b"],
                    "continuity_1980_ok": meta["continuity_1980_ok"],
                    "point_2104": meta["point_2104"],
                    "old_5b_reproduction": meta["old_5b_reproduction"],
                    "minute_vs_jump_parity": meta["minute_vs_jump_parity"],
                    "outbound": 0,
                    "key_reads": len(key_calls),
                }
        if args == ["--compare-gates"]:
            with handoff.verified_2104_handoff(run_isolated_checkout=False) as (
                day,
                reset_2104,
                _ans,
                meta,
            ):
                val, pre, _st = executor.freeze_validated_2105(
                    day,
                    reset_2104,
                    meta["handoff_1301"],
                    expected_raw_wire_bytes=meta["raw_wire_bytes_before_5c"],
                    anchor_verified=True,
                )
                return {
                    "stage": "P3.4B-2C-5C",
                    "old_5b_reproduction": meta["old_5b_reproduction"],
                    "new_5c_scope_allowed": val["scope_allowed"],
                    "batch_signature": val["batch_signature"],
                    "wire_sha256": val["wire_sha256"],
                    "zero_byte_diff": {
                        a: val["per_actor"][a]["zero_byte_diff_vs_old_raw"]
                        for a in ("A01", "A02")
                    },
                    "independent_anchor_checks": pre["independent_anchor_checks"],
                    "a02_farewell_audit": pre["a02_farewell_audit"],
                    "a03_storage_only_audit": pre["a03_storage_only_audit"],
                    "outbound": 0,
                    "key_reads": len(key_calls),
                }
        if args == ["--matrix"]:
            with handoff.verified_2104_handoff(run_isolated_checkout=False) as (
                day,
                reset_2104,
                answers,
                meta,
            ):
                val, _pre, st = executor.freeze_validated_2105(
                    day,
                    reset_2104,
                    meta["handoff_1301"],
                    expected_raw_wire_bytes=meta["raw_wire_bytes_before_5c"],
                    anchor_verified=True,
                )
                mat = matrix.run_exhaustive_380_matrix(
                    day, reset_2104, answers, meta["handoff_1301"], val, st
                )
                return {
                    "stage": "P3.4B-2C-5C",
                    "counts": mat["counts"],
                    "counts_match_expected": mat["counts_match_expected"],
                    "normalized_matrix_digest": mat["normalized_matrix_digest"],
                    "native_conflicts_count": len(mat["native_conflicts"]),
                    "anomalies_count": len(mat["anomalies"]),
                    "effect_pairs_histogram": mat["effect_pairs_histogram"],
                    "outbound": 0,
                    "key_reads": len(key_calls),
                }
        if args == ["--fixtures"]:
            return fixtures.run_all_synthetic_fixtures()
        if args == ["--privacy"]:
            fix = fixtures.run_all_synthetic_fixtures()
            return {
                "stage": "P3.4B-2C-5C",
                "privacy_4dr_7probes": fix["cases"]["privacy_4dr_7probes"],
                "outbound": 0,
                "key_reads": len(key_calls),
            }
        if args == ["--replay"]:
            return report.verify_two_process_5c_replay()
        if args == ["--generate-reports"]:
            return report.generate_all(run_isolated_checkout=True)
        raise ValueError(f"unsupported arguments (5C is strictly offline): {args}")


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        print(json.dumps(main(sys.argv[1:]), ensure_ascii=False, indent=2))
    except handoff.Blocked as exc:
        print(
            json.dumps(
                {
                    "stage": "P3.4B-2C-5C",
                    "engineering_status": "BLOCKED",
                    "reason": exc.reason,
                    "missing_evidence": exc.missing,
                    "authorized": False,
                    "dispatch": False,
                    "outbound": 0,
                    "key_reads": 0,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(2)
    except Exception as exc:  # noqa: BLE001
        print(
            json.dumps(
                {
                    "stage": "P3.4B-2C-5C",
                    "status": "failed",
                    "error": type(exc).__name__,
                    "authorized": False,
                    "dispatch": False,
                    "outbound": 0,
                    "key_reads": 0,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(1)
