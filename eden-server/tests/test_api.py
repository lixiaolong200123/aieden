import asyncio
import json
import time
from pathlib import Path

import jsonschema
import pytest
from eden.api import Controller, app_for
from eden.protocol import Snapshot, wire
from fastapi.testclient import TestClient

P = "/api/v1"
WS = "/ws/v1/world"


@pytest.fixture
def client(cfg):
    cfg.server.debug = True
    with TestClient(app_for(cfg)) as c:
        assert c.post(P + "/world/create").status_code == 201
        yield c


def test_04_05_realtime(client):
    def now():
        return client.get(P + "/world/time").json()["absolute_minute"]

    client.post(P + "/simulation/speed", json={"speed": 25})
    assert client.post(P + "/simulation/start").is_success
    assert client.post(P + "/simulation/start").status_code == 409
    time.sleep(0.15)
    client.post(P + "/simulation/pause")
    paused = now()
    time.sleep(0.15)
    assert now() == paused > 420
    client.post(P + "/simulation/resume")
    time.sleep(0.15)
    assert now() > paused


def test_23_http(client):
    s = client.get(P + "/world/state").json()
    assert len(s["payload"]["residents"]) == 12
    assert "personality" not in str(s) and "attachment" not in str(s)
    for path in [
        "health",
        "residents",
        "residents/A01",
        "rooms",
        "rooms/STUDY",
        "resources",
        "events",
        "snapshots",
    ]:
        assert client.get(P + "/" + path).is_success
    save = client.post(P + "/snapshots").json()
    client.post(P + "/simulation/step")
    assert len(client.get(P + "/events?start=421&end=421&limit=1&offset=0").json()) == 1
    restored = client.post(P + "/snapshots/" + save["snapshot_id"] + "/restore").json()
    assert restored["simulation_minute"] == 420 and restored["run_id"] != s["run_id"]


def test_24_invalid(client):
    for value in [0, -1, True, "1", 1.1]:
        r = client.post(P + "/simulation/advance", json={"minutes": value})
        assert r.status_code == 422 and set(r.json()) == {"code", "detail"}
    assert client.get(P + "/rooms/x").status_code == 404
    assert client.post(P + "/simulation/resume").status_code == 409
    assert client.post(P + "/snapshots/x/restore").status_code == 404


def test_25_snapshot(client):
    with client.websocket_connect(WS) as ws:
        msg = wire.validate_json(ws.receive_text())
        assert isinstance(msg, Snapshot) and len(msg.payload.rooms) == 17
        ws.send_json({"command": "step"})
        assert ws.receive_json()["message_type"] == "ERROR"
        assert client.get(P + "/world/time").json()["absolute_minute"] == 420


def test_26_movement(client):
    with client.websocket_connect(WS) as ws:
        seq = ws.receive_json()["sequence"]
        assert client.post(
            P + "/debug/move", json={"actors": ["A01"], "room": "LIVING_ROOM"}
        ).is_success
        msg = ws.receive_json()
        assert (
            msg["event_type"] == "RESIDENT_MOVE_STARTED" and msg["sequence"] == seq + 1
        )
        assert ws.receive_json()["message_type"] == "SIMULATION_STATUS"
        client.post(P + "/simulation/step")
        assert ws.receive_json()["event_type"] == "RESIDENT_MOVE_COMPLETED"
    with client.websocket_connect(WS) as ws:
        assert ws.receive_json()["payload"]["rooms"]["LIVING_ROOM"]["occupants"] == [
            "A01"
        ]


def test_27_disconnect(client):
    with client.websocket_connect(WS) as ws:
        ws.receive_json()
    client.post(P + "/simulation/speed", json={"speed": 20})
    client.post(P + "/simulation/start")
    time.sleep(0.2)
    assert client.get(P + "/world/time").json()["absolute_minute"] > 420


def test_28_multiple(client):
    with client.websocket_connect(WS) as a, client.websocket_connect(WS) as b:
        assert a.receive_json() == b.receive_json()
        client.post(P + "/simulation/step")
        assert a.receive_json() == b.receive_json()
        assert client.get(P + "/world/time").json()["absolute_minute"] == 421


@pytest.mark.asyncio
async def test_backpressure(cfg):
    ctrl = Controller(cfg)
    q = asyncio.Queue(2)
    ctrl.clients.add(q)
    ctrl.command("create")
    ctrl.command("advance", minutes=1440)
    assert q.qsize() == 1 and (await q.get()).simulation_minute == 1860


def test_default_debug(cfg):
    with TestClient(app_for(cfg)) as c:
        assert c.post(P + "/debug/move").status_code == 404
        assert len(c.get("/openapi.json").json()["paths"]) == 18


def test_examples():
    shared = Path(__file__).resolve().parents[2] / "shared"
    schema = json.loads((shared / "schemas/world.json").read_text(encoding="utf8"))
    files = list((shared / "examples").glob("*.json"))
    assert len(files) == 6
    for f in files:
        raw = f.read_text(encoding="utf8")
        assert wire.validate_json(raw).message_type == f.stem
        jsonschema.validate(json.loads(raw), schema)
