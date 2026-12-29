from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from eden.core import Conflict
from eden.p33br_budget import today
from eden.pilot import offline
from eden.projection import digest

from tools.eden_action_effects.projection import Unsupported
from tools.eden_effects_trial import control as c
from tools.eden_effects_trial import ledger as j
from tools.eden_effects_trial import plan as p
from tools.eden_effects_trial import runner as r
from tools.eden_effects_trial.__main__ import CASES, cli
from tools.eden_effects_trial.analysis import analyze


@pytest.fixture(autouse=True)
def isolated():
    with offline():
        yield


@pytest.fixture
def sample(tmp_path):
    d, b = r.synthetic()
    return (
        tmp_path / "mock",
        {"plan": d, "design": digest(d), "mode": "synthetic", "date": today()},
        b,
    )


@pytest.mark.parametrize("case", CASES)
def test_scenarios(case, sample, monkeypatch):
    folder, m, b = sample
    calls = []
    original = r.fixture

    def observe(slot, kind):
        calls.append(slot["slot"])
        assert j.inspect(folder)["rows"][-1]["error"] == "uncertain"
        return original(slot, kind)

    monkeypatch.setattr(r, "fixture", observe)
    r.run(folder, m, b, lambda: None, case)
    state = j.inspect(folder, m)
    report = analyze(state)
    n = {"timeout2": 2, "timeout12": 12, "duplicate": 2}.get(
        case, 12 if case in CASES[:3] else 1
    )
    valid = n if case in CASES[:3] else n - 1
    assert calls == list(range(1, n + 1)) and state["sealed"]
    assert state["attempted"] == n and state["unsent"] == 12 - n
    assert state["valid"] == valid and report["complete_pairs"] == valid // 2
    assert state["released"] == sum(x["reserve"] for x in m["plan"]["slots"][n:])
    assert state["stop"] == ("complete" if valid == 12 else "fault")
    assert state["confirmed"] == n - int(
        case.startswith("timeout") or case == "connect"
    )
    if valid == 12:
        assert all(x["valid"] == 3 for x in report["groups"].values())
        assert report["stay_delta"] == (3 if case == "reverse" else 0)
        assert report["simulation"]["counts"]["farewell"] == (
            3 if case == "reverse" else 0
        )
        assert state["rows"][0]["fallback"] == (case == "fallback")
    else:
        assert report["stay_delta"] is report["share_delta"] is None
    charged = case in ("keys", "cut", "bool", "invalid", "overrun")
    assert state["risk"] == (
        0 if valid == 12 or charged else state["rows"][-1]["reserve"]
    )
    assert state["settled"] == 264 * valid + (
        180064 if case == "overrun" else 264 if charged else 0
    )
    with pytest.raises(Conflict):
        r.run(folder, m, b, lambda: None, case)
    assert len(calls) == n and state == j.inspect(folder)


@pytest.mark.parametrize("at", ["hold", "attempt", "result", "seal"])
def test_disk(at, sample, monkeypatch):
    f, m, b = sample
    original = j.write

    def fail(path, value):
        if (
            path.name
            == {"hold": "hold", "attempt": "01", "result": "02", "seal": "seal"}[at]
        ):
            raise OSError
        original(path, value)

    monkeypatch.setattr(j, "write", fail)
    with pytest.raises(OSError):
        r.run(f, m, b, lambda: None, "identical")
    assert not j.fresh(f)
    if at == "hold":
        with pytest.raises(FileNotFoundError):
            j.inspect(f)
    else:
        state = j.inspect(f)
        assert not state["sealed"] and analyze(state)["stay_delta"] is None
        assert state["risk"] == (18440 if at == "result" else 0)
        assert state["attempted"] == {"attempt": 0, "result": 1, "seal": 12}[at]
        assert state["occupied"] == (3168 if at == "seal" else p.LIMIT)
    with pytest.raises(Conflict):
        r.run(f, m, b, lambda: None, "identical")


