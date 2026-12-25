from collections import Counter
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import httpx
import pytest
from eden import p33, p33_budget, p33_run, pilot, pilot_local, pilot_report
from eden.core import Conflict
from eden.memory import compact
from eden.p33_scene import REF, data, preview
from eden.p33b_budget import Batch, Scope, history
from eden.p33b_run import fixture, run
from eden.p33b_scene import OLD, check, manifest, prepare, validate


@pytest.fixture(scope="module")
def matrix(tmp_path_factory):
    with pilot.offline():
        return manifest(tmp_path_factory.mktemp("plan"))[0]


def stage(m, daily=1000000, path=":memory:"):
    return Batch(path, Scope(True, daily), m, {"used": 0, "charges": {}}, lambda: True)


@pytest.mark.parametrize(
    "strategy", ["A02", "首行", "小号", "共读", "继续", "经历", "人格"]
)
def test_strategy(strategy, matrix, tmp_path):
    s = stage(matrix)
    with pilot.offline() as attempts:
        rows, stop = run(s, tmp_path, "credential-for-fixture", fixture(strategy))
    assert (
        not attempts
        and stop == "清单结束"
        and len({r["execution"] for r in rows}) == 100
    )
    assert s.report()["blocked"] and s.report(0, slots=0)["dispatched"] == 100
    c = matrix["cases"][0]
    with pytest.raises(Conflict):
        s.hold(c, c["quote"], c["context"])
    for r in rows:
        assert r["adopted"] and r["replay"] and r["valid"]
        assert r["mapping"][str(r["display_pick"])] == r["pick"]
        if strategy == "A02":
            assert r["target"] == "A02"
        if strategy == "首行":
            assert r["position"] == 1
        if strategy == "小号":
            assert r["display_pick"] == min(r["accept_ids"])
        if strategy == "共读":
            assert r["activity"] == "read" and r["accepted"]
        if strategy == "继续":
            assert r["action"] == "continue"
        if strategy == "经历":
            assert r["accepted"] == (r["history"] == "H1")
            if r["accepted"]:
                assert r["target"] == r["focus"]
        if strategy == "人格":
            assert r["accepted"] == (r["extraversion"] == 0.8)
    from eden.p33b_report import analyze

    summary = analyze(rows)
    assert (
        summary["complete_blocks"] == 33
        and sum(x["n"] for x in summary["stimuli"].values()) == 56
    )
    assert summary["E7"]["H1−H0"]["delta"] == int(strategy == "经历")
    assert summary["effects"] == ([1, 1, 0] if strategy == "人格" else [0, 0, 0])
    bias = summary["E8"]["混合"]
    assert bias["位置差"] == int(strategy == "首行") and bias["编号差"] == int(
        strategy == "小号"
    )
    if strategy == "经历":
        for r in rows:
            if r["history"] == "H1" and r["focus"] == "A02":
                r["replay"] = None
        stats = analyze(rows)["E7"]
        assert (
            stats["H1−H0"]["delta"] is None
            and stats["H1−H0"]["observed"] == 1
            and stats["H2−H0"]["delta"] == 0
        )
    if strategy == "继续":
        assert bias["仅接受"]["首行"] == "不可估计"


def test_counts():
    from eden.p33b_report import describe

    assert describe([])["D"] is None and describe([1])["D"] is None
    assert describe([1] * 10)["D"] == 0 and describe([1, 2])["D"] == 1
    tied = describe([1, 2] * 5)
    assert tied["D"] == 25 / 45 and tied["modes"] == [1, 2]


def test_matrix(matrix, tmp_path):
    cases = deepcopy(matrix["cases"])
    assert Counter(r["group"] for r in cases) == {
        "E5": 20,
        "E7": 36,
        "E6": 24,
        "E8": 20,
    }
    assert Counter(
        r["first"]
        for r in cases
        if r["group"] == "E5"
        and r["case_id"]
        == next(x["case_id"] for x in cases if x["block"] == r["block"])
    ) == {"A02": 5, "A03": 5}
    for p in REF.values():
        for pos in (1, 2):
            g = [
                r
                for r in cases
                if r["group"] == "E7" and r["focus"] == p and r["focus_position"] == pos
            ]
            for i in range(3):
                assert sorted(r["history"] for r in g[i::3]) == ["H0", "H1", "H2"]
    for scene in {r["scene"] for r in cases}:
        cells = [r for r in cases if r["scene"] == scene and r["group"] == "E6"]
        assert Counter(r["first"] for r in cells) == {"A02": 4, "A03": 4}
    for r in cases:
        if r["group"] == "E8":
            assert (
                len(
                    {
                        (x["small"], x["first"])
                        for x in cases
                        if x["block"] == r["block"]
                    }
                )
                == 4
            )
            assert all(
                int(i) == v or v in r["accept_ids"] for i, v in r["mapping"].items()
            )
    cases[0]["repeat"] = 2
    with pytest.raises(Conflict):
        validate(cases)
    c = next(r for r in cases if r["history"] == "H1")
    _, e = prepare(tmp_path, c)
    request = preview(e)
    for change in ("wrong", "cut", "duplicate"):
        d = data(request)
        if change == "cut":
            d["truncated"] = True
        if change == "wrong":
            d["episodes"][-1]["peer"] = "other"
        if change == "duplicate":
            opts = d["options"]["accept"]
            opts[1][0] = opts[0][0]
        body = deepcopy(request.body)
        body["messages"][1]["content"] = compact(d)
        with pytest.raises(Conflict):
            check(c, replace(request, body=body))


