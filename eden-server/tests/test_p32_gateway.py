import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from eden.core import Conflict
from eden.decisions import reference
from eden.engine import Engine
from eden.gateway import Fixture, Request
from eden.projection import Projection
from test_social import A, B, C, rows, setup, walk
from test_world import business, save


def fixture_engine(cfg):
    cfg.llm.provider = "fixture"
    e = Engine(cfg)
    e.execute("create")
    return e


def synthetic(payload):
    data = json.loads(payload)["data"]
    if "options" in data:
        choices = data["options"]
        picked = next(
            (
                choices[k][0]
                for k in ("continue", "wait", "stay", "quiet", "pass", "go", "silent")
                if k in choices
            ),
            next(iter(choices.values()))[0],
        )
        return Fixture({"pick": picked[0]}, (len(payload.encode()), 30))
    t = data["minute"]
    return Fixture(
        {
            "version": data["version"],
            "items": [
                {
                    "goal": "sleep",
                    "main": True,
                    "room": "home",
                    "earliest": t + 900,
                    "latest": t + 1440,
                    "duration": 480,
                }
            ],
        },
        (len(payload.encode()), 200),
    )


def triplet(cfg):
    base = setup(cfg, walk)
    base.execute("advance", target=440)
    run = base.state.run_id
    table = base.gateway.ledger.rows(
        "SELECT request,response FROM attempts WHERE run=?", (run,)
    )
    answers = {r["request"]: json.loads(r["response"]) for r in table}
    calls = []

    def recorded(payload):
        calls.append(payload)
        return Fixture(
            answers[payload],
            (len(payload.encode()), len(json.dumps(answers[payload]).encode())),
        )

    def forbidden(*_):
        pytest.fail("provider called")

    for mode in ("fixture", "replay"):
        cfg.llm.provider = mode
        cfg.llm.source = run if mode == "replay" else None
        e = Engine(cfg)
        e.planner.plan_day = e.decider.decide = forbidden
        e.gateway.fixture = recorded if mode == "fixture" else forbidden
        e.execute("create")
        e.execute("social", actors=[A, B])
        e.execute("advance", target=440)
        assert business(e) == business(base)
        for kind in ("episode", "opportunity", "plan", "decide", "input_size"):
            assert rows(e, kind) == rows(base, kind)
    assert len(calls) == len(table)
    report = e.gateway.ledger.report()
    assert report["replay_hits"] == len(table) == report["sim_attempts"]
    return report


def test_modes(cfg):
    triplet(cfg)
    cfg.llm.prompt = "changed"
    for source in (cfg.llm.source, "missing"):
        cfg.llm.source = source
        e = Engine(cfg)
        e.execute("create")
        with pytest.raises(Conflict, match="回放"):
            e.execute("social", actors=[A, B])
        assert not e.state.routines


def race(cfg):
    cfg.llm.total = 2000
    cfg.llm.max_output = 1000
    e = fixture_engine(cfg)
    ledger = e.gateway.ledger
    view = Projection("x" * 1000, (), "home", "s", frozenset())
    barrier = Barrier(4)

    def reserve(i):
        r = Request(str(i), "ctx", str(i), "t", 0, view)
        barrier.wait()
        try:
            return ledger.reserve(r)
        except Conflict:
            return None

    with ThreadPoolExecutor(4) as pool:
        attempts = list(filter(None, pool.map(reserve, range(4))))
    assert len(attempts) == 2
    before = ledger.report()
    assert before["held"] == 2000 and before["warning"]
    assert ledger.finish(attempts[0], "completed", (1000, 1000))
    assert not ledger.finish(attempts[0], "completed", (1000, 1000))
    assert ledger.finish(attempts[1], "unsent")
    assert ledger.report()["settled"] == 1000
    sid = save(e)
    e.execute("restore", snapshot_id=sid)
    later = Engine(cfg, reopen=True).gateway.ledger
    assert later.report() == ledger.report()
    return [before, later.report()]


