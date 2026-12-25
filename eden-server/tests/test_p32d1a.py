import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest
from eden import deepseek, smoke
from eden.core import Conflict
from eden.deepseek import Adapter
from eden.flash_budget import MODEL, Policy, Stage, price
from test_flash import META, USAGE
from test_p32d0 import new, usage


def timeout(path):
    s = new(path)
    assert s.reserve("a", 32768, META) == 67584
    s.sent("a")
    assert not s.receipt("a", None, reason="timeout")
    return s


def snapshot(s):
    return [
        list(map(tuple, s.db.execute("select * from " + table)))
        for table in ("charges", "transitions", "evidence")
    ]


@pytest.mark.parametrize("state", ["reserved", "unsent", "sent"])
def test_premature(tmp_path, state):
    s = new(tmp_path)
    s.reserve("a", 32768, META)
    if state != "reserved":
        getattr(s, state)("a")
    old = snapshot(s)
    assert not s.confirm("a", 12)
    if state != "sent":
        assert not s.receipt("a", USAGE, MODEL, late=True)
    assert old == snapshot(s)


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize(
    "model,data,fault,cost",
    [
        (MODEL, usage(33000, 5), "input_bound", 66040),
        (MODEL, usage(100, 257), "output_bound", 2256),
        (MODEL, usage(True, 5), "invalid_usage", None),
        (MODEL, usage(100, 5) | {"total_tokens": 1}, "invalid_usage", None),
        ("private-value", USAGE, "model_mismatch", None),
        (MODEL, USAGE, None, 142),
    ],
)
def test_order(tmp_path, first, model, data, fault, cost):
    s = timeout(tmp_path)
    if first:
        assert s.confirm("a", 66040)
    assert s.receipt("a", data, model, late=True) == (fault is None)
    if not first:
        assert s.confirm("a", 66040)
    old = snapshot(s)
    assert not s.receipt("a", data, model, late=True)
    assert not s.confirm("a", 66040)
    with pytest.raises(Conflict):
        s.valid_response("a")
    assert old == snapshot(s) and "private-value" not in str(old)
    row = s.db.execute("select * from charges").fetchone()
    assert row["cost"] == cost and row["status"] == "confirmed"
    if cost:
        assert json.loads(row["usage"]) == data
    for stage in (s, new(tmp_path, "restart")):
        r = stage.report()
        assert r["used"] == r["confirmed"] == 66040
        assert r["unknown"] == r["held"] == r["valid_responses"] == 0
        assert r["block_reasons"] == ([fault] if fault else [])
        if fault:
            with pytest.raises(Conflict):
                stage.reserve("b", 100, META)


@pytest.mark.parametrize("first", [True, False])
def test_no_adoption(tmp_path, first):
    s = new(tmp_path)
    _, engine = smoke.prepare(tmp_path, "dual", 1)

    def fail(req):
        raise httpx.ReadTimeout("synthetic")

    engine.gateway.adapter = Adapter(
        s, httpx.MockTransport(fail), lambda: "synthetic-test-only"
    )
    before = engine.state
    with pytest.raises(Conflict):
        engine.execute("step")
    key = s.db.execute("select attempt from charges").fetchone()[0]
    if first:
        assert s.confirm(key, 66040)
    assert not s.receipt(key, usage(33000, 5), MODEL, late=True)
    if not first:
        assert s.confirm(key, 66040)
    assert before == engine.state
    assert not engine.store.query(
        "select * from adoptions where adopted_attempt_id=?", (key,)
    )
    assert s.report()["block_reasons"] == ["input_bound"]


def test_invoice_only(tmp_path):
    s = timeout(tmp_path)
    assert s.confirm("a", 0)
    assert not s.report()["blocked"] and s.report()["used"] == 0
    assert s.reserve("b", 100, META)


