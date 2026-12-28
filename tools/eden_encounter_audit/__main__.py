import argparse
import json
import os

from .history import ROOT, guarded, history, read, require


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic", action="store_true")
    mode.add_argument("--history", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    with guarded():
        public = read(ROOT / "reports/p34b2b-r/experiment-b.json")
        require(
            len(public["decisions"]) == public["comparison"]["B"]["请求"]
            and sum(b - a for a, b, _ in public["ordinary_co_presence_A02_A03"])
            == public["comparison"]["B"]["居民对"]["A02A03"][1]
        )
        if args.synthetic:
            from .synthetic import run

            print(json.dumps(run(), ensure_ascii=False, sort_keys=True))
            return
        try:
            result = history()
        except FileNotFoundError:
            print(
                json.dumps(
                    {
                        "verified": False,
                        "public_checked": True,
                        "missing": "private evidence",
                    }
                )
            )
            raise SystemExit(3) from None
        output = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        if args.write:
            from .report import publish

            publish(result, output)
        else:
            print(output, end="")


if __name__ == "__main__":
    main()