def test_race(cfg):
    race(cfg)


def unknown(cfg):
    e = fixture_engine(cfg)
    e.gateway.fixture = lambda _: Fixture(status="timeout")
    with pytest.raises(Conflict):
        e.execute("life", actors=[A])
    e = Engine(cfg, reopen=True)
    ledger = e.gateway.ledger
    e.gateway.fixture = synthetic
    with pytest.raises(Conflict):
        e.execute("life", actors=[A])
    before = ledger.report()
    assert before["sim_attempts"] == before["unknown"] == 1 and before["held"] > 0
    attempt = ledger.rows("SELECT attempt FROM attempts")[0]["attempt"]
    assert ledger.reconcile(attempt, (100, 20))
    assert not ledger.reconcile(attempt, (100, 20))
    assert not e.state.routines
    e.execute("life", actors=[A])
    return [before, ledger.report()]


def test_unknown(cfg):
    unknown(cfg)


@pytest.mark.parametrize("failure", ["timeout", "unsent"])
def test_retry(cfg, failure):
    e = fixture_engine(cfg)
    attempts = []

    def once(payload):
        attempts.append(payload)
        if len(attempts) == 1:
            return Fixture(usage=(4, 0), status=failure)
        return synthetic(payload)

    e.gateway.fixture = once
    e.execute("life", actors=[A])
    assert len(attempts) == 2
    assert e.gateway.ledger.rows("SELECT cost FROM attempts ORDER BY rowid")[0][
        "cost"
    ] == int(failure == "timeout")


def test_overrun(cfg):
    e = fixture_engine(cfg)
    e.gateway.fixture = lambda _: Fixture({"pick": 0}, (80000, 40000))
    for _ in range(2):
        with pytest.raises(Conflict):
            e.execute("life", actors=[A])
    report = e.gateway.ledger.report()
    assert report["sim_attempts"] == 1 and report["settled"] == 50000


@pytest.mark.parametrize("mode", ["live", "deepseek"])
def test_block(cfg, mode):
    cfg.llm.provider = mode
    with pytest.raises(ValueError):
        Engine(cfg)


def test_limits(cfg):
    cfg.llm.max_output = None
    e = fixture_engine(cfg)
    e.gateway.fixture = lambda _: pytest.fail("sent")
    with pytest.raises(Conflict):
        e.execute("life")
    cfg.llm.provider = "mock"
    e = Engine(cfg, reopen=True)
    e.execute("life", actors=[A])


def test_day(cfg):
    cfg.llm.attempts = 1
    e = fixture_engine(cfg)
    g = e.gateway
    view = Projection("x", (), "home", "s", frozenset())

    def spend(day, i):
        key = g.ledger.reserve(Request(str(i), "ctx", str(i), "run", day, view))
        g.ledger.finish(key, "completed", (10, 10))

    spend(0, 1)
    with pytest.raises(Conflict):
        spend(0, 2)
    spend(1, 3)


def test_restart_partial(cfg):
    e = fixture_engine(cfg)
    cfg.llm.attempts = 1
    e = Engine(cfg, reopen=True)
    e.gateway.fixture = synthetic
    with pytest.raises(Conflict, match="预算"):
        e.execute("life", actors=[A, B])
    assert not e.state.routines
    cfg.llm.attempts = 3
    e = Engine(cfg, reopen=True)
    e.gateway.fixture = synthetic
    with e.store.connect() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON private_log BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        e.execute("life", actors=[A, B])
    with e.store.connect() as db:
        db.execute("DROP TRIGGER fail")
    e = Engine(cfg, reopen=True)
    e.gateway.fixture = lambda _: pytest.fail("charged twice")
    e.execute("life", actors=[A, B])
    assert len(rows(e, "plan")) == 2
    assert e.gateway.ledger.report()["sim_attempts"] == 2


