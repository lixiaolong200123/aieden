import json
import time

import pytest
from eden.decisions import reference
from test_social import A, B, C, option, rows, segments, setup, walk


def last_partner(serialized):
    return next(
        x["peer"]
        for x in json.loads(serialized)["episodes"]
        if x["kind"] == "shared_activity" and x.get("outcome") == "completed"
    )


def dual(cfg, chosen, captured):
    cfg.residents[0].identity.name = cfg.residents[2].identity.name

    def policy(c):
        if c.actor_id == chosen:
            time.sleep(0.001)
        if c.minute == 421 and c.actor_id != B:
            return option(c, "invite", B)
        if c.actor_id == B:
            captured.append(c.model_dump_json())
            if c.minute == 422:
                return option(c, "accept", chosen)
        if c.minute == 423 and c.actor_id in (chosen, B):
            return "go"

    e = setup(cfg, policy, (A, B, C))
    e.execute("remind", actor=B, minute=440)
    e.execute("advance", target=440)
    return e


@pytest.mark.parametrize("chosen", [C, A])
def test_dual(cfg, chosen):
    captured = []
    e = dual(cfg, chosen, captured)
    assert segments(e, "walk") == [(439, 15)] * 2
    assert last_partner(captured[-1]) == reference(B, chosen)
    views = json.loads(captured[-1])["episodes"]
    assert {x["peer"] for x in views if x["kind"] == "invitation"} == {
        reference(B, i) for i in (A, C)
    }
    assert any(
        x.get("outcome") == "accepted" and x["episode"] == views[0]["episode"]
        for x in views
    )


def protected(cfg, goal="rest"):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return "talk"
        if c.minute == 422 and c.actor_id == B:
            return "accept"

    e = setup(cfg, policy)
    plan = e.planner.plan_day

    def changed(m):
        p = plan(m)
        if m.profile.identity.resident_id == A:
            p.items[0].goal = goal
        return p

    e.planner.plan_day = changed
    e.execute("create")
    e.execute("social", actors=[A, B])
    e.execute("advance", target=422)
    return e


@pytest.mark.parametrize("goal", ["rest", "sleep"])
def test_protected(cfg, goal):
    e = protected(cfg, goal)
    assert e.state.position(A).current_activity == goal
    assert not rows(e, "conversation")
    assert all(x["status"] != "declined" for _, _, x in rows(e, "proposal"))


def test_no_poll(cfg):
    e = setup(cfg, walk)
    e.execute("advance", target=440)
    calls = [t for t, a, x in rows(e, "decide") if x["reasons"] == ["participation"]]
    assert len(calls) == 0


def early(cfg):
    e = setup(cfg, walk)
    decide = e.decider.decide

    def leave(c):
        r = decide(c)
        if c.minute == 423 and c.actor_id == B:
            r["leave_after"] = 6
        return r

    e.decider.decide = leave
    e.execute("advance", target=500)
    return e


def test_early(cfg):
    e = early(cfg)
    assert segments(e, "walk") == [(430, 6)] * 2
    assert segments(e, "read") == [(423, 2)] * 2 + [(489, 58)] * 2
    assert not any(424 <= t <= 430 for t, _, _ in rows(e, "decide"))


def test_history(cfg):
    from eden.decisions import MockDecider
    from eden.engine import Engine
    from test_world import save

    def run(mode):
        inputs = {}

        def policy(c):
            inputs[c.minute, c.actor_id] = c.model_dump_json()
            if c.minute == 421 and c.actor_id == A:
                return option(c, "invite", B)
            if c.minute == 422 and c.actor_id == B:
                return "accept"
            if c.minute == 423 and c.actor_id in (A, B):
                return "go"
            if "turn" in c.reasons:
                return "say"
            if (
                c.minute >= 440
                and c.actor_id == B
                and any(
                    o.choice == "talk" and o.peer == reference(B, C) for o in c.options
                )
            ):
                return option(c, "talk", C)
            if c.actor_id == C and "invitation" in c.reasons:
                return "accept"
            if not any(
                o.choice in ("stay", "quiet", "continue", "wait") for o in c.options
            ):
                return next(
                    o
                    for o in c.options
                    if o.option_id == MockDecider().decide(c).option_id
                )

        e = setup(
            cfg, policy, (A, B, C), (1, 120, 240, 360, 421, 440, 500, 800, 1000, 1200)
        )
        end = 420 + 7 * 1440
        if mode == "fork":
            e.execute("advance", minutes=3 * 1440)
            for _ in range(2):
                sid = save(e)
                cutoff = e.state.current_time
                e.execute("advance", minutes=1500)
                future = e.recall(B, reference(B, C))
                assert future[0]["minute"] > cutoff
                e.execute("restore", snapshot_id=sid)
                assert all(x["minute"] <= cutoff for x in e.recall(B, reference(B, C)))
                e.execute("advance", minutes=100)
        if mode == "step":
            for _ in range(end - 420):
                e.execute("step")
        else:
            e.execute("advance", target=end)
        e = Engine(cfg, reopen=True)
        logs = e.store.private_history(e.state.run_id)
        assert (
            sum(
                x["owner_id"] == B
                and x["kind"] == "episode"
                and json.loads(x["body"])["view"]["peer"] == reference(B, C)
                for x in logs
            )
            >= 20
        )
        result = e.recall(B, reference(B, A))
        assert result[0]["outcome"] == "completed" and result[0]["minute"] == 439
        assert not e.recall(B, reference(A, B))
        assert not any(
            x.get("outcome") == "completed" for x in e.recall(B, reference(B, A), 438)
        )
        return result, inputs

    base = run("continuous")
    assert run("fork") == base
    assert run("step") == base


