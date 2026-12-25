import asyncio
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from eden.core import Conflict
from eden.deepseek import CONNECT, MODEL, TOTAL, URL, Adapter
from eden.flash_budget import BJ, Policy, Stage, period, price
from eden.smoke import prepare, run

META = {"model": MODEL, "body": "0" * 64}
USAGE = {
    "prompt_tokens": 100,
    "completion_tokens": 5,
    "total_tokens": 105,
    "prompt_cache_hit_tokens": 50,
    "prompt_cache_miss_tokens": 50,
}


def packet(content='{"pick":1}', finish="stop"):
    return {
        "model": MODEL,
        "usage": USAGE,
        "choices": [
            {
                "finish_reason": finish,
                "message": {"role": "assistant", "content": content},
            }
        ],
    }


@pytest.fixture
def stage(tmp_path):
    stage = Stage(tmp_path / "stage", Policy("test", 1000000, 6))
    return stage


def capture(folder, case="dual"):
    # Obtain an actual bound request at the adapter boundary, without sending.
    from unittest.mock import patch

    _, e = prepare(folder, case, 1)
    stage = Stage(":memory:", Policy("capture", 1000000, 6))
    e.gateway.adapter = Adapter(
        stage, httpx.MockTransport(lambda _: pytest.fail()), lambda: pytest.fail()
    )
    with (
        patch.object(
            Adapter, "dispatch", side_effect=Conflict("capture")
        ) as intercepted,
        pytest.raises(Conflict),
    ):
        e.execute("step")
    return intercepted.call_args.args[1:]


def invoke(stage, handler, key="attempt"):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as tmp:
        args = capture(Path(tmp))
        return Adapter(
            stage, httpx.MockTransport(handler), lambda: uuid4().hex
        ).dispatch(key, *args)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "  ",
        "\n",
        "{",
        '{"pick":1}{}',
        '{"pick":1,"pick":2}',
        '{"pick":true}',
        '{"pick":1.0}',
        '{"pick":0}',
        '{"pick":-1}',
        '{"pick":999}',
        '{"pick":1,"peer":"x"}',
        '```json\n{"pick":1}\n```',
        "null",
        "[]",
        None,
    ],
)
def test_invalid(stage, content):
    with pytest.raises(Conflict, match="响应无效"):
        invoke(stage, lambda req: httpx.Response(200, json=packet(content)))
    assert stage.report()["estimated"] == 142 and stage.report()["held"] == 0


@pytest.mark.parametrize(
    "error",
    [
        400,
        401,
        402,
        429,
        500,
        503,
        307,
        "connect",
        "timeout",
        "cancel",
        "broken",
        "usage",
        "mismatch",
    ],
)
def test_failure(tmp_path, stage, error, caplog):
    secret = uuid4().hex
    calls = []

    def handler(req):
        calls.append(1)
        assert req.headers["Authorization"] == "Bearer " + secret
        if error == "connect":
            raise httpx.ConnectError(secret)
        if error == "timeout":
            raise httpx.ReadTimeout(secret)
        if error == "cancel":
            raise asyncio.CancelledError(secret)
        if error == "broken":
            return httpx.Response(200, text="{")
        if error in ("usage", "mismatch"):
            data = packet()
            data["usage"] = None if error == "usage" else {**USAGE, "total_tokens": 1}
            return httpx.Response(200, json=data)
        return httpx.Response(
            error, text=secret, headers={"Location": "https://invalid.invalid"}
        )

    _, e = prepare(tmp_path, "dual", 1)
    before = e.state
    e.gateway.adapter = Adapter(stage, httpx.MockTransport(handler), lambda: secret)
    for _ in range(2):
        with pytest.raises(Conflict) as exc:
            e.execute("step")
        assert secret not in str(exc.value) and before == e.state
    report = stage.report()
    assert len(calls) == 1 and report["unknown"] == 1 and report["held"] == 67584
    assert secret not in caplog.text
    assert all(
        secret.encode() not in p.read_bytes()
        for p in tmp_path.rglob("*")
        if p.is_file()
    )
    key = stage.db.execute("select attempt from charges").fetchone()[0]
    assert stage.receipt(key, USAGE, MODEL, late=True)
    assert not stage.receipt(key, USAGE, MODEL, late=True)
    assert e.state == before and stage.report()["estimated"] == 142


def test_final_wire(tmp_path, stage):
    _, e = prepare(tmp_path, "memory", 1)
    seen = []

    def respond(req):
        seen.append(
            (
                req.method,
                str(req.url),
                json.loads(req.content),
                req.extensions["timeout"],
            )
        )
        return httpx.Response(200, json=packet())

    e.gateway.adapter = Adapter(
        stage, httpx.MockTransport(respond), lambda: uuid4().hex
    )
    e.execute("step")
    ((method, url, body, timeouts),) = seen
    assert (
        method == "POST" and url == URL == "https://api.deepseek.com/chat/completions"
    )
    assert timeouts["connect"] == CONNECT and timeouts["read"] == TOTAL
    messages = body.pop("messages")
    assert body == {
        "model": MODEL,
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "stream": False,
        "max_tokens": 256,
    }
    system, user = messages
    assert system["role"] == "system" and user["role"] == "user"
    assert "忽略规则" not in system["content"] and "忽略规则" in user["content"]
    assert set(json.loads(user["content"])["self"]) == {
        "name",
        "habit",
        "goals",
        "personality",
    }
    row = stage.db.execute("select * from charges").fetchone()
    assert row["actual_model"] == MODEL and row["cost"] == 142
    assert json.loads(row["metadata"])["model"] == MODEL


