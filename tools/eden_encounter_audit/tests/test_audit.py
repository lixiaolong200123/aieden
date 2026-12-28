import json
import os
import socket
import subprocess
import sys
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from eden.core import Conflict
from eden.decisions import reference
from eden.p34a2_route import Windows
from eden.p34a_route import ACTORS
from eden.p34b1.parallel import Batch
from eden.p34b1.run import runtime
from eden.p34b2a import review
from eden.p34b2a.report import metrics
from eden.p34b2a.validation import synthetic
from eden.projection import digest

from tools.eden_encounter_audit.history import guarded, observe, readonly
from tools.eden_encounter_audit.probe import wire
from tools.eden_encounter_audit.summary import (
    classify,
    coverage,
    link,
    outcomes,
    timeline,
)
from tools.eden_encounter_audit.synthetic import run

A, B, C = ACTORS


@pytest.fixture(autouse=True)
def isolate():
    with guarded():
        yield


def frames(rooms):
    data = []
    for t, places in enumerate(rooms):
        for a, room in zip(ACTORS, places, strict=True):
            goal = "sleep" if room == "-" else "move" if room == "." else "idle"
            refs = [
                reference(a, b)
                for b, r in zip(ACTORS, places, strict=True)
                if a != b and room == r
            ]
            data.append([t, a, goal, room, refs, None])
    return data


def test_boundaries():
    data = frames(["..y", "xxy", "xxy", "yyy", "-yy", "xyy", "yyx"])
    s, p, _ = timeline(data, {(1, A, "x"): "ordinary", (1, B, "x"): "ordinary"}, 1, 7)
    assert [(e["start"], e["end"]) for e in s if e["pair"] == [A, B]] == [
        (1, 3),
        (3, 4),
        (6, 7),
    ]
    assert s[0]["entering"] == [A, B] and s[-1]["right"]
    left, _, _ = timeline(data, {}, 2, 4)
    assert left[0]["left"] and left[0]["visibility"] == [[2, 3, [True, True]]]
    assert p["同室"] == 13
    assert coverage(s, [])["direction"] == "0/10"


def test_physical_distinct():
    rows = frames(["xxx"])
    rows[0][4] = []
    s, p, _ = timeline(rows, {}, 0, 1)
    assert p["同室"] == 3 and len(s) == 3 and s[0]["visibility"][0][2] == [False, True]


def test_transient_and_departure():
    s, _, _ = timeline(frames(["xxy", "xzy"]), {}, 0, 2)
    e = {
        "actor": A,
        "target": B,
        "t": 1,
        "room": "x",
        "post": ["idle"],
        "peer_post": "move",
    }
    assert link(e, s, {}) == 0
    assert link(e, s, {(1, B, "x"): "ordinary"}) is None
    assert link(e | {"room": "z"}, s, {}) is None


@pytest.mark.parametrize(
    "target,peers,door,label",
    [
        (B, [], False, "empty"),
        (B, [C], False, "bystander"),
        (B, [B], False, "hit"),
        (None, [C], False, "ordinary"),
        (None, [B], True, "entry"),
    ],
)
def test_source(target, peers, door, label):
    assert classify(target, peers, door) == label


@pytest.mark.parametrize(
    "mode,before,kept",
    [
        ("fixed", "remote", True),
        ("fixed", "face", False),
        ("fixed", "empty", False),
        ("fixed", "open", True),
        ("empty", "remote", False),
        ("original", "remote", False),
        ("original", "open", True),
    ],
)
def test_filter_and_consume(mode, before, kept):
    w = Windows(mode)
    z = NS(window_state={A: {"2": before}}, used={} if before == "open" else {A: 2})
    b = NS(
        t=3,
        z=z,
        extra={A: [("talk", B, {}), ("seek", C, {})]},
        bindings={"o": B, "q": C},
    )
    w.filter(b, A, 2, [B], ["new_peer"])
    assert bool(b.extra[A]) == kept
    if kept:
        opts = [
            NS(choice=k, option_id="o" if k == "talk" else "q")
            for k, _, _ in b.extra[A]
        ]
        w.resolve(b, {A: NS(options=opts)}, {A: NS(choice="solitude")})
        assert w.pending[-1]["after"] == "face"
    else:
        assert (
            w.pending[-1]["raw"]["face"] == [B] and not w.pending[-1]["legal"]["face"]
        )


