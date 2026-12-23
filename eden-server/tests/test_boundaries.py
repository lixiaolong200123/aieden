import random

import pytest
from eden.core import Conflict
from eden.engine import Engine
from eden.world import Draft

A, B, C = "A01", "A02", "A03"
L, H = "LIVING_ROOM", "BEDROOM_A02"


def test_access(engine):
    e = engine.execute
    e("move", actors=[A, C], room=L)
    e("step")
    e("grant", owner=B, guest=A)
    e("revoke", owner=B, guest=A)
    assert not engine.state.can_enter(A, H)
    e("grant", owner=B, guest=A)
    e("advance", minutes=15)
    assert not engine.state.can_enter(A, H)
    e("grant", owner=B, guest=A, ttl=1)
    e("grant", owner=B, guest=C)
    e("move", actors=[A], room=H)
    for _ in range(2):
        assert not engine.state.can_enter(B, L)
        with pytest.raises(Conflict, match="HOST_REQUIRED"):
            e("move", actors=[B], room=L)
        e("step")
    assert A in engine.state.admissions and A not in engine.state.permissions[H]
    assert e("move", actors=[C], room=H)[0].event_type == "ROOM_FULL"
    assert C in engine.state.permissions[H]
    e("move", actors=[A], room=L)
    e("step")
    with pytest.raises(Conflict, match="ACCESS_DENIED"):
        e("move", actors=[A], room=H)
    assert engine.state.can_enter(C, H)
    e("move", actors=[B], room=L)
    assert H not in engine.state.permissions


def test_unexpired_cannot_reuse(engine):
    e = engine.execute
    e("grant", owner=B, guest=A)
    for k in (L, H, L):
        e("move", actors=[A], room=k)
        e("step")
    assert not engine.state.can_enter(A, H)


def test_scoped(engine, cfg):
    old = engine.state.run_id
    engine.execute("snapshot")
    history = engine.store.history(old)
    engine.execute("create")
    with pytest.raises(KeyError):
        engine.execute("restore", snapshot_id="latest")
    with pytest.raises(Conflict):
        Engine(cfg).execute("restore", snapshot_id="latest")
    engine.execute("restore", snapshot_id="latest", source_run=old)
    assert engine.state.run_id != old and history == engine.store.history(old)


def test_group(engine, cfg):
    actors = [A, B, C]
    engine.execute("move", actors=actors, room=L)
    engine.execute("step")

    def trial(order):
        d = Draft(engine.state, cfg)
        return d.resolve_batch({}, {a: ("TV", 10) for a in order}), d.events

    original = trial(actors)
    assert original == trial(reversed(actors))
    for i in range(10):
        random.Random(i).shuffle(actors)
        assert original == trial(actors)
