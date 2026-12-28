import json
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from eden.core import Conflict
from eden.p33br_budget import exclusive
from eden.p34a_route import Personal
from eden.pilot import offline

from tools.eden_target_probe import send
from tools.eden_target_probe.__main__ import main, rehearse
from tools.eden_target_probe.freeze import schedule


@pytest.fixture(autouse=True)
def isolated():
    with offline():
        yield


@pytest.fixture
def samples():
    # Minimal wire fixture, explicitly ineligible for the real allowlist.
    body = {
        "model": "deepseek-flash",
        "max_tokens": 256,
        "messages": [
            {},
            {
                "content": json.dumps(
                    {"options": {"continue": [[1, {}]], "talk": [[2, {}]]}}
                )
            },
        ],
        "fixture": "x" * 2400,
    }
    r = Personal(
        "logical",
        "context",
        "id",
        "test",
        0,
        SimpleNamespace(ids=[1, 2]),
        body,
        (),
        {"inverse": [2, 1], "picks": [2, 1]},
    )
    menu = [[1, "continue", None], [2, "talk", "A02"]]
    return {
        "G1": (r, menu, None),
        "B": (replace(r, body=dict(body, fixture="b" * 2650)), menu, None),
    }


def test_rehearsal(samples):
    assert [x["dispatches"] for x in rehearse(samples)] == [6, 3]
    rows = schedule(samples)
    assert len({r.execution for _, r in rows}) == 6
    assert [x["label"] for x, _ in rows] == ["B", "G1", "G1", "B", "B", "G1"]
    with pytest.raises(Conflict):
        send.manifest(samples, False)


def test_binding(samples):
    r, menu, _ = samples["G1"]
    samples["B"] = r, menu[::-1], None
    with pytest.raises(Conflict):
        schedule(samples)


@pytest.mark.parametrize(
    "fault",
    [
        "timeout",
        "connection",
        "pick",
        "model",
        "usage",
        "broken",
        "over",
        "partial",
        "fallback",
        "interrupt",
    ],
)
def test_stop(tmp_path, samples, fault):
    f = tmp_path / "trial"
    m = send.manifest(samples, True)
    calls = []

    def handler(req):
        calls.append(len(req.content))
        if len(calls) == 1:
            return send.uncached_fixture(req)
        if fault == "timeout":
            raise TimeoutError
        if fault == "connection":
            raise httpx.ConnectError("offline")
        if fault == "interrupt":
            raise KeyboardInterrupt
        if fault == "broken":
            return httpx.Response(200, content=b"{")
        p = send.uncached_fixture(req).json()
        if fault == "model":
            p["model"] = "wrong"
        if fault == "usage":
            del p["usage"]
        if fault == "fallback":
            del p["usage"]["prompt_cache_hit_tokens"]
        if fault == "pick":
            p["choices"][0]["message"]["content"] = '{"pick":99}'
        if fault in ("over", "partial"):
            n = 12000 if fault == "over" else 5200
            p["usage"].update(
                prompt_tokens=n, prompt_cache_miss_tokens=n, total_tokens=n + 5
            )
        return httpx.Response(200, json=p)

    if fault == "fallback":
        send.execute(f, samples, m, handler=handler)
    else:
        with pytest.raises(Conflict):
            send.execute(f, samples, m, handler=handler)
    x = send.replay(f, samples, True)
    assert x["dispatches"] == len(calls)
    if fault == "fallback":
        assert x["complete"] and x["all_miss_fallback"] == 5
    elif fault == "partial":
        assert len(calls) == 4 and not x["pending"]
    elif fault == "over":
        assert x["peak"] == 26080 and not x["pending"] and len(calls) == 2
    else:
        assert len(calls) == 2 and x["pending"] and x["peak"] == 2040
        assert x["contexts"]["G1"]["invalid"] == int(fault == "pick")
    with pytest.raises(Conflict):
        send.execute(f, samples, m)
    assert send.replay(f, samples, True) == x


@pytest.mark.parametrize("fault", ["plan", "body", "seal", "marker", "crash"])
def test_tamper(tmp_path, samples, fault):
    f = tmp_path / "trial"
    m = send.manifest(samples, True)
    if fault == "plan":
        m["plan"][0]["execution"] = "wrong"
    elif fault == "body":
        samples["B"][0].body["fixture"] = "changed"
    elif fault == "crash":
        f.with_suffix(".consumed").touch()
    else:
        send.execute(f, samples, m)
        p = f / "sealed.json" if fault == "seal" else f.with_suffix(".consumed")
        p.write_text('"bad"')
        with pytest.raises(Conflict):
            send.replay(f, samples, True)
    with pytest.raises(Conflict):
        send.execute(f, samples, m)


def test_lock(tmp_path):
    a = SimpleNamespace(first=tmp_path / "stage", unchanged=lambda: True)
    a.first.with_suffix(".initialized").touch()
    with exclusive(a), pytest.raises(BlockingIOError), exclusive(a):
        pytest.fail()


@pytest.mark.parametrize(
    "args",
    [["--live", "B"], ["--live", "A", "--url", "x"], ["--live", "A", "--dry-run"]],
)
def test_cli(monkeypatch, args):
    monkeypatch.setattr("sys.argv", ["probe", *args])
    with pytest.raises(SystemExit):
        main()


def test_no_evidence(monkeypatch):
    from tools.eden_target_probe import freeze

    monkeypatch.setattr(freeze, "seals", lambda: "changed")
    with pytest.raises(Conflict):
        freeze.freeze()


def test_crash_after_dispatch(tmp_path, samples, monkeypatch):
    f = tmp_path / "run"
    m = send.manifest(samples, True)

    def fail(*args, **kwargs):
        raise RuntimeError("receipt unavailable")

    monkeypatch.setattr(send.ProbeStage, "receipt", fail)
    with pytest.raises(RuntimeError):
        send.execute(f, samples, m)
    result = send.replay(f, samples, True)
    assert result["dispatches"] == 1 and not result["complete"]
    assert (
        result["unknown_hold"]
        == result["pending"]
        == m["plan"][0]["quote"]["estimated_cost"]
    )
    with pytest.raises(Conflict):
        send.execute(f, samples, m)


def test_no_terminal(monkeypatch):
    monkeypatch.setattr(send.pilot_local, "terminal", lambda: False)
    monkeypatch.setattr(send.pilot_local, "read_credential", lambda: pytest.fail())
    with pytest.raises(Conflict):
        send.authorize({}, lambda: True)


def test_dry_preserves_marker(tmp_path, samples):
    f = tmp_path / "A"
    m = send.manifest(samples, True)
    send.execute(f, samples, m)
    before = send.replay(f, samples, True)
    rehearse(samples)
    assert not send.fresh(f) and before == send.replay(f, samples, True)
