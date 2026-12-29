"""Use the complete historical fixture only where local evidence is available."""

import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from eden.memory import compact

from tools.eden_action_effects import history as h
from tools.eden_action_effects.__main__ import cli
from tools.eden_action_effects.projection import (
    Unsupported,
    explain,
    project,
    schedule,
)
from tools.eden_action_effects.review import review
from tools.eden_action_effects.synthetic import example, person


def test_history_when_available():
    if h.audit.recovery.control.fresh() or not h.audit.PROOF.exists():
        assert cli(["--history"])[0] == 2
        return
    from tools.eden_action_effects.report import build

    d = build()
    cells = d.pop("cells")
    assert len(cells) == 88 and sum(x["heard"] for x in cells) == 6
    assert sum(x["next_batch"] for x in cells) == 6
    assert d["fits"]
    assert (
        d["quotes"]["batch"]["V1"]["estimated_cost"]["delta"]
        == 4 * d["quotes"]["batch"]["V1"]["wire_bytes"]["delta"]
    )
    assert d["outbound"] == 0
    assert not d["official_replay_passed"] and not d["original_seal_verified"]
    released = h.audit.ROOT / "reports" / "p34b2c4b"
    assert d == json.loads((released / "summary.json").read_bytes())
    assert cells == json.loads((released / "matrix.json").read_bytes())


def test_patch_cleanup(monkeypatch):
    before = h.audit.grid
    monkeypatch.setattr(h.audit.recovery.control, "fresh", lambda: False)
    monkeypatch.setattr(
        h.audit.recovery.control, "directory", lambda: Path(__file__).parent
    )
    old = h.audit.PROOF
    monkeypatch.setattr(h.audit, "PROOF", Path(__file__))
    with (
        patch.object(h.audit, "history", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        h.history()
    assert h.audit.grid is before
    monkeypatch.setattr(h.audit, "PROOF", old)


def test_invalid_binding():
    b = example()
    me = person()
    raw = json.loads(b["messages"][1]["content"])
    raw["options"]["exit"][0][1]["request"] = "elsewhere"
    b["messages"][1]["content"] = compact(raw)
    with pytest.raises(Unsupported):
        project(b, me)


def test_hidden_independence():
    b = example()
    snapshot = deepcopy(b)
    me = person()

    def resident(world):
        return project(world["self"], me)

    world = {
        "self": b,
        "other": {"pick": 1, "memory": "other", "claim": True},
        "future": [2],
    }
    before = resident(world)
    world.update(other={"pick": 3, "memory": "changed", "claim": False}, future=[])
    assert resident(world) == before and b == snapshot
    assert project(b, replace(me, cooldown={"unrelated": 300})) == before


def test_schedule_variants():
    me = person()
    task = me.plan[0].model_copy(update={"latest": 300, "resource": "DESK"})
    assert schedule(me, "postpone", task)[1] == 0
    assert "申请失败" in explain(me, "postpone", task)
    assert schedule(me, "replace", task) == (task, 0)
    assert schedule(me, "abandon", None)[1] == 60
    assert "系统安排" in explain(me, "abandon")
    assert "主动等待" not in explain(me, "abandon")
    assert (
        schedule(
            replace(me, plan=(me.plan[-1].model_copy(update={"latest": 95}),)),
            "wait",
            None,
        )[1]
        == 60
    )
    with pytest.raises(Unsupported):
        schedule(replace(me, plan=()), "wait", None)


@pytest.mark.parametrize(
    "field,value",
    [
        ("rotation", None),
        ("heard", []),
        ("end", None),
        ("next_request", None),
        ("adopted", []),
    ],
)
def test_independent_review(field, value):
    prior = h.public()
    menu = {a: {n: f for n, *f in m} for a, m in prior["menus"].items()}
    cell = next(
        x
        for x in prior["cells"]
        if x["picks"] == ([11, 5] if field == "end" else [6, 2])
    )
    cell[field] = value
    with pytest.raises(Unsupported):
        review(prior["cells"], menu)
