"""Six isolated social trials. No persistent database or model connection."""

import argparse
import json
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from eden.config import load
from eden.engine import Engine
from eden.metrics import summarize
from eden.world import check

root = Path(__file__).resolve().parents[1]


def trial(days, seed, inspect_run=None):
    cfg = load(root / "configs")
    with TemporaryDirectory() as tmp:
        cfg.database.path = str(Path(tmp) / "trial.db")
        cfg.simulation.seed = seed
        cfg.simulation.duration_days = days
        e = Engine(cfg)
        start = perf_counter()
        e.execute("create")
        e.execute("start")
        e.execute("social")
        e.execute("advance", target=e.limit)
        elapsed = perf_counter() - start
        s = e.state
        check(s, cfg.simulation.physiology)
        assert e.store.load()[0] == s and s.current_time == e.limit
        data = summarize(e, cfg.simulation.start, days)
        assert (
            data["integrity"] == [{"integrity_check": "ok"}]
            and not data["foreign_keys"]
        )
        assert len(data["people"]) == 12
        assert data["events"] == s.event_sequence
        assert data["social"]["opportunities"] <= days * 12 * len(
            cfg.simulation.social.windows
        )
        for a, p in data["people"].items():
            assert (
                p["meals"] >= 2 * days and p["sleep"] >= 360 * days and p["free"] > 0
            ), (a, p)
            assert (
                p["moves"] >= days and p["meal_gap"] < 1440 and p["longest_stay"] < 1440
            ), (a, p)
            assert data["social"]["max_wait"][a] < 1440
        assert data["cost_yuan"] == data["api_calls"] == 0
        if inspect_run:
            inspect_run(e, data)
        data["seconds"] = round(elapsed, 4)
        print(days, seed, data["seconds"], data["digest"], flush=True)
        return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=root / "docs")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    attempts = []

    def deny(*args, **kwargs):
        attempts.append(1)
        raise AssertionError("offline only")

    socket.socket.connect = socket.socket.connect_ex = deny
    runs = []
    for days in (7, 30):
        first, again, different = [trial(days, i) for i in (1, 1, 2)]
        assert all(
            first[k] == again[k] for k in first if k not in ("seconds", "run_id")
        )
        assert first["digest"] != different["digest"]
        runs.extend([first, again, different])
    assert not attempts
    (args.output_dir / "p2-3-results.json").write_text(
        json.dumps(
            {"python": sys.version, "network_attempts": len(attempts), "runs": runs},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
