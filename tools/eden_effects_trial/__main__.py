"""Only allowlisted exports go to stdout."""

import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.p33br_budget import today
from eden.pilot import offline, require
from eden.projection import digest

from . import control, ledger, plan, runner
from .analysis import analyze

CASES = (
    "identical",
    "reverse",
    "fallback",
    "timeout1",
    "timeout2",
    "timeout12",
    "connect",
    "http",
    "broken",
    "duplicate",
    "invalid",
    "bool",
    "keys",
    "cut",
    "model",
    "overrun",
    "cache",
    "bool_usage",
)


def rehearse(case, folder):
    d, bodies = runner.synthetic()
    m = {"plan": d, "mode": "synthetic", "date": today(), "design": digest(d)}
    runner.run(folder, m, bodies, lambda: None, case)
    state = ledger.inspect(folder, m)
    report = analyze(state)
    return {
        k: report[k]
        for k in (
            "status",
            "stop",
            "attempted",
            "confirmed",
            "valid",
            "unsent",
            "complete_pairs",
            "settled",
            "risk",
            "released",
            "sealed",
        )
    }


def preview():
    before = control.evidence()
    d, _ = plan.freeze()
    require(before == control.evidence())
    pin = control.pin(digest(d))
    require(pin == json.loads(control.PIN.read_bytes()))
    return {
        "status": "verified",
        "design": digest(pin),
        "release": control.release(),
        "date": today(),
        "originals_unchanged": True,
        "available": ledger.fresh(control.directory()),
        "budget": d["budget"],
        "terms": d["terms"],
        "slots": d["slots"],
        "authorized": False,
    }


def cli(args):
    try:
        require(not sys.flags.optimize)
        if args == ["--live"]:
            return 0, control.launch()
        with offline():
            if args == ["--verify"]:
                return 0, control.verify()
            if args == ["--dry-run"]:
                return 0, preview()
            if args == ["--rehearse"]:
                with TemporaryDirectory() as tmp:
                    return 0, {
                        "mode": "synthetic",
                        "outbound": 0,
                        "paid": 0,
                        "cases": {
                            case: rehearse(case, Path(tmp) / case) for case in CASES
                        },
                    }
            if not args:
                return 0, {"status": "disabled", "outbound": 0, "paid": 0}
            return 2, {"status": "invalid"}
    except (FileNotFoundError, plan.h.audit.j.Incomplete):
        return 2, {"status": "incomplete"}
    except BaseException:  # noqa: BLE001 - suppress private diagnostics
        return 1, {"status": "failed"}


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    code, report = cli(sys.argv[1:])
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(code)