def test_copy_lock(sample):
    f, m, _b = sample
    journal = j.Journal(f, m)
    with pytest.raises(Conflict):
        j.Journal(f, m)
    slot = m["plan"]["slots"][0]
    event = {"slot": 1, "key": digest([digest(m), slot]), "time": j.stamp()}
    journal.append("attempt", **event)
    with pytest.raises(Conflict):
        j.scan(m, [dict(kind="attempt", **event)] * 2)
    assert j.inspect(f)["risk"] == 18440


def test_hash_change(sample):
    f, m, b = sample
    r.run(f, m, b, lambda: None, "identical")
    path = f / "02"
    path.write_bytes(path.read_bytes().replace(b'"pick":1', b'"pick":2'))
    with pytest.raises(Conflict):
        j.inspect(f)


def test_budget(sample):
    _, m, b = sample
    slots = m["plan"]["slots"]
    assert [
        sum(x["reserve"] for x in slots if x["batch"] == i) for i in range(1, 7)
    ] == [36852, 44496, 44496, 36852, 36852, 44496]
    assert len({digest(x) for x in slots}) == 12
    assert p.budget(p.PAST, p.PAST)["remaining"] == 474835
    for past, day, due in [
        (p.PAST + 1, p.PAST, 0),
        (p.PAST, p.PAST, 1),
        (p.PAST, p.PAST + 1, 0),
    ]:
        with pytest.raises(Conflict):
            p.budget(past, day, due)
    b["A02V1"]["messages"][1]["content"] += "!"
    with pytest.raises(Conflict):
        p.design(b, {})


@pytest.mark.parametrize("field", ["date", "release", "originals", "review", "source"])
def test_drift(field, sample, monkeypatch):
    _, m, _ = sample
    monkeypatch.setattr(c.old, "environment", lambda: True)
    monkeypatch.setattr(c, "release", lambda: "new")
    monkeypatch.setattr(c, "evidence", lambda: "ok")
    expected = c.manifest(m["plan"], "new", "ok")
    with pytest.raises(Conflict):
        c.stable(expected | {field: "stale"}, SimpleNamespace(closed=False))


def test_denied(sample, monkeypatch):
    f, m, b = sample
    monkeypatch.setattr(c, "directory", lambda: f)
    monkeypatch.setattr(c.old, "environment", lambda: False)
    with pytest.raises(Conflict):
        c.approve(m, SimpleNamespace(closed=False))
    with pytest.raises(Conflict):
        r.run(f, m | {"mode": "live"}, b, lambda: None, secret="fixture")
    assert j.fresh(f)


def test_old_approval(sample, monkeypatch):
    f, m, _b = sample
    monkeypatch.setattr(c, "stable", lambda *args: None)
    monkeypatch.setattr(c, "directory", lambda: f)
    monkeypatch.setattr("builtins.input", lambda prompt: "B")
    with pytest.raises(Conflict):
        c.approve(c.manifest(m["plan"], "new", "ok"), None)
    assert j.fresh(f)


def test_mutation(sample):
    f, m, b = sample

    def guard():
        if (f / "02").exists():
            b["A02V1"]["stream"] = True

    r.run(f, m, b, guard, "reverse")
    s = j.inspect(f)
    assert s["stop"] == "blocked" and s["valid"] == 1 and s["sealed"]


def test_missing(monkeypatch):
    monkeypatch.setattr(p.h.audit.recovery.control, "fresh", lambda: True)
    with pytest.raises(p.h.audit.j.Incomplete):
        p.freeze()


def test_offline(monkeypatch):
    monkeypatch.setattr(c, "directory", lambda: pytest.fail("live namespace"))
    assert cli([])[1]["status"] == "disabled"
    assert cli(["--live", "B"])[0] == 2
    assert analyze()["groups"] is None


def test_binding(sample):
    f, m, b = sample
    r.run(f, m, b, lambda: None, "identical")
    with pytest.raises(Conflict):
        j.inspect(f, m | {"date": "old"})


def test_menu():
    old = p.h.public()
    assert [len(old["menus"][x]) for x in (p.L, p.S)] == [11, 8]
    menus = {a: {n: fields for n, *fields in menu} for a, menu in old["menus"].items()}
    menus[p.L][6], menus[p.L][11] = menus[p.L][11], menus[p.L][6]
    with pytest.raises(Unsupported):
        p.review.review(old["cells"], menus)