def test_conflicts(tmp_path):
    s = timeout(tmp_path)
    assert s.receipt("a", USAGE, MODEL, late=True)
    assert s.confirm("a", 130)
    for _ in range(2):
        assert not s.confirm("a", 155)
        assert not s.receipt("a", usage(33000, 5), MODEL, late=True)
    t = new(tmp_path, "again")
    assert t.report()["block_reasons"] == [
        "input_bound",
        "invoice_conflict",
        "receipt_conflict",
    ]
    assert t.report()["confirmed"] == t.report()["used"] == 130
    assert t.report()["estimated"] == 142
    assert t.db.execute("select count(*) from evidence").fetchone()[0] == 3
    assert (
        t.db.execute(
            "select count(*) from transitions where state='invoice_conflict'"
        ).fetchone()[0]
        == 1
    )
    with pytest.raises(Conflict):
        t.reserve("b", 100, META)


@pytest.mark.parametrize("event", ["confirmed", "late", "invoice_conflict"])
def test_rollback(tmp_path, event):
    s = timeout(tmp_path)
    if event != "confirmed":
        assert s.confirm("a", 12)
    old = snapshot(s)
    s.db.execute(f"""create trigger fail before insert on transitions when new.state='{event}'
    begin select raise(abort,'rollback'); end""")
    with pytest.raises(sqlite3.IntegrityError):
        if event == "late":
            s.receipt("a", usage(33000, 5), MODEL, late=True)
        else:
            s.confirm("a", 13)
    assert snapshot(s) == old


def test_two_connections(tmp_path):
    s = timeout(tmp_path)
    t = new(tmp_path, "second")
    barrier = Barrier(2)

    def run(invoice):
        barrier.wait()
        if invoice:
            return s.confirm("a", 66040)
        return t.receipt("a", usage(33000, 5), MODEL, late=True)

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(run, [True, False])) == [True, False]
    for stage in (s, t):
        r = stage.report()
        assert r["used"] == r["estimated"] == r["confirmed"] == 66040
        assert r["block_reasons"] == ["input_bound"]


def test_d0_migration(tmp_path):
    s = timeout(tmp_path)
    assert s.confirm("a", 66040)
    s.db.executescript("""drop table evidence;
    insert into charges(attempt,status,reserved) values('orphan','unknown',10);
    insert into transitions(attempt,state) values('orphan','unknown');""")
    s.db.close()
    t = new(tmp_path, "reload")
    assert not t.confirm("orphan", 10)
    assert not t.receipt("a", usage(33000, 5), MODEL, late=True)
    assert "input_bound" in t.report()["block_reasons"]
    assert t.report()["used"] == 66050
    assert t.db.execute("pragma integrity_check").fetchone()[0] == "ok"


def test_lock_with_capacity(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-only-value")
    for module in (deepseek, smoke):
        monkeypatch.setattr(module, "trusted_bound", lambda: 98976)
    policy = Policy("fake", 1000000, 6, False)
    s = Stage(tmp_path / "locked", policy)
    with pytest.raises(Conflict, match="D-0"):
        s.reserve("x", deepseek.trusted_bound(), META)
    with pytest.raises(Conflict, match="D-0"):
        Adapter(
            s,
            httpx.MockTransport(lambda request: pytest.fail()),
            lambda: "synthetic-only-value",
        )
    with pytest.raises(Conflict, match="D-0"):
        smoke.run(tmp_path, policy)
    assert s.report()["local_checks"] == 0


def test_capacity():
    assert 5 * price(usage(98976, 256), "peak")[0] == 1000000
    assert 5 * price(usage(98977, 256), "peak")[0] > 1000000
    assert deepseek.trusted_bound() is None


def test_old_invalid_usage(tmp_path):
    s = timeout(tmp_path)
    s.db.executescript("""drop table evidence;
        insert into transitions(attempt,state) values('a','invalid_usage');""")
    s.db.close()
    t = new(tmp_path, "migrated")
    assert t.confirm("a", 1)
    assert t.report()["block_reasons"] == ["invalid_usage"]
    assert new(tmp_path, "again").report()["block_reasons"] == ["invalid_usage"]
