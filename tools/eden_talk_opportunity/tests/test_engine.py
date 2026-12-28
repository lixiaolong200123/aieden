import json
import random
import subprocess
import sys
from unittest.mock import patch

import pytest
from eden.core import Conflict
from eden.p34b1.run import runtime
from eden.p34b2b.people import Observed

from tools.eden_encounter_audit.history import guarded
from tools.eden_talk_opportunity import engine
from tools.eden_talk_opportunity.engine import Experiment
from tools.eden_talk_opportunity.run import fixture, strategy, summarize, synthetic


@pytest.fixture(autouse=True)
def scope():
    with guarded(), runtime():
        yield


def day(path, mode="REUNION", name="keep"):
    def act(c, r):
        return (early if c.minute < 1155 else late)(c, r)

    early, late = strategy("keep"), strategy(name)
    return Experiment(
        path, fixture(), policy=mode, cut=420, strategy=act, level=2, mode="M"
    )


def test_rebuild(tmp_path):
    a = day(tmp_path / "direct")
    a.execute("advance", target=1860)
    b = day(tmp_path / "split")
    for t in (1135, 1155, 1219):
        b.execute("advance", target=t)
    snap = json.loads(json.dumps(b.snapshot()))
    c = Experiment.resume(tmp_path / "fork", snap, strategy("keep"))
    assert c.ledger is not b.ledger
    assert c.ledger.decisions == {"1080/A03": 1}
    b.execute("advance", target=1860)
    for t in range(1220, 1861):
        c.execute("advance", target=t)
    assert a.finish() == b.finish() == c.finish()
    assert a.ledger == b.ledger == c.ledger
    snap["ledger"]["threshold"] = 45
    with pytest.raises(Conflict):
        Experiment.resume(tmp_path / "bad", snap)


def test_every_minute(tmp_path):
    a, b = day(tmp_path / "a"), day(tmp_path / "b")
    a.execute("advance", target=1860)
    for t in range(421, 1861):
        b.execute("advance", target=t)
    assert a.finish() == b.finish() and a.ledger == b.ledger


def test_process():
    result = subprocess.check_output(
        [sys.executable, "-m", "tools.eden_talk_opportunity", "--synthetic"]
    )
    assert json.loads(result)["synthetic"] == json.loads(json.dumps(synthetic()))


@pytest.mark.parametrize("block", ["default", "cap", "construction", "no_raw"])
def test_equivalent(tmp_path, block):
    saved = random.getstate()
    original = Observed(
        tmp_path / "base",
        fixture(),
        cut=420,
        strategy=strategy("keep"),
        level=2,
        mode="M",
    )
    original.execute("advance", target=1860)
    d = day(tmp_path / "trial", "BASE" if block == "default" else "TARGET")
    if block == "cap":
        d.ledger.added["0"] = 6
    with (
        patch.object(
            engine,
            "preview",
            side_effect=Conflict("test") if block == "construction" else None,
            wraps=engine.preview,
        ),
        patch.object(engine, "candidates", wraps=engine.candidates) as candidates,
    ):
        if block == "no_raw":
            candidates.return_value = {}
        d.execute("advance", target=1860)
    assert original.checkpoint() == d.checkpoint() and random.getstate() == saved
    assert not d.ledger.decisions
    if block in ("cap", "construction"):
        assert any(
            x[-1] == ("global_cap" if block == "cap" else block) for x in d.blocks
        )


def test_rollback(tmp_path):
    d = day(tmp_path / "test")
    d.execute("advance", target=1218)
    snap = d.snapshot()
    hook = engine.Windows.filter

    def fail(c, r):
        raise RuntimeError("injected")

    with (
        patch.object(d.g, "strategy", fail),
        pytest.raises(Exception, match="injected"),
    ):
        d.execute("advance", target=1219)
    assert engine.Windows.filter is hook and snap == d.snapshot()
    d.execute("advance", target=1860)
    assert d.ledger.added == {"0": 1}


