import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

import pytest
from eden.config import Config
from eden.core import Conflict, Scheduler, SimulationClock
from eden.engine import Engine
from eden.scenario import exercise
from eden.world import check

A = "A01"
B = "A02"
L = "LIVING_ROOM"


def move(e, actors=(A,), room=L):
    return e.execute("move", actors=list(actors), room=room)


def enter(e, actors=(A,), room=L):
    move(e, actors, room)
    e.execute("step")


def tv(e, actors=(A,)):
    return e.execute("acquire", actors=list(actors), resource="TV", duration=4)


def save(e):
    e.execute("snapshot")
    return e.store.snapshots()[0]["snapshot_id"]


def normalized(e):
    return e.state.model_dump(
        exclude={"run_id", "world_id", "world_version", "event_sequence"}
    )


def business(e):
    return [
        r.model_dump(exclude={"event_id", "sequence_number", "world_version"})
        for r in e.store.history(e.state.run_id, limit=100000)
        if r.category == "business"
    ]


def test_01_initial(engine):
    s = engine.state
    assert (len(s.residents), len(s.rooms), len(s.resources)) == (12, 17, 5)
    check(s)


def test_02_homes(engine):
    s = engine.state
    for a in s.residents:
        k = "BEDROOM_" + a
        assert (
            s.position(a).location_id == k
            and s.rooms[k].occupants == [a]
            and s.rooms[k].connected_rooms == [L]
        )


def test_03_midnight(engine):
    assert engine.state.current_time == 420
    events = engine.execute("advance", target=1441)
    assert [
        (e.scheduled_minute, e.payload) for e in events if e.event_type == "DAY_CHANGED"
    ] == [(1440, {"day": 2})]
    c = SimulationClock(engine.state.current_time)
    assert (c.day, c.hour, c.minute) == (2, 0, 1)
    assert SimulationClock(**asdict(c)) == c


def test_06_step(engine):
    engine.execute("step")
    assert engine.state.current_time == 421


def test_07_order():
    for _ in range(2):
        q = Scheduler()
        for k, p in zip("abc", [1, 0, 0]):
            q.add(k, 2, p)
        restored = Scheduler(0, q.pending(), q.sequence)
        out = []
        restored.next(lambda e, out=out: out.append(e.event_type))
        restored.run(4, out.append)
        assert out == ["b", "c", "a"]


def test_08_cancel():
    q = Scheduler()
    e = q.add("a", 2)
    assert q.cancel(e.event_id) and not q.cancel(e.event_id)
    q.run(2, lambda _: pytest.fail("取消后执行"))


def test_09_past():
    with pytest.raises(Conflict):
        Scheduler(5).add("a", 4)


def test_recursion():
    q = Scheduler(limit=5)
    q.add("x", 0)
    with pytest.raises(Conflict):
        q.run(0, lambda e: q.add("x", 0))


def test_10_edges(engine):
    with pytest.raises(Conflict):
        move(engine, room="GARDEN")
    enter(engine)
    enter(engine, room="GARDEN")
    assert (
        engine.state.current_time == 422
        and engine.state.position(A).location_id == "GARDEN"
    )


def test_11_transit(engine):
    move(engine)
    s = engine.state
    assert not any(A in r.occupants for r in s.rooms.values())
    assert s.position(A).location_id is None and s.position(A).destination_id == L
    with pytest.raises(Conflict):
        move(engine)


def test_12_capacity(engine):
    actors = list(engine.state.residents)
    enter(engine, actors)
    events = move(engine, actors, "BALCONY")
    assert sum(e.event_type == "ROOM_FULL" for e in events) == 10
    assert engine.state.remaining("BALCONY") == 0
    engine.execute("step")
    assert len(engine.state.rooms["BALCONY"].occupants) == 2


def test_13_privacy(engine):
    enter(engine)
    room = "BEDROOM_A02"
    with pytest.raises(Conflict):
        move(engine, room=room)
    with pytest.raises(PermissionError):
        engine.state.visible_room(A, room)
    engine.execute("grant", owner=B, guest=A)
    move(engine, room=room)
    with pytest.raises(Conflict):
        move(engine, [B])
    engine.execute("step")
    assert set(engine.state.visible_room(A, room).occupants) == {A, B}
    enter(engine)
    enter(engine, [B])
    with pytest.raises(Conflict):
        move(engine, room=room)


def test_14_repeat(engine):
    enter(engine)
    tv(engine)
    before = engine.state
    with pytest.raises(Conflict):
        tv(engine)
    assert engine.state == before


def test_15_expire(engine):
    enter(engine)
    tv(engine)
    engine.execute("advance", minutes=3)
    assert engine.state.resources["TV"].holders == [A]
    engine.execute("step")
    assert not engine.state.resources["TV"].holders


def test_16_depart(engine):
    enter(engine)
    tv(engine)
    move(engine, room="STUDY")
    assert not engine.state.resources["TV"].holders
    engine.execute("advance", minutes=5)
    assert sum(e["event_type"] == "RESOURCE_RELEASED" for e in business(engine)) == 1


def test_17_lottery(engine):
    enter(engine, [A, B])
    result = tv(engine, [A, B])
    assert len(engine.state.resources["TV"].holders) == 1
    assert sum(r.event_type == "RESOURCE_CONFLICT" for r in result) == 1


