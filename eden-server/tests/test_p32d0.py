import json
import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from eden import deepseek, flash_budget, smoke
from eden.__main__ import main
from eden.core import Conflict
from eden.deepseek import MODEL, Adapter
from eden.flash_budget import Policy, Stage
from test_flash import META, USAGE, capture, packet


def new(path, name="first"):
    return Stage(path / "charges", Policy(name, 1000000, 6))


def usage(i, o):
    return {"prompt_tokens": i, "completion_tokens": o, "total_tokens": i + o}


def exercise(path, data, accepted=False):
    s = new(path)
    _, e = smoke.prepare(path, "dual", 1)
    e.gateway.adapter = Adapter(
        s,
        httpx.MockTransport(lambda _: httpx.Response(200, json=data)),
        lambda: uuid4().hex,
    )
    before = e.state
    if accepted:
        e.execute("step")
    else:
        with pytest.raises(Conflict):
            e.execute("step")
        assert before == e.state
    key = s.db.execute("select attempt from charges").fetchone()[0]
    assert e.store.query(
        "select count(*) n from adoptions where adopted_attempt_id=?", (key,)
    )[0]["n"] == int(accepted)
    assert s.report()["valid_responses"] == int(accepted)
    return s, key


@pytest.mark.parametrize(
    "model",
    [
        None,
        False,
        42,
        {},
        [],
        "",
        "  ",
        "deepseek-flash-01",
        "deepseek-v4-pro",
        "deepseek-unknown",
        "deepseek-synthetic",
        "missing",
    ],
)
def test_model(tmp_path, model):
    data = packet() | {"model": model, "usage": usage(100, 5)}
    if model == "missing":
        del data["model"]
    s, key = exercise(tmp_path, data)
    r = s.report()
    assert (
        r["unknown"] == 1
        and r["held"] == r["used"] == 67584
        and "model_mismatch" in r["block_reasons"]
    )
    row = s.db.execute("select * from charges").fetchone()
    assert (
        json.loads(row["usage"]) == usage(100, 5)
        and row["cost"] is row["confirmed"] is None
    )
    assert not s.receipt(key, USAGE, MODEL, late=True)
    with pytest.raises(Conflict):
        new(tmp_path, "second").reserve("next", 32768, META)


@pytest.mark.parametrize(
    "i,o,hit,cost,fault",
    [
        (32768, 256, False, 67584, None),
        (33000, 5, False, 66040, "input_bound"),
        (50000, 5, False, 100040, "input_bound"),
        (100, 257, False, 2256, "output_bound"),
        (33000, 5, True, 1360, "input_bound"),
    ],
)
def test_limits(tmp_path, i, o, hit, cost, fault):
    u = usage(i, o)
    if hit:
        u.update(prompt_cache_hit_tokens=i, prompt_cache_miss_tokens=0)
    s, key = exercise(tmp_path, packet() | {"usage": u}, not fault)
    r = s.report()
    assert r["estimated"] == r["used"] == cost and r["held"] == r["unknown"] == 0
    assert r["overrun_microyuan"] == max(0, cost - 67584)
    if fault:
        assert fault in r["block_reasons"]
        assert s.confirm(key, 1)
        t = new(tmp_path, "second")
        assert t.report()["used"] == 1 and fault in t.report()["block_reasons"]
        with pytest.raises(Conflict):
            t.reserve("next", 32768, META)


@pytest.mark.parametrize(
    "bad",
    [
        {},
        usage(-1, 5),
        usage(True, 5),
        USAGE | {"total_tokens": 0},
        USAGE | {"prompt_cache_hit_tokens": 1},
        usage(100, 5) | {"prompt_cache_hit_tokens": 0},
    ],
)
def test_untrusted(tmp_path, bad):
    s, key = exercise(tmp_path, packet() | {"usage": bad})
    assert s.report()["unknown"] == 1 and s.report()["held"] == 67584
    assert not s.receipt(key, USAGE, "deepseek-v4-pro", late=True)
    assert (
        s.report()["estimated"] == 0 and "model_mismatch" in s.report()["block_reasons"]
    )


