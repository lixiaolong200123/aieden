import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from eden.config import Physiology
from eden.core import Conflict
from eden.decisions import (
    ActionIntent,
    MockDecider,
    MockPlanner,
    bind,
    build_options,
    observe,
)
from eden.engine import Engine
from eden.models import DayPlan, Item
from eden.protocol import snapshot, update
from eden.scenario import ReadingPlanner
from test_world import business, normalized, save

A, B = "A01", "A02"


def reading(cfg):
    cfg.simulation.physiology.initial_hunger = 0.684
    e = Engine(cfg)
    e.planner = ReadingPlanner()
    e.execute("create")
    e.execute("life", actors=[A])
    return e


def audit(e):
    return e.store.query(
        "SELECT ordinal,owner_id,minute,kind,body FROM private_log WHERE run_id=? ORDER BY ordinal",
        (e.state.run_id,),
    )


def test_read(cfg):
    e = reading(cfg)
    e.execute("advance", minutes=20)
    r = e.state.routines[A]
    assert r.plan.items[1].remaining == 40 and r.version == 1
    assert e.state.position(A).hunger == 0.7
    e.execute("advance", target=480)
    assert e.state.routines[A].activity.end == 514
    e.execute("advance", target=514)
    assert [
        (x["scheduled_minute"], x["payload"]["elapsed"])
        for x in business(e)
        if x["payload"].get("activity") == "read" and "elapsed" in x["payload"]
    ] == [(440, 20), (514, 40)]
    assert e.state.position(A).hunger == 0.136
    assert len([x for x in audit(e) if x["kind"] == "threshold"]) == 1


def test_segment(cfg):
    a, b = reading(cfg), reading(cfg)
    a.execute("advance", minutes=480)
    for _ in range(480):
        b.execute("step")
    assert normalized(a) == normalized(b)
    assert audit(a) == audit(b)
    assert business(a) == business(b)


def test_sleep(engine):
    engine.execute("life")
    engine.execute("advance", target=1500)
    sleeping = [
        a
        for a, r in engine.state.routines.items()
        if r.activity and r.activity.item.main
    ]
    assert sleeping
    assert all(engine.state.routines[a].version == 1 for a in sleeping)
    engine.execute("advance", target=2000)
    assert all(r.version == 2 for r in engine.state.routines.values())


def test_rates(cfg):
    with pytest.raises(ValueError):
        Physiology(hunger=0.3)
    with pytest.raises(ValueError):
        Physiology(rates={})
    cfg.simulation.physiology.rates["read"] = [-60000, 60000]
    e = Engine(cfg)
    e.planner = ReadingPlanner()
    e.execute("create")
    e.execute("life", actors=[A])
    e.execute("step")
    assert e.state.position(A).energy == 0 and e.state.position(A).hunger == 1
    assert [
        json.loads(x["body"])["reasons"] for x in audit(e) if x["kind"] == "decide"
    ] == [["energy", "hunger"]]


def test_fork(cfg):
    a, b = Engine(cfg), Engine(cfg)
    for e in (a, b):
        e.execute("create")
        e.execute("life")
    a.execute("advance", minutes=7 * 1440)
    b.execute("advance", minutes=3 * 1440)
    sid = save(b)
    past, records = business(b), audit(b)
    b.execute("advance", minutes=250)
    b.execute("restore", snapshot_id=sid)
    b.execute("advance", minutes=4 * 1440)
    assert past + business(b) == business(a)
    assert records + audit(b) == audit(a)
    assert normalized(a) == normalized(b)


def compare_restore(e, n):
    sid = save(e)
    before = normalized(e)
    history = len(business(e))
    notes = len(audit(e))
    e.execute("advance", minutes=n)
    state, events, logs = normalized(e), business(e)[history:], audit(e)[notes:]
    e.execute("restore", snapshot_id=sid)
    assert normalized(e) == before
    e.execute("advance", minutes=n)
    assert (normalized(e), business(e), audit(e)) == (state, events, logs)


@pytest.mark.parametrize("n", [10, 19, 20, 22, 60])
def test_restore_activity(cfg, n):
    e = reading(cfg)
    e.execute("advance", minutes=n)
    compare_restore(e, 90)


