import argparse
import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.p33br_budget import today
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.history import guarded

from . import control, runner


def cli():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--synthetic", action="store_true")
    group.add_argument("--replay", choices=["B"])
    group.add_argument("--live", choices=["B"])
    if len(sys.argv) == 1:
        return parser.print_help()
    args = parser.parse_args()
    if args.live:
        return runner.launch()
    if args.replay:
        return runner.replay()
    with guarded():
        expected, seal = control.preflight()
        result = {
            "accepted": control.BASE,
            "design": control.DESIGN,
            "source": control.code(),
            "unused": control.fresh(),
            "outbound": 0,
            "authorized": False,
            "experiment": "未运行" if control.fresh() else "已锁定",
            "microyuan": 0,
            "planned_terms": control.TERMS_LIVE,
        }
        if args.dry_run:
            try:
                head = control.release()
            except (ValueError, OSError):
                result["release"] = "未封版，禁止实付"
            else:
                plan = control.manifest(seal, head, today(), "live")
                result.update(release=head, date=plan["date"], manifest=digest(plan))
        if args.synthetic:
            with TemporaryDirectory() as tmp:
                for case in (
                    "neither",
                    "zhou",
                    "mutual",
                    "depart",
                    "timeout",
                    "mid_chat",
                    "overrun",
                    "invalid",
                    "heavy",
                    "fallback",
                ):
                    m = control.manifest(seal, "offline", today(), case)
                    folder = Path(tmp) / case
                    runner.execute(folder, m, expected)
                    item = runner.audit(folder, m, expected)
                    require(item["sealed"])
                    result[case] = item["ledger"]
        return result


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        result = cli()
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - no raw exception or provider data in terminal
        raise SystemExit("核验或执行中止。若已消费，只准只读审计，禁止重发。") from None