def test_limits(matrix, tmp_path):
    c = matrix["cases"][0]
    q = c["quote"]
    k = c["case_id"]
    amount = c["cost"]
    s = stage(matrix, amount)
    with pilot.offline():
        rows, stop = run(s, tmp_path, "unused", fixture("继续"))
    assert "块前" in stop and not any(r["attempted"] for r in rows)
    with pytest.raises(Conflict):
        s.hold(c, q | {"sha256": "changed"}, c["context"])
    s.hold(c, q, c["context"])
    s.sent(k)
    assert s.report(0, slots=0)["in_flight"] == 1 and s.report()["blocked"]
    with pytest.raises(Conflict):
        s.sent(k)
    assert not s.unsent(k)
    assert not s.receipt(k, None, "wrong", "http_500")
    assert s.report()["unknown"] == 1


def test_rollback(matrix, tmp_path):
    path = tmp_path / "crash.db"
    s = stage(matrix, path=path)
    c = matrix["cases"][0]
    with pytest.raises(RuntimeError), s.write() as db:
        db.execute("INSERT INTO results VALUES('x','x')")
        raise RuntimeError
    assert not s.db.execute("SELECT * FROM results").fetchall()
    s.hold(c, c["quote"], c["context"])
    s.guard = lambda: False
    with pytest.raises(Conflict):
        s.sent(c["case_id"])
    assert s.report()["unsent"] == 1
    s.db.close()
    with pytest.raises(Conflict):
        stage(matrix, path=path)


def test_race(matrix, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    s = stage(matrix)
    c = matrix["cases"][0]
    s.hold(c, c["quote"], c["context"])

    def send(i):
        try:
            s.sent(c["case_id"])
            return 1
        except Conflict:
            return 0

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(send, range(2))) == 1
    root = tmp_path / "stage"
    pilot_local.initialize(root)
    with pytest.raises(FileExistsError):
        pilot_local.initialize(root)


@pytest.mark.parametrize("mode", ["http", "replay", "model", "usage"])
def test_abnormal(matrix, tmp_path, mode):
    calls = []

    def reply(req):
        calls.append(1)
        packet = pilot.synthetic(req).json()
        if mode == "usage":
            del packet["usage"]
        if mode == "model":
            packet["model"] = "unknown"
        return httpx.Response(500 if mode == "http" else 200, json=packet)

    with pilot.offline(), patch("eden.p33b_run.replay", side_effect=Conflict("test")):
        rows, _stop = run(
            stage(matrix), tmp_path, "private-test-secret", httpx.MockTransport(reply)
        )
    assert (
        calls == [1]
        and rows[0]["missing"]
        and not rows[0]["replay"]
        and "private-test-secret" not in compact(rows)
    )
    assert rows[0]["adopted"] == (mode == "replay")


def test_sealed(tmp_path):
    with pilot.offline():
        one = tmp_path / "pilot"
        one.mkdir()
        p = pilot.Pilot(tmp_path / "world")
        p.execute(
            one / "stage.sqlite3", "test-only-key", httpx.MockTransport(pilot.synthetic)
        )
        with p.stage.write() as db:
            db.execute("CREATE TABLE outcome(result TEXT)")
            db.execute(
                "INSERT INTO outcome VALUES(?)", (compact(pilot_report.report(p)),)
            )
        one.with_suffix(".initialized").write_text(p.stage.scope)
        two = tmp_path / ".eden-p33-v1"
        two.mkdir()
        m = p33.read(OLD / "manifest.json")
        p33.freeze(two, m, p33.read(OLD / "pair_checks.json"))
        s = p33_budget.Batch(
            two / "stage.sqlite3",
            p33_budget.Scope(True),
            m,
            p33_budget.legacy(one, True),
            lambda: True,
        )
        two.with_suffix(".initialized").write_text(s.scope)
        rows, stop = p33_run.run(
            s,
            tmp_path / "second",
            "test-only-key",
            httpx.MockTransport(pilot.synthetic),
        )
        with s.write():
            s.event("batch", stop)
        h = history(one, True)
        assert (
            len(h["charges"]) == 26
            and h["used"]
            == sum(r["usage_cost"] for r in rows) + p.stage.report()["used"]
        )
        with s.write() as db:
            db.execute("UPDATE charges SET status='sent'")
        with pytest.raises(Conflict):
            history(one, True)
