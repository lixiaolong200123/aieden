"""Offline acceptance tests, including reference arithmetic independent of Decimal."""

import os
from contextlib import closing
from dataclasses import replace
from fractions import Fraction as R
from types import SimpleNamespace

import pytest
from eden.core import Conflict
from eden.p33br_audit import DB
from eden.p33br_budget import exclusive, today
from eden.p34a2_budget import read
from eden.p34a2_fixture import Fixture
from eden.p34a2_route import GROUPS
from eden.p34a2_run import ledger
from eden.p34a3.history import payload
from eden.p34a_run import events, save
from eden.p34b1 import run as baseline
from eden.p34b1.parallel import installed
from eden.p34b2 import __main__ as cli
from eden.p34b2.budget import Stage, terms
from eden.p34b2.engine import MODES, attach, receive, simulate, transform
from eden.p34b2.probe import plan, summary
from eden.p34b2.report import overlaps
from eden.p34b2.run import costs, execute, replay
from eden.p34b2.state import INITIAL, Person, Q, display, quant, step
from eden.p34b2.validation import mock
from eden.pilot import offline, quote
from test_p34b1 import base, controller
from test_social import A, B, option


@pytest.fixture(autouse=True)
def local_only():
    old = os.umask(0o077)
    try:
        with offline():
            yield
    finally:
        os.umask(old)


def person():
    return Person(SimpleNamespace(extraversion=0.5, openness=0.6))


@pytest.mark.parametrize(
    "member,expected",
    [
        (False, ["35.0600", "9.9200", "24.9417", "29.9722", "50.0000"]),
        (True, ["35.0000", "11.2000", "25.5917", "29.9722", "50.0000"]),
    ],
)
def test_gold(member, expected):
    assert (
        list(map(str, step(INITIAL, Q(".5"), 60000, 0, False, member, not member)))
        == expected
    )


def reference(v, e, en, hu, sleep, j, a):
    d, f, s, c, m = map(R, v)
    c += (25 - c) / 180
    if sleep:
        d += (35 - d) / 480
        f -= R(1, 5)
        s += (20 - s) / 180
        m += (50 - m) / 120
    else:
        d += (1 - j) * (35 + 25 * a) * (R(3, 4) + e / 2) / 1000
        f += R(6, 5) * j - (1 - j) * R(1 + a, 25)
        s += R(3, 5) * j * (R(5, 4) - e / 2) - R(a, 20) + (20 - s) / 600
        target = (
            50 - 20 * max(0, R(hu - 42000, 18000)) - 20 * max(0, R(15000 - en, 15000))
        )
        m += (target - m) / 60
    return tuple(
        R(int(max(0, min(100, x)) * 10000 + R(1, 2)), 10000) for x in (d, f, s, c, m)
    )


@pytest.mark.parametrize("duration", [60, 1440, 1800])
@pytest.mark.parametrize("level", ["0.4", "0.5", "0.6"])
def test_reference(duration, level):
    v = ref = INITIAL
    for t in range(420, 420 + duration):
        j = 80 <= t % 300 < 210
        args = (
            max(0, 60000 - 52 * t),
            min(60000, 57 * t),
            1380 <= t < 1800,
            j,
            not j and t % 4 != 0,
        )
        ref = reference(ref, R(level), *args)
        v = step(v, Q(level), *args)
        assert ref == v


def test_traits_and_rounding():
    assert quant("0.00005") == Q(".0001") and quant("-1") == 0 and quant(101) == 100
    assert list(display([Q("2.5")] * 5).values())[1:] == [3] * 5
    for member in (False, True):
        lo, hi = [
            step(INITIAL, Q(e), 60000, 0, False, member, False) for e in (".4", ".6")
        ]
        assert lo[2] > hi[2] if member else lo[0] < hi[0]


def test_novel():
    p = person()
    for peers in (None, {"a"}, set(), {"a"}):
        assert not p.contact(peers)
    assert p.values == INITIAL
    assert p.contact({"b", "c"}) == ["b", "c"] and p.values[3] == 50
    assert not p.contact({"b"}) and p.contact({"d"}) == ["d"] and p.values[3] == 61