def test_stale_fixture(cfg):
    e = fixture_engine(cfg)
    recorded = []

    def record(payload):
        recorded.append(synthetic(payload))
        return recorded[0]

    e.gateway.fixture = record
    e.execute("life", actors=[A])
    e.execute("create")
    with pytest.raises(Conflict):
        e.execute("life", actors=[A])
    assert not e.state.routines
    assert (
        e.gateway.ledger.rows("SELECT reason FROM attempts ORDER BY rowid")[-1][
            "reason"
        ]
        == "mismatch"
    )


def test_fixture_privacy(cfg):
    from eden.protocol import snapshot, update
    from test_social_privacy import marked, public_relay

    def run_whisper(marker):
        cfg.llm.provider = "mock"
        e = marked(cfg, marker, [])
        e.execute("advance", target=428)
        original = e.gateway.ledger.rows(
            "SELECT request,response,logical FROM attempts WHERE run=?",
            (e.state.run_id,),
        )
        answers = {x["request"]: json.loads(x["response"]) for x in original}
        from eden.projection import digest

        third = {digest(["decide", C, t, 1]) for t in range(421, 429)}
        wanted = {x["request"] for x in original if x["logical"] in third}
        seen = []

        def adapter(payload):
            if payload in wanted:
                seen.append(payload)
            return Fixture(answers[payload], (100, 100))

        e = fixture_engine(cfg)
        e.gateway.fixture = adapter
        e.execute("social", actors=[A, B, C])
        e.execute("remind", actor=C, minute=424)
        e.execute("advance", target=427)
        s = e.state
        public = [snapshot(s), *[update(s, x) for x in e.store.history(s.run_id)]]
        output = (
            str([x.model_dump() for x in public])
            .replace(s.run_id, "run")
            .replace(s.world_id, "world")
        )
        assert seen and marker not in str(seen) + output
        e.execute("step")
        assert marker not in str(seen) and reference(B, A) not in seen[-1]
        return seen, output

    def run_public(marker):
        cfg.llm.provider = "mock"
        e = marked(cfg, marker, [], policy=public_relay)
        e.execute("advance", target=428)
        original = e.gateway.ledger.rows(
            "SELECT request,response,logical FROM attempts WHERE run=?",
            (e.state.run_id,),
        )
        answers = {x["request"]: json.loads(x["response"]) for x in original}
        from eden.projection import digest

        third = {digest(["decide", C, t, 1]) for t in range(421, 429)}
        wanted = {x["request"] for x in original if x["logical"] in third}
        seen = []

        def adapter(payload):
            if payload in wanted:
                seen.append(payload)
            return Fixture(answers[payload], (100, 100))

        e = fixture_engine(cfg)
        e.gateway.fixture = adapter
        e.execute("social", actors=[A, B, C])
        e.execute("remind", actor=C, minute=424)
        e.execute("advance", target=428)
        assert marker in seen[-1] and reference(B, A) not in seen[-1]
        assert any(
            x.get("knowledge") == "reported"
            for x in json.loads(seen[-1])["data"]["episodes"]
        )

    assert run_whisper("甲私语") == run_whisper("乙私语")
    run_public("丙公语")


def test_crash(cfg):
    """Exit a real isolated interpreter while a synthetic dispatch is outstanding."""
    import subprocess
    import sys
    from pathlib import Path

    e = fixture_engine(cfg)
    program = """
import os,socket,sys
from eden.engine import Engine
from eden.config import load
def offline(*args):
    raise AssertionError
socket.socket.connect=socket.socket.connect_ex=offline
c=load()
c.database.path=sys.argv[1]
c.llm.provider="fixture"
e=Engine(c,reopen=True)
e.gateway.fixture=lambda payload:os._exit(17)
e.execute("life",actors=["A01"])
"""
    root = Path(__file__).resolve().parents[2]
    process = subprocess.run(
        [sys.executable, "-c", program, cfg.database.path],
        cwd=root,
        env={"PYTHONPATH": str(root / "eden-server/src")},
        check=False,
        timeout=10,
    )
    assert process.returncode == 17
    after = Engine(cfg, reopen=True)
    assert after.state == e.state
    ledger = after.gateway.ledger
    assert ledger.report()["unknown"] == 1
    after.gateway.fixture = lambda _: pytest.fail("duplicate attempt")
    with pytest.raises(Conflict):
        after.execute("life", actors=[A])
    key = ledger.rows("SELECT attempt FROM attempts")[0]["attempt"]
    assert ledger.reconcile(key, (1, 1))
    assert after.state == e.state and ledger.report()["settled"] == 1


