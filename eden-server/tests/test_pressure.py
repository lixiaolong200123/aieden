from eden.engine import Engine
from eden.scenario import ReadingPlanner
from test_life import A, B, audit, work
from test_world import business


def reader(cfg, margin=0):
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        p.items[0].latest = m.minute + 60 + margin
        return p

    e.planner.plan_day = plan
    e.execute("create")
    e.execute("life", actors=[A])
    return e


def segments(e, goal):
    return [
        (x["scheduled_minute"], x["payload"]["elapsed"])
        for x in business(e)
        if x["payload"].get("activity") == goal and "elapsed" in x["payload"]
    ]


def test_tight_continue(cfg):
    e = reader(cfg)
    for t in [440, 440, 479, 480]:
        e.execute("remind", actor=A, minute=t)
    e.execute("advance", target=480)
    assert segments(e, "read") == [(480, 60)]
    assert [x["minute"] for x in audit(e) if x["kind"] == "decide"] == [440, 479, 480]
    assert e.state.position(A).hunger == 0.048


def test_twice(cfg):
    e = reader(cfg, 30)
    for t in [440, 465]:
        e.execute("remind", actor=A, minute=t)
    e.decider.decide = lambda c: {
        "decision_id": c.decision_id,
        "option_id": c.options[-1].option_id,
    }
    e.execute("advance", target=510)
    assert segments(e, "read") == [(440, 20), (465, 10), (510, 30)]
    assert segments(e, "wait") == [(455, 15), (480, 15)]
    assert e.state.position(A).hunger == 0.072


def test_occupied(cfg):
    e = work(cfg)
    e.execute("advance", target=423)
    assert len(e.state.resources["DESK"].holders) == 1
    loser = next(a for a in (A, B) if a not in e.state.resources["DESK"].holders)
    assert e.state.position(loser).current_activity == "alone"
    assert e.state.position(loser).hunger == 0.0028


def test_long_work_late_meal(cfg):
    cfg.simulation.physiology.initial_hunger = 0.638
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        x = p.items[0]
        x.goal, x.room, x.resource, x.duration = "work", "STUDY", "DESK", 120
        return p

    e.planner.plan_day = plan
    e.execute("create")
    e.execute("life", actors=[A])
    e.execute("advance", target=482)
    assert e.state.position(A).hunger == 0.7
    assert segments(e, "work") == [(482, 60)] and not e.state.resources["DESK"].holders
    e.execute("advance", target=574)
    assert segments(e, "eat") == [(513, 30)]
    assert segments(e, "work")[-1] == (574, 60)
    assert e.state.position(A).hunger == 0.162


def test_short_sleep(cfg):
    cfg.simulation.physiology.initial_energy = 0.3
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        p.items[0].goal = "sleep"
        p.items[0].duration = 10
        return p

    e.planner.plan_day = plan
    e.execute("create")
    e.execute("life", actors=[A])
    e.execute("remind", actor=A, minute=425)
    e.execute("advance", target=430)
    assert segments(e, "sleep") == [(430, 10)] and e.state.position(A).energy == 0.32
    assert [x["minute"] for x in audit(e) if x["kind"] == "decide"] == [430]


def test_habits(cfg):
    def run():
        e = Engine(cfg)
        e.execute("create")
        e.execute("life")
        return e.store.load()[0].routines

    cfg.simulation.habit_seed = 77
    old = run()
    cfg.simulation.schedule_seed = 92
    new = run()
    assert all(old[a].habit == new[a].habit for a in old)
    assert old[A].plan != new[A].plan
    x, y = cfg.residents[:2]
    x.habit, y.habit = "work", "chore"
    x.identity.name, y.identity.name = y.identity.name, x.identity.name
    x.identity.resident_id, y.identity.resident_id = B, A
    changed = run()
    assert changed[B].habit == "work" and changed[A].habit == "chore"
    assert changed["A03"].plan == new["A03"].plan
