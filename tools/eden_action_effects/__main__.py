"""Single threaded, no output paths, network, credentials or provider inputs."""

import json
import logging
import os
import sys

from .history import audit, public
from .projection import Unsupported
from .report import build
from .review import review
from .synthetic import run


def cli(argv):
    try:
        if sys.flags.optimize or argv not in (["--history"], ["--synthetic"]):
            return 2, dict(status="invalid_arguments", **audit.status())
        if argv == ["--synthetic"]:
            return 0, dict(**audit.status(), **run())
        old = public()
        menus = {
            a: {n: values for n, *values in menu} for a, menu in old["menus"].items()
        }
        review(old["cells"], menus)
        try:
            return 0, build()
        except (audit.j.Incomplete, FileNotFoundError):
            return 2, dict(
                status="incomplete",
                scope="public_only",
                published_cells=88,
                **audit.status(),
            )
    except Unsupported:
        return 1, dict(status="unsupported", **audit.status())
    except Exception:  # noqa: BLE001 - no private exception text in offline output
        return 1, dict(status="failed", **audit.status())


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    code, summary = cli(sys.argv[1:])
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(code)