@pytest.mark.parametrize(
    "name,submitted,opened",
    [
        ("keep", 0, 0),
        ("depart", 1, 0),
        ("accept", 1, 1),
        ("withdraw", 1, 0),
        ("decline", 1, 0),
        ("silent", 1, 0),
        ("mutual", 2, 1),
        ("later", 0, 0),
    ],
)
def test_execution(tmp_path, name, submitted, opened):
    d = day(tmp_path / name, name=name)
    d.execute("advance", target=1860)
    x = summarize(d)
    o = x["outcomes"]
    assert x["end"] == 1860 and x["checks"] == 6
    assert (
        o["submitted"] == submitted
        and o["opened"] == opened
        and o["speech"] == 4 * opened
        and o["both"] == opened
    )
    if opened:
        assert min(t for t, k, *_ in d.actions if k == "accepted") > min(
            t for t, k, *_ in d.actions if k == "proposed"
        )
    if name in ("decline", "withdraw"):
        assert d.ledger.refused == {"1080/A02/A03": True}
    if name in ("depart", "silent"):
        assert o["expired"] == 1 and not d.ledger.refused
    if name == "later":
        assert x["new"] == 1 and x["segments"][1][0] - x["segments"][0][1] == 23
        assert sum(r[-1] == "short" for r in x["opportunities"]) == 2
    if name == "mutual":
        assert o["blocked"] == 1
    assert not d.e._state.social.chats and not d.e._state.social.pending


def test_later_15(tmp_path):
    d = day(tmp_path / "later15", name="later")
    d.ledger.threshold = 15
    d.execute("advance", target=1860)
    x = summarize(d)
    assert x["new"] == 3 and x["coverage"] == "4/4"
    assert x["outcomes"]["submitted"] == 2 and x["outcomes"]["opened"] == 1


def test_three(tmp_path):
    from eden.decisions import reference
    from eden.memory import MemoryStore
    from eden.p34b1 import parallel
    from eden.p34b2a import review
    from eden.world import Draft

    from tools.eden_talk_opportunity.state import Ledger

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
    old = review.menu(s, b)
    review.enrich(draft, old)
    ledger = Ledger("TARGET")
    ledger.added["0"] = 5
    with review.installed(d):
        rows = []
        limited = engine.construct(d, batch, {b: old}, ledger, rows)
        assert list(limited) == [b] and sum(r[-1] == "global_cap" for r in rows) == 2, (
            rows
        )
        assert limited[b][0].options[:-2] == old.options
        ledger.added["0"] = 4
        plans = engine.construct(d, batch, {b: old}, ledger, [])
        assert set(plans) == {a, b, c}
        ctx, bindings, extra, _, _ = plans[b]
        assert set(extra) == {a, c} and len(set(bindings.values())) == 2
        with pytest.raises(Conflict):
            engine.preview(d, batch, ctx, dict.fromkeys(bindings, c))
        ledger.record(batch.t, 1080, b, extra, extra, False)
        assert ledger.decisions == {"1080/A02": 1} and ledger.added["0"] == 4
    contexts = {x: plans[x][0] for x in plans}
    for x in plans:
        batch.bindings.update(plans[x][1])
    choices = {
        x: next(o for o in ctx.options if o.peer == reference(x, b))
        if x != b
        else ctx.options[0]
        for x, ctx in contexts.items()
    }
    batch.resolve(contexts, choices, {}, {}, {})
    assert len(s.social.pending) == 2 and {
        p.receiver for p in s.social.pending.values()
    } == {b}
    assert not s.social.chats


def test_missing(tmp_path):
    from tools.eden_talk_opportunity import run

    with (
        patch.object(run, "root", return_value=tmp_path / "missing"),
        pytest.raises(FileNotFoundError),
    ):
        run.history(True, False)


def test_no_network():
    import socket

    with pytest.raises(Conflict), guarded():
        socket.create_connection(("invalid", 1))
