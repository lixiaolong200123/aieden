import json
from contextlib import closing
from dataclasses import replace
from shutil import copytree

import pytest
from eden import life, social, world
from eden.core import Conflict
from eden.engine import Engine
from eden.p34a2_route import Windows
from eden.p34a2_run import ledger
from eden.p34a3.run import costs
from eden.p34b1.parallel import Batch, installed
from eden.p34b1.run import DB, Stage
from eden.pilot import quote
from eden.scenario import ReadingPlanner
from test_social import A, B, C, option, rows, setup, statuses


def base(cfg, goals=("eat", "eat"), durations=(10, 12), delay=False, next_due=False):
    cfg.simulation.social.windows = [422]
    cfg.simulation.social.turns = 4
    cfg.simulation.physiology.initial_energy = 0.65
    cfg.simulation.physiology.initial_hunger = 0.694
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        i = [A, B, C].index(m.profile.identity.resident_id)
        x = p.items[0]
        x.goal = goals[i]
        x.room = "KITCHEN_DINING"
        x.duration = durations[i]
        x.resource = {"eat": "DINING", "chore": "COOK"}.get(x.goal)
        if next_due and i == 0:
            p.items[-1].earliest = 422 + x.duration
        if delay and i == 1:
            p.items.insert(
                0,
                x.model_copy(
                    update={
                        "room": m.home,
                        "goal": "alone",
                        "duration": 2,
                        "resource": None,
                    }
                ),
            )
        return p

    e.planner.plan_day = plan
    e.execute("create")
    e.execute("social", actors=[A, B, C][: len(goals)])
    e.execute("advance", target=421)
    return e


def controller(e, mode="say", when=422):
    log = []
    e.gateway.listener_choices = True
    e.gateway.windows = Windows("fixed")

    def choose(c):
        a = c.actor_id
        kinds = [o.choice for o in c.options]
        log.append((c.minute, a, kinds))
        if c.physical.current_activity in ("eat", "rest"):
            assert not set(kinds) & {
                "wait",
                "replace",
                "postpone",
                "abandon",
                "solitude",
                "whisper",
                "invite",
                "join",
            }
        if (
            c.minute == when
            and (a == A or a == C and mode == "competition")
            and mode != "control"
        ):
            o = option(c, "talk", B)
        else:
            priority = [mode, "accept", "say", "stay", "continue", "wait"]
            o = next(o for k in priority for o in c.options if o.choice == k)
        return {"decision_id": c.decision_id, "option_id": o.option_id}

    e.decider.decide = choose
    return log


def observed(e, idle):
    s = e.state
    result = [s.resources, s.waiting_since]
    for a, r in s.routines.items():
        p = s.position(a)
        result.extend(
            [
                round(p.energy * life.SCALE),
                round(p.hunger * life.SCALE),
                r.armed,
                r.maximum,
                r.streak,
                r.plan,
                r.version,
                r.cooldown,
            ]
        )
        if (a == B and idle) or (
            r.activity and r.activity.item.goal in ("talk", "wait")
        ):
            continue
        result.extend(
            [
                r.activity,
                s.residents[a].runtime,
                sorted(
                    (q.event_type, q.scheduled_minute, q.target_id)
                    for q in s.pending_events
                    if q.actor_id == a
                ),
            ]
        )
    result.append(
        [
            (v["scheduled_minute"], v["actor_id"], v["target_id"])
            for row in e.store.query("select body from events order by sequence")
            if (v := json.loads(row["body"]))["event_type"] == world.FREE
        ]
    )
    return result


@pytest.mark.parametrize(
    "goals", [("eat", "eat"), ("eat", "chore"), ("read", "rest"), ("rest", "alone")]
)
@pytest.mark.parametrize("short", [True, False])
def test_conservation(cfg, tmp_path, goals, short):
    idle = goals[1] == "alone"
    with installed():
        cfg.database.path = str(tmp_path / "before" / "world.sqlite3")
        e = base(cfg, goals, (2 if short else 10, 1 if idle else 12))
        cfg2 = cfg.model_copy(deep=True)
        cfg2.database.path = str(
            copytree(tmp_path / "before", tmp_path / "copy") / "world.sqlite3"
        )
        other = Engine(cfg2, reopen=True)
        assert e.state == other.state
        controller(e)
        controller(other, "control")
        for t in range(421, 436):
            if t > 421:
                for x in (e, other):
                    x.gateway.windows.pending = []
                    x.execute("advance", target=t)
            assert observed(e, idle) == observed(other, idle), t
            if t in (422, 423, 425, 432, 434):
                assert Engine(cfg, reopen=True).state == e.state
            if t == 423:
                assert e.state.social.chats and not other.state.social.chats
                with pytest.raises(Conflict):
                    world_check(e.state)
        assert [a for _, a, _ in rows(e, "utterance")] == [A, B, A, B]
        assert not e.state.social.chats
        assert not [
            r
            for r in rows(e, "experience")
            if r[2]["fact"]["kind"] == "ACTIVITY_INTERRUPTED"
            and r[2]["fact"]["detail"] in ("eat", "read", "rest", "chore")
        ]
        assert len(observed(e, idle)[-1]) == sum(k in ("eat", "chore") for k in goals)


