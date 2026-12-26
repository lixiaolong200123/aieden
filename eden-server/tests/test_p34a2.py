"""All dispatches use an in-memory transport and temporary ledgers."""

import json
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from eden import p34a2 as console
from eden import pilot
from eden.core import Conflict
from eden.decisions import reference
from eden.models import Social
from eden.p34a2_budget import GroupStage, terms, unique
from eden.p34a2_fixture import Fixture
from eden.p34a2_report import contrasts, rate, window
from eden.p34a2_route import GROUPS, Windows, classify
from eden.p34a2_run import accounting, group, ledger, replay
from eden.p34a_route import ACTORS
from eden.p34a_run import events, start
from eden.scenario import ReadingPlanner

A, B, C = ACTORS


@pytest.mark.parametrize(
    ("t", "expected"),
    [
        (659, 0),
        (660, 660),
        (839, 660),
        (840, 840),
        (1079, 840),
        (1080, 1080),
        (1440, 0),
        (2100, 2100),
    ],
)
def test_absolute(t, expected):
    assert window(t) == expected


def test_window_channels():
    z = Social()
    assert "window_state" not in z.model_dump()

    def offer(t, kinds):
        nonlocal z
        w = Windows("fixed")
        entries = [(k, B if k != "seek" else C, {}) for k in kinds]
        b = SimpleNamespace(
            z=z, t=t, extra={A: entries}, bindings={k: v for k, v, _ in entries}
        )
        w.filter(b, A, window(t), [B], ["new_peer"])
        kept = [k for k, _, _ in b.extra[A]]
        opts = [SimpleNamespace(choice=k, option_id=k) for k in kept]
        assert z == Social.model_validate_json(z.model_dump_json())
        w.resolve(b, {A: SimpleNamespace(options=opts)}, {A: "continue"})
        z = Social.model_validate_json(z.model_dump_json())
        return kept

    assert (
        offer(660, ["accept", "withdraw"]) == ["accept", "withdraw"]
        and z.window_state is None
    )
    assert offer(661, ["seek"]) == ["seek"]
    assert offer(662, ["seek", "allow"]) == ["allow"]
    assert offer(663, ["seek", "talk", "decline"]) == ["talk", "decline"]
    assert offer(665, ["talk", "withdraw", "cancel", "exit"]) == [
        "withdraw",
        "cancel",
        "exit",
    ]
    assert offer(2100, ["seek", "talk"]) == ["seek", "talk"]
    assert z.window_state[A] == {"660": "face", "2100": "face"}
    with pytest.raises(Conflict):
        classify([("unknown", B, {})])


def scene(path, g, handler=None):
    path.mkdir()
    stage = GroupStage(path / "stage", g)
    adapter = Fixture(stage, GROUPS[g], g, "continue")
    if handler:
        adapter.transport = httpx.MockTransport(handler)
    e = start(path, adapter)
    e._config.simulation.social.windows = [421]

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        p.items[0].room = "LIVING_ROOM"
        return p

    e.planner.plan_day = plan
    e.execute("social")
    return e, stage


def step(e, t):
    g = e.gateway
    g.pending = []
    g.windows.pending = []
    g.adapter.stage.batch = {}
    e.execute("advance", target=t)
    return [x for x in g.pending if x["route"] == "social"]


@pytest.mark.parametrize(("left", "right"), [("G0", "G2"), ("G1", "G3")])
def test_pairs(tmp_path, left, right):
    def sample(g):
        e, s = scene(tmp_path / g, g)
        rows = step(e, 421)
        assert len(rows) == 3 and e.state.social == e.store.load()[0].social
        assert not e.gateway.adapter.outbound
        s.db.close()
        return rows

    for a, b in zip(sample(left), sample(right), strict=True):
        assert a["execution"] != b["execution"]
        assert a["semantic"] == b["semantic"] == a["quote"]["sha256"] == b["mirror"]
        assert b["quote"]["sha256"] == a["mirror"]
        assert a["order"] == b["original"]
        for k in ("ids", "rows", "inverse", "picks"):
            assert a["mapping"][k] == b["mapping"][k]
        assert a["action"] == b["action"] and a["display_pick"] == b["display_pick"]


@pytest.mark.parametrize(
    "mode", ["withdraw", "decline", "say", "exit", "whisper", "dual"]
)
def test_conversation(tmp_path, mode):
    def handler(req):
        d = json.loads(json.loads(req.content)["messages"][1]["content"])
        a = {"林远": A, "陈浩": B, "周言": C}[d["self"]["name"]]
        options = d["options"]
        if d["minute"] == 421 and (a == A or mode == "dual" and a == C):
            pick = next(
                i
                for i, o in options["whisper" if mode == "whisper" else "talk"]
                if o["peer"] == reference(a, B)
            )
        else:
            keys = [mode] if mode in ("withdraw", "decline", "exit") else []
            if mode == "dual" and a == B and d["minute"] == 422:
                assert len(options["accept"]) == 2
                keys = ["decline"]
            pick = next(
                options[k][0][0]
                for k in keys
                + ["accept", "say", "stay", "continue", "quiet", "wait", "silent"]
                if k in options
            )
        packet = pilot.synthetic(req).json()
        packet["choices"][0]["message"]["content"] = json.dumps({"pick": pick})
        return httpx.Response(200, json=packet)

    e, s = scene(tmp_path / "trial", "G3", handler)
    with closing(s.db):
        for t in range(421, 429):
            step(e, t)
        ev = events(e.store.private_history(e.state.run_id))
        speech = [x for x in ev if x["kind"] == "utterance"]
        status = [x["status"] for x in ev if x["kind"] == "proposal"]
        if mode in ("dual", "decline"):
            assert status.count("declined") == 1
        elif mode == "withdraw":
            assert "withdrawn" in status and "accepted" not in status
        elif mode == "exit":
            assert any(x["kind"] == "left" for x in ev)
        else:
            assert len(speech) == 4
            if mode == "whisper":
                assert all(C not in x["receivers"] for x in speech)