def test_six_unsent(tmp_path):
    args = capture(tmp_path)
    s = new(tmp_path)

    def fail():
        raise ValueError

    a = Adapter(s, httpx.MockTransport(lambda _: pytest.fail()), fail)
    for i in range(6):
        with pytest.raises(Conflict, match="未发送"):
            a.dispatch(str(i), *args)
    r = s.report()
    assert r["local_checks"] == r["unsent"] == 6
    assert r["used"] == r["attempts"] == r["dispatched"] == r["held"] == 0
    assert (
        s.db.execute(
            "select count(*) from transitions where state='unsent'"
        ).fetchone()[0]
        == 6
    )
    ok = Adapter(
        s,
        httpx.MockTransport(lambda _: httpx.Response(200, json=packet())),
        lambda: uuid4().hex,
    )
    assert ok.dispatch("next", *args) == {"pick": 1}
    assert s.report()["dispatched"] == 1 and s.report()["used"] == 142


def test_transactions(tmp_path, monkeypatch):
    s = new(tmp_path)
    t = new(tmp_path, "second")
    for i in range(5):
        s.reserve(str(i), 100, META)
        s.sent(str(i))
        assert s.receipt(str(i), USAGE, MODEL)
    barrier = Barrier(2)

    def reserve(stage):
        barrier.wait()
        try:
            stage.reserve("last", 100, META)
            return stage
        except Conflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        (winner,) = filter(None, pool.map(reserve, [s, t]))
        assert t.report()["reserved_count"] == 1 and t.report()["attempts"] == 6
        winner.sent("last")
        assert not s.unsent("last")
        assert new(tmp_path, "restart").report()["in_flight"] == 1
        with monkeypatch.context() as patch:
            patch.setattr(flash_budget, "OUTPUT", 1000)
            patch.setitem(flash_budget.RATES, "peak", (1, 1, 1))
            s.db.execute(
                "CREATE TRIGGER rollback_test BEFORE INSERT ON transitions WHEN NEW.state='late' BEGIN SELECT RAISE(ABORT,'test'); END"
            )
            with pytest.raises(sqlite3.IntegrityError):
                s.receipt("last", USAGE, MODEL, late=True)
            assert s.report()["in_flight"] == 1
            s.db.execute("DROP TRIGGER rollback_test")

            def finish(stage):
                barrier.wait()
                return stage.receipt("last", USAGE, MODEL, late=True)

            assert sum(pool.map(finish, [s, t])) == 1
        assert s.report()["used"] == 6 * 142 and s.report()["dispatched"] == 6
        with pytest.raises(Conflict):
            t.reserve("extra", 100, META)


def test_late_limit(tmp_path, monkeypatch):
    s = new(tmp_path)
    s.reserve("a", 100, META)
    s.sent("a")
    assert not s.receipt("a", None, reason="timeout")
    monkeypatch.setattr(flash_budget, "OUTPUT", 1000)
    assert not s.receipt("a", usage(101, 257), MODEL, late=True)
    assert {"input_bound", "output_bound", "overrun"} <= set(
        s.report()["block_reasons"]
    )
    assert not s.receipt("a", USAGE, MODEL, late=True)
    assert s.report()["used"] == 2258


def test_migration(tmp_path):
    db = sqlite3.connect(tmp_path / "charges")
    db.executescript("""
    CREATE TABLE charges(attempt TEXT PRIMARY KEY,experiment TEXT,day TEXT,reserved INTEGER,
          cost INTEGER,confirmed INTEGER,status TEXT,reason TEXT,rate TEXT,usage TEXT,
          missing_split INTEGER,metadata TEXT,actual_model TEXT);
    INSERT INTO charges(attempt,experiment,reserved,status,cost) VALUES
      ('a','old',100,'unknown',NULL),('b','old',100,'estimated',110),('c','old',200,'unsent',0);
    CREATE TABLE transitions(attempt TEXT,state TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);
    INSERT INTO transitions(attempt,state) VALUES('a','unknown');
    """)
    db.close()
    s = new(tmp_path)
    assert not s.receipt("a", USAGE, MODEL, late=True)
    assert s.report()["held"] == 100 and s.report()["used"] == 210
    assert {"overrun", "legacy_unverified", "unknown"} <= set(
        s.report()["block_reasons"]
    )
    assert (
        s.db.execute("select state from transitions order by rowid").fetchone()[0]
        == "unknown"
    )
    assert (
        new(tmp_path, "second").db.execute("pragma integrity_check").fetchone()[0]
        == "ok"
    )


