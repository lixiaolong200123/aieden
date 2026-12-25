import json
import sqlite3
from multiprocessing import get_context
from uuid import uuid4

import httpx
import pytest
from eden import pilot, pilot_local
from eden.core import Conflict
from eden.flash_budget import MODEL, Policy, Stage
from eden.pilot_report import markdown, report

META = {"model": MODEL, "body": "a" * 64}
USAGE = {"prompt_tokens": 8, "completion_tokens": 1, "total_tokens": 9}


def run(tmp_path, change, which=1):
    calls = []
    secret = uuid4().hex
    p = pilot.Pilot(tmp_path)

    def handle(request):
        calls.append(request.url)
        packet = pilot.synthetic(request).json()
        if len(calls) == which:
            return change(packet, secret, p)
        return httpx.Response(200, json=packet)

    p.execute(tmp_path / "stage", secret, httpx.MockTransport(handle))
    r = report(p)
    assert len(calls) == len(p.transports) == r["attempts"]
    assert all(str(url) == pilot.ds.URL for url in calls)
    assert secret not in json.dumps(r) + markdown(r) + "".join(p.stage.db.iterdump())
    return r


@pytest.mark.parametrize("idx", [1, 2])
@pytest.mark.parametrize(
    "failure",
    [
        401,
        402,
        429,
        500,
        307,
        "model",
        "timeout",
        "disconnect",
        "object",
        "contradiction",
        "tool",
        "blank",
        "leak",
        "usage",
        "invalid",
        "over",
        "length",
        "duplicate",
        "bool",
        "extra",
        "wrong",
        "missing_split",
    ],
)
def test_failure(tmp_path, idx, failure):
    def change(packet, secret, p):
        c = packet["choices"][0]
        m = c["message"]
        if isinstance(failure, int):
            return httpx.Response(
                failure,
                json={"error": secret},
                headers={"Location": "https://invalid.example"},
            )
        if failure == "model":
            packet["model"] = "unknown-" + secret
        elif failure == "timeout":
            raise httpx.ReadTimeout(secret)
        elif failure == "disconnect":
            raise httpx.ReadError(secret)
        elif failure == "object":
            packet["object"] = "chat.completion.chunk"
        elif failure == "contradiction":
            packet["usage"]["prompt_tokens_details"]["cached_tokens"] = 1
        elif failure == "tool":
            packet["usage"]["server_tool_use"] = {"tool_search": 1}
        elif failure == "leak":
            packet["debug"] = secret
        elif failure == "blank":
            m["content"] = "   "
        elif failure == "usage":
            del packet["usage"]
        elif failure == "missing_split":
            del (
                packet["usage"]["prompt_cache_hit_tokens"],
                packet["usage"]["prompt_cache_miss_tokens"],
            )
        elif failure == "invalid":
            packet["usage"]["total_tokens"] = 0
        elif failure == "over":
            packet["usage"].update(
                prompt_tokens=80000, prompt_cache_miss_tokens=80000, total_tokens=80005
            )
        elif failure == "length":
            c["finish_reason"] = "length"
        elif failure == "duplicate":
            m["content"] = (
                '{"ok":true,"ok":true}' if idx == 1 else '{"pick":1,"pick":1}'
            )
        elif failure == "bool":
            m["content"] = '{"ok":1}' if idx == 1 else '{"pick":true}'
        elif failure == "extra":
            m["content"] = m["content"][:-1] + ',"extra":0}'
        elif failure == "wrong":
            m["content"] = '{"ok":false}' if idx == 1 else '{"pick":20}'
        return httpx.Response(200, json=packet)

    r = run(tmp_path, change, idx)
    assert r["attempts"] == idx and r["adoptions"] == 0 and not r["observation"]
    row = r["requests"][f"T{idx}"]
    assert not row["valid"] and row["invoice_confirmed"] is None
    assert r["requests"]["T1"]["valid"] == (idx == 2)
    if failure in ("model", "timeout", "disconnect", "usage", "invalid") or isinstance(
        failure, int
    ):
        assert row["unknown"] and row["usage_cost"] is None and r["stage"]["blocked"]
    if failure == "model":
        assert row["usage"] and row["response_model"].startswith("sha256:")
    if failure == "over":
        assert r["stage"]["blocked"] and row["usage_cost"] > row["reserved"]


