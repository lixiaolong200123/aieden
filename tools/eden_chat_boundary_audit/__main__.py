import argparse
import json
import logging
import os
import sys

from .audit import history, j, published, status, summary
from .synthetic import check


def cli(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    options = parser.add_mutually_exclusive_group(required=True)
    for name in ("synthetic", "history", "matrix"):
        options.add_argument("--" + name, action="store_true")
    args = parser.parse_args(argv)
    try:
        if sys.flags.optimize:
            raise ValueError
        if args.synthetic:
            return dict(**status(), cases=check())
        data = history()
        return data if args.matrix else summary(data)
    except (j.Incomplete, FileNotFoundError):
        prior = published()
        print(
            json.dumps(
                dict(
                    status="incomplete",
                    missing="local originals or observation",
                    published_rows=prior["rows"],
                    **status(),
                )
            )
        )
        raise SystemExit(2) from None
    except Exception as exc:  # noqa: BLE001 - only publish the exception type
        print(json.dumps(dict(status="failed", error=type(exc).__name__, **status())))
        raise SystemExit(1) from None


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    print(json.dumps(cli(sys.argv[1:]), ensure_ascii=False, indent=2))
