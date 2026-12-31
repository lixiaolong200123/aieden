"""CLI entry for P3.4B-2C-4E. Disabled by default; offline verification only unless owner launches."""

import json
import logging
import os
import sys

from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_dialogue_trial import privacy as privacy4d

from . import branch, control, history, rehearse


def main(args):
    if not args:
        return {"status": "disabled", "stage": control.STAGE, "outbound": 0}
    require(not sys.flags.optimize)
    if args == ["--live"]:
        return control.launch()
    with offline():
        if args == ["--privacy"]:
            cur = privacy4d.probe()
            mock_leak = privacy4d.whisper_in_public()
            syn = rehearse.synthetic_fixtures()
            leaked = (
                mock_leak
                or not all(cur.values())
                or not syn["private_scope_truncation"]["passed"]
            )
            return {
                "status": "passed" if not leaked else "failed",
                "stage": control.STAGE,
                "private_relay_to_public": leaked,
                "current_4dr_7probes": cur,
                "private_scope_truncation": syn["private_scope_truncation"],
                "dispatch": False,
                "outbound": 0,
            }
        if args == ["--history"]:
            hist = history.verify_history()

            def _cap(day, reset, answers, meta):
                first = branch.capture_first_boundary(
                    day, reset, answers, meta["handoff"]
                )
                return {
                    "point_1299": meta["point_1299"],
                    "point_1301": meta["point_1301"],
                    "handoff": meta["handoff"],
                    "first_1304": first,
                }

            hand = history.handoff(_cap, verify=False)
            return {
                "status": "verified",
                "stage": control.STAGE,
                "history": hist,
                "handoff": hand,
                "outbound": 0,
            }
        if args == ["--branches"]:

            def _branches(day, reset, answers, meta):
                return rehearse.seven_branches(day, reset, answers, meta["handoff"])

            return {
                "mode": "synthetic",
                "stage": control.STAGE,
                "outbound": 0,
                "paid": 0,
                **history.handoff(_branches, verify=True),
            }
        if args == ["--rehearse"]:

            def _all(day, reset, answers, meta):
                return rehearse.run_all(day, reset, answers, meta["handoff"])

            return {
                "mode": "synthetic",
                "stage": control.STAGE,
                "outbound": 0,
                "paid": 0,
                "results": history.handoff(_all, verify=True),
            }
        if args == ["--replay"]:

            def _rep(day, reset, answers, meta):
                first = branch.capture_first_boundary(
                    day, reset, answers, meta["handoff"]
                )
                br = rehearse.seven_branches(day, reset, answers, meta["handoff"])
                tr = rehearse.full_trajectories(day, reset, answers, meta["handoff"])
                # Strip wall-clock time_estimate so independent runs in different windows compare equal
                tr_norm = {}
                for k, v in tr.items():
                    row = dict(v)
                    row.pop("time_estimate", None)
                    tr_norm[k] = row
                return {
                    "point_1301": meta["point_1301"],
                    "first_1304_signature": first["signature"],
                    "branches": br,
                    "trajectories": tr_norm,
                }

            rep = history.handoff(_rep, verify=True)
            return {
                "status": "matched",
                "stage": control.STAGE,
                "point_1301": rep["point_1301"],
                "first_1304_signature": rep["first_1304_signature"],
                "digest": digest(rep),
                "outbound": 0,
            }
        if args == ["--preflight"]:
            return control.preflight()
        if args == ["--verify"]:
            return control.verify()
        raise ValueError(f"unsupported arguments: {args}")


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        print(json.dumps(main(sys.argv[1:]), ensure_ascii=False, indent=2))
    except (FileNotFoundError, history.Incomplete):
        print(
            '{"status":"incomplete","stage":"P3.4B-2C-4E-R","eligible":false,"authorized":false,"dispatch":false,"outbound":0}'
        )
        sys.exit(2)
    except Exception:  # noqa: BLE001 - never echo owner input or private transcript
        print(
            '{"status":"failed","stage":"P3.4B-2C-4E-R","eligible":false,"authorized":false,"dispatch":false,"outbound":0}'
        )
        sys.exit(1)