@pytest.mark.parametrize("private", [True, False])
def test_member_times(private):
    people = {a: person() for a in "abc"}

    def say(a, members, heard):
        event = {
            "key": "k",
            "speaker": a,
            "members": members,
            "receivers": members if private else "abc",
            "listeners": heard,
        }
        receive(people, event)
        receive(people, event)
        return [k for k, p in people.items() if p.settle()]

    assert not say("a", "ab", "b")
    assert not say("a", "ab", "b")
    assert not people["c"].heard
    assert not say("c", "abc", "")
    assert not say("c", "bc", "b")
    assert not people["a"].heard
    assert say("b", "bc", "c") == ["b", "c"]
    assert not say("b", "bc", "c")
    assert people["b"].values[0] == 23


@pytest.mark.parametrize(
    "mode", ["say", "pass", "decline", "silent", "withdraw", "exit"]
)
def test_parallel(cfg, mode):
    with installed():
        e = attach(base(cfg, ("rest", "eat")), "DYN", None)
        controller(e, mode)
        for t in range(422, 429):
            e.execute("advance", target=t)
        trace = e.gateway.trace
        for a in (A, B):
            assert sum(bool(x["people"][a]["exchange"]) for x in trace) == int(
                mode == "say"
            )
        if mode == "say":
            assert sum(len(x["speech"]) for x in trace) == 4
            assert (
                trace[3]["people"][A]["pre"]["values"][0]
                != trace[3]["people"][A]["post"]["values"][0]
            )
            people = {a: person() for a in (A, B)}
            for x in trace[:4]:
                if x["minute"] != 425:
                    for u in x["speech"]:
                        receive(people, u)
            assert all(not p.settle() for p in people.values())


def test_reciprocal(cfg):
    with installed():
        e = attach(base(cfg), "DYN", None)
        controller(e)
        decide = e.decider.decide

        def mutual(c):
            if c.minute == 422:
                o = option(c, "talk", B if c.actor_id == A else A)
                return {"decision_id": c.decision_id, "option_id": o.option_id}
            return decide(c)

        e.decider.decide = mutual
        for t in range(422, 429):
            e.execute("advance", target=t)
        trace = e.gateway.trace
        ev = events(e.store.private_history(e.state.run_id))
        assert [x["reason"] for x in overlaps(ev, trace)] == ["双向重叠"]
        assert (
            overlaps([x for x in ev if x["kind"] != "execution"], trace)[0]["reason"]
            == "原因未知"
        )
        assert sum(len(x["speech"]) for x in trace) == 4


def test_rollback(cfg, monkeypatch):
    with installed():
        e = attach(base(cfg), "DYN", None)
        controller(e)
        old = e.gateway.people

        def fail(*args, **kw):
            raise OSError

        monkeypatch.setattr(e.store, "commit", fail)
        with pytest.raises(OSError):
            e.execute("advance", target=422)
        assert e.gateway.people is old and not e.gateway.trace


@pytest.fixture(scope="module")
def samples(tmp_path_factory):
    path = tmp_path_factory.mktemp("b2")
    old = os.umask(0o077)
    try:
        with offline():
            baseline.dry(path)
            b = read(path / "continue" / "bundle.json")
            out = []
            with baseline.runtime():
                simulate(path / "prefix", record=b["record"], mode=None, capture=out)
            return out
    finally:
        os.umask(old)


def test_pairing(samples):
    rows, requests = plan(samples, "run")
    assert len(rows) == 27 and len({r.execution for r in requests}) == 27
    for i in range(3):
        assert all(sum(r["cell"] == k for r in rows[i::3]) == 3 for k in MODES)
    assert len({r["node"] for r in rows if r["minute"] == 734}) == 1
    assert summary([])["comparisons"]["DYN-N"]["talk"]["difference"] == "NA"