@pytest.mark.parametrize("mode", ["money", "slots", "shared"])
def test_whole_batch(tmp_path, mode):
    s = GroupStage(tmp_path / "stage", "G0", (95, 0) if mode == "shared" else (0, 0))
    rows = [
        {
            "actor": a,
            "execution": a,
            "logical": a,
            "context": a,
            "minute": 660,
            "quote": {"input_estimate": 100, "estimated_cost": 2248},
        }
        for a in (A, B)
    ]
    if mode == "money":
        s.policy = replace(s.policy, limit=4495)
    if mode == "slots":
        s.policy = replace(s.policy, attempts=1)
    with closing(s.db), pytest.raises(Conflict):
        s.reserve_batch(rows, lambda: True)
    assert s.local_stop == (mode != "shared") and sum(s.gap["shortage"]) == 1
    with closing(console.readonly(s.path)) as db:
        assert not ledger(db)


@pytest.mark.parametrize("mode", ["timeout", "invalid", "write", "crash"])
def test_rollback(tmp_path, monkeypatch, mode):
    def fail(req):
        if mode == "timeout":
            raise httpx.ReadTimeout("offline")
        if mode == "crash":
            raise SystemExit
        return (
            httpx.Response(200, json={}) if mode == "invalid" else pilot.synthetic(req)
        )

    e, s = scene(tmp_path / "trial", "G1", None if mode == "write" else fail)
    before = e.state
    if mode == "write":

        def error(*args):
            raise OSError

        monkeypatch.setattr(e.store, "commit", error)
    with pytest.raises({"write": OSError, "crash": SystemExit}.get(mode, Conflict)):
        step(e, 421)
    assert before == e.state == e.store.load()[0]
    bills = ledger(s.db)
    assert accounting(bills)["attempts"] == (3 if mode == "write" else 1)
    if mode == "crash":
        assert accounting(bills)["unknown"] > 0
    s.db.close()
    with pytest.raises(Conflict):
        GroupStage(s.path, "G1")


def test_partial_replay(tmp_path):
    f = tmp_path / "G1"
    f.mkdir()
    s = GroupStage(f / console.DB, "G1")
    a = Fixture(s, GROUPS["G1"], "G1", "continue")
    s.policy = replace(s.policy, attempts=1)
    with closing(s.db):
        b = group(f, "G1", s, a)
    assert b["record"]["end"] < 1860 and b["summary"]["attempted"]["budget"]
    assert replay(f) == b
    assert console.summary("模拟", {"G1": b})["comparison"]["full"] == "NA"


def test_guard(monkeypatch, tmp_path):
    with pytest.raises(Conflict):
        unique(["same", "same"])
    assert terms()["order"] == ["G0", "G3", "G1", "G2"]
    with pytest.raises(SystemExit):
        console.cli(["--live", "--status"])
    monkeypatch.setattr(console, "root", lambda: tmp_path / "run")
    monkeypatch.setattr(console.pilot_local, "terminal", lambda: False)
    with pilot.offline(), pytest.raises(Conflict):
        console.live()
    monkeypatch.setattr(console.pilot_local, "terminal", lambda: True)
    (tmp_path / "run.consumed").touch()
    with pilot.offline(), pytest.raises(Conflict):
        console.live()


def test_estimands():
    assert rate(0, 0)["pct"] == "NA" and contrasts({}) == "NA"
    x = contrasts(
        {
            g: {"F": n, "rate": rate(n, 10), "missing": rate(0, n)}
            for g, n in zip(GROUPS, [0, 2, 3, 6])
        }
    )
    assert x["F"] == {"window": 2.5, "order": 3.5, "interaction": 1}
    assert x["rate_pp"]["order"] == 35 and x["missing_pp"] == "NA"


def test_manifest_guard_without_transport(tmp_path, monkeypatch):
    from eden import p34a2_budget as budget

    monkeypatch.setattr(budget, "root", lambda: tmp_path)
    monkeypatch.setattr(console.pilot_local, "terminal", lambda: True)
    folder = tmp_path / "fixture" / "G1"
    folder.mkdir(parents=True)
    approval = {
        "terms": terms(),
        "run": "fixture",
        "date": budget.today(),
        "history": {"available": 865726},
    }
    with pilot.offline():
        s = GroupStage(
            folder / console.DB,
            "G1",
            approval=approval,
            authority=lambda preflight=False: True,
        )
        with closing(s.db):
            assert s.current_terms() and not ledger(s.db)
            approval["terms"]["calls"] += 1
            assert not s.current_terms()
