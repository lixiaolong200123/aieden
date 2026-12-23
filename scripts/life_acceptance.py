"""Repeat the isolated P2 runs with a network tripwire."""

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
docs = root / "docs"
connections = []


def deny(*args, **kwargs):
    connections.append(1)
    raise AssertionError("offline only")


def trial(days, seed, trace):
    with TemporaryDirectory() as tmp:
        cfg = load(root / "configs")
        cfg.database.path = str(Path(tmp) / "life.sqlite")
        cfg.simulation.duration_days = days
        cfg.simulation.seed = seed
        t = perf_counter()
        engine = Engine(cfg)
        engine.execute("create")
        engine.execute("start")
        engine.execute("life")
        engine.execute("advance", target=engine.limit)
        elapsed = perf_counter() - t
        check(engine.state)
        data = summarize(engine, cfg.simulation.start, days, trace)
        assert (
            data["integrity"] == [{"integrity_check": "ok"}]
            and not data["foreign_keys"]
        )
        assert len(data["people"]) == 12
        for person in data["people"].values():
            assert person["meals"] >= 2 * days and person["sleep"] >= 360 * days
            assert person["moves"] >= days and person["free"] > 0
            assert person["longest_stay"] < 1440 and person["meal_gap"] < 1440
        data["seconds"] = round(elapsed, 4)
        print(days, seed, elapsed, data["digest"], flush=True)
        return data


if __name__ == "__main__":
    socket.socket.connect = socket.socket.connect_ex = deny
    results = []
    for days in (7, 30):
        first = trial(days, 1, docs / "p2-A01.jsonl" if days == 7 else None)
        again = trial(days, 1, None)
        different = trial(days, 2, None)
        assert first["digest"] != different["digest"]
        assert all(
            first[k] == again[k] for k in first if k not in ("run_id", "seconds")
        )
        results.extend([first, again, different])
    assert not connections
    (docs / "p2-results.json").write_text(
        json.dumps(
            {
                "python": sys.version,
                "network_attempts": len(connections),
                "runs": results,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf8",
    )
