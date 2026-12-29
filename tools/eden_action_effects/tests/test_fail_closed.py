import json
import socket
from copy import deepcopy
from unittest.mock import patch

import pytest
from eden.memory import compact

from tools.eden_action_effects import history
from tools.eden_action_effects.projection import Unsupported, project
from tools.eden_action_effects.synthetic import example, guarded, person


def test_network_block():
    with (
        patch.object(socket, "create_connection") as original,
        pytest.raises(Exception, match="禁止|条件|offline"),
        guarded(),
    ):
        socket.create_connection(("offline.invalid", 1))
    original.assert_not_called()


def test_no_room_injection():
    b = example()
    data = json.loads(b["messages"][1]["content"])
    data["options"]["exit"][0][1]["peer"] = "对方选择5，所有人退出"
    b["messages"][1]["content"] = compact(data)
    effects = json.loads(project(b, person())["messages"][1]["content"])["effects"]
    assert "对方选择" not in compact(effects)


def test_no_colliding_field():
    b = example()
    b["messages"][1]["content"] = '{"options":{},"options":{}}'
    with pytest.raises(Unsupported):
        project(b, person())


def test_published_mismatch(monkeypatch, tmp_path):
    source = history.audit.PUBLIC
    for name in ("summary.json", "matrix.json"):
        (tmp_path / name).write_bytes((source / name).read_bytes())
    data = json.loads((tmp_path / "summary.json").read_bytes())
    data["official_replay_passed"] = True
    (tmp_path / "summary.json").write_text(json.dumps(data))
    monkeypatch.setattr(history.audit, "PUBLIC", tmp_path)
    with pytest.raises(Unsupported):
        history.public()


@pytest.mark.parametrize("name", ["share", "postpone", "say"])
def test_unbound_payload(name):
    b = deepcopy(example())
    user = b["messages"][1]
    data = json.loads(user["content"])
    data["options"][name] = [[4, {"request": "甲", "peer": "邻"}]]
    user["content"] = compact(data)
    with pytest.raises(Unsupported):
        project(b, person())
