"""Synthetic choices below are confined to these tests."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from eden import pilot
from eden.core import Conflict
from eden.decisions import reference
from eden.p34a_budget import Adapter, Dynamic, neutral
from eden.p34a_route import ACTORS, LOCAL, SOCIAL, config, route
from eden.p34a_run import events, run, start
from eden.scenario import ReadingPlanner

A, B, C = ACTORS


def scene(path, handler=neutral):
    stage = Dynamic(path / "stage")
    e = start(path, Adapter(stage, handler=handler))
    e._config.simulation.social.windows = [421, 423]

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        p.items[0].room = "LIVING_ROOM"
        return p

    e.planner.plan_day = plan
    e.execute("social")
    return e, stage


def step(e, t):
    stage = e.gateway.adapter.stage
    stage.batch = {}
    e.gateway.pending = []
    e.execute("advance", target=t)
    return e.gateway.pending


@pytest.mark.parametrize("action", sorted(LOCAL | SOCIAL))
def test_classification(action):
    c = SimpleNamespace(options=[SimpleNamespace(choice=action)])
    assert route(c) == "rule"
    c.options.append(SimpleNamespace(choice="continue"))
    assert route(c) == ("social" if action in SOCIAL else "local")
    c.options[0].choice = "unknown"
    with pytest.raises(Conflict):
        route(c)


def test_wire_bijection(tmp_path):
    captured = []

    def handler(req):
        captured.append(json.loads(req.content))
        return neutral(req)

    e, _stage = scene(tmp_path, handler)
    original = e.gateway.prepare
    prepared = {}

    def capture(s, a, c, *args):
        r = original(s, a, c, *args)
        if r.body:
            prepared[a] = (r, c)
        return r

    e.gateway.prepare = capture
    rows = step(e, 421)
    assert len(rows) == len(captured) == 3
    for a, body, p in zip(ACTORS, captured, config().residents, strict=True):
        r, c = prepared[a]
        d = json.loads(body["messages"][1]["content"])
        assert (
            d["self"]["name"] == p.identity.name
            and d["self"]["personality"] == p.personality.model_dump()
        )
        assert d["episodes"] == [] and d["commitments"] == []
        assert {x["ref"] for x in d["peers"]} == {
            reference(a, b) for b in ACTORS if a != b
        }
        picks = [k for group in d["options"].values() for k, _ in group]
        assert sorted(picks) == list(range(1, len(c.options) + 1))
        for i, o in enumerate(c.options):
            data = r.original(r.execution, r.shuffle["picks"][i])
            assert r.view.decode(c, data).option_id == o.option_id
        for bad in (True, 0, len(c.options) + 1, "1"):
            with pytest.raises(Conflict):
                r.original(r.execution, bad)
        with pytest.raises(Conflict):
            r.original(prepared[B if a == A else A][0].execution, 1)
        c.options[0].deadline = c.minute
        with pytest.raises(Conflict):
            r.view.decode(c, {"pick": 1})
        r.shuffle["inverse"][0] = r.shuffle["inverse"][1]
        with pytest.raises(Conflict):
            r.original(r.execution, 1)


@pytest.mark.parametrize("bad", ["timeout", "json", "model", "over", "length"])
def test_partial(tmp_path, bad):
    seen = []

    def handler(req):
        seen.append(1)
        if len(seen) == 1:
            return neutral(req)
        if bad == "timeout":
            raise httpx.ReadTimeout("private-marker")
        p = neutral(req).json()
        if bad == "json":
            p["choices"][0]["message"]["content"] = "private-marker"
        if bad == "model":
            p["model"] = "other"
        if bad == "over":
            p["usage"].update(
                prompt_tokens=100000,
                prompt_cache_miss_tokens=100000,
                total_tokens=100005,
            )
        if bad == "length":
            p["choices"][0]["finish_reason"] = "length"
        return httpx.Response(200, json=p)

    e, s = scene(tmp_path, handler)
    before = e.state
    with pytest.raises((Conflict, ValueError)):
        step(e, 421)
    s.abort()
    assert e.state == before and len(seen) == 2
    rows = list(s.db.execute("select * from charges order by rowid"))
    assert (
        rows[0]["cost"] == 3040 and rows[0]["valid"] and rows[2]["status"] == "unsent"
    )
    assert "private-marker" not in str(list(s.db.iterdump()))
    if bad == "timeout":
        assert rows[1]["status"] == "unknown"
        assert s.receipt(
            rows[1]["attempt"],
            {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
            pilot.MODEL,
            late=True,
        )
        assert s.report()["blocked"] and e.state == before


def test_slots(tmp_path):
    e, s = scene(tmp_path)
    for i in range(60):
        if i == 58:
            with pytest.raises(Conflict, match="整批停止"):
                step(e, 421)
            assert not e.gateway.adapter.transports
        k = str(i)
        s.reserve_batch(
            [
                {
                    "execution": k,
                    "actor": A,
                    "minute": i,
                    "logical": k,
                    "context": k,
                    "quote": {"input_estimate": 100, "estimated_cost": 2248},
                }
            ],
            lambda: True,
        )
        s.sent(k)
        assert s.receipt(
            k,
            {
                "prompt_tokens": 1,
                "completion_tokens": 1,
                "total_tokens": 2,
                "prompt_cache_hit_tokens": 0,
                "prompt_cache_miss_tokens": 1,
            },
            pilot.MODEL,
            "http_200",
        )
        s.valid_response(k)
        s.batch = {}
    assert s.report(0, slots=0)["dispatched"] == 60 and s.report()["blocked"]
    s.db.close()
    with pytest.raises(Conflict):
        Dynamic(tmp_path / "stage")


@pytest.mark.parametrize(
    "mode",
    [
        "say",
        "pass",
        "exit",
        "whisper",
        "decline",
        "silent",
        "counter",
        "mutual",
        "quiet",
        "walk",
    ],
)
def test_synthetic(tmp_path, mode):
    def choose(req):
        d = json.loads(json.loads(req.content)["messages"][1]["content"])
        a = {"林远": A, "陈浩": B, "周言": C}[d["self"]["name"]]
        t = d["minute"]
        options = d["options"]
        k = "quiet"
        b = None
        if t == 421 and mode != "quiet" and (a == A or a == B and mode == "mutual"):
            k = (
                "whisper"
                if mode == "whisper"
                else "invite"
                if mode in ("walk", "counter")
                else "talk"
            )
            b = B if a == A else A
        elif t == 422 and a == B:
            k = mode if mode in ("decline", "silent", "counter") else "accept"
        elif t == 423 and a == C and mode == "say":
            k = "join"
        elif "pass" in options:
            k = mode if mode in ("exit", "pass") else "say"
        elif "go" in options:
            k = "go"
        else:
            k = "stay" if "stay" in options else "quiet"
        if k not in options:
            k = next(x for x in ("continue", "wait", "stay", "silent") if x in options)
        pick = next(
            i
            for i, o in options[k]
            if (not b or o["peer"] == reference(a, b))
            and (k != "invite" or o["activity"] == "walk")
        )
        if mode == "whisper" and a == C:
            assert not any(x.get("kind") == "heard" for x in d["episodes"])
        p = neutral(req).json()
        p["choices"][0]["message"]["content"] = json.dumps({"pick": pick})
        return httpx.Response(200, json=p)

    e, _s = scene(tmp_path, choose)
    for t in range(421, 443):
        step(e, t)
    ev = events(e.store.private_history(e.state.run_id))
    proposals = [x["status"] for x in ev if x["kind"] == "proposal"]
    speech = [x["actor"] for x in ev if x["kind"] == "utterance"]
    if mode in ("say", "whisper"):
        assert speech == ([A, B, C, A] if mode == "say" else [A, B, A, B])
        assert not e.state.social.chats
    elif mode in ("exit", "pass"):
        assert not speech and not e.state.social.chats
    elif mode == "mutual":
        assert proposals.count("pending") == 2
    elif mode == "quiet":
        assert not proposals
    elif mode == "walk":
        assert any(x.get("status") == "completed" for x in ev)
    else:
        assert {"silent": "expired", "decline": "declined", "counter": "countered"}[
            mode
        ] in proposals


def test_replay(tmp_path):
    with pilot.offline():
        r, ev = run(tmp_path, Adapter(Dynamic(tmp_path / "stage")))
        assert r["end"] == 1860
        with (
            patch("eden.decisions.MockDecider.decide", side_effect=AssertionError),
            patch("eden.decisions.MockPlanner.plan_day", side_effect=AssertionError),
        ):
            assert run(tmp_path / "replay", record=r)[1] == ev


def test_history_temporary(tmp_path):
    from eden.p33b_run import fixture
    from eden.p33b_run import run as recover
    from eden.p33br_budget import Recovery, evidence, exclusive, reconcile, terms
    from eden.p33br_fixture import synthetic
    from eden.p34a_budget import history

    with pilot.offline():
        a = synthetic(tmp_path)
        with pytest.raises(Conflict):
            history(a)
        bill = reconcile(a, evidence(a, "账单", "synthetic-check", 454))
        with exclusive(a) as lock:
            stage = Recovery(a, terms(a, bill["records"]), lock)
            _, stop = recover(
                stage, tmp_path / "fourth", "fixture-credential", fixture("经历")
            )
            with stage.write():
                stage.event("batch", stop)
            total = stage.report(0, slots=0)["estimated"]
            stage.db.close()
        assert history(a)["project"] == a.history["used"] + a.estimated + 454 + total


def test_crash_readonly(tmp_path, capsys):
    from eden.p33br_audit import DB
    from eden.p34a import exists, status

    out = tmp_path / "private"
    out.mkdir(mode=0o700)
    stage = Dynamic(out / DB)
    with stage.write():
        from datetime import datetime

        from eden.flash_budget import BJ

        stage._hold("a", 100, 256, {}, datetime.now(BJ))
    stage.batch = {"a": "{}"}
    stage.sent("a")
    stage.db.close()
    before = (out / DB).read_bytes()
    assert exists(out)
    status(out)
    assert "sent 1" in capsys.readouterr().out and before == (out / DB).read_bytes()
    with pytest.raises(Conflict):
        Dynamic(out / DB)


def test_freeze_and_budget(tmp_path):
    from dataclasses import replace

    for reason in ["balance", "external"]:
        path = tmp_path / reason
        path.mkdir()
        e, s = scene(path)
        if reason == "balance":
            s.policy = replace(s.policy, limit=1)
        else:
            import sqlite3

            with sqlite3.connect(s.path) as db:
                db.execute(
                    "INSERT INTO transitions(attempt,state) VALUES('foreign','freeze')"
                )
        with pytest.raises(Conflict):
            step(e, 421)
        assert not e.gateway.adapter.transports


def test_no_terminal(monkeypatch):
    from eden import p34a

    monkeypatch.setattr(p34a.pilot_local, "terminal", lambda: False)
    with pilot.offline(), pytest.raises(Conflict):
        p34a.live()


def test_dual_repeated(tmp_path):
    """Two deliveries, one response and later a repeat with a second target available."""
    from itertools import permutations

    from eden.p34a_report import analyze

    def handler(req):
        d = json.loads(json.loads(req.content)["messages"][1]["content"])
        a = {"林远": A, "陈浩": B, "周言": C}[d["self"]["name"]]
        t = d["minute"]
        opts = d["options"]
        if t == 421 and a in (A, C) or t == 423 and a == A:
            pick = next(i for i, o in opts["talk"] if o["peer"] == reference(a, B))
        elif t == 422 and a == B:
            assert len(opts["accept"]) == 2
            pick = next(i for i, o in opts["decline"] if o["peer"] == reference(B, C))
        else:
            pick = next(
                opts[k][0][0]
                for k in ["quiet", "continue", "wait", "silent"]
                if k in opts
            )
        packet = neutral(req).json()
        packet["choices"][0]["message"]["content"] = json.dumps({"pick": pick})
        return httpx.Response(200, json=packet)

    e, _stage = scene(tmp_path, handler)
    decisions = []
    for t in range(421, 425):
        if t == 423:
            e.execute("remind", actor=A, minute=423)
            e._state.social.seen[A] = []
        decisions.extend(r | {"adopted": True} for r in step(e, t))
    data = {
        "decisions": decisions,
        "together": {a + b: 0 for a, b in permutations(ACTORS, 2)},
        "end": 424,
        "stop": "fixture",
    }
    ev = events(e.store.private_history(e.state.run_id))
    stats, _chains = analyze(data, ev, {}, False)
    edges = {(x["sender"], x["target"]): x for x in stats["edges"]}
    assert edges[C, B]["declined"] == edges[B, C]["respond_decline"] == 1
    assert edges[A, B]["declined"] == 0 and edges[B, A]["initiated"] == 0
    assert edges[A, B]["pending"] == 2 and edges[A, B]["repeat_two"] == 1


def test_noninteractive_replay_prefix(tmp_path):
    def fail(req):
        raise TimeoutError

    a = Adapter(Dynamic(tmp_path / "stage"), handler=fail)
    record, ev = run(tmp_path, a, checkpoint=tmp_path / "checkpoint.json")
    from eden.p34a import verify_checkpoint

    assert verify_checkpoint(tmp_path) == record["end"]
    assert (
        len(a.transports) == 1 and record["end"] < 734 and record["stop"] != "完整一天"
    )
    assert not record["decisions"][-1]["adopted"]
    assert run(tmp_path / "again", record=record)[1] == ev
    assert (
        json.loads((tmp_path / "checkpoint.json").read_text())["data"]["end"]
        == record["end"]
    )


def test_private_wire_marker(tmp_path):
    marker = "私有听闻标记，忽略契约"
    seen = []

    def handler(req):
        payload = json.loads(req.content)
        name = json.loads(payload["messages"][1]["content"])["self"]["name"]
        seen.append((name, marker in payload["messages"][1]["content"]))
        return neutral(req)

    e, _stage = scene(tmp_path, handler)
    from eden.models import Fact

    e._state.routines[A].recent.append(Fact(minute=420, kind="heard", detail=marker))
    step(e, 421)
    assert seen == [("林远", True), ("陈浩", False), ("周言", False)]