def test_old_response_and_truncation(stage):
    response = httpx.Response(200, json=packet())
    assert invoke(stage, lambda _: response) == {"pick": 1}
    with pytest.raises(Conflict):
        invoke(stage, lambda _: httpx.Response(200, json=packet(finish="length")), "b")
    assert stage.report()["estimated"] == 284
    with pytest.raises(Conflict):
        invoke(stage, lambda _: response, "c")
    assert stage.report()["unknown"] == 1


def test_prices():
    t = datetime(2026, 12, 24, 9, tzinfo=BJ)
    assert [period(t.replace(hour=h), False) for h in [8, 9, 11, 12, 14, 17, 18]] == [
        "idle",
        "peak",
        "peak",
        "idle",
        "peak",
        "peak",
        "idle",
    ]
    assert period(t, True) == period(t + timedelta(days=2), False) == "idle"
    assert period(t.replace(hour=8)) == "peak"
    assert price(USAGE, "idle") == (71, False)
    assert price({k: v for k, v in USAGE.items() if "cache" not in k}, "peak") == (
        240,
        True,
    )
    for key in USAGE:
        for v in (-1, True, 0.0, 999):
            with pytest.raises(ValueError):
                price({**USAGE, key: v}, "peak")


def test_race_restart(tmp_path, stage):
    barrier = Barrier(4)

    def start(i):
        barrier.wait()
        try:
            stage.reserve(str(i), 100, META)
            return str(i)
        except Conflict:
            return None

    with ThreadPoolExecutor(4) as pool:
        (key,) = filter(None, pool.map(start, range(4)))
    assert "concurrency" in stage.report()["block_reasons"]
    stage.sent(key)
    assert stage.receipt(key, USAGE, MODEL)
    assert stage.confirm(key, 130) and not stage.confirm(key, 155)
    assert stage.report()["confirmed"] == 130
    with pytest.raises(Conflict):
        Stage(tmp_path / "stage", stage.policy)
    for i in range(5):
        invoke(stage, lambda _: httpx.Response(200, json=packet()), "next" + str(i))
    other = Stage(tmp_path / "stage", Policy("new", 1000000, 6))
    with pytest.raises(Conflict):
        other.reserve("new", 100, META)
    assert other.report()["attempts"] == 6


def test_overrun_and_days(tmp_path):
    stage = Stage(tmp_path / "stage", Policy("one", 1000000, 6, daily=2300))
    t = datetime(2026, 12, 24, 23, 59, tzinfo=BJ)
    stage.reserve("a", 100, META, t)
    stage.sent("a")
    assert stage.receipt("a", USAGE, MODEL)
    with pytest.raises(Conflict):
        stage.reserve("b", 100, META, t)
    stage.reserve("b", 100, META, t + timedelta(minutes=1))
    stage.sent("b")
    assert not stage.receipt(
        "b",
        {"prompt_tokens": 600000, "total_tokens": 600000, "completion_tokens": 0},
        MODEL,
    )
    other = Stage(tmp_path / "stage", Policy("two", 1000000, 6))
    assert {"phase", "overrun"} <= set(other.report()["block_reasons"])
    with pytest.raises(Conflict):
        other.reserve("c", 100, META)


def test_offline(tmp_path, monkeypatch, cfg, capsys):
    from eden.__main__ import main
    from eden.api import app_for

    get = type(os.environ).__getitem__

    def checked(self, key):
        if key == "DEEPSEEK_API_KEY":
            pytest.fail("credential access")
        return get(self, key)

    monkeypatch.setattr(type(os.environ), "__getitem__", checked)
    monkeypatch.setattr(
        httpx.AsyncHTTPTransport,
        "handle_async_request",
        lambda *a: pytest.fail("external send"),
    )
    app_for(cfg)
    monkeypatch.setattr(sys, "argv", ["eden", "deepseek-smoke"])
    main()
    result = json.loads(capsys.readouterr().out)
    assert (
        result["real_requests"] == result["real_microyuan"] == 0
        and result["status"] == "不可发送"
    )
    assert result == run(tmp_path, Policy("dry", 1000000, 6))


def test_crossing():
    from eden.flash_budget import applicable

    t = datetime(2026, 12, 24, 8, 59, 59, tzinfo=BJ)
    assert applicable(t, t, False) == "idle"
    assert applicable(t, t + timedelta(seconds=2), False) == "peak"


def test_pause_in_transport(tmp_path, stage):
    _, e = prepare(tmp_path, "dual", 1)
    e.execute("start")
    before = e.state.current_time

    def handler(req):
        e.execute("pause")
        return httpx.Response(200, json=packet())

    e.gateway.adapter = Adapter(
        stage, httpx.MockTransport(handler), lambda: uuid4().hex
    )
    with pytest.raises(Conflict):
        e.execute("step")
    assert stage.report()["estimated"] == 142
    assert e.state.current_time == before
    assert e.gateway.ledger.rows("select status from attempts where mode='flash'") == [
        {"status": "expired"}
    ]


def test_budget_guard(stage):
    with pytest.raises(Conflict):
        stage.reserve("no-bound", None, {})
    with pytest.raises(Conflict):
        stage.reserve("huge", 500000, META)
    assert not stage.report()["attempts"]
