import asyncio
import multiprocessing
import os
import sqlite3
from copy import copy
from unittest.mock import patch

import httpx
import pytest
from eden import pilot
from eden.core import Conflict
from eden.p33b_run import run
from eden.p33br_audit import KEY, Prefix
from eden.p33br_budget import Recovery, evidence, exclusive, reconcile, terms
from eden.p33br_fixture import synthetic
from eden.p33br_report import merge


@pytest.fixture(scope="module")
def prefix(tmp_path_factory):
    with pilot.offline():
        return synthetic(tmp_path_factory.mktemp("sealed"))


@pytest.fixture
def a(prefix, tmp_path):
    with pilot.offline():
        x = copy(prefix)
        x.root = tmp_path / "journal"
        x.path = x.root / "stage.sqlite3"
        x.marker = x.root.with_suffix(".initialized")
        x.spent = x.root.with_suffix(".consumed")
        yield x
        assert prefix.unchanged()


def settle(a, amount=0):
    return reconcile(
        a, evidence(a, "账单" if amount else "未扣费", "offline-only", amount)
    )


def authorize(a):
    return terms(a, settle(a)["records"])


def test_unknown(a):
    rows, s = merge(a)
    assert s["bill"]["faults"] and not s["dispatch_allowed"] and s["B"]["attempts"] == 0
    assert (
        rows[47]["attempted"]
        and rows[47]["action"] is None
        and s["pairs"] == [10, 9, 9]
    )
    with pytest.raises(sqlite3.Error), exclusive(a) as lock:
        Recovery(a, terms(a, []), lock)
    with pytest.raises(Conflict):
        evidence(a, "账单", "not-a-proof", 0)


@pytest.mark.parametrize("amount", [0, 532, 27033])
def test_invoice(a, amount):
    b = settle(a, amount)
    assert settle(a, amount) == b and b["confirmed"] == amount and b["held"] == 0
    rows, s = merge(a)
    assert (
        s["budget"]["used"] == a.estimated + amount
        and s["budget"]["project"] == a.history["used"] + a.estimated + amount
    )
    assert bool(b["faults"]) == (amount > 27032) and not rows[47]["valid"]
    assert settle(a, 123)["faults"]
    with pytest.raises(Conflict), exclusive(a) as lock:
        Recovery(a, terms(a, merge(a)[1]["bill"]["records"]), lock)


@pytest.mark.parametrize(
    "model,i,o,ok",
    [
        (pilot.MODEL, 10, 5, True),
        ("wrong", 10, 5, False),
        (pilot.MODEL, 12500, 1, False),
        (pilot.MODEL, 10, 257, False),
    ],
)
def test_late(a, model, i, o, ok):
    u = {
        "prompt_tokens": i,
        "completion_tokens": o,
        "total_tokens": i + o,
        "prompt_cache_hit_tokens": 0,
        "prompt_cache_miss_tokens": i,
    }
    bill = reconcile(
        a, evidence(a, "迟到用量", "offline-only", 2 * i + 8 * o, model, u)
    )
    assert (not bill["faults"]) == ok and bill["confirmed"] is None
    assert not merge(a)[0][47]["adopted"]
    if not ok:
        assert settle(a)["faults"]


def test_lost(a):
    approval = authorize(a)
    a.path.rename(a.path.with_suffix(".lost"))
    with pytest.raises(Conflict):
        settle(a)
    with pytest.raises(sqlite3.Error), exclusive(a) as lock:
        Recovery(a, approval, lock)
    assert not a.path.exists()


def test_limits(a):
    bill = settle(a)
    with pytest.raises(Conflict), exclusive(a) as lock:
        Recovery(a, terms(a, bill["records"], daily=1), lock)
    with exclusive(a) as lock:
        stage = Recovery(a, terms(a, bill["records"], [5, 210, 900]), lock)
        c = a.cases[48]
        assert stage.amount(c) > c["cost"]
        with pytest.raises(Conflict):
            stage.hold(a.cases[47], a.cases[47]["quote"], a.cases[47]["context"])
        stage.hold(c, c["quote"], c["context"])
        assert stage.report(0, slots=0)["used"] == a.estimated + stage.amount(c)
        stage.db.close()


def compete(a, approval, queue, crash):
    try:
        with exclusive(a) as lock:
            stage = Recovery(a, approval, lock)
            c = a.cases[48]
            stage.hold(c, c["quote"], c["context"])
            stage.sent(c["case_id"])
            if crash:
                os._exit(9)
            queue.put(1)
    except (Conflict, BlockingIOError):
        queue.put(0)


