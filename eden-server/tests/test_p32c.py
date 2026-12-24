import pytest
from eden.core import Conflict
from eden.engine import Engine
from eden.gateway import Fixture
from test_p32_gateway import fixture_engine, synthetic
from test_social import A, B, rows


def replay(cfg, e):
    cfg.llm.provider = "replay"
    cfg.llm.source = e.state.run_id
    r = Engine(cfg)
    r.execute("create")
    r.planner.plan_day = r.decider.decide = lambda _: pytest.fail("provider")
    r.execute("life", actors=[A, B])
    assert rows(r, "plan") == rows(e, "plan")
    return r


@pytest.mark.parametrize(
    "restart,pause", [(False, True), (True, True), (False, False), (True, False)]
)
def test_partial(cfg, restart, pause):
    cfg.llm.attempts = 1
    e = fixture_engine(cfg)
    e.execute("start")
    calls = []

    def send(x):
        calls.append(x)
        return synthetic(x)

    e.gateway.fixture = send
    with pytest.raises(Conflict):
        e.execute("life", actors=[A, B])
    assert e.state.current_time == 420 and not rows(e, "plan")
    if pause:
        e.execute("pause")
        e.execute("resume")
    if restart:
        e = Engine(cfg, reopen=True)
    e.gateway.policy.attempts = 3
    e.gateway.fixture = send
    e.execute("life", actors=[A, B])
    assert len(calls) == 2
    assert len(rows(e, "plan")) == 2
    replay(cfg, e)
    assert (
        len(
            e.store.query(
                "select distinct batch_id from adoptions where run_id=?",
                (e.state.run_id,),
            )
        )
        == 1
    )


def test_over(cfg):
    cfg.llm.max_output = 1
    e = fixture_engine(cfg)
    e.gateway.fixture = lambda x: Fixture(synthetic(x).data, (80000, 40000))
    e.execute("life", actors=[A])
    v = e.gateway.ledger.report()
    assert v["warning"] and v["blocked"] and v["overrun_count"] == 1
    assert v["overrun_microyuan"] == 50000 - v["reserved_total"]
    assert v["reconciliation_required"] and not v["unknown"]


def test_adopt(cfg):
    e = fixture_engine(cfg)
    e.gateway.fixture = synthetic
    e.execute("life", actors=[A, B])
    import json

    from eden.ledger import binding

    l = e.gateway.ledger
    row = l.rows("select * from attempts")[0]
    answer = json.loads(row["response"])
    answer["items"][0]["duration"] = 470
    row.update(attempt="second", execution="other", response=json.dumps(answer))
    row["binding"] = binding(row, row["response"])
    with l.write() as db:
        db.execute(
            "insert into attempts values(" + ",".join("?" for _ in row) + ")",
            tuple(row.values()),
        )
    replay(cfg, e)


@pytest.mark.parametrize("command", ["step", "advance"])
def test_controls(cfg, command):
    cfg.llm.attempts = 3
    e = fixture_engine(cfg)
    e.gateway.fixture = synthetic
    e.execute("start")
    e.execute("life", actors=[A, B])
    for a in [A, B]:
        for t in [421, 425, 430]:
            e.execute("remind", actor=a, minute=t)
    args = {} if command == "step" else {"target": 430}
    with pytest.raises(Conflict):
        e.execute(command, **args)
    e.execute("speed", speed=2)
    e.execute("pause")
    e.execute("resume")
    cfg.llm.attempts = 15
    e = Engine(cfg, reopen=True)
    e.gateway.fixture = synthetic
    e.execute(command, **args)
    count = 2 if command == "step" else 6
    assert len(rows(e, "decide")) == count
    assert e.gateway.ledger.report()["sim_attempts"] == count + 2
    r = replay(cfg, e)
    for a in [A, B]:
        for t in [421, 425, 430]:
            r.execute("remind", actor=a, minute=t)
    r.execute(command, **args)
    assert rows(r, "decide") == rows(e, "decide")


def test_exit_before_commit(cfg):
    import subprocess
    import sys
    from pathlib import Path

    e = fixture_engine(cfg)
    program = """
import os,sys
from eden.config import load
from eden.engine import Engine
from test_p32_gateway import synthetic
c=load()
c.database.path=sys.argv[1]
c.llm.provider="fixture"
e=Engine(c,reopen=True)
e.gateway.fixture=synthetic
e.store.commit=lambda *args:os._exit(27)
e.execute("life",actors=["A01","A02"])
"""
    root = Path(__file__).resolve().parents[2]
    assert (
        subprocess.run(
            [sys.executable, "-c", program, cfg.database.path],
            cwd=root,
            check=False,
            env={"PYTHONPATH": "eden-server/src:eden-server/tests"},
        ).returncode
        == 27
    )
    assert not e.store.query("select * from adoptions")
    e = Engine(cfg, reopen=True)
    e.gateway.fixture = lambda _: pytest.fail("charged twice")
    e.execute("life", actors=[A, B])
    assert len(e.store.query("select * from adoptions")) == 2
    replay(cfg, e)


def test_rollback_over(cfg):
    import sqlite3

    cfg.llm.max_output = 1
    e = fixture_engine(cfg)
    e.gateway.fixture = lambda x: Fixture(synthetic(x).data, (80000, 40000))
    with e.store.connect() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON private_log BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        e.execute("life", actors=[A])
    assert not e.store.query("select * from adoptions")
    v = e.gateway.ledger.report()
    assert v["block_reasons"] == ["overrun"] and v["settled"] == 50000
    with e.store.connect() as db:
        db.execute("DROP TRIGGER fail")
    e = Engine(cfg, reopen=True)
    e.execute("life", actors=[A])
    assert len(e.store.query("select * from adoptions")) == 1
    assert e.gateway.ledger.report() == v
    with e.store.connect() as db:
        db.execute("delete from adoptions")
    with pytest.raises(Conflict, match="回放"):
        replay(cfg, e)
