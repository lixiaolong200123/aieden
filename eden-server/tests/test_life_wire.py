import json
from pathlib import Path

import jsonschema
from eden.api import app_for
from eden.engine import Engine
from eden.protocol import wire
from fastapi.testclient import TestClient

WS = "/ws/v1/world"
P = "/api/v1"


def apply(view, e):
    kind = e["event_type"]
    a = e["actor_id"]
    target = e["target_id"]
    if not a:
        return
    f = view["residents"][a]["physical"]
    if kind == "RESIDENT_MOVE_STARTED":
        view["rooms"][f["location_id"]]["occupants"].remove(a)
        f.update(
            location_id=None,
            destination_id=target,
            movement_state="moving",
            current_activity="move",
        )
    elif kind == "RESIDENT_MOVE_COMPLETED":
        view["rooms"][target]["occupants"].append(a)
        f.update(
            location_id=target,
            destination_id=None,
            movement_state="idle",
            current_activity="idle",
        )
    elif kind == "ACTIVITY_STARTED":
        f["current_activity"] = e["payload"]["activity"]
    elif kind in ("ACTIVITY_ENDED", "ACTIVITY_INTERRUPTED"):
        f["current_activity"] = "idle"
    elif kind == "RESOURCE_ACQUIRED":
        r = view["resources"][target]
        r["holders"].append(a)
        r["acquired_at"][a] = e["scheduled_minute"]
        r["release_at"][a] = e["payload"]["release_at"]
    elif kind == "RESOURCE_RELEASED":
        r = view["resources"][target]
        r["holders"].remove(a)
        del r["acquired_at"][a], r["release_at"][a]


def test_full_wire(cfg):
    cfg.server.queue_limit = 3000
    marker = "private-token-for-A02"
    cfg.residents[1].identity.occupation = marker
    e = Engine(cfg)
    e.execute("create")
    e.execute("life")
    e.execute("remind", actor="A01", minute=421)
    with TestClient(app_for(cfg)) as client:
        with client.websocket_connect(WS) as ws:
            initial = ws.receive_json()
            seq = initial["sequence"]
            view = initial["payload"]
            final = client.post(P + "/simulation/advance", json={"minutes": 700}).json()
            assert final["sequence"] > seq + 100
            while True:
                m = ws.receive_json()
                assert marker not in str(m)
                if m["message_type"] == "TIME_SYNC":
                    view["time"] = m["payload"]
                    assert m["sequence"] == seq
                    break
                seq += 1
                assert m["sequence"] == seq == m["payload"]["sequence_number"]
                apply(view, m["payload"])
            assert view == final["payload"] and seq == final["sequence"]
        for path in (
            "/world/state",
            "/snapshots",
            "/events?limit=1000",
            "/residents/A02",
            "/residents",
        ):
            raw = client.get(P + path).text
            assert marker not in raw and "reasons" not in raw and "recent" not in raw
        with client.websocket_connect(WS) as ws:
            assert ws.receive_json() == final
        assert (
            e.store.query("SELECT count(*) n FROM private_log WHERE kind='decide'")[0][
                "n"
            ]
            > 0
        )


def test_slow(cfg):
    cfg.server.queue_limit = 2
    engine = Engine(cfg)
    engine.execute("create")
    engine.execute("life")
    with TestClient(app_for(cfg)) as client, client.websocket_connect(WS) as ws:
        before = ws.receive_json()
        final = client.post(P + "/simulation/advance", json={"minutes": 200}).json()
        assert final["sequence"] > before["sequence"] + 2 and ws.receive_json() == final


def test_sample():
    shared = Path(__file__).resolve().parents[2] / "shared"
    schema = json.loads((shared / "schemas/world.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)
    messages = json.loads((shared / "examples/activity/reading.json").read_text())
    for m in messages:
        validator.validate(m)
        wire.validate_python(m)
    assert {m["event_type"] for m in messages} >= {
        "ACTIVITY_STARTED",
        "ACTIVITY_INTERRUPTED",
        "ACTIVITY_ENDED",
    }
