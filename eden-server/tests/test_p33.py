import json
import multiprocessing
import sqlite3
from dataclasses import replace
from unittest.mock import patch

import httpx
import pytest
from eden import p33, pilot, pilot_report
from eden.core import Conflict
from eden.flash_budget import Policy
from eden.memory import compact
from eden.p33_budget import Batch, Scope, legacy
from eden.p33_report import analyze
from eden.p33_run import run
from eden.p33_scene import REF, B, data, inspect, manifest, prepare, preview, show
from eden.projection import digest


@pytest.fixture(scope="module")
def matrix(tmp_path_factory):
    with pilot.offline():
        return manifest(tmp_path_factory.mktemp("plan"))[0]


def batch(matrix, daily=1000000):
    return Batch(
        ":memory:", Scope(True, daily), matrix, {"used": 0, "charges": {}}, lambda: True
    )


def test_pairs(matrix, tmp_path):
    m, checks = manifest(tmp_path / "repeat")
    assert digest(m) == digest(matrix) and m["total"] > m["target"]
    assert sum(bool(c.get("duplicate_of")) for c in m["cases"]) == 2
    for c in m["cases"]:
        if c["round"] == 2:
            assert checks[c["block"]]["branches"] == 19
            continue
        _, e = prepare(tmp_path / c["case_id"], c)
        r = preview(e)
        assert pilot.quote(r.body) == c["quote"]
        if c["group"] == "E1":
            original = json.loads(r.view.payload)["data"]
            altered = data(r)
            assert sorted(altered["options"]["accept"]) == original["options"]["accept"]
            altered["options"]["accept"] = original["options"]["accept"]
            assert compact(altered) == compact(original)
            assert show(r.body, REF[original["options"]["accept"][0][1]["peer"]])[
                "messages"
            ][1]["content"] == compact(original)
        if c["history"] in ("H1", "H2"):
            for mutation in ("drop", "truncate", "wrong"):
                d = data(r)
                if mutation == "drop":
                    d["episodes"] = d["episodes"][:2]
                if mutation == "truncate":
                    d["truncated"] = True
                if mutation == "wrong":
                    d["episodes"][2]["role"] = "receiver"
                body = json.loads(compact(r.body))
                body["messages"][1]["content"] = compact(d)
                with pytest.raises(Conflict):
                    inspect(c, replace(r, body=body))


@pytest.mark.parametrize("strategy", ["person", "position", "decline", "memory"])
def test_choices(strategy, tmp_path, matrix):
    def handle(req):
        d = json.loads(json.loads(req.content)["messages"][1]["content"])
        choices = d["options"]["accept"]
        pick = choices[0][0]
        if strategy == "person":
            pick = next(i for i, o in choices if REF[o["peer"]] == B)
        if strategy == "decline":
            pick = d["options"]["decline"][0][0]
        if strategy == "memory":
            peer = next(
                (x["peer"] for x in d["episodes"] if x.get("outcome") == "completed"),
                None,
            )
            pick = next(
                (i for i, o in choices if o["peer"] == peer),
                d["options"]["continue"][0][0],
            )
        packet = pilot.synthetic(req).json()
        packet["choices"][0]["message"]["content"] = compact({"pick": pick})
        return httpx.Response(200, json=packet)

    s = batch(matrix)
    with pilot.offline():
        rows, stop = run(s, tmp_path, "offline-only-test", httpx.MockTransport(handle))
        stats = analyze(rows)
    assert stop == "清单结束" and stats["complete_blocks"] == 10
    assert stats["real_attempts"] == 0 and s.report()["blocked"]
    first = matrix["cases"][0]
    with pytest.raises(Conflict):
        s.hold(first, first["quote"], first["context"])
    if strategy == "person":
        assert stats["E1_repeat"] == "2/2" and stats["E4_repeat"] == "2/2"
    if strategy == "position":
        assert all(v["first_twice"] and v["switched"] for v in stats["E1"].values())
    if strategy == "decline":
        assert stats["actions"] == {"decline": 24} and stats["E4_repeat"] == "不可估计"
    if strategy == "memory":
        assert (
            stats["contrasts"]["H1−H0"]["increase"] == 4
            and stats["contrasts"]["H2−H0"]["same"] == 4
        )
        rows[0]["replay"] = None
        assert analyze(rows)["contrasts"]["H1−H0"]["n"] == 3


