import json

from eden.engine import Engine
from eden.scenario import ReadingPlanner
from test_life import A, B
from test_pressure import segments

C = "A03"
L = "LIVING_ROOM"


def rows(e, kind):
    return [
        (r["minute"], r["owner_id"], json.loads(r["body"]))
        for r in e.store.query(
            "select * from private_log where run_id=? and kind=? order by ordinal",
            (e.state.run_id, kind),
        )
    ]


def setup(cfg, policy, actors=(A, B), windows=(421,), duration=60, margin=120):
    cfg.simulation.social.windows = list(windows)
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        x = p.items[0]
        x.room = L
        x.duration = duration
        x.latest = m.minute + 1 + duration + margin
        return p

    e.planner.plan_day = plan
    e.execute("create")

    def decide(c):
        preferred = policy(c)
        if isinstance(preferred, str):
            preferred = next(o for o in c.options if o.choice == preferred)
        o = preferred or next(
            o
            for k in ("stay", "quiet", "continue", "wait")
            for o in c.options
            if o.choice == k
        )
        return {"decision_id": c.decision_id, "option_id": o.option_id}

    e.decider.decide = decide
    e.execute("social", actors=list(actors))
    return e


def walk(c):
    if c.minute == 421 and c.actor_id == A:
        return "invite"
    if c.minute == 422 and c.actor_id == B:
        return "accept"
    if c.minute == 423:
        return "go"


def test_walk_exit(cfg):
    e = setup(cfg, lambda c: "exit" if c.minute == 430 and c.actor_id == B else walk(c))
    e.execute("remind", actor=B, minute=430)
    e.execute("advance", target=500)
    assert segments(e, "walk") == [(430, 6)] * 2
    assert segments(e, "read") == [(423, 2)] * 2 + [(489, 58)] * 2
    assert e.state.position(A).hunger == 0.0658
    assert not e.state.social.meetings


def option(c, choice, b=None, activity=None):
    from eden.decisions import reference

    return next(
        o
        for o in c.options
        if o.choice == choice
        and (not b or o.peer == reference(c.actor_id, b))
        and (not activity or o.activity == activity)
    )


def statuses(e, kind="proposal"):
    return [x["status"] for _, _, x in rows(e, kind)]


def decline_world(cfg):
    from eden.models import Item

    cfg.simulation.start_hour = 6
    cfg.simulation.start_minute = 59
    cfg.simulation.social.windows = [439]
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        x = p.items[0]
        x.room = L
        x.latest = 480 if m.profile.identity.resident_id != C else 510
        if m.profile.identity.resident_id == C:
            p.items.insert(
                0,
                Item(goal="alone", room=m.home, earliest=419, latest=438, duration=19),
            )
        return p

    e.planner.plan_day = plan

    def policy(c):
        if c.minute == 439 and c.actor_id == A:
            o = option(c, "invite", B)
        elif c.minute == 440 and c.actor_id == B:
            o = option(c, "decline")
        else:
            o = option(c, "continue")
        return {"decision_id": c.decision_id, "option_id": o.option_id}

    e.decider.decide = policy
    e.execute("create")
    e.execute("social", actors=[A, B, C])
    e.execute("remind", actor=B, minute=440)
    e.execute("advance", target=480)
    return e


def test_decline_exact(cfg):
    e = decline_world(cfg)
    assert statuses(e) == ["pending", "declined"]
    assert segments(e, "read") == [(480, 60)] * 2
    assert e.state.position(B).hunger == 0.049
    assert (
        len(
            [
                1
                for t, a, x in rows(e, "decide")
                if t == 440
                and a == B
                and set(x["reasons"]) == {"reminder", "invitation"}
            ]
        )
        == 1
    )


def test_counter(cfg):
    def policy(c):
        if c.minute == 421:
            return "invite" if c.actor_id == A else "quiet"
        if "invitation" in c.reasons:
            if c.minute == 424:
                assert all(o.choice != "counter" for o in c.options)
                return "accept"
            return "counter"
        if "appointment" in c.reasons:
            return "go"

    e = setup(cfg, policy)
    e.execute("advance", target=475)
    proposals = [p for t, a, p in rows(e, "proposal") if p["status"] == "pending"]
    assert [x["previous"] for x in proposals] == [
        None,
        proposals[0]["key"],
        proposals[1]["key"],
    ]
    assert statuses(e) == [
        "pending",
        "countered",
        "pending",
        "countered",
        "pending",
        "accepted",
    ]
    assert segments(e, "walk") == [(469, 15)] * 2


