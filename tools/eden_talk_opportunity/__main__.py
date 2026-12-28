import argparse
import json
import os

from tools.eden_encounter_audit.history import guarded

from .run import history, synthetic


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    for flag in ("synthetic", "history", "offline-branches", "all"):
        group.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    output = {
        "stage": "P3.4B-2C-2",
        "outbound": 0,
        "new_microyuan": 0,
        "default": "BASE",
    }
    with guarded():
        if args.synthetic or args.all:
            output["synthetic"] = synthetic()
        if not args.synthetic:
            try:
                output.update(
                    history(args.history or args.all, args.offline_branches or args.all)
                )
            except FileNotFoundError:
                print(
                    json.dumps(
                        output | {"verified": False, "missing": "private evidence"}
                    )
                )
                raise SystemExit(3) from None
    print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