def test_legacy(tmp_path):
    with pytest.raises(Conflict):
        Policy("old", 100000, 7)
    old = tmp_path / "sealed"
    old.mkdir()
    path = old / "stage.sqlite3"
    p = pilot.Pilot(tmp_path / "fixture")
    p.execute(path, "fake-offline-credential", httpx.MockTransport(pilot.synthetic))
    with p.stage.write() as db:
        db.execute("CREATE TABLE outcome(result TEXT)")
        db.execute("INSERT INTO outcome VALUES(?)", (compact(pilot_report.report(p)),))
    old.with_suffix(".initialized").write_text(p.stage.scope)
    before = path.read_bytes()
    h = legacy(old, True)
    assert h["used"] == 3128 and before == path.read_bytes()
    with pytest.raises(Conflict):
        legacy(old)
    with p.stage.write() as db:
        db.execute("UPDATE charges SET faults='input_bound'")
    with pytest.raises(Conflict):
        legacy(old, True)


@pytest.mark.parametrize("mode", ["budget", "timeout", "model", "freeze", "replay"])
def test_stop(mode, tmp_path, matrix):
    s = batch(matrix, 50000 if mode == "budget" else 1000000)
    calls = []

    def handle(req):
        calls.append(1)
        if mode == "timeout":
            raise httpx.ReadTimeout("offline")
        packet = pilot.synthetic(req).json()
        if mode == "model":
            packet["model"] = "unknown"
        if mode == "freeze":
            s.guard = lambda: False
        return httpx.Response(200, json=packet)

    with patch(
        "eden.p33_run.replay",
        side_effect=Conflict("failed") if mode == "replay" else None,
    ):
        rows, _ = run(s, tmp_path, "offline-test", httpx.MockTransport(handle))
    assert len(calls) == int(mode != "budget") and analyze(rows)["complete_blocks"] == 0
    if mode == "timeout":
        assert s.report()["unknown"] == 1
        key = rows[0]["case_id"]
        usage = {"prompt_tokens": 33000, "completion_tokens": 5, "total_tokens": 33005}
        s.receipt(key, usage, "deepseek-flash", late=True)
        assert "input_bound" in s.report()["block_reasons"]
    if mode == "model":
        assert "model_mismatch" in s.report()["block_reasons"]


def compete(path, m, q):
    try:
        s = Batch(path, Scope(True), m, {"used": 0, "charges": {}}, lambda: True)
        c = m["cases"][0]
        s.hold(c, c["quote"], c["context"])
        s.sent(c["case_id"])
        q.put(True)
    except Conflict:
        q.put(False)


def test_race_crash(tmp_path, matrix):
    path = tmp_path / "stage.sqlite3"
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    jobs = [ctx.Process(target=compete, args=(path, matrix, q)) for _ in range(2)]
    for p in jobs:
        p.start()
    for p in jobs:
        p.join(30)
    assert sorted(q.get(timeout=3) for _ in jobs) == [False, True]
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT status FROM charges").fetchall() == [("sent",)]
    with pytest.raises(Conflict):
        Batch(path, Scope(True), matrix, {}, lambda: True)


def test_no_auth_or_network(tmp_path, monkeypatch):
    root = tmp_path / "private"
    monkeypatch.setattr(p33.pilot_local, "terminal", lambda: False)
    monkeypatch.setattr(
        p33.pilot_local, "read_credential", lambda: pytest.fail("credential")
    )
    with pilot.offline(), pytest.raises(Conflict):
        p33.live(root, tmp_path)
    monkeypatch.setattr(p33, "legacy", lambda _: {"used": 0})
    for report in (True, False):
        assert not p33.status(root, tmp_path, report)["authorized"]
    assert not root.exists()