def test_empty_and_non_talk():
    for mode in ("original", "fixed", "empty"):
        w = Windows(mode)
        b = NS(z=NS(window_state={}, used={}), extra={A: []}, t=4)
        w.filter(b, A, 2, [], [])
        assert w.pending[-1]["after"] == ("empty" if mode == "original" else "open")
    b.extra[A] = [("invite", B, {})]
    w.filter(b, A, 3, [B], [])
    assert w.pending[-1]["raw"]["face"] == [B] and all(
        x[0] != "talk" for x in b.extra[A]
    )


@pytest.mark.parametrize("wrong", [None, "alias", "binding", "duplicate"])
def test_wire(wrong):
    opts = [
        NS(option_id=p, peer=reference(A, p), choice="talk", item=None, room="x")
        for p in (B, C)
    ]
    c = NS(options=opts, actor_id=A, reasons=["new_peer"])
    menu = [[2, {"peer": opts[0].peer}], [1, {"peer": opts[1].peer}]]
    bindings = {B: B, C: C}
    if wrong == "alias":
        menu[0][1]["peer"] = opts[1].peer
    if wrong == "binding":
        bindings[B] = C
    if wrong == "duplicate":
        menu.append(menu[0])
    r = NS(
        body={"messages": [{}, {"content": json.dumps({"options": {"talk": menu}})}]},
        execution="fixture",
        original=lambda k, i: {"pick": 3 - i},
    )
    if wrong:
        with pytest.raises(Conflict):
            wire(c, r, bindings)
    else:
        assert [(x[0], x[2]) for x in wire(c, r, bindings)] == [(2, B), (1, C)]


def test_roles():
    s, _, _ = timeline(frames(["xxx"]), {}, 0, 1)
    rows = [
        {"actor": A, "id": "one", "segment": i, "picks": [i + 1], "t": 0}
        for i in (0, 1)
    ]
    assert coverage(s, rows + [rows[0] | {"picks": []}])["direction"] == "2/6"


def test_parallel():
    b = object.__new__(Batch)
    b.available = lambda a: False
    b.goal = lambda a: "eat" if a == A else "read"
    b.room = lambda a: "x"
    b.s = NS(position=lambda a: NS(destination_id=None))
    b.busy = {}
    assert b.talkable(A) and not b.talkable(B)
    b.busy[A] = True
    assert not b.talkable(A)


def test_review_priority():
    s = NS(current_time=1155, routines={A: NS(activity=None)}, position=lambda a: None)
    assert review.eligible(s, A, {A: object()}, None) == "原决定优先"
    review.arrivals(NS(travel={}), NS(s=s), {A: object()}, {})


@pytest.mark.parametrize(
    "case", ["none", "lost", "decline", "expired", "withdrawn", "silent", "both"]
)
def test_funnel(case):
    p = {
        "kind": "proposal",
        "status": "pending",
        "activity": "talk",
        "actor": A,
        "sender": A,
        "receiver": B,
        "key": 1,
    }
    ev = [] if case == "none" else [p]
    if case not in ("none", "lost"):
        ev.append(
            {"kind": "episode", "actor": B, "key": 1, "memory": {"knowledge": "direct"}}
        )
        ev.append({"kind": "opportunity", "request": 1, "choice": case, "actor": B})
        ev.append({"kind": "proposal", "actor": A, "key": 1, "status": case})
    if case == "both":
        ev.extend({"kind": "utterance", "actor": a, "key": 1} for a in [A, B])
    r = outcomes(ev)
    if case in ("none", "lost"):
        assert r["refusal_rate"] == "N/A" and r["submitted"] == (case == "lost")
    else:
        assert r[case] == 1