def test_18_seed(cfg):
    def trial(seed, actors):
        cfg.simulation.seed = seed
        e = Engine(cfg)
        e.execute("create")
        enter(e, actors)
        tv(e, actors)
        return business(e), e.state.resources["TV"].holders[0]

    assert trial(1, [A, B]) == trial(1, [B, A])
    assert len({trial(i, [A, B])[1] for i in range(12)}) == 2


def test_19_snapshot(engine):
    enter(engine)
    tv(engine)
    sid = save(engine)
    before = normalized(engine)
    old = engine.state.run_id
    engine.execute("advance", minutes=5)
    history = engine.store.history(old)
    engine.execute("restore", snapshot_id=sid)
    assert normalized(engine) == before and old != engine.state.run_id
    assert engine.store.history(old) == history
    engine.execute("advance", minutes=4)
    assert not engine.state.resources["TV"].holders


def test_20_transit(engine):
    move(engine)
    engine.execute("restore", snapshot_id=save(engine))
    assert engine.state.position(A).movement_state == "moving"
    engine.execute("step")
    assert engine.state.rooms[L].occupants == [A]


def test_21_queue(engine):
    enter(engine)
    tv(engine)
    move(engine, [B])
    queue = engine.state.pending_events
    engine.execute("restore", snapshot_id=save(engine))
    assert len(queue) == 2 and queue == engine.state.pending_events
    engine.execute("advance", minutes=10)
    assert not engine.state.pending_events


def test_22_continuation(engine, cfg):
    exercise(engine, 7)
    fork = Engine(cfg)
    fork.execute("create")
    exercise(fork, 3)
    first = business(fork)
    fork.execute("restore", snapshot_id=save(fork))
    exercise(fork, 4)
    assert first + business(fork) == business(engine)
    assert normalized(engine) == normalized(fork)


def test_29_month(engine):
    exercise(engine, 30)
    check(engine.state)
    assert engine.state.current_time == 43620
    assert len(engine.store.snapshots()) == 720
    assert sum(r["event_type"] == "RESOURCE_CONFLICT" for r in business(engine)) == 330
    with pytest.raises(Conflict):
        engine.execute("step")


def test_30_offline(cfg):
    assert cfg.llm.enabled is False and cfg.llm.provider == "mock"
    cfg.llm.enabled = True
    with pytest.raises(ValueError):
        Config.model_validate(cfg.model_dump())


def test_rollback(engine):
    with engine.store.connect() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'test'); END"
        )
    before = engine.state
    with pytest.raises(sqlite3.IntegrityError):
        move(engine)
    assert engine.state == before == engine.store.load()[0]


def test_single_writer(engine, cfg):
    stale = Engine(cfg, reopen=True)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: engine.execute("step"), range(10)))
    assert engine.state.current_time == 430
    with pytest.raises(Conflict):
        stale.execute("step")
    assert engine.store.load()[0] == engine.state


@pytest.mark.parametrize("key", ["residents", "rooms", "resources"])
def test_duplicates(cfg, key):
    items = getattr(cfg, key)
    items[1] = items[0]
    with pytest.raises(ValueError, match="重复"):
        Config.model_validate(cfg.model_dump())


def test_invariants(engine):
    for mutate in [
        lambda s: s.rooms[L].occupants.append(A),
        lambda s: s.resources["TV"].holders.append(A),
        lambda s: s.pending_events.clear(),
    ]:
        move_state = engine.state
        if not move_state.pending_events:
            move(engine)
        s = engine.state
        mutate(s)
        with pytest.raises(Conflict):
            check(s)
        check(engine.state)


def test_wait_priority(engine):
    enter(engine, [A, B, "A03"])
    tv(engine)
    tv(engine, [B])
    engine.execute("advance", minutes=4)
    engine.execute("restore", snapshot_id=save(engine))
    tv(engine, [B, "A03"])
    assert engine.state.resources["TV"].holders == [B]
    engine.execute("release", actor=B, resource="TV")
    assert not engine.state.pending_events
    move(engine, ["A03"], "GARDEN")
    assert not engine.state.waiting_since["TV"]


def test_duplicate_queue():
    q = Scheduler()
    event = q.add("a", 10)
    with pytest.raises(Conflict):
        Scheduler(pending=[event, event])
    assert Scheduler(pending=[event]).add("b", 11).sequence_number == 2


@pytest.mark.parametrize("field", ["snapshot_version", "random_states", "residents"])
def test_invalid_save(engine, field):
    import json

    sid = save(engine)
    before = engine.state
    data = before.model_dump()
    del data[field]
    with engine.store.connect() as db:
        db.execute(
            "UPDATE world_snapshots SET state=? WHERE snapshot_id=?",
            (json.dumps(data), sid),
        )
    with pytest.raises(Conflict):
        engine.execute("restore", snapshot_id=sid)
    assert engine.state == before


def test_autosave_transit(engine):
    engine.execute("advance", minutes=58)
    enter(engine)
    tv(engine)
    engine.execute("advance", minutes=75)
    sid = engine.store.snapshots()[-1]["snapshot_id"]
    engine.execute("restore", snapshot_id=sid)
    assert engine.state.current_time == 480
    assert engine.state.resources["TV"].holders == [A]
    engine.execute("advance", minutes=3)
    assert not engine.state.resources["TV"].holders