class WorkPlanner:
    def plan_day(self, m):
        return DayPlan(
            version=m.version,
            items=[
                Item(
                    goal="work",
                    room="STUDY",
                    duration=60,
                    earliest=m.minute,
                    latest=m.minute + 300,
                    resource="DESK",
                ),
                Item(
                    goal="sleep",
                    room=m.home,
                    duration=480,
                    earliest=m.minute + 900,
                    latest=m.minute + 1500,
                    main=True,
                ),
            ],
        )


def work(cfg):
    next(r for r in cfg.resources if r.resource_id == "DESK").capacity = 1
    e = Engine(cfg)
    e.planner = WorkPlanner()
    e.execute("create")
    e.execute("life", actors=[A, B])
    return e


def test_wait_fork(cfg):
    e = work(cfg)
    e.execute("advance", minutes=2)
    assert len(e.state.waiting_since["DESK"]) == 1
    compare_restore(e, 61)
    assert not e.state.waiting_since["DESK"]
    assert not e.state.resources["DESK"].holders


def test_interrupt_release(cfg):
    e = work(cfg)
    e.execute("advance", minutes=3)
    a = e.state.resources["DESK"].holders[0]
    e.execute("remind", actor=a, minute=430)
    e.decider.decide = lambda c: ActionIntent(
        decision_id=c.decision_id, option_id=c.options[-1].option_id
    )
    e.execute("advance", target=431)
    assert not e.state.resources["DESK"].holders
    assert e.state.routines[a].plan.items[0].remaining == 52
    e.execute("advance", target=500)
    assert [
        x["scheduled_minute"]
        for x in business(e)
        if x["event_type"] == "RESOURCE_RELEASED"
    ] == [430, 497]


def test_private(cfg):
    marker = "private-only-097331"
    cfg.residents[1].identity.occupation = marker
    e = Engine(cfg)
    e.execute("create")
    seen = []

    def capture(m):
        if m.profile.identity.resident_id == A:
            seen.append(m.model_dump_json())
        return MockPlanner().plan_day(m)

    def decide(c):
        seen.append(c.model_dump_json())
        assert len(c.recent) <= 5 and c.actor_id == A
        return MockDecider().decide(c)

    e.planner.plan_day = capture
    e.decider.decide = decide
    e.execute("life", actors=[A, B])
    e.execute("remind", actor=A, minute=421)
    e.execute("step")
    s = e.state
    assert len(seen) == 2 and marker not in str(seen)
    assert marker not in snapshot(s).model_dump_json()
    assert all(
        marker not in update(s, x).model_dump_json() for x in e.store.history(s.run_id)
    )

    def visible():
        obs = observe(s, A)
        return obs, build_options(s.routines[A].plan, obs, 421, "id", {})

    first = visible()
    s.residents[B].physical.hunger = 0.999
    s.rooms["LIVING_ROOM"].occupants = list(s.residents)
    s.routines[B].plan.items[0].latest = 99999
    assert first == visible() and "LIVING_ROOM" in first[0].attempts


def reminders(e):
    e.execute("start")
    e.execute("life", actors=[A, B])
    for a in (A, B):
        e.execute("remind", actor=a, minute=421)


def test_intents(engine):
    reminders(engine)
    seen = {}

    def decide(c):
        seen[c.actor_id] = c
        return dict(
            decision_id=c.decision_id,
            option_id=c.options[-1].option_id,
            **({"target": B} if c.actor_id == A else {}),
        )

    engine.decider.decide = decide
    engine.execute("step")
    assert engine.state.position(A).current_activity == "alone"
    assert engine.state.position(B).current_activity == "wait"
    c = seen[A]
    for reply in [
        {"decision_id": c.decision_id, "option_id": "fake"},
        MockDecider().decide(seen[B]),
        {"decision_id": "old", "option_id": c.options[-1].option_id},
        [MockDecider().decide(c)] * 2,
    ]:
        assert bind(c, reply) is None
    assert all(x.valid_at == 421 for x in c.options)


@pytest.mark.parametrize("switch", ["pause", "restore"])
def test_late(engine, switch):
    reminders(engine)
    sid = save(engine)
    pending, done = Event(), Event()

    def decide(c):
        pending.set()
        assert done.wait(5)
        return MockDecider().decide(c)

    engine.decider.decide = decide
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(engine.execute, "step")
        assert pending.wait(3)
        with pytest.raises(Conflict):
            engine.execute("snapshot")
        with engine.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
        if switch == "pause":
            engine.execute("pause")
        else:
            engine.execute("restore", snapshot_id=sid)
        done.set()
        with pytest.raises(Conflict):
            job.result()
    assert engine.state.current_time == 420 and not engine.answers
    if switch == "pause":
        engine.execute("resume")
    engine.execute("step")


