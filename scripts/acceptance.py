"""在独立数据库中复验 P1，真实网络仅访问回环地址。"""

import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import mkdtemp

import httpx
import uvicorn
import yaml
from eden.api import app_for
from eden.config import load
from eden.engine import Engine
from eden.protocol import wire
from eden.scenario import exercise
from eden.world import check
from websockets.sync.client import connect
from ws_client import observe


def cli(folder: Path, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "eden", "--config", str(folder), *args], check=True
    )


def business(e: Engine) -> list:
    return [
        v.model_dump(exclude={"event_id", "sequence_number", "world_version"})
        for v in e.store.history(e.state.run_id, limit=100000)
        if v.category == "business"
    ]


def normalized(e: Engine) -> dict:
    return e.state.model_dump(
        exclude={"world_id", "run_id", "event_sequence", "world_version"}
    )


def network(folder: Path) -> dict:
    cfg = load(folder)
    cfg.server.debug = True
    cfg.server.heartbeat_seconds = 1
    cfg.database.path = str(folder / "network.db")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app_for(cfg), log_level="error", ws="websockets-sansio")
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.02)
            assert server.started
            url = f"ws://127.0.0.1:{port}/ws/v1/world"
            results = []
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/v1/", trust_env=False
            ) as client:

                def request(
                    path: str,
                    code: int = 200,
                    body: dict | None = None,
                    post: bool = True,
                ):
                    r = client.post(path, json=body) if post else client.get(path)
                    assert r.status_code == code, (path, r.text)
                    results.append([path, code])
                    return r.json()

                request("health", post=False)
                request("world/create", 201)
                assert (
                    len(request("world/state", post=False)["payload"]["residents"])
                    == 12
                )
                request("simulation/advance", 422, {"minutes": -1})
                with connect(url, proxy=None) as a, connect(url, proxy=None) as b:
                    messages = []

                    def both():
                        x, y = [wire.validate_json(ws.recv(timeout=4)) for ws in (a, b)]
                        assert x == y
                        messages.append(getattr(x, "event_type", x.message_type))
                        return x

                    first = both()
                    assert first.message_type == "WORLD_SNAPSHOT"
                    request(
                        "debug/move", body={"actors": ["A01"], "room": "LIVING_ROOM"}
                    )
                    assert both().sequence == first.sequence + 1
                    both()
                    request("simulation/step")
                    assert both().sequence == first.sequence + 2
                    both()
                    both()
                    assert messages == [
                        "WORLD_SNAPSHOT",
                        "RESIDENT_MOVE_STARTED",
                        "SIMULATION_STATUS",
                        "RESIDENT_MOVE_COMPLETED",
                        "TIME_ADVANCED",
                        "TIME_SYNC",
                    ]
                request("simulation/speed", body={"speed": 20})
                request("simulation/start")
                request("simulation/start", 409)
                time.sleep(0.25)
                assert request("simulation/pause")["simulation_minute"] > 421
                observe(url, 2)
                request(
                    "debug/resource/acquire",
                    body={"actors": ["A01"], "resource": "TV", "duration": 3},
                )
                request(
                    "debug/resource/release", body={"actor": "A01", "resource": "TV"}
                )
                sid = request("snapshots", 201)["snapshot_id"]
                request(f"snapshots/{sid}/restore")
            return {"http": results, "ws_pair": messages}
        finally:
            server.should_exit = True
            thread.join(5)


def main() -> None:
    Path("data").mkdir(exist_ok=True)
    folder = Path(mkdtemp(dir="data", prefix="p1-"))
    for name in Path("configs").glob("*.yaml"):
        (folder / name.name).write_bytes(name.read_bytes())
    path = folder / "simulation.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf8"))
    doc["database"]["path"] = str(folder / "experiment.db")
    path.write_text(yaml.safe_dump(doc), encoding="utf8")
    cfg = load(folder)
    report = {}
    for days in (0, 7, 30, 100):
        start = time.perf_counter()
        if days:
            cli(folder, "simulate", "--days", str(days), "--seed", "1")
        else:
            cli(folder, "init")
        elapsed = time.perf_counter() - start
        engine = Engine(cfg, reopen=True)
        s = engine.state
        check(s)
        assert s.current_time == 420 + days * 1440
        store = engine.store
        counts = {
            table: store.query(
                f"SELECT count(*) n FROM {table} WHERE run_id=?", (s.run_id,)
            )[0]["n"]
            for table in (
                "events",
                "world_snapshots",
                "residents",
                "rooms",
                "resources",
            )
        }
        stats = {
            v["kind"]: v["n"]
            for v in store.query(
                "SELECT kind,count(*) n FROM events WHERE run_id=? GROUP BY kind",
                (s.run_id,),
            )
        }
        assert counts["residents"] == 12 and counts["rooms"] == 17
        if days:
            assert (
                stats["RESIDENT_MOVE_COMPLETED"] == 24 * days
                and stats["RESOURCE_CONFLICT"] == 11 * days
                and stats["RESOURCE_REQUESTED"] == 12 * days
                and stats["RESOURCE_RELEASED"] == days
            )
            assert counts["world_snapshots"] == 24 * days
        report[str(days)] = {
            "run": s.run_id,
            "seconds": round(elapsed, 4),
            "minute": s.current_time,
            **counts,
            "stats": stats,
        }
        if days == 7:
            reference = normalized(engine), business(engine)
    cfg.simulation.duration_days = 7
    fork = Engine(cfg)
    start = time.perf_counter()
    fork.execute("create")
    fork.execute("start")
    exercise(fork, 3)
    fork.execute("snapshot")
    sid = fork.store.snapshots()[0]["snapshot_id"]
    prefix = business(fork)
    cli(folder, "restore", "--snapshot-id", sid)
    resumed = Engine(cfg, reopen=True)
    exercise(resumed, 4)
    elapsed = time.perf_counter() - start
    joined = prefix + business(resumed)
    assert reference == (normalized(resumed), joined)
    report["split"] = {
        "business": len(joined),
        "seconds": round(elapsed, 4),
        "parent": fork.state.run_id,
        "child": resumed.state.run_id,
    }
    report["integrity"] = store.query("PRAGMA integrity_check")
    assert report["integrity"] == [{"integrity_check": "ok"}] and not store.query(
        "PRAGMA foreign_key_check"
    )
    report["network"] = network(folder)
    (folder / "results.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(folder)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