@pytest.mark.parametrize("pick", [1, 4, 12, 14, 18])
def test_pair(tmp_path, pick):
    def change(packet, secret, p):
        packet["choices"][0]["message"]["content"] = json.dumps({"pick": pick})
        return httpx.Response(200, json=packet)

    r = run(tmp_path, change, 2)
    assert r["attempts"] == 2 and r["adoptions"] == 1 and r["real_attempts"] == 0
    assert r["observation"]["pick"] == pick
    assert r["replay"]["network_or_key_attempts"] == 0 and r["replay"]["hits"] == 9
    assert r["stage"]["used"] == 3128 and r["remaining_target"] == 96872
    assert all(x["verified_upper_bound"] is None for x in r["requests"].values())


@pytest.mark.parametrize("kind", ["stale", "changed", "scope", "invoice"])
def test_preflight_binding(tmp_path, kind):
    def change(packet, secret, p):
        if kind == "stale":
            p.engine.execute("speed", speed=2)
        elif kind == "changed":
            p.request.body["max_tokens"] = 1
        elif kind == "scope":
            with p.stage.write() as db:
                db.execute("UPDATE pilot SET scope='different'")
        return httpx.Response(200, json=packet)

    if kind == "invoice":
        p = pilot.Pilot(tmp_path)
        stage = pilot.PilotStage(":memory:", Policy("pair", 28100, 2))
        stage.authorize(p.quotes)
        stage.sent("T1")
        assert stage.receipt("T1", USAGE, MODEL)
        stage.valid_response("T1")
        stage.confirm("T1", 90000)
        with pytest.raises(Conflict):
            stage.sent("T2")
        assert stage.report()["dispatched"] == 1
        return
    r = run(tmp_path, change)
    assert r["attempts"] == 1 and r["requests"]["T1"]["valid"] and not r["adoptions"]


def test_budget(tmp_path):
    p = pilot.Pilot(tmp_path)
    for policy in (Policy("amount", 28099, 2), Policy("count", 100000, 1)):
        s = pilot.PilotStage(":memory:", policy)
        with pytest.raises(Conflict):
            s.authorize(p.quotes)
        assert not s.report()["attempts"]


