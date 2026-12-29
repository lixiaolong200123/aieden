import argparse
import json
import logging
import os
import sys

from . import audit as a
from .journal import Failure, Incomplete


def cli(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--synthetic", action="store_true")
    for option in ("audit", "write-recovery", "verify-recovery"):
        group.add_argument("--" + option, choices=["B"])
    if not argv:
        return parser.print_help()
    args = parser.parse_args(argv)
    if args.synthetic:
        from .synthetic import check

        return check()
    progress = dict(step="inventory", **a.ZERO)
    try:
        if sys.flags.optimize:
            raise Failure("optimized execution")
        public, proof = a.audit(progress)
        a.public_check(public)
        if args.write_recovery or args.verify_recovery:
            progress["step"] = "private attestation"
            with a.j.locked() as (_, inventory):
                if (
                    proof["inventory"] != inventory
                    or proof["source"] != a.fingerprint()
                ):
                    raise Failure("inventory or tool changed")
                a.attest(a.PROOF, proof, bool(args.write_recovery))
        return public
    except Exception as exc:  # noqa: BLE001 - never echo private exceptions
        progress["recovery_status"] = (
            "incomplete"
            if isinstance(exc, (Incomplete, FileNotFoundError))
            else "failed"
        )
        progress["diagnostic"] = (
            str(exc) if isinstance(exc, Failure) else type(exc).__name__
        )
        print(json.dumps(progress))
        raise SystemExit(1) from None


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    result = cli(sys.argv[1:])
    if result:
        print(json.dumps(result, ensure_ascii=False, indent=2))