def test_metrics_hand():
    from eden.social_metrics import layers

    logs = []

    def record(k, a=A, t=421, **v):
        logs.append({"kind": k, "owner_id": a, "minute": t, "body": json.dumps(v)})

    for mode, b in (("seek", B), ("knock", C), ("direct", B)):
        record(
            "opportunity",
            targets=[B, C],
            selected=b,
            channels={mode: [B, C, B]},
            choice="invite" if mode == "direct" else mode,
            options=["solitude"],
        )
    record("search", found=False)
    record("proposal", activity="knock", status="expired", key="door")
    for key in ("walk", "missed"):
        record("proposal", activity="walk", status="accepted", key=key)
    for a in (A, B):
        for status, t in (("arrived", 424), ("started", 424), ("completed", 439)):
            record("meeting", a, t, status=status, key="walk")
        record("meeting", a, status="no_show", key="missed")
    record("utterance", target=B, receivers=[B, C], key="chat")
    record("utterance", B, target=A, receivers=[A, C], key="chat")
    x = layers(logs, [A, B, C], 420, 1860)
    assert x["realized"] == {
        "found": 0,
        "allowed": 0,
        "entered": 0,
        "accepted": 2,
        "both_arrived": 1,
        "chat": 0,
    }
    p = x["pairs"][0]
    assert p["direct_only"] == {"A": 1, "E": 0.5, "difference": 0.5, "eligible": 1}
    assert p["channels"]["seek"] == {"n": 1, "d": 1, "value": 1}
    assert x["pairs"][-1]["channels"]["direct"]["value"] is None
    assert x["investment"]["two_way_pairs"] == x["investment"]["completed"] == 1
    assert x["investment"]["overlap_minutes"] == 15


def test_small_budget(cfg):
    cfg.simulation.social.memory_chars = 80
    captured = []

    def policy(c):
        if c.actor_id == B:
            captured.append(c.model_dump_json())
        return walk(c)

    e = setup(cfg, policy)
    e.execute("advance", target=440)
    request = json.loads(captured[-1])
    assert request["episodes"] == [] and request["truncated"]
    go = next(o for o in request["options"] if o["choice"] == "go")
    assert (
        go["peer"] == reference(B, A)
        and go["request"] == request["commitments"][0]["episode"]
    )
    assert all(x["memory_chars"] <= 80 for _, _, x in rows(e, "input_size"))


def test_reworded_relay(cfg):
    from uuid import uuid4

    from test_social_privacy import marked

    heard = []
    marker = uuid4().hex
    e = marked(cfg, marker, heard)
    decide = e.decider.decide

    def policy(c):
        ans = decide(c)
        if c.actor_id == B and c.minute == 427:
            ans["text"] = "另一句话 说 内容"
        return ans

    e.decider.decide = policy
    e.execute("advance", target=428)
    assert marker not in str(heard)
    statement = next(
        x for x in json.loads(heard[-1])["episodes"] if x["kind"] == "heard"
    )
    assert statement["peer"] == reference(C, B) and statement["knowledge"] == "reported"
    assert statement["content"] == "另一句话 说 内容"
    assert "source" not in statement and "private" not in statement
    assert any(x["role"] == "bystander" for x in e.recall(A, reference(A, B)))
    assert any(x["kind"] == "speech" for x in e.recall(B, reference(B, C)))


def test_rest_result(cfg):
    e = protected(cfg)
    feedback = e.recall(B, reference(B, A))
    assert [x["outcome"] for x in feedback[:2]] == ["blocked", "accepted"]
    assert "rest" not in str(feedback)
    e.execute("advance", target=481)
    assert segments(e, "rest") == [(481, 60)]
    assert not rows(e, "conversation")


