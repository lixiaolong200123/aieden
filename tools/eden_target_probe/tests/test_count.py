from copy import deepcopy

import pytest
from eden.core import Conflict
from eden.p34b1.run import runtime
from eden.p34b2a import review

from tools.eden_encounter_audit.history import guarded
from tools.eden_talk_opportunity import engine
from tools.eden_talk_opportunity.tests.test_engine import day


@pytest.fixture(autouse=True)
def isolation():
    with guarded(), runtime():
        yield


@pytest.fixture
def triple(tmp_path):
    from eden.memory import MemoryStore
    from eden.p34b1 import parallel
    from eden.p34b2a import review
    from eden.world import Draft

    d = day(tmp_path / "triple")
    d.execute("advance", target=1220)
    s = d.e._state.model_copy(deep=True)
    a, b, c = sorted(s.routines)
    room = s.position(b).location_id
    s.rooms[s.position(a).location_id].occupants.remove(a)
    s.residents[a].physical.location_id = room
    s.rooms[room].occupants.append(a)
    s.residents[a].identity.name = s.residents[c].identity.name
    d.book = type(d.book)()
    d.book.cursor = s.current_time
    draft = Draft(s, d.e._config)
    draft.memory = MemoryStore(d.e.store, s)
    draft.windows = engine.Windows("fixed")
    batch = parallel.Batch(draft)
    batch.filtered = {}
    for x in (a, b, c):
        peers = sorted({a, b, c} - {x})
        batch.previous = set()
        batch.contacts(x, peers)
        raw = list(batch.extra[x])
        draft.windows.filter(batch, x, 1080, peers, ["new_peer"])
        engine.removed(draft.windows, batch, x, 1080, peers, ["new_peer"], raw, [])
    assert len(batch.filtered) == 6
    with review.installed(d):
        yield d, batch


@pytest.mark.parametrize("route", ["rule", "local", "social", "none"])
@pytest.mark.parametrize("spent,other", [(6, False), (5, False), (5, True), (4, True)])
def test_admission(triple, route, spent, other):
    d, b = triple
    a = "A02"
    b.filtered = {
        k: v for k, v in b.filtered.items() if k[0] == a or (other and k[0] == "A01")
    }
    contexts = {}
    if route != "none":
        old = (
            review.menu(b.s, a)
            if route == "social"
            else review.context(b.s, a, "new_peer")
        )
        if route != "social":
            old.options = [o for o in old.options if o.choice == "continue"]
            if route == "local":
                review.add(old, "quiet")
        review.enrich(b.d, old)
        assert review.route(old) == route
        assert bool(engine.preview(d, b, old, b.bindings)) == (route == "social")
        contexts[a] = old
    before = deepcopy(contexts)
    ledger = engine.Ledger("TARGET")
    ledger.added["0"] = spent
    plans = engine.construct(d, b, contexts, ledger, [])
    assert contexts == before
    for actor, (_, _, extras, _, prior) in plans.items():
        for _ in range(2):
            ledger.record(b.t, 1080, actor, extras, extras, prior is None)
        assert ledger.decisions[f"1080/{actor}"] == 1
    assert ledger.added["0"] == spent + sum(p[4] is None for p in plans.values())
    if a in plans:
        c, bindings, extra, q, prior = plans[a]
        assert review.route(c) == "social" and len(extra) == len(bindings) == 2
        assert (prior is not None) == (route == "social")
        assert q["estimated_cost"] > 0
        if prior:
            assert q["sha256"] != prior[0]["sha256"]
        if route == "rule":
            assert q["estimated_cost"] == 14872
    new = set(plans) - ({a} if route == "social" else set())
    need = (route != "social") + int(other)
    assert len(new) == (need if spent + need <= 6 else 0)
    assert (a in plans) == (route == "social" or spent + need <= 6)


@pytest.mark.parametrize("choice", ["keep", "accept"])
@pytest.mark.parametrize(
    "shadow,spent", [(False, 5), (True, 5), (False, 6), (False, 0)]
)
def test_conversion_commit(tmp_path, monkeypatch, choice, shadow, spent):
    # Inject a rule menu at the actual schedule boundary, before Experiment.merge.
    original = engine.parallel.schedule

    def schedule(d, ask):
        def inject(kind, contexts):
            if kind == "decide" and d.s.current_time == 1219:
                assert "A03" not in contexts
                c = review.context(d.s, "A03", "new_peer")
                c.options = [o for o in c.options if o.choice == "continue"]
                review.enrich(d, c)
                assert review.route(c) == "rule"
                contexts["A03"] = c
            return ask(kind, contexts)

        return original(d, inject)

    monkeypatch.setattr(engine.parallel, "schedule", schedule)
    d = day(tmp_path / "test", "TARGET", choice)
    d.shadow = shadow
    d.execute("advance", target=1218)
    if spent:
        d.ledger.added["0"] = spent
    d.execute("advance", target=1219)
    assert d.ledger.added["0"] == min(spent + 1, 6)
    assert d.ledger.decisions.get("1080/A03", 0) == int(spent < 6)
    rows = [x for x in d.log if x["extra"]]
    assert len(rows) == int(spent < 6)
    if rows:
        assert rows[0]["converted"] and rows[0]["new"] and not rows[0]["independent"]
    assert bool(d.e._state.social.pending) == (
        choice == "accept" and not shadow and spent < 6
    )
    if not spent:
        import json

        copy = engine.Experiment.resume(
            tmp_path / "fork", json.loads(json.dumps(d.snapshot())), d.g.strategy
        )
        copy.execute("advance", target=1220)
    d.execute("advance", target=1220)
    assert d.e._state.current_time == 1220
    if not spent:
        assert copy.snapshot() == d.snapshot()


def test_order_and_projection(triple, monkeypatch):
    d, b = triple
    c = review.context(b.s, "A02", "new_peer")
    c.options = [x for x in c.options if x.choice == "continue"]
    review.enrich(b.d, c)

    def build():
        return engine.construct(d, b, {"A02": c}, engine.Ledger("TARGET"), [])

    plans = build()
    b.filtered = dict(reversed(list(b.filtered.items())))
    assert plans == build()
    real = engine.preview

    def fail(day, b, old, bindings):
        if old is c:
            raise ValueError
        return real(day, b, old, bindings)

    monkeypatch.setattr(engine, "preview", fail)
    assert set(build()) == {"A01", "A03"}


def test_final_set_rollback(tmp_path, monkeypatch):
    from dataclasses import replace

    d = day(tmp_path / "target", "TARGET")
    d.execute("advance", target=1218)
    snapshot = d.snapshot()
    prepare = d.g.prepare

    def lose(s, a, *args):
        r = prepare(s, a, *args)
        return replace(r, body=None) if a == "A03" else r

    monkeypatch.setattr(d.g, "prepare", lose)
    with pytest.raises(Conflict):
        d.execute("advance", target=1219)
    assert snapshot == d.snapshot()


def test_reachable(tmp_path, monkeypatch):
    original = engine.construct
    observed = []

    def check(d, b, contexts, ledger, rows):
        plans = original(d, b, contexts, ledger, rows)
        if plans:
            observed.append((b.t, engine.window(b), sorted(plans), sorted(contexts)))
        return plans

    monkeypatch.setattr(engine, "construct", check)
    d = day(tmp_path / "natural", "TARGET")
    d.execute("advance", target=1860)
    assert observed == [(1219, 1080, ["A03"], ["A02"])]
    assert d.ledger.added == {"0": 1}