world_check = world.check


@pytest.mark.parametrize(
    "mode,outcome,n",
    [
        ("exit", "accepted", 0),
        ("pass", "accepted", 0),
        ("bye", "accepted", 1),
        ("withdraw", "withdrawn", 0),
        ("decline", "declined", 0),
        ("silent", "expired", 0),
        ("continue", "expired", 0),
    ],
)
def test_choices(cfg, mode, outcome, n):
    with installed():
        e = base(cfg, durations=(30, 30))
        log = controller(e, mode)
        e.execute("remind", actor=A, minute=425)
        e.execute("remind", actor=B, minute=437)
        e.execute("advance", target=437)
        assert statuses(e) == ["pending", outcome]
        assert len(rows(e, "utterance")) == n and not e.state.social.chats
        assert all(
            r.activity.start == 422 and "reminder" in r.reasons
            for r in e.state.routines.values()
        )
        assert sum("accept" in k for _, _, k in log) == 1
        assert not any(t == 437 for t, _, _ in log)
        assert all(x.event_type != "SOCIAL" for x in e.state.pending_events)


def test_protected_initiates(cfg):
    with installed():
        e = base(cfg, delay=True)
        log = controller(e, when=424)
        e.execute("advance", target=430)
        assert (424, A, ["continue", "talk"]) in log
        assert len(rows(e, "utterance")) == 4


def test_compete(cfg):
    with installed():
        e = base(cfg, ("eat",) * 3, (30,) * 3)
        controller(e, "competition")
        e.execute("advance", target=423)
        assert len(e.state.social.chats) == len(e.state.social.pending) == 1
        assert len(e.state.resources["DINING"].holders) == 3


def test_reject_changed_check(cfg):
    with installed():
        e = base(cfg)
        controller(e)
        e.execute("advance", target=423)
        s = e.state
        s.pending_events = [x for x in s.pending_events if x.event_type != "SOCIAL"]
        with pytest.raises(Conflict):
            world.check(s)
    assert social.Batch is not Batch and world.check is world_check


@pytest.mark.parametrize("dimension", ["attempts", "limit", "write", "crash"])
def test_reserve(tmp_path, dimension, monkeypatch):
    s = Stage(tmp_path / DB)
    row = {
        "actor": A,
        "minute": 725,
        "execution": "a",
        "logical": "l",
        "context": "c",
        "quote": quote({"input": "test", "max_tokens": 256}),
    }
    batch = [row, row | {"actor": B, "execution": "b"}]
    with closing(s.db):
        if dimension in ("attempts", "limit"):
            s.policy = replace(
                s.policy,
                **{
                    dimension: 1
                    if dimension == "attempts"
                    else 2 * row["quote"]["estimated_cost"] - 1
                },
            )
            with pytest.raises(Conflict):
                s.reserve_batch(batch, lambda: True)
            assert not ledger(s.db) and sum(s.gap["shortage"]) == 1
        elif dimension == "write":
            orig = s._hold

            def fail(*args):
                orig(*args)
                raise OSError

            monkeypatch.setattr(s, "_hold", fail)
            with pytest.raises(OSError):
                s.reserve_batch(batch, lambda: True)
            assert not ledger(s.db)
        else:
            s.reserve_batch(batch, lambda: True)
            s.sent("a")
            with pytest.raises(Conflict):
                s.sent("a")
    if dimension == "crash":
        assert (
            costs(tmp_path)["unknown"]
            == costs(tmp_path)["held"]
            == row["quote"]["estimated_cost"]
        )
    with pytest.raises(Conflict):
        Stage(tmp_path / DB)


@pytest.mark.parametrize(
    "case",
    [
        "public_join",
        "differential",
        "late_listener",
        "window_channels",
        "stale_counter",
        "both_depart",
    ],
)
def test_compatibility(cfg, case, monkeypatch):
    import test_p34a2 as windows
    import test_p34a3 as previous
    import test_social_privacy as privacy

    with installed():
        if case == "window_channels":
            windows.test_window_channels()
        elif case == "stale_counter":
            previous.test_stale_counter(cfg, monkeypatch)
        elif case == "both_depart":
            previous.test_both_depart(cfg)
        else:
            getattr(privacy, "test_" + case)(cfg)


def test_wait_blocks(cfg):
    def choose(c):
        if c.actor_id == A:
            return "talk" if c.minute == 421 else "wait"
        if c.minute == 422:
            return "accept"

    with installed():
        e = setup(cfg, choose)
        e.execute("advance", target=422)
        assert statuses(e) == ["pending", "accepted"] and statuses(e, "execution") == [
            "blocked"
        ]


