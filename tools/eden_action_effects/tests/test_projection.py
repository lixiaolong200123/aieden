import json
import socket
from copy import deepcopy
from dataclasses import replace
from random import Random

import pytest
from eden.memory import compact

from tools.eden_action_effects import __main__ as main
from tools.eden_action_effects.history import audit, public
from tools.eden_action_effects.projection import (
    Unsupported,
    explain,
    project,
    rows,
    schedule,
    validate,
)
from tools.eden_action_effects.review import review, verify
from tools.eden_action_effects.synthetic import example, guarded, person


def data(body):
    return json.loads(body["messages"][1]["content"])


def modified(body, **kw):
    copy = deepcopy(body)
    copy["messages"][1]["content"] = compact(data(copy) | kw)
    return copy


@pytest.mark.parametrize(
    "kwargs", [{"enabled": False}, {"kind": "plan"}, {"kind": "other"}]
)
def test_bypass(kwargs):
    b = example()
    assert project(b, person(), **kwargs) is b
    assert project(b) is b
    for group in ({"wait": [[1, {}]]}, {"accept": [[1, {}]]}):
        pending = modified(b, options=group)
        assert project(pending, person()) is pending


def test_privacy_shuffle():
    b = example()
    me = person()
    original = compact(b)
    v = project(b, me)
    ref = data(v)["effects"]
    assert compact(v) == compact(project(b, me))
    assert compact(b) == original
    assert "邻" not in compact(ref) and "甲" not in compact(ref)
    assert (
        ref
        == data(
            project(
                modified(b, opaque="unseen", recent=["different"], episodes=[42]), me
            )
        )["effects"]
    )
    for seed in range(16):
        menu = data(b)["options"]
        ids = [1, 2, 3]
        Random(seed).shuffle(ids)
        for group in menu.values():
            group[0][0] = ids[group[0][0] - 1]
        other = modified(b, options=menu)
        assert data(project(other, me))["effects"] == {
            str(i): ref[str(n)] for n, i in enumerate(ids, 1)
        }


@pytest.mark.parametrize("n", [0, 2, 4, True, -1, 1.0, "1", None])
def test_bad_number(n):
    menu = data(example())["options"]
    menu["stay"][0][0] = n
    with pytest.raises(Unsupported):
        rows(menu)


@pytest.mark.parametrize(
    "bad",
    [
        {"unknown": [[4, {}]]},
        {"wait": [[3, {"peer": "x"}]]},
        {"exit": [[2, {}]]},
        {"stay": [[1, {"peer": "M", "request": "B"}]]},
        {"bye": [[4, {"peer": "M", "request": "甲", "content": "other"}]]},
        {"pass": [1]},
        {"wait": []},
    ],
)
def test_reject(bad):
    b = example()
    with pytest.raises(Unsupported):
        project(modified(b, options=data(b)["options"] | bad), person())


def test_tamper():
    b = example()
    v = project(b, person())
    e = data(v)["effects"]
    expected = {int(k): s for k, s in e.items()}
    assert validate(b, v, expected) == expected
    for bad in (
        {"1": e["3"], "3": e["1"]},
        {"1,2": "建议"},
        {"1": "必然听见"},
        {"2": "所有人退出"},
        {"3": "永远等15分钟"},
        {"1": "对方选择5"},
        {"01": e["1"]},
    ):
        with pytest.raises(ValueError):
            validate(b, modified(v, effects=e | bad), expected)
    with pytest.raises(Unsupported):
        project(v, person())
    with pytest.raises(ValueError):
        validate(b, modified(v, minute=91), expected)


def test_public_matrix():
    prior = public()
    menus = {a: {n: v for n, *v in m} for a, m in prior["menus"].items()}
    assert len(review(prior["cells"], menus)[0]) == 88
    prior["cells"][0]["execution"]["A03"] = "pass"
    with pytest.raises(Unsupported):
        review(prior["cells"], menus)


@pytest.mark.parametrize(
    "text", ["必然听见", "所有人退出", "永久等15分钟", "对方选择5"]
)
def test_semantic_errors(text):
    with pytest.raises(Unsupported):
        verify({1: ["stay", None, None, None]}, {1: text})


def test_cleanup():
    before = socket.socket.connect
    with pytest.raises(RuntimeError), guarded():
        assert socket.socket.connect is not before
        raise RuntimeError
    assert socket.socket.connect is before


def test_missing(monkeypatch):
    monkeypatch.setattr(audit.recovery.control, "fresh", lambda: True)
    assert main.cli(["--history"])[0] == 2


def test_sanitized(monkeypatch):
    def fail():
        raise ValueError("private")

    monkeypatch.setattr(main, "build", fail)
    assert main.cli(["--history"])[0] == 1
    assert "private" not in compact(main.cli(["--history"]))


def test_cli():
    for arg in ([], ["--live"], ["--synthetic", "--history"]):
        assert main.cli(arg)[0] == 2
    assert main.cli(["--synthetic"])[0] == 0


def test_expiry_and_nonparallel():
    me = person()
    assert schedule(me, "wait", None)[0].remaining == 12
    assert schedule(replace(me, planned=False), "wait", None)[0].main
    assert "阅读" not in explain(replace(me, public=False), "stay")
    assert "暂停" in explain(replace(me, activity="chore"), "wait")
    assert "未必" in explain(me, "bye")
    assert "自然结束" not in explain(me, "say", form="question")
    assert "1分钟" in explain(
        replace(me, room="STUDY"),
        "postpone",
        me.plan[0].model_copy(update={"latest": 200}),
    )