def test_parallel_claim(sample):
    f, m, _ = sample

    def claim(i):
        try:
            j.Journal(f, m)
            return 1
        except (Conflict, FileExistsError):
            return 0

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(claim, range(4))) == 1
    assert j.inspect(f)["occupied"] == p.LIMIT


def test_uncertain_attempt(sample):
    f, m, b = sample

    def drift():
        if (f / "01").exists():
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        r.run(f, m, b, drift, "reverse")
    state = j.inspect(f)
    assert state["attempted"] == 1 and not state["confirmed"] and not state["sealed"]
    assert state["risk"] == 18440


def test_exact_boundary(sample, monkeypatch):
    f, m, b = sample
    q = m["plan"]["quotes"]
    old = r.fixture

    def exact(slot, case):
        status, raw = old(slot, case)
        packet = r.deepseek.strict(raw.decode())
        n = q[slot["body"]]["input_estimate"]
        packet["usage"] = {
            "prompt_tokens": n,
            "completion_tokens": 256,
            "total_tokens": n + 256,
        }
        return status, r.compact(packet).encode()

    monkeypatch.setattr(r, "fixture", exact)
    r.run(f, m, b, lambda: None, "identical")
    assert j.inspect(f)["settled"] == p.LIMIT
    assert m["plan"]["budget"]["combined"] == 525165


def test_receipt_replay(sample):
    f, m, b = sample
    r.run(f, m, b, lambda: None, "reverse")
    report = analyze(j.inspect(f))
    assert [x["batch"] for x in report["pairs"]] == list(range(1, 7))
    assert report["by_version"]["V1"]["heard"] == 3
    assert report["by_version"]["V0"]["pre"] == 3
    assert report["groups"]["A03V1"]["actions"]["bye"] == 3
    assert report["groups"]["A02V0"]["numbers"]["1"] == 3


def test_verify_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "directory", lambda: tmp_path / "independent")
    assert cli(["--verify"])[1] == analyze()


def test_unsafe_pick(sample):
    _, m, _ = sample
    slot = m["plan"]["slots"][0]
    status, raw = r.fixture(slot, "identical")
    import json

    for value in (12, 1.0, "1", False):
        packet = json.loads(raw)
        packet["choices"][0]["message"]["content"] = r.compact({"pick": value})
        assert (
            r.validate(status, r.compact(packet).encode(), "fixture-secret", 11)[
                "error"
            ]
            == "invalid_receipt"
        )


def test_simulation_separation(sample, monkeypatch):
    f, m, b = sample
    monkeypatch.setattr(c, "directory", lambda: f)
    r.run(f, m, b, lambda: None, "identical")
    with pytest.raises(Conflict):
        c.verify()


def test_controlled_drift(sample):
    folder, m, bodies = sample

    def changed():
        if (folder / "01").exists():
            raise Conflict("drift")

    r.run(folder, m, bodies, changed, "reverse")
    state = j.inspect(folder)
    assert state["sealed"] and state["cancelled_before_send"]
    assert state["attempted"] == 0 and state["released"] == p.LIMIT


def test_cache_contradiction(sample):
    f, m, b = sample
    r.run(f, m, b, lambda: None, "split")
    s = j.inspect(f)
    assert s["stop"] == "fault" and s["risk"] == 18440 and s["attempted"] == 1


def test_estimate_changes(sample):
    _, m, _b = sample
    quotes = m["plan"]["quotes"]
    quotes["A02V0"]["estimated_cost"] -= 1
    with pytest.raises(Conflict):
        p.schedule(quotes)


def test_contradictory_http_identity(sample):
    _, m, _b = sample
    status, raw = r.fixture(m["plan"]["slots"][0], "identical")
    assert (
        r.validate(
            status, raw.replace(b'"id":', b'"id":"other","id":'), "fixture-secret", 11
        )["error"]
        == "unknown_usage"
    )