def test_duplicate_and_order(cfg, tmp_path, monkeypatch):
    with installed():
        cfg.database.path = str(tmp_path / "initial" / "w")
        e = base(cfg)
        cfg2 = cfg.model_copy(deep=True)
        cfg2.database.path = str(
            copytree(tmp_path / "initial", tmp_path / "branch") / "w"
        )
        f = Engine(cfg2, reopen=True)
        for x in [e, f]:
            controller(x)
            x.execute("remind", actor=B, minute=424)
            x.execute("remind", actor=B, minute=424)
        e.execute("advance", target=430)
        resolve = Batch.resolve

        def reverse(self, contexts, choices, *args):
            return resolve(
                self,
                dict(reversed(contexts.items())),
                dict(reversed(choices.items())),
                *args,
            )

        monkeypatch.setattr(Batch, "resolve", reverse)
        f.execute("advance", target=430)
        assert f.state == e.state
        assert [t for t, _, _ in rows(e, "utterance")] == [424, 425, 426, 427]


def test_single_use(tmp_path):
    from types import SimpleNamespace

    from eden.p33br_budget import exclusive
    from eden.p34b1.__main__ import cli, consume

    a = SimpleNamespace(first=tmp_path / "old", unchanged=lambda: True)
    a.first.with_suffix(".initialized").touch()
    with exclusive(a):
        with pytest.raises(BlockingIOError), exclusive(a):
            pytest.fail("second lock")
        f = tmp_path / "run"
        consume(f, {})
        with pytest.raises(Conflict):
            consume(f, {})
    with pytest.raises(SystemExit):
        cli(["--status", "--report"])


@pytest.mark.parametrize("fault", ["timeout", "pick", "short"])
def test_abort(tmp_path, fault):
    import httpx
    from eden.p34a2_fixture import Fixture
    from eden.p34a2_route import GROUPS
    from eden.p34b1.run import execute, replay, save, terms, today
    from eden.pilot import offline, synthetic

    def bad(req):
        if fault == "timeout":
            raise httpx.ReadTimeout("fixture")
        packet = synthetic(req).json()
        packet["choices"][0]["message"]["content"] = '{"pick":0}'
        return httpx.Response(200, json=packet)

    s = Stage(tmp_path / DB)
    m = {"part": "B", "source": "合成", "plan": [], "terms": terms(), "date": today()}
    save(tmp_path / "manifest.json", m)
    with closing(s.db), offline():
        a = Fixture(s, GROUPS["G3"], fault, "continue")
        if fault == "short":
            s.policy = replace(s.policy, attempts=1)
            v = execute(tmp_path, m, s, a)
            assert v["gap"]["shortage"][0] > 0 and v["cost"]["attempts"] == 0
            for p in (tmp_path / "world").glob("*.sqlite3"):
                p.chmod(0o600)
            (tmp_path / "world").chmod(0o700)
            assert v == replay(tmp_path, True)
        else:
            a.transport = httpx.MockTransport(bad)
            with pytest.raises(Conflict):
                execute(tmp_path, m, s, a)
            assert (
                costs(tmp_path)["attempts"] == 1 and not replay(tmp_path, True)["safe"]
            )


@pytest.mark.parametrize("duration", [5, 6])
def test_last_turn(cfg, duration):
    with installed():
        e = base(cfg, durations=(duration, 10))
        controller(e)
        e.execute("advance", target=429)
        assert len(rows(e, "utterance")) == 4
        assert [
            x[0] for x in rows(e, "progress") if x[1] == A and x[2]["goal"] == "eat"
        ] == [422 + duration]
        assert len(rows(e, "conversation")) == 2 and not e.state.social.chats


def test_required_departure(cfg):
    with installed():
        e = base(cfg, durations=(3, 20), next_due=True)
        log = controller(e)
        e.execute("advance", target=425)
        assert not e.state.social.chats and e.state.position(A).destination_id
        assert rows(e, "conversation")[-1][-1]["reason"] == "schedule"
        e.execute("advance", target=430)
        assert e.state.position(A).current_activity == "sleep"
        assert not [k for t, a, k in log if t > 425 and a == A]
        assert len(rows(e, "utterance")) == 1


def test_reminder_threshold_end(cfg):
    with installed():
        e = base(cfg, ("eat", "chore"), (5, 5))
        controller(e)
        e.execute("remind", actor=A, minute=427)
        e.execute("advance", target=427)
        assert any(a == B for _, a, _ in rows(e, "threshold"))
        assert rows(e, "utterance")[-1][0] == 427
        assert not any(r.holders for r in e.state.resources.values())
        assert [
            v["goal"]
            for _, _, v in rows(e, "progress")
            if v["goal"] in ("eat", "chore")
        ] == ["eat", "chore"]


def test_technical_rollback(cfg):
    with installed():
        e = base(cfg)
        controller(e)
        e.execute("advance", target=423)
        before = e.state

        def fail(c):
            raise Conflict("synthetic")

        e.decider.decide = fail
        with pytest.raises(Conflict):
            e.execute("advance", target=424)
        assert before == e.state
        assert set(e.state.resources["DINING"].holders) == {A, B}
