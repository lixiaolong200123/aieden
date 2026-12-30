"""Terminal entry. No credential or path arguments."""

import json
import logging
import os
import sys

from eden.pilot import offline, require
from eden.projection import digest

from . import control as c
from .rehearse import practice


def compare():
    d = c.review()
    review_digest = digest(d)
    require(
        c.disk.fresh(c.directory())
        and json.loads(c.pin.read_bytes()) == d
        and review_digest != c.OLD_REVIEW
    )
    leaked = bool(d["privacy"]["private_relay_to_public"])
    return {
        "status": "verified",
        "stage": "P3.4B-2C-4D-R",
        "release": c.release(),
        "base": c.base,
        "review": review_digest,
        "private_relay_to_public": leaked,
        "technical_checks_passed": not leaked,
        "authorized": False,
        "eligible": False,
        "dispatch": False,
        "blocker": "private_relay_to_public" if leaked else "owner_authorization",
        "outbound": 0,
    }


def main(args):
    if not args:
        return {"status": "disabled", "outbound": 0}
    require(not sys.flags.optimize)
    if args == ["--live"]:
        return c.launch()
    with offline():
        if args == ["--verify"]:
            return c.verify()
        if args == ["--privacy"]:
            return c.privacy.report(include_baseline=True)
        if args == ["--preflight"]:
            c.preflight()
            return compare()
        if args == ["--history"]:
            c.preflight()

            def check(day, reset, answers):
                from .branch import run, signature

                class Frozen(Exception):
                    pass

                def capture(t, packet):
                    require(t == 1300)
                    exc = Frozen()
                    exc.value = signature(packet)
                    raise exc

                marks = []
                for _ in range(2):
                    try:
                        run(day, reset, answers, capture, None)
                    except Frozen as exc:
                        marks.append(exc.value)
                require(len(marks) == 2 and marks[0] == marks[1])
                return {
                    "status": "verified",
                    "stage": "P3.4B-2C-4D-R",
                    "minute": 1300,
                    "actors": list(c.b.actors),
                    "point_1299": c.b.HANDOFF["point_1299"],
                    "outbound": 0,
                }

            return c.b.history(check, handoff=c.b.HANDOFF)
        if args == ["--rehearse"]:
            c.preflight()
            return {
                "mode": "synthetic",
                "stage": "P3.4B-2C-4D-R",
                "outbound": 0,
                "paid": 0,
                "cases": c.b.history(practice, handoff=c.b.HANDOFF),
            }
        if args == ["--replay"]:
            c.preflight()
            report = c.b.history(
                lambda *args: practice(*args, names=["ordinary", "relay"]),
                handoff=c.b.HANDOFF,
            )
            return {
                "status": "matched",
                "stage": "P3.4B-2C-4D-R",
                "outbound": 0,
                "digest": digest(report),
            }
        raise ValueError


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        print(json.dumps(main(sys.argv[1:]), ensure_ascii=False, indent=2))
    except (FileNotFoundError, c.b.h.audit.j.Incomplete):
        print(
            '{"status":"incomplete","eligible":false,"authorized":false,"dispatch":false}'
        )
        sys.exit(2)
    except Exception:  # noqa: BLE001 - never echo owner input or transcript
        print(
            '{"status":"failed","eligible":false,"authorized":false,"dispatch":false}'
        )
        sys.exit(1)