def test_protected_meal(cfg):
    from eden.engine import Engine
    from eden.scenario import ReadingPlanner

    cfg.simulation.social.windows = [422]
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        p.items[0].room = "KITCHEN_DINING"
        if m.profile.identity.resident_id == A:
            p.items[0].goal = "eat"
            p.items[0].resource = "DINING"
        return p

    e.planner.plan_day = plan

    def decide(c):
        k = "talk" if c.actor_id == A else ("accept" if c.minute == 423 else "quiet")
        return {"decision_id": c.decision_id, "option_id": option(c, k).option_id}

    e.decider.decide = decide
    e.execute("create")
    e.execute("social", actors=[A, B])
    e.execute("advance", target=423)
    assert e.state.position(A).current_activity == "eat"
    assert e.state.resources["DINING"].holders == [A]
    assert not e.state.social.chats and not e.state.social.pending
    e.execute("advance", target=482)
    assert segments(e, "eat") == [(482, 60)]
    assert not e.state.resources["DINING"].holders


def test_deferred_review(cfg):
    def policy(c):
        if c.actor_id == B and c.minute in (425, 430):
            return "defer" if c.minute == 425 else "exit"
        return walk(c)

    e = setup(cfg, policy)
    e.execute("remind", actor=B, minute=425)
    e.execute("advance", target=500)
    assert segments(e, "walk") == [(430, 6)] * 2
    assert [(t, a) for t, a, _ in rows(e, "decide") if 424 <= t < 439] == [
        (425, B),
        (430, B),
    ]


def test_reject_v3(engine):
    from eden.core import Conflict
    from test_world import save

    sid = save(engine)
    with engine.store.connect() as db:
        db.execute(
            "UPDATE world_snapshots SET state=json_set(state,'$.snapshot_version',3) WHERE snapshot_id=?",
            (sid,),
        )
    before = engine.state
    with pytest.raises(Conflict, match="v4"):
        engine.execute("restore", snapshot_id=sid)
    assert engine.state == before == engine.store.load()[0]


def test_passive_listener(cfg):
    from test_social_privacy import whisper

    e = setup(cfg, whisper)
    e.execute("advance", target=424)
    assert [(t, a) for t, a, _ in rows(e, "decide") if t >= 423] == [(423, A), (424, B)]


def test_counter_links(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return "invite"
        if "invitation" in c.reasons:
            return "counter" if c.actor_id == B else "accept"
        if "appointment" in c.reasons:
            return "go"

    e = setup(cfg, policy)
    e.execute("advance", target=425)
    for a, b in ((A, B), (B, A)):
        views = e.recall(a, reference(a, b))
        accepted, counter, response, invitation = views
        assert counter["kind"] == "counter"
        assert accepted["episode"] == counter["episode"] != invitation["episode"]
        assert counter["previous"] == invitation["episode"] == response["episode"]
        assert accepted["outcome"] == "accepted"
        assert all(x["kind"] != "shared_activity" for x in views)


def test_subscribed_listener(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "talk", B)
        if c.minute == 422 and c.actor_id == B:
            return "accept"
        if c.minute == 423 and c.actor_id == C:
            return "join"
        if "turn" in c.reasons:
            return "say"
        if "heard_turn" in c.reasons:
            assert c.actor_id == C and c.minute == 424
            assert any(x["kind"] == "heard" and x["minute"] == 423 for x in c.episodes)
            assert all(o.choice not in ("say", "relay") for o in c.options)
            return "exit"

    e = setup(cfg, policy, (A, B, C), (421, 423))
    decide = e.decider.decide

    def notify(c):
        r = decide(c)
        if c.actor_id == C and c.minute == 423:
            r["listen"] = True
        return r

    e.decider.decide = notify
    e.execute("advance", target=425)
    assert [(t, a) for t, a, _ in rows(e, "left")] == [(424, C)]


def test_no_poll_across_saves(cfg):
    cfg.simulation.auto_save_interval_minutes = 1
    e = setup(cfg, walk)
    for _ in range(20):
        e.execute("step")
    assert len(e.store.snapshots()) == 20
    assert not any(424 <= t < 439 for t, _, _ in rows(e, "decide"))
    assert segments(e, "walk") == [(439, 15)] * 2


def test_stale_accept_after_deadline(cfg):
    e = setup(cfg, lambda c: "talk" if c.minute == 421 and c.actor_id == A else None)
    decide = e.decider.decide
    late = []

    def provider(c):
        if c.actor_id == B:
            if c.minute == 422:
                late.append(
                    {
                        "decision_id": c.decision_id,
                        "option_id": option(c, "accept").option_id,
                    }
                )
            if c.minute == 436:
                return late[0]
        return decide(c)

    e.decider.decide = provider
    e.execute("remind", actor=B, minute=436)
    e.execute("advance", target=437)
    assert [
        (t, x["choice"]) for t, a, x in rows(e, "decide") if a == B and t == 436
    ] == [(436, "invalid")]
    assert not rows(e, "conversation") and not e.state.social.pending
    assert e.recall(B, reference(B, A))[0]["outcome"] == "expired"