def test_sensitive(samples):
    def sensitive(r):
        data = payload(r)
        return data.get("inner_state", {}).get("想与人交流", 0)

    for c, r, v in samples:
        h, n, d = [transform(r, k, v, "scope") for k in MODES]
        assert h.body == r.body and h.execution != r.execution
        assert (
            sensitive(h) == 0
            and sensitive(n) == 35
            and sensitive(d) == display(v)["想与人交流"]
        )
        assert transform(r, "DYN", INITIAL, "scope").body == n.body
        for req in (n, d):
            data = payload(req)
            assert list(data)[-1] == "inner_state"
            data.pop("inner_state")
            assert data == payload(h) and req.shuffle == r.shuffle
            assert req == transform(r, "N" if req == n else "DYN", v, "scope")


@pytest.mark.parametrize("low,n", [(True, 27), (False, 20)])
def test_probe(tmp_path, samples, low, n):
    f = tmp_path / "paired"
    v = mock(f, "H", samples, low_usage=low)
    assert v == replay(f, samples, True) and v["cost"]["attempts"] == n
    assert v["analysis"]["complete"] == n // 3


@pytest.mark.parametrize("part", ["A", "B"])
@pytest.mark.parametrize("fault", ["money", "calls", "crash", "write"])
def test_budget(tmp_path, part, fault, monkeypatch):
    row = {
        "actor": A,
        "minute": 725,
        "execution": "a",
        "logical": "l",
        "context": "c",
        "quote": quote({"input": "fixture", "max_tokens": 256}),
    }
    batch = [row] if part == "A" else [row, row | {"actor": B, "execution": "b"}]
    amount = row["quote"]["estimated_cost"]
    s = Stage(tmp_path / DB, part)
    s.plan = batch
    with closing(s.db):
        if fault == "crash":
            s.reserve_batch(batch, lambda: True)
            s.sent("a")
            with pytest.raises(Conflict):
                s.sent("a")
        else:
            if fault == "write":
                hold = s._hold

                def fail(*args):
                    hold(*args)
                    raise OSError

                monkeypatch.setattr(s, "_hold", fail)
            elif fault == "money":
                s.policy = replace(s.policy, limit=amount * len(batch) - 1)
            else:
                s.policy = replace(s.policy, attempts=len(batch) - 1)
            with pytest.raises(OSError if fault == "write" else Conflict):
                s.reserve_batch(batch, lambda: True)
            assert not ledger(s.db)
    if fault == "crash":
        assert costs(tmp_path)["unknown"] == amount
        assert costs(tmp_path)["held"] == (len(batch) - 1) * amount
    with pytest.raises(Conflict):
        Stage(tmp_path / DB, part)


def test_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "root", lambda part: tmp_path / part)
    a = SimpleNamespace(first=tmp_path / "old", unchanged=lambda: True)
    a.first.with_suffix(".initialized").touch()
    with exclusive(a):
        with pytest.raises(BlockingIOError), exclusive(a):
            pytest.fail()
        for part in "BA":
            cli.consume(part, {})
            with pytest.raises(Conflict):
                cli.consume(part, {})
    with pytest.raises(SystemExit):
        cli.cli(["--live-probe", "--live-day"])


@pytest.mark.parametrize("fault", ["invalid", "short", "timeout"])
def test_prefix(tmp_path, fault):
    import httpx
    from eden.pilot import synthetic

    def bad(req):
        if fault == "timeout":
            raise httpx.ReadTimeout("fixture")
        packet = synthetic(req).json()
        packet["choices"][0]["message"]["content"] = '{"pick":0}'
        return httpx.Response(200, json=packet)

    s = Stage(tmp_path / DB, "B")
    m = {"part": "B", "source": "合成", "plan": [], "terms": terms(), "date": today()}
    save(tmp_path / "manifest.json", m)
    with closing(s.db):
        adapter = Fixture(s, GROUPS["G3"], fault, "continue")
        if fault == "short":
            s.policy = replace(s.policy, attempts=1)
            assert execute(tmp_path, None, m, s, adapter)["cost"]["attempts"] == 0
        else:
            adapter.transport = httpx.MockTransport(bad)
            with pytest.raises(Conflict):
                execute(tmp_path, None, m, s, adapter)
            v = replay(tmp_path, synthetic=True)
            assert not v["safe"] and v["ledger_ahead"] > 0
        cp = read(tmp_path / "checkpoint.json")
        cp["inner"][0]["people"][A]["pre"]["values"][0] = "99"
        save(tmp_path / "checkpoint.json", cp)
        with pytest.raises(Conflict):
            replay(tmp_path, synthetic=True)