@pytest.mark.parametrize("crash", [False, True])
def test_process(a, crash):
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    approval = authorize(a)
    workers = [
        ctx.Process(target=compete, args=(a, approval, q, crash))
        for _ in range(1 if crash else 2)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join(20)
        assert w.exitcode == (9 if crash else 0)
    if not crash:
        assert sum(q.get(timeout=2) for _ in workers) == 1
    assert merge(a)[1]["B"]["attempts"] == 1
    with pytest.raises(Conflict), exclusive(a) as lock:
        Recovery(a, approval, lock)


def test_changed(a):
    approval = authorize(a)
    with exclusive(a) as lock:
        stage = Recovery(a, approval, lock)
        c = a.cases[48]
        stage.hold(c, c["quote"], c["context"])
        stage.db.execute(
            "CREATE TEMP TRIGGER abort_sent BEFORE INSERT ON transitions WHEN new.state='sent' BEGIN SELECT RAISE(ABORT,'stop'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            stage.sent(c["case_id"])
        assert not stage.dispatched_row(c["case_id"])
        stage.db.execute("DROP TRIGGER abort_sent")
        with patch.object(a, "unchanged", return_value=False), pytest.raises(Conflict):
            stage.sent(c["case_id"])
        assert stage.report()["unsent"] == 1
        stage.db.close()


@pytest.mark.parametrize(
    "exc,label",
    [
        (httpx.ConnectTimeout, "connect"),
        (httpx.PoolTimeout, "pool"),
        (httpx.WriteTimeout, "write"),
        (httpx.ReadTimeout, "read"),
        (httpx.ReadError, "transport"),
        (asyncio.CancelledError, "cancelled"),
        (None, "total"),
        (False, "freeze"),
    ],
)
def test_second_failure(a, tmp_path, exc, label):
    approval = authorize(a)
    seen = []

    async def handler(req):
        seen.append(1)
        if exc:
            raise exc("masked")
        if exc is None:
            await asyncio.sleep(0.12)
        else:
            with sqlite3.connect(a.path) as db:
                db.execute("UPDATE charges SET faults='external_freeze'")
        return pilot.synthetic(req)

    with exclusive(a) as lock:
        stage = Recovery(a, approval, lock)
        stage.total_timeout = 0.06
        rows, _ = run(
            stage,
            tmp_path / "world",
            "fixture-credential",
            httpx.MockTransport(handler),
        )
        assert seen == [1] and not rows[0]["adopted"] and rows[0]["attempted"]
        if exc is False:
            assert rows[0]["usage_cost"] and rows[0]["faults"] == "external_freeze"
        else:
            assert rows[0]["error_class"] == label and rows[0]["state"] == "unknown"
        stage.db.close()
    rows, s = merge(a)
    assert (
        rows[47]["case_id"] == KEY
        and s["B"]["attempts"] == 1
        and not rows[48]["adopted"]
    )
    with pytest.raises(Conflict), exclusive(a) as lock:
        Recovery(a, approval, lock)


def test_scaled_delay(a, tmp_path):
    approval = authorize(a)

    async def handler(req):
        await asyncio.sleep(0.08)
        return pilot.synthetic(req)

    from eden.p33b_run import unit

    with exclusive(a) as lock:
        stage = Recovery(a, approval, lock)
        stage.total_timeout = 0.24
        c = a.cases[48]
        row = a.blank(c)
        unit(
            row,
            c,
            tmp_path / "slow",
            stage,
            "fixture-credential",
            httpx.MockTransport(handler),
        )
        assert row["latency_ms"] > 60 and row["adopted"] and row["replay"]
        stage.db.close()


def test_manifest_tamper(prefix):
    path = prefix.first.with_name(".eden-p33b-v1") / "manifest.json"
    old = path.read_bytes()
    path.chmod(0o600)
    try:
        path.write_bytes(old.replace(b"E5-10-A02", b"E5-10-A03"))
        assert not prefix.unchanged()
        with pytest.raises(Conflict):
            Prefix(prefix.first, True)
    finally:
        path.write_bytes(old)
        path.chmod(0o400)


def test_difference(a):
    from copy import deepcopy

    from eden.p33br_difference import difference

    a.events = deepcopy(a.events)
    for k in a.rows:
        a.events[k][1][1]["北京"] = "2026-12-25T15:07:04+08:00"
    head = "user_id,start_time_iso,end_time_iso,model,name,"
    row = "fixture,2026-12-25T15:00:00+08:00,2026-12-25T16:00:00+08:00,deepseek-flash,deepseek-flash,"
    amount = (
        head
        + "api_key_name,api_key,project_id,type,price,amount\n"
        + "".join(
            row + "label,masked,project," + v + "\n"
            for v in (
                "input_cache_hit_tokens,0.00000004,1536",
                "input_cache_miss_tokens,0.000002,70676",
                "output_tokens,0.000008,240",
                "request_count,,48",
            )
        )
    ).encode()
    cost = (
        head + "wallet_type,currency,cost\n" + row + "Paid,CNY,0.14333344\n"
    ).encode()
    for bad, other in [
        (amount.replace(b",48", b",49"), cost),
        (amount, cost.replace(b"344", b"345")),
        (amount, cost.replace(b"Paid", b"Gift")),
        (amount.replace(b"label", b"other", 1), cost),
        (amount.replace(b"1536", b"1535"), cost),
        (amount, cost.replace(b"T15:", b"T14:")),
        (amount.replace(b"0.000002,", b"0.000003,"), cost),
    ]:
        with pytest.raises(Conflict):
            difference(a, bad, other)
    item = difference(a, amount, cost)
    assert (
        item["hundredths_microyuan"] == 45344 and item["usage"]["total_tokens"] == 1717
    )
    bill = reconcile(a, item)
    assert (
        bill == reconcile(a, item)
        and bill["estimated"] == 454
        and bill["confirmed"] is None
    )
    assert bill["held"] == 0 and not bill["faults"]
    rows, s = merge(a)
    assert rows[47]["action"] is None and s["budget"]["used"] == a.estimated + 454
    with exclusive(a) as lock:
        stage = Recovery(a, terms(a, bill["records"]), lock)
        assert stage.prefix()["sequence"] == 49
        stage.db.close()