def test_retry(engine):
    reminders(engine)
    seen = []

    def decide(c):
        seen.append(c.actor_id)
        if c.actor_id == B and seen.count(B) == 1:
            raise RuntimeError
        return MockDecider().decide(c)

    engine.decider.decide = decide
    before = engine.state
    with pytest.raises(Conflict):
        engine.execute("step")
    assert before == engine.state
    with pytest.raises(Conflict):
        engine.execute("advance", minutes=5)
    engine.execute("step")
    assert seen.count(A) == 1 and seen.count(B) == 2


def test_rollback_life(cfg):
    e = work(cfg)
    before = e.state
    with e.store.connect() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON private_log BEGIN SELECT RAISE(ABORT,'test'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        e.execute("advance", minutes=30)
    assert e.state == before == e.store.load()[0]
    with e.store.connect() as db:
        db.execute("DROP TRIGGER fail")
    e.execute("advance", minutes=30)
    assert e.state.random_states != before.random_states


def test_arrival(cfg):
    def run(delay):
        e = Engine(cfg)
        e.execute("create")
        reminders(e)

        def decide(c):
            if c.minute != 421:
                return MockDecider().decide(c)
            time.sleep(delay[c.actor_id])
            return ActionIntent(
                decision_id=c.decision_id,
                option_id=next(
                    o.option_id
                    for o in c.options
                    if o.item and o.item.room == "LIVING_ROOM"
                ),
            )

        e.decider.decide = decide
        e.execute("advance", minutes=2)
        return business(e), normalized(e)

    next(r for r in cfg.rooms if r.room_id == "LIVING_ROOM").capacity = 1
    assert run({A: 0, B: 0.02}) == run({A: 0.02, B: 0}) == run({A: 0.007, B: 0.003})


def test_bad_plan_retry(engine):
    engine.planner.plan_day = lambda _: {"version": 1, "items": []}
    with pytest.raises(Conflict):
        engine.execute("life")
    engine.planner = MockPlanner()
    engine.execute("life")
    assert len(engine.state.routines) == 12


def test_old_version(engine):
    sid = save(engine)
    with engine.store.connect() as db:
        db.execute(
            "UPDATE world_snapshots SET state=json_set(state,'$.snapshot_version',1) WHERE snapshot_id=?",
            (sid,),
        )
    with pytest.raises(Conflict, match="v2"):
        engine.execute("restore", snapshot_id=sid)


def test_missing_threshold(cfg):
    e = reading(cfg)
    sid = save(e)
    s = e.state
    s.pending_events = [x for x in s.pending_events if x.event_type != "THRESHOLD"]
    with e.store.connect() as db:
        db.execute(
            "UPDATE world_snapshots SET state=? WHERE snapshot_id=?",
            (s.model_dump_json(), sid),
        )
    with pytest.raises(Conflict):
        e.execute("restore", snapshot_id=sid)


def test_snooze(cfg):
    cfg.simulation.physiology.initial_hunger = 0.698
    e = Engine(cfg)
    e.execute("create")

    def nap(m):
        plan = ReadingPlanner().plan_day(m)
        plan.items.insert(
            0,
            Item(
                goal="sleep",
                room=m.home,
                duration=15,
                earliest=m.minute,
                latest=m.minute + 15,
            ),
        )
        return plan

    e.planner.plan_day = nap
    e.execute("life", actors=[A])
    e.execute("advance", minutes=14)
    assert not any(x["kind"] == "decide" for x in audit(e))
    e.execute("step")
    assert e.state.routines[A].version == 1
    assert [x["minute"] for x in audit(e) if x["kind"] == "decide"] == [435]


def test_no_repeated_alarm(cfg):
    cfg.simulation.physiology.rates["read"][1] = 60000
    e = Engine(cfg)
    e.planner = ReadingPlanner()
    e.decider.decide = lambda c: ActionIntent(
        decision_id=c.decision_id, option_id=c.options[0].option_id
    )
    e.execute("create")
    e.execute("life", actors=[A])
    e.execute("advance", minutes=180)
    assert [x["minute"] for x in audit(e) if x["kind"] == "decide"] == [421]
    assert e.state.routines[A].maximum["hunger"] == 180
