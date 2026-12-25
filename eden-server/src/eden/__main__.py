import argparse
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from .config import Config, load
from .engine import Engine
from .metrics import summarize
from .persistence import Store
from .scenario import exercise
from .world import check, create


def main() -> None:
    if sys.argv[1:2] == ["deepseek-pilot"]:
        from .pilot_local import cli

        return cli(sys.argv[2:])
    if sys.argv[1:2] == ["deepseek-key-check"]:
        from .core import Conflict
        from .deepseek import credential

        try:
            if len(sys.argv) != 2:
                raise Conflict()
            credential()
        except LookupError:
            print("未配置")
            raise SystemExit(2) from None
        except Conflict:
            print("格式不符合本地要求")
            raise SystemExit(1) from None
        print("本地格式通过，未联网验证")
        raise SystemExit(0)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--config", type=Path, default=os.getenv("EDEN_CONFIG", "configs")
    )
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("init").add_argument("--life", action="store_true")
    for name in ("serve", "validate"):
        subs.add_parser(name)
    for mode in ("life", "social"):
        life = subs.add_parser(mode)
        life.add_argument("--days", type=int, default=7)
        life.add_argument("--seed", type=int)
        life.add_argument("--db", type=Path)
        life.add_argument("--trace", type=Path)
    sim = subs.add_parser("simulate")
    sim.add_argument("--days", type=int)
    sim.add_argument("--seed", type=int)
    subs.add_parser("snapshot").add_argument("operation", choices=["list"])
    restore = subs.add_parser("restore")
    restore.add_argument("--source-run")
    restore.add_argument("--snapshot-id", default="latest")
    smoke = subs.add_parser("deepseek-smoke")
    modes = smoke.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--paid", action="store_true")
    smoke.add_argument("--max-microyuan", type=int)
    smoke.add_argument("--max-attempts", type=int)
    smoke.add_argument("--experiment")
    args = parser.parse_args()
    try:
        if args.action == "deepseek-smoke":
            from .smoke import main as smoke_main

            print(json.dumps(smoke_main(args), ensure_ascii=False))
            return
        c = load(args.config)
        match args.action:
            case "validate":
                check(create(c))
                print("配置有效", c.digest())
                return
            case "serve":
                import uvicorn

                from .api import app_for

                uvicorn.run(app_for(c), host=c.server.host, port=c.server.port)
                return
            case "snapshot":
                for row in Store(c.database.path).snapshots():
                    print(row)
                return
            case "simulate" | "life" | "social":
                if args.days is not None:
                    c.simulation.duration_days = args.days
                if args.seed is not None:
                    c.simulation.seed = args.seed
                c = Config.model_validate(c.model_dump())
        start = time.perf_counter()
        if args.action in ("life", "social"):
            with TemporaryDirectory() as tmp:
                c.database.path = str(args.db or Path(tmp) / "life.db")
                engine = Engine(c)
                engine.execute("create")
                engine.execute("start")
                engine.execute(args.action)
                engine.execute("advance", target=engine.limit)
                elapsed = time.perf_counter() - start
                report = summarize(engine, c.simulation.start, args.days, args.trace)
                print(
                    json.dumps(
                        dict(report, seconds=round(elapsed, 4)), ensure_ascii=False
                    )
                )
                return
        engine = Engine(c)
        if args.action == "restore":
            engine.execute(
                "restore", snapshot_id=args.snapshot_id, source_run=args.source_run
            )
        else:
            engine.execute("create")
            if args.action == "init" and args.life:
                engine.execute("life")
            if args.action == "simulate":
                engine.execute("start")
                exercise(engine, c.simulation.duration_days)
            if (
                engine.state.current_time
                != engine.state.next_save - c.simulation.auto_save_interval_minutes
                or args.action == "init"
            ):
                engine.execute("snapshot")
        s = engine.state
        print(
            s.run_id,
            s.simulation_status,
            s.current_time,
            len(s.residents),
            len(s.rooms),
            f"{time.perf_counter() - start:.3f}s",
        )
        print(
            engine.store.query(
                "SELECT kind,count(*) AS n FROM events WHERE run_id=? GROUP BY kind",
                (s.run_id,),
            )
        )
        print("快照", len(engine.store.snapshots(s.run_id)))
    except (ValueError, KeyError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
