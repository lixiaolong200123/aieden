"""Owner-operated A only. No batch mode for live authorization."""

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from eden import pilot_local
from eden.p33br_audit import Prefix
from eden.p33br_budget import exclusive
from eden.pilot import offline, require
from eden.projection import digest

from .freeze import fingerprint, freeze
from .send import ALLOW, directory, execute, fresh, manifest, replay, verified


def rehearse(samples):
    results = []
    with TemporaryDirectory() as tmp, offline():
        for fixture in (samples, dict(samples, B=samples["G1"])):
            m = manifest(fixture, True)
            f = Path(tmp) / str(len(results))
            execute(f, fixture, m)
            x = replay(f, fixture, True)
            require(
                x == replay(f, fixture, True)
                and x["complete"]
                and not x["pending"]
                and x["dispatches"] == len(m["plan"])
            )
            results.append(
                {k: x[k] for k in ("dispatches", "peak", "pending", "complete")}
            )
    return results


def show(x):
    print(json.dumps(x, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--replay", choices=["A"])
    group.add_argument("--live", choices=["A"])
    if len(sys.argv) == 1:
        return parser.print_help()
    args = parser.parse_args()
    f = directory()
    with offline():
        if args.replay and fresh(f):
            return print("A 未运行")
        samples = freeze()
        require(fingerprint(samples) == ALLOW)
        if args.replay:
            return show(replay(f, samples, False))
        results = rehearse(samples)
        m = manifest(samples, False)
        show(
            {
                "design": ALLOW,
                "manifest": digest(m),
                "source": m["source"],
                "mock": results,
                "outbound": 0,
                "order": [r["label"] for r in m["plan"]],
                "unused": fresh(f),
            }
        )
        if args.dry_run:
            return
        require(fresh(f) and pilot_local.terminal() and verified(m, samples))
        prefix = Prefix(pilot_local.directory())
    with exclusive(prefix) as lock:
        try:
            execute(f, samples, m, lock=lock)
        finally:
            if (f / "stage.sqlite3").exists():
                with offline():
                    show(replay(f, samples, False))


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        main()
    except (Exception, KeyboardInterrupt):  # noqa: BLE001
        raise SystemExit(
            "证据、授权或执行检查未完成。禁止重发或续跑，已有记录请用 --replay A 审计。"
        ) from None