def test_wrong_response(cfg):
    e = setup(cfg, walk)
    with e.gateway.ledger.write() as db:
        db.execute("UPDATE attempts SET response='{}' WHERE mode='mock'")
    cfg.llm.provider = "replay"
    cfg.llm.source = e.state.run_id
    replay = Engine(cfg)
    replay.execute("create")
    with pytest.raises(Conflict, match="错配"):
        replay.execute("social", actors=[A, B])


def test_old_plan(cfg):
    e = Engine(cfg)
    e.execute("create")
    plan = e.planner.plan_day
    seen = []

    def stale(m):
        seen.append(plan(m))
        return seen[0]

    e.planner.plan_day = stale
    e.execute("life", actors=[A])
    e.execute("create")
    with pytest.raises(Conflict):
        e.execute("life", actors=[A])


def test_four_dispatches(cfg):
    actors = [A, B, C, "A04"]
    e = Engine(cfg)
    e.execute("create")
    e.execute("life", actors=actors)
    for a in actors:
        e.execute("remind", actor=a, minute=421)
    cfg.llm.provider = "fixture"
    cfg.llm.total = 8200
    e = Engine(cfg, reopen=True)
    seen = []

    def provider(payload):
        seen.append(payload)
        return Fixture(synthetic(payload).data, (len(payload.encode()), 4096), delay=10)

    e.gateway.fixture = provider
    with pytest.raises(Conflict, match="预算"):
        e.execute("step")
    assert len(seen) == 2 and e.state.current_time == 420
    cfg.llm.total = 20000
    e = Engine(cfg, reopen=True)
    e.gateway.fixture = provider
    e.execute("step")
    assert len(seen) == len(rows(e, "decide")) == 4


def test_request_limit(cfg):
    cfg.llm.request_chars = 5
    e = fixture_engine(cfg)
    e.gateway.fixture = lambda _: pytest.fail("over budget")
    with pytest.raises(Conflict, match="必要输入"):
        e.execute("social", actors=[A, B])
    assert not e.state.routines and not e.gateway.ledger.report()["sim_attempts"]


def test_legacy_config(cfg):
    import hashlib

    e = Engine(cfg)
    e.execute("create")
    original = cfg.model_dump()
    original["llm"] = {"provider": "mock", "enabled": False}
    del original["simulation"]["social"]["quotas"]
    assert (
        hashlib.sha256(json.dumps(original, sort_keys=True).encode()).hexdigest()
        == e.state.config_digest
    )
    with e.store.connect() as db:
        db.execute("UPDATE runs SET config_json=?", (json.dumps(original),))
    assert Engine(cfg, reopen=True).state == e.state


def test_malformed_and_error(cfg):
    e = fixture_engine(cfg)

    def fail(_):
        raise RuntimeError("秘密内容")

    e.gateway.fixture = fail
    with pytest.raises(Conflict) as exc:
        e.execute("life", actors=[A])
    assert "秘密内容" not in str(exc.value)
    ledger = e.gateway.ledger
    assert ledger.report()["unknown"] == 1
    ledger.reconcile(ledger.rows("SELECT attempt FROM attempts")[0]["attempt"], (2, 0))
    e.gateway.fixture = lambda _: Fixture({"invalid": 1}, (100, 5))
    with pytest.raises(Conflict):
        e.execute("life", actors=[A])
    assert ledger.report()["sim_attempts"] == 2
    assert (
        ledger.rows("SELECT status FROM attempts ORDER BY rowid")[-1]["status"]
        == "invalid"
    )