def test_simultaneous(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id != B:
            return option(c, "invite", B)
        if c.minute == 422 and c.actor_id == B:
            assert len([o for o in c.options if o.choice == "accept"]) == 2
            return option(c, "accept", C)
        if c.minute == 423 and c.actor_id != A:
            return "skip" if c.actor_id == B else "go"

    e = setup(cfg, policy, (A, B, C))
    e.execute("advance", target=450)
    assert statuses(e).count("expired") == statuses(e).count("accepted") == 1
    assert statuses(e, "meeting").count("no_show") == 2
    assert not e.state.social.meetings
    assert sum(t == 422 and a == B for t, a, _ in rows(e, "decide")) == 1


def test_withdraw(cfg):
    e = setup(
        cfg, lambda c: "withdraw" if c.actor_id == A and c.minute == 422 else walk(c)
    )
    e.execute("advance", minutes=20)
    assert statuses(e) == ["pending", "withdrawn"] and not e.state.social.meetings


def test_silence(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return "invite"
        if c.minute == 422 and c.actor_id == B:
            return "silent"
        if c.minute == 436:
            assert not any(o.choice == "accept" for o in c.options)

    e = setup(cfg, policy)
    e.execute("remind", actor=B, minute=436)
    e.execute("advance", target=435)
    assert statuses(e) == ["pending"]
    e.execute("step")
    assert statuses(e) == ["pending", "expired"]


def test_cancel(cfg):
    e = setup(
        cfg, lambda c: "cancel" if c.minute == 423 and c.actor_id == B else walk(c)
    )
    e.execute("advance", minutes=10)
    assert statuses(e, "meeting")[-1] == "cancelled"
    assert all(e.state.position(a).current_activity == "read" for a in (A, B))


def test_resources(cfg):
    from eden.models import Item

    next(x for x in cfg.resources if x.resource_id == "DESK").capacity = 2

    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "invite", B, "read")
        if c.actor_id != C:
            return walk(c)

    e = setup(cfg, policy, (A, B, C))
    # A third resident works at one desk before the pair arrives.
    plan = e.planner.plan_day

    def work(m):
        p = plan(m)
        if m.profile.identity.resident_id == C:
            p.items[0] = Item(
                goal="work",
                room="STUDY",
                earliest=420,
                latest=550,
                duration=60,
                resource="DESK",
            )
        return p

    e.planner.plan_day = work
    e.execute("create")
    e.execute("social", actors=[A, B, C])
    e.execute("advance", target=425)
    assert e.state.resources["DESK"].holders == [C]
    assert statuses(e, "meeting")[-1] == "blocked"


def test_solitary(cfg):
    from eden.decisions import MockDecider

    e = Engine(cfg)
    e.execute("create")

    def policy(c):
        if "quiet" in {x.choice for x in c.options}:
            return {
                "decision_id": c.decision_id,
                "option_id": option(c, "quiet").option_id,
            }
        return MockDecider().decide(c)

    e.decider.decide = policy
    e.execute("social")
    e.execute("advance", minutes=3 * 1440)
    assert not rows(e, "proposal") and not rows(e, "utterance")
    assert all(not x["selected"] for t, a, x in rows(e, "opportunity"))
    assert all(r.version >= 3 for r in e.state.routines.values())


def test_cooldown(cfg):
    from eden.decisions import reference

    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "invite", B, "walk")
        if c.minute == 422 and c.actor_id == B:
            return "decline"

    e = setup(cfg, policy, windows=(421, 422), duration=1)
    e.execute("advance", target=423)
    assert len(e.state.social.cooldown) == 1
    assert next(iter(e.state.social.cooldown.values())) == 482
    assert any(
        v["peer"] == reference(B, A) and v["activity"] == "walk"
        for t, a, x in rows(e, "opportunity")
        if a == B and t == 421
        for v in x["presented"]
    )
    e.execute("advance", target=482)
    assert not e.state.social.cooldown


def test_joint_meal(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "invite", B, "eat")
        return walk(c)

    cfg.simulation.physiology.initial_hunger = 0.5
    e = setup(cfg, policy)
    e.execute("advance", target=424)
    assert set(e.state.resources["DINING"].holders) == {A, B}
    assert e.state.position(A).hunger == 0.5036
    e.execute("advance", target=454)
    assert segments(e, "eat") == [(454, 30)] * 2
    assert not e.state.resources["DINING"].holders and e.state.position(A).hunger == 0
    assert statuses(e, "meeting").count("completed") == 2


def test_cooldown_options(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "invite", B, "walk")
        if c.minute == 422 and c.actor_id == B:
            return "decline"

    e = setup(cfg, policy, windows=(421, 423, 482), duration=2)
    original = e.planner.plan_day

    def plan(m):
        p = original(m)
        x = p.items[0]
        p.items[1:1] = [x.model_copy(update={"duration": 59}), x.model_copy()]
        return p

    e.planner.plan_day = plan
    e.execute("create")
    e.execute("social", actors=[A, B])
    e.execute("advance", target=482)
    offered = {
        (t, a): {v["activity"] for v in x["presented"] if v["choice"] == "invite"}
        for t, a, x in rows(e, "opportunity")
    }
    assert offered[423, A] == {"eat", "read"}
    assert "walk" in offered[423, B] and "walk" in offered[482, A]


def test_resource_continuation(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "invite", B, "read")
        if c.minute == 431 and c.actor_id == A:
            return "exit"
        return walk(c)

    e = setup(cfg, policy)
    e.execute("remind", actor=A, minute=431)
    e.execute("advance", target=430)
    assert e.state.resources["DESK"].acquired_at == {A: 424, B: 424}
    assert e.state.resources["DESK"].release_at == {A: 444, B: 444}
    e.execute("step")
    assert not e.state.resources["DESK"].holders
    e.execute("advance", target=500)
    assert segments(e, "read") == [(423, 2)] * 2 + [(431, 7)] * 2 + [(490, 58)] * 2


def test_remote_no_reply(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return "invite"
        if c.minute == 422 and c.actor_id == B:
            return next(o for o in c.options if o.item and o.item.room == "GARDEN")
        if c.minute == 423:
            assert all(
                o.choice not in {"accept", "withdraw", "decline"} for o in c.options
            )

    e = setup(cfg, policy)
    for a in (A, B):
        e.execute("remind", actor=a, minute=423)
    e.execute("advance", target=436)
    assert statuses(e) == ["pending", "expired"]
    assert e.state.position(B).location_id == "GARDEN"
    assert all(m.fact.detail != "expired" for m in e.state.social.memory[A])
