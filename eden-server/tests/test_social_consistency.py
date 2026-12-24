import sqlite3
import time
from fractions import Fraction

import pytest
from eden.core import Conflict
from eden.engine import Engine
from eden.social_metrics import directed
from test_life import audit
from test_social import A, B, rows, setup, walk
from test_world import business, normalized, save


def test_manual():
    x = directed(
        [
            (["甲", "乙", "甲"], "甲"),
            (["甲", "丙", "丁"], "甲"),
            (["乙", "丙"], "乙"),
            (["甲"], "甲"),
            (["甲", "乙"], None),
        ]
    )
    assert x["甲"] == {
        "A": 2,
        "E": float(Fraction(5, 6)),
        "difference": float(Fraction(7, 6)),
        "eligible": 2,
    }
    assert x["丙"]["A"] == 0 and x["乙"]["E"] == 1


def test_no_social(engine):
    engine.execute("life")
    engine.execute("advance", minutes=1440)
    assert engine.state.social is None and not rows(engine, "opportunity")
    assert all(
        x["payload"].get("activity") not in ("walk", "talk") for x in business(engine)
    )


def test_delay(cfg):
    def run(slow):
        def policy(c):
            if c.actor_id == slow:
                time.sleep(0.001)
            return walk(c)

        e = setup(cfg, policy)
        e.execute("advance", minutes=40)
        return normalized(e), audit(e), business(e)

    assert run(A) == run(B)


def test_repeated(cfg):
    e = setup(cfg, walk)
    e.execute("step")
    good = e.decider.decide

    def duplicate(c):
        result = good(c)
        return [result, result] if c.actor_id == B else result

    e.decider.decide = duplicate
    e.execute("step")
    assert not e.state.social.meetings
    assert rows(e, "opportunity")[-1][2]["choice"] == "invalid"
    assert all(x["status"] == "pending" for _, _, x in rows(e, "proposal"))


def test_retry_social(cfg):
    e = setup(cfg, walk)
    e.execute("step")
    before = e.state
    replies = []
    good = e.decider.decide

    def unreliable(c):
        replies.append(c.actor_id)
        if c.actor_id == B and replies.count(B) == 1:
            raise RuntimeError("hidden")
        return good(c)

    e.decider.decide = unreliable
    with pytest.raises(Conflict) as exc:
        e.execute("step")
    assert "hidden" not in str(exc.value) and e.state == before
    with e.store.connect() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON private_log BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        e.execute("step")
    assert before == e.state == e.store.load()[0]
    with e.store.connect() as db:
        db.execute("DROP TRIGGER fail")
    e.execute("step")
    assert (
        replies.count(A) == 1
        and replies.count(B) == 2
        and len(e.state.social.meetings) == 1
    )
    assert len(rows(e, "provider_failure")) == 1
    assert [x["status"] for _, _, x in rows(e, "proposal")] == ["pending", "accepted"]


def test_seven_day_fork(cfg):
    a, b = Engine(cfg), Engine(cfg)
    for e in (a, b):
        e.execute("create")
        e.execute("social")
    a.execute("advance", minutes=7 * 1440)
    b.execute("advance", minutes=3 * 1440)
    sid = save(b)
    past = business(b)
    logs = audit(b)
    b.execute("advance", minutes=800)
    b.execute("restore", snapshot_id=sid)
    b.execute("advance", minutes=4 * 1440)
    assert normalized(a) == normalized(b)
    assert business(a) == past + business(b)
    assert audit(a) == logs + audit(b)


def test_no_target(cfg):
    e = setup(cfg, lambda c: pytest.fail("empty social request"), actors=(A,))
    e.execute("step")
    assert rows(e, "opportunity")[0][2]["targets"] == [] and not rows(e, "decide")


def test_steps(cfg):
    a, b = setup(cfg, walk), setup(cfg, walk)
    a.execute("advance", minutes=30)
    for _ in range(30):
        b.execute("step")
    assert (
        normalized(a) == normalized(b)
        and business(a) == business(b)
        and audit(a) == audit(b)
    )


def test_cancel_provider(cfg):
    import asyncio

    e = setup(cfg, walk)
    e.execute("step")
    old = e.decider.decide

    def cancel(c):
        if c.actor_id == B:
            raise asyncio.CancelledError()
        return old(c)

    e.decider.decide = cancel
    with pytest.raises(Conflict):
        e.execute("step")
    assert e.state.social.pending
    e.decider.decide = old
    e.execute("step")
    assert e.state.social.meetings and rows(e, "provider_failure")[0][1] == B


def test_reject_v2(engine):
    sid = save(engine)
    with engine.store.connect() as db:
        db.execute(
            "UPDATE world_snapshots SET state=json_set(state,'$.snapshot_version',2) WHERE snapshot_id=?",
            (sid,),
        )
    before = engine.state
    with pytest.raises(Conflict, match="v3"):
        engine.execute("restore", snapshot_id=sid)
    assert before == engine.state == engine.store.load()[0]
