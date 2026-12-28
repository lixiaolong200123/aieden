"""No credential reader, network transport or paid command in this release."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import mkdtemp

from eden import pilot_local
from eden.p33br_audit import Prefix
from eden.p33br_budget import exclusive
from eden.pilot import require
from eden.projection import digest

from .evidence import (
    PROJECT,
    ROOT,
    TERMS,
    VERSION,
    fingerprint,
    isolated,
    verify_history,
)
from .fixtures import CASES, FAULTS
from .ledger import journal
from .world import attest, run

HOME = ROOT / "data" / VERSION


def design():
    expected = attest(verify_history())
    source = fingerprint()
    binding = digest([source, expected])
    result = {
        "stage": "P3.4B-2C-3B",
        "source": source,
        "design": binding,
        "terms": TERMS,
        "history": {
            "project": PROJECT,
            "available": 1000000 - PROJECT,
            "prior": 261277,
            "A": 4696,
            "pending": 0,
            "prefix": expected[0],
            "first_difference": 1219,
            "matched": True,
            "first": [
                [x["actor"], x["quote"]["wire_bytes"], x["quote"]["estimated_cost"]]
                for x in expected[1]
            ],
        },
        "rehearsal": {
            "outbound": 0,
            "microyuan": 0,
            "first_hold": 34552,
            "remaining_if_full": 614027,
            "usage": "ceil(bytes/3), 8 output, all miss; heavy uses estimate and 256 output",
        },
        "real": {
            "status": "新 B 未运行",
            "sent": None,
            "cost": None,
            "strict": None,
            "decisions": None,
            "chains": None,
            "memory": None,
        },
    }
    return expected, result


def matrix(path, expected, binding, replay):
    output = {}
    for case in CASES + FAULTS:
        if replay and not (path / case / "audit.sqlite3").exists():
            output[case] = None
            continue
        with journal(path / case, binding, case, replay) as log:
            business = run(log, expected, split=replay)
            output[case] = {"ledger": log.report(), "business": business}
    return output


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--synthetic", action="store_true")
    group.add_argument("--audit", type=Path, metavar="OFFLINE_DIRECTORY")
    group.add_argument("--replay", choices=["B"])
    if len(sys.argv) == 1:
        return parser.print_help()
    args = parser.parse_args()
    if args.replay:
        if (HOME / "real").exists():
            raise SystemExit("发现未知记录，锁定待审")
        return print("新 B 未运行")
    with isolated():
        expected, result = design()
        if args.synthetic or args.audit:
            if args.audit:
                path = args.audit.resolve()
                require(path.parent == HOME.resolve() and path.name.startswith("mock-"))
            else:
                HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
                path = Path(mkdtemp(prefix="mock-", dir=HOME))
                print(path.relative_to(ROOT), file=sys.stderr)
            if args.audit:
                rows = matrix(path, expected, result["design"], True)
            else:
                with exclusive(Prefix(pilot_local.directory())):
                    rows = matrix(path, expected, result["design"], False)
            result["synthetic"] = {k: rows[k] for k in CASES}
            result["faults"] = {k: rows[k] for k in FAULTS}
        require(result["source"] == fingerprint())
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    os.umask(0o077)
    main()