def test_repeat_and_process():
    first = run()
    assert (
        first
        == run()
        == json.loads(
            subprocess.check_output(
                [sys.executable, "-m", "tools.eden_encounter_audit", "--synthetic"]
            )
        )
    )


def test_supplement_and_speech(tmp_path):
    with runtime():
        day = synthetic(tmp_path, "mutual", 2)
        m = metrics(day)
        assert m["补充"] == 2 and any(x["both"] for x in m["提议"])
        assert m["检查生成展示提交"] == [6, 4, 4, 4]
        assert all(x["shown"] == (x["reason"] == "符合") for x in day.checks)


@pytest.mark.parametrize("action", ["socket", "secret", "http"])
def test_denied(action):
    import httpx

    with pytest.raises((Conflict, RuntimeError)), guarded():
        if action == "socket":
            socket.create_connection(("invalid", 0))
        if action == "secret":
            os.environ["DEEPSEEK_API_KEY"]
        if action == "http":
            httpx.get("https://invalid.invalid")


def test_original(tmp_path):
    p = tmp_path / "sealed"
    p.write_text("original")
    with readonly([tmp_path]), pytest.raises(PermissionError):
        p.write_text("changed")
    assert p.read_text() == "original"


def test_missing(tmp_path):
    from eden.p34b2b.history import inventory

    with pytest.raises(FileNotFoundError):
        inventory(tmp_path)


def test_tamper(tmp_path):
    with runtime():
        cp = synthetic(tmp_path / "a", "continue", 2).checkpoint()
    bad = deepcopy(cp)
    bad["decisions"][-1]["logical"] = "wrong"
    with pytest.raises(Conflict):
        observe(tmp_path / "b", bad)
    bad.pop("binding")
    bad["binding"] = digest(bad)
    with pytest.raises((Conflict, ValueError)):
        observe(tmp_path / "c", bad)


def test_public_artifact():
    from tools.eden_encounter_audit.history import ROOT, read
    from tools.eden_encounter_audit.report import render

    result = read(ROOT / "reports/p34b2c1/summary.json")
    assert render(result) == (ROOT / "docs/P3_4B2C1_ENCOUNTER_AUDIT.md").read_text()
    for label, x in result["tracks"].items():
        assert x["offered"] == x["legacy"] == 1
        assert x["requests"] == len({d["id"] for d in x["decisions"]})
        for src in x["sources"]:
            assert src["commit"] == [
                "resolve",
                src["request"]["chosen"][1],
                src["window"]["after"],
            ]
        assert x["coverage"]["direction"] == ("1/4" if label == "B" else "0/2")
        for e in x["events"]:
            if e["block"] == "spent_face":
                assert e["trial"]["additional"] == 1 and not e["trial"]["reuse"]
                assert e["phases"] == [1, 2, 4] and not e["picks"]
            elif e["block"] == "no_trigger":
                assert "filter" not in e and e["trial"]["stop"] == ["spent_face"]
            else:
                assert e["phases"] == [1, 2, 3, 4] and e["picks"] == [8]
    assert result["tracks"]["B"]["segments"][1]["no_new_event"] == [[1270, 1280]]
    result["comparison"][3]["G1_equal_B"] = False
    with pytest.raises(Conflict):
        render(result)


def test_missing_cli(monkeypatch, capsys):
    from tools.eden_encounter_audit import __main__ as cli

    def missing():
        raise FileNotFoundError

    monkeypatch.setattr(cli, "history", missing)
    monkeypatch.setattr(sys, "argv", ["audit", "--history", "--write"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert (
        exc.value.code == 3 and json.loads(capsys.readouterr().out)["verified"] is False
    )