@pytest.mark.parametrize("answer", ["", "yes", "同意最多两次", "取消"])
def test_rejection(monkeypatch, tmp_path, answer):
    p = pilot.Pilot(tmp_path)
    monkeypatch.setattr(pilot_local, "terminal", lambda: True)
    monkeypatch.setattr(pilot_local, "fresh", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    monkeypatch.setattr(
        pilot_local.os, "getenv", lambda *_: pytest.fail("credential read")
    )
    with pytest.raises(Conflict):
        pilot_local.authorize(p.quotes)


def test_missing(monkeypatch, tmp_path):
    p = pilot.Pilot(tmp_path)
    monkeypatch.setattr(pilot_local, "terminal", lambda: False)
    with pytest.raises(Conflict):
        pilot_local.authorize(p.quotes)
    monkeypatch.setattr(pilot_local, "terminal", lambda: True)
    monkeypatch.setattr(pilot_local, "fresh", lambda: False)
    with pytest.raises(Conflict):
        pilot_local.authorize(p.quotes)
    monkeypatch.setattr(pilot_local, "fresh", lambda: True)
    monkeypatch.setattr(pilot_local.os, "getenv", lambda *_: None)
    monkeypatch.setattr(pilot_local.getpass, "getpass", lambda _: "")
    with pytest.raises(Conflict):
        pilot_local.read_credential()


def test_restart_and_readonly(tmp_path, monkeypatch):
    root = tmp_path / "fixed"
    assert not pilot_local.status(root)["real_attempts"] and not root.exists()
    marker = pilot_local.initialize(root)
    marker.chmod(0o600)
    with pytest.raises(FileExistsError):
        pilot_local.initialize(root)
    path = root / "stage.sqlite3"
    s = pilot.PilotStage(path, Policy("test", 100000, 2, False))
    path.chmod(0o600)
    s.db.execute("CREATE TABLE outcome(result TEXT)")
    s.authorize(pilot.Pilot(tmp_path).quotes)
    marker.write_text(s.scope)
    monkeypatch.setattr(pilot, "fresh", lambda: True)
    s.sent("T1")
    s.db.close()
    stamp = path.stat().st_mtime_ns
    for _ in range(2):
        r = pilot_local.status(root)
        assert r["real_attempts"] == 1 and r["requests"]["T1"]["unknown"]
        assert r["stage"]["blocked"] and r["stage"]["held"] == 28100
    assert path.stat().st_mtime_ns == stamp
    path.write_bytes(b"corrupt")
    with pytest.raises(sqlite3.DatabaseError):
        pilot_local.status(root)
    assert path.read_bytes() == b"corrupt"


@pytest.mark.parametrize("cause", ["invoice_conflict", "model_mismatch", "experiment"])
def test_interleave(tmp_path, cause):
    path = tmp_path / "s"
    s = Stage(path, Policy("one", 2300, 2))
    t = Stage(path, Policy("two", 1000000, 6))
    s.reserve("prior", 100, META)
    s.sent("prior")
    assert s.receipt("prior", USAGE, MODEL)
    s.reserve("next", 100, META)
    if cause == "invoice_conflict":
        t.confirm("prior", 24)
        t.confirm("prior", 25)
    elif cause == "model_mismatch":
        t.receipt("prior", USAGE, "wrong", late=True)
    else:
        t.confirm("prior", 100)
    with pytest.raises(Conflict):
        s.sent("next")
    state, reason = t.db.execute(
        "select status,reason from charges where attempt='next'"
    ).fetchone()
    assert state == "unsent" and cause in reason


def test_rollback_and_adoption(tmp_path):
    path = tmp_path / "s"
    s = Stage(path, Policy("one", 2248, 1))
    t = Stage(path, Policy("two", 1000000, 6))
    s.reserve("a", 100, META)
    s.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON transitions
    WHEN NEW.state='sent' BEGIN SELECT RAISE(ABORT,'rollback'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        s.sent("a")
    assert t.report()["reserved_count"] == 1
    s.db.execute("DROP TRIGGER fail")
    s.sent("a")
    assert s.receipt("a", USAGE, MODEL)
    s.valid_response("a")
    t.receipt("a", USAGE, "wrong", late=True)
    with pytest.raises(Conflict), s.adoption(["a"]):
        pytest.fail("frozen")


def compete(path, name, barrier, queue):
    s = Stage(path, Policy(name, 2248, 1))
    s.policy = Policy("owner", 2248, 1)
    barrier.wait(timeout=15)
    try:
        s.sent("a")
    except Conflict:
        queue.put("released" if s.unsent("a") else "lost")
    else:
        queue.put("won")


def test_processes(tmp_path):
    path = tmp_path / "s"
    s = Stage(path, Policy("owner", 2248, 1))
    s.reserve("a", 100, META)
    ctx = get_context("spawn")
    barrier = ctx.Barrier(2)
    queue = ctx.Queue()
    workers = [
        ctx.Process(target=compete, args=(path, n, barrier, queue))
        for n in ("worker1", "worker2")
    ]
    for proc in workers:
        proc.start()
    for proc in workers:
        proc.join(20)
        assert proc.exitcode == 0
    assert sorted(queue.get(timeout=2) for _ in workers) == ["lost", "won"]
    assert s.report()["in_flight"] == 1


def test_changed_reservation(tmp_path):
    s = Stage(tmp_path / "stage", Policy("owner", 2248, 1))
    s.reserve("a", 100, META)
    with s.write() as db:
        db.execute("UPDATE charges SET metadata='{}'")
    with pytest.raises(Conflict):
        s.sent("a")
    assert s.report()["unsent"] == 1 and not s.report()["dispatched"]


def test_offline_probe(monkeypatch):
    with pytest.raises(Conflict), pilot.offline() as attempts:
        pilot.ds.credential()
    assert len(attempts) == 1
    r = pilot.dry_run()
    assert r["network_or_key_attempts"] == 0 and r["transport_entries"] == ["T1", "T2"]
    assert r["observation"]["social_events"] and r["stage"]["confirmed"] is None
