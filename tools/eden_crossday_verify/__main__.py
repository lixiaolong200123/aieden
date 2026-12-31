"""Pure offline CLI entry for P3.4B-2C-5A. Zero live/paid entry, zero key reads, zero network."""

import json
import logging
import os
import sys

from eden.pilot import offline, require

from . import actions, boundary, fixtures, history, report, runner


def main(args):
    require(not sys.flags.optimize)
    with offline(), history.key_sentinel() as key_calls:
        if not args or args == ["--status"]:
            return {
                "stage": "P3.4B-2C-5A",
                "mode": "offline_only",
                "live_entry": None,
                "authorized": False,
                "dispatch": False,
                "outbound": 0,
                "key_reads": len(key_calls),
            }
        if args == ["--taxonomy"]:
            return actions.verify_taxonomy()
        if args == ["--verify-4er"]:
            return history.verify_and_extract_1860(run_isolated_checkout=True)
        if args == ["--boundary"]:
            with boundary.verified_extended_1860(run_isolated_checkout=False) as (
                _day,
                _reset,
                _ans,
                meta,
            ):
                return {
                    "stage": "P3.4B-2C-5A",
                    "point_1860_extended": meta["point_1860_extended"],
                    "boundary_equivalence": meta["boundary_equivalence"],
                    "anchors_1860": meta["anchors_1860"],
                    "outbound": 0,
                    "key_reads": len(key_calls),
                }
        if args == ["--run"]:
            return runner.run_full_observation(run_isolated_checkout=False)
        if args == ["--fixtures"]:
            return fixtures.run_all_fixtures()
        if args == ["--privacy"]:
            fix = fixtures.run_all_fixtures()
            return {
                "stage": "P3.4B-2C-5A",
                "privacy": fix["cases"]["privacy_scope_exceeded"],
                "outbound": 0,
                "key_reads": len(key_calls),
            }
        if args == ["--replay"]:
            return runner.verify_two_process_replay()
        if args == ["--generate-reports"]:
            return report.generate_all(run_isolated_checkout=True)
        raise ValueError(f"unsupported arguments (5A is strictly offline): {args}")


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        print(json.dumps(main(sys.argv[1:]), ensure_ascii=False, indent=2))
    except history.Blocked as exc:
        print(
            json.dumps(
                {
                    "stage": "P3.4B-2C-5A",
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
                    "stage": "P3.4B-2C-5A",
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