@pytest.mark.parametrize("goal", ["eat", "rest", "move", "alone", "sleep"])
def test_split(cfg, goal):
    from eden import life
    from eden.models import Routine, Social
    from eden.p34a_route import config
    from eden.world import create

    cfg = config()
    s = create(cfg)
    s.current_time = 1430
    s.social = Social()
    s.routines = {A: Routine(habit="work")}
    f = s.residents[A].physical
    f.current_activity = goal
    f.energy = 0.24
    f.hunger = 0.72
    before = s.model_dump()
    p = person()
    q = person()
    interval = p.advance(s, A, 1490, cfg.simulation.physiology)
    assert s.model_dump() == before
    if goal in ("move", "sleep"):
        assert not interval["alone"]
    draft = SimpleNamespace(cfg=cfg.simulation, s=s)
    for t in (1431, 1437, 1440, 1441, 1475, 1490):
        q.advance(s, A, t, cfg.simulation.physiology)
        life.integrate(draft, t - s.current_time)
        s.current_time = t
    assert q.snapshot() == p.snapshot() and q.stats() == p.stats()


def test_sensitive_wire(samples, tmp_path):
    import json

    import httpx
    from eden.p34a_budget import Adapter
    from eden.p34b2.probe import nodes
    from eden.p34b2.validation import cached

    rows, _ = plan(samples, "wire")
    m = {
        "part": "A",
        "source": "合成",
        "plan": rows,
        "run": "wire",
        "terms": terms(),
        "date": today(),
    }
    save(tmp_path / "manifest.json", m)
    stage = Stage(tmp_path / DB, "A")
    seen = []

    def choose(req):
        row = rows[len(seen)]
        _, r, v = nodes(samples)[row["node"]]
        body = json.loads(req.content)
        d = json.loads(body["messages"][1]["content"])
        state = d.pop("inner_state", None)
        assert (
            state == {"H": None, "N": display(INITIAL), "DYN": display(v)}[row["cell"]]
        )
        assert d == payload(r) and body["messages"][0] == r.body["messages"][0]
        choice = "talk" if state and state["想与人交流"] > 35 else "continue"
        pick = d["options"][choice][0][0]
        packet = cached(req).json()
        packet["choices"][0]["message"]["content"] = json.dumps({"pick": pick})
        seen.append(choice)
        return httpx.Response(200, json=packet)

    with closing(stage.db):
        result = execute(tmp_path, samples, m, stage, Adapter(stage, handler=choose))
    assert len(seen) == 27
    assert result["analysis"]["comparisons"]["DYN-N"]["talk"]["difference"] == 1


def test_reversed_evidence():
    events = [
        {
            "key": "x",
            "members": "ab",
            "speaker": a,
            "receivers": "ab",
            "listeners": "ab",
        }
        for a in "ab"
    ]

    def resolve(seq):
        people = {a: person() for a in "ab"}
        for event in seq:
            receive(people, event)
        return [(p.settle(), p.snapshot()) for p in people.values()]

    assert resolve(events) == resolve(reversed(events))


@pytest.mark.parametrize("part,prior", [("A", (32, 100000)), ("B", (27, 80000))])
def test_separate_caps(tmp_path, part, prior):
    stage = Stage(tmp_path / DB, part, prior)
    with closing(stage.db):
        assert not stage.report(stage.policy.limit, slots=stage.policy.attempts)[
            "blocked"
        ]
        assert stage.report(stage.policy.limit + 1)["blocked"]
        assert stage.report(1, slots=stage.policy.attempts + 1)["blocked"]
