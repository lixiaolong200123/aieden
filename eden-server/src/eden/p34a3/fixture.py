"""Artificial talk at 912 for portable, nonhistorical tests only."""

import json
from contextlib import closing

import httpx

from ..decisions import reference
from ..p34a2_budget import GroupStage
from ..p34a2_fixture import Fixture
from ..p34a2_route import GROUPS
from ..p34a_run import run
from ..pilot import require, synthetic
from .history import R, S, Snapshot


def artificial(req):
    d = json.loads(json.loads(req.content)["messages"][1]["content"])
    groups = d["options"]
    if d["minute"] == 912 and d["self"]["name"] == "周言":
        n = next(i for i, v in groups["talk"] if v["peer"] == reference(S, R))
    else:
        n = next(
            groups[k][0][0]
            for k in ["accept", "withdraw", "continue", *groups]
            if k in groups
        )
    packet = synthetic(req).json()
    packet["choices"][0]["message"]["content"] = json.dumps({"pick": n})
    return httpx.Response(200, json=packet)


def sample(path):
    path.mkdir()
    stage = GroupStage(path / "sim.sqlite3", "G3")
    with closing(stage.db):
        a = Fixture(stage, GROUPS["G3"], "artificial", "continue")
        a.transport = httpx.MockTransport(artificial)
        data, ev = run(path / "world", a)
        require(data["end"] == 1860 and not a.outbound)
    return Snapshot(path / "base", {"record": data, "events": ev}, 913)