@pytest.mark.parametrize(
    "attack",
    [
        "role",
        "private",
        "extra",
        "options",
        "expired",
        "actor",
        "route",
        "model",
        "output",
        "url",
        "system",
    ],
)
def test_preflight(tmp_path, monkeypatch, attack):
    req, w, c, kind, limits = capture(
        tmp_path, "memory" if attack == "private" else "dual"
    )
    body = req.body
    if attack == "role":
        body["messages"][1]["role"] = "system"
    if attack == "private":
        body["messages"][1]["content"] += smoke.PRIVATE
    if attack == "extra":
        body["extra"] = True
    if attack == "options":
        c.options.reverse()
    if attack == "expired":
        c.options[0].deadline = c.minute
    if attack == "actor":
        c.actor_id = "A02"
    if attack == "route":
        kind = "plan"
    if attack == "model":
        body["model"] = "deepseek-v4-pro"
    if attack == "output":
        body["max_tokens"] = 257
    if attack == "url":
        monkeypatch.setattr(deepseek, "URL", "https://invalid.invalid")
    if attack == "system":
        body["messages"][0]["content"] += smoke.INJECTION
    s = new(tmp_path)
    a = Adapter(s, httpx.MockTransport(lambda _: pytest.fail()), lambda: pytest.fail())
    with pytest.raises(Conflict):
        a.dispatch("key", req, w, c, kind, limits)
    assert s.report()["local_checks"] == 0


def test_stop(monkeypatch, capsys):
    for module in (smoke, deepseek):
        monkeypatch.setattr(module, "trusted_bound", lambda: 100)

    def deny(*a, **kw):
        pytest.fail()

    monkeypatch.setattr(deepseek, "credential", deny)
    monkeypatch.setattr(smoke, "run", deny)
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", deny)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "eden",
            "deepseek-smoke",
            "--paid",
            "--experiment",
            "fake",
            "--max-microyuan",
            "1000000",
            "--max-attempts",
            "6",
        ],
    )
    with pytest.raises(SystemExit):
        main()
    assert "D-0" in capsys.readouterr().err
    with pytest.raises(Conflict, match="D-0"):
        Adapter(Stage(":memory:", Policy("fake", 1000000, 6, False)))


@pytest.mark.parametrize(
    "code,msg",
    [(2, "未配置"), (1, "格式不符合本地要求"), (0, "本地格式通过，未联网验证")],
)
def test_key(tmp_path, monkeypatch, capsys, caplog, code, msg):
    def deny(*args, **kw):
        pytest.fail()

    import socket

    import eden.__main__ as cli

    for obj, name in [
        (httpx, "AsyncClient"),
        (socket.socket, "connect"),
        (cli, "load"),
        (cli, "Engine"),
        (sqlite3, "connect"),
    ]:
        monkeypatch.setattr(obj, name, deny)
    monkeypatch.chdir(tmp_path)
    secret = uuid4().hex + (" " if code == 1 else "")
    monkeypatch.setattr(
        os, "environ", {} if code == 2 else {"DEEPSEEK_API_KEY": secret}
    )
    monkeypatch.setattr(sys, "argv", ["eden", "deepseek-key-check"])
    with pytest.raises(SystemExit) as exc:
        main()
    out, err = capsys.readouterr()
    assert exc.value.code == code and out == msg + "\n" and not err
    assert secret not in caplog.text and not list(tmp_path.iterdir())


def test_reserve_rollback_and_crash(tmp_path):
    s = new(tmp_path)
    s.db.execute(
        "CREATE TRIGGER fail BEFORE INSERT ON transitions BEGIN SELECT RAISE(ABORT,'rollback'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        s.reserve("k", 32768, META)
    assert s.report()["local_checks"] == 0
    s.db.execute("DROP TRIGGER fail")
    s.reserve("k", 32768, META)
    s.db.close()
    t = new(tmp_path, "restart")
    assert not t.unsent("k")
    assert t.report()["held"] == 67584 and t.report()["attempts"] == 1
    with pytest.raises(Conflict):
        t.reserve("next", 32768, META)


def test_redaction(tmp_path, caplog, capsys):
    secret = uuid4().hex
    s = new(tmp_path)
    s.reserve("k", 32768, META)
    s.sent("k")
    s.receipt("k", USAGE | {"extra": secret}, secret, secret)
    report = json.dumps(s.report())
    assert secret not in report + caplog.text + "".join(capsys.readouterr())
    assert all(
        secret.encode() not in p.read_bytes() for p in tmp_path.iterdir() if p.is_file()
    )
