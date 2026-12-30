from uuid import uuid4

import pytest
from eden.api import app_for
from eden.decisions import reference
from eden.protocol import snapshot, update
from fastapi.testclient import TestClient
from test_life import compare_restore
from test_life_wire import WS, P, apply
from test_social import A, B, C, L, option, rows, setup, walk
from test_world import save


def whisper(c):
    a, t = c.actor_id, c.minute
    if a == A and t == 421:
        return option(c, "whisper", B)
    if a == B and t == 422:
        return "accept"
    if a == A and t == 423:
        return "say"
    if a == B and t == 424:
        return "bye"
    if a == B and t == 425:
        return option(c, "talk", C)
    if a == C and t == 426:
        return "accept"
    if a == B and t == 427:
        assert all(o.choice != "relay" for o in c.options)
        return "say"
    if a == C and t == 428:
        return "bye"


def public_relay(c):
    a, t = c.actor_id, c.minute
    if a == A and t == 421:
        return option(c, "talk", B)
    if a == B and t == 422:
        return "accept"
    if a == A and t == 423:
        return "say"
    if a == B and t == 424:
        return "bye"
    if a == B and t == 425:
        return option(c, "talk", C)
    if a == C and t == 426:
        return "accept"
    if a == B and t == 427:
        return "relay"
    if a == C and t == 428:
        return "bye"


def marked(cfg, marker, seen, policy=whisper, duration=60):
    cfg.residents[1].identity.name = cfg.residents[2].identity.name
    e = setup(cfg, policy, (A, B, C), (421, 425), duration=duration)
    decide = e.decider.decide

    def provider(c):
        if c.actor_id == C:
            seen.append(c.model_dump_json().replace(e.state.run_id, "RUN"))
        if c.minute == 421 and c.actor_id == A:
            b, z = c.observation.peers
            assert b.name == z.name and b.ref != z.ref
        answer = decide(c)
        if c.actor_id == A and c.minute == 423:
            answer["text"] = marker
        return answer

    e.decider.decide = provider
    e.execute("remind", actor=C, minute=424)
    return e


def test_differential(cfg):
    def run_whisper():
        seen = []
        marker = uuid4().hex
        e = marked(cfg, marker, seen, policy=whisper)
        e.execute("advance", target=427)
        s = e.state
        assert marker not in str(seen)
        public = [
            snapshot(s).model_dump_json(),
            *[update(s, r).model_dump_json() for r in e.store.history(s.run_id)],
        ]
        assert marker not in str(public)
        speech = rows(e, "utterance")
        assert [(a, x["receivers"]) for _, a, x in speech] == [
            (A, [B]),
            (B, [A]),
            (B, [A, C]),
        ]
        assert speech[2][2]["form"] == "say"
        e.execute("step")
        assert marker not in str(seen)
        assert any(
            x["kind"] == "heard"
            and x["channel"] == "whisper"
            and x["content"] == marker
            for x in e.recall(B, reference(B, A))
        )
        return seen, str(public).replace(s.run_id, "run").replace(s.world_id, "world")

    def run_public():
        seen = []
        marker = uuid4().hex
        e = marked(cfg, marker, seen, policy=public_relay, duration=4)
        orig_plan = e.planner.plan_day

        def two_reads(m):
            p = orig_plan(m)
            p.items.insert(
                1,
                p.items[0].model_copy(
                    update={"earliest": 425, "duration": 60, "latest": 600}
                ),
            )
            return p

        e.planner.plan_day = two_reads
        e.execute("create")
        e.execute("social", actors=[A, B, C])
        e.execute("remind", actor=C, minute=424)
        seen.clear()
        e.execute("advance", target=427)
        s = e.state
        public = [
            snapshot(s).model_dump_json(),
            *[update(s, r).model_dump_json() for r in e.store.history(s.run_id)],
        ]
        assert marker not in str(public)
        speech = rows(e, "utterance")
        assert [(a, x["receivers"]) for _, a, x in speech] == [
            (A, [B, C]),
            (B, [A, C]),
            (B, [A, C]),
        ]
        assert speech[2][2]["form"] == "relay"
        e.execute("step")
        assert marker in seen[-1] and reference(C, B) + " 说 " + marker in seen[-1]
        assert reference(B, A) not in seen[-1] and "ordinal" not in seen[-1]
        return [x.replace(marker, "MARKER") for x in seen[:-1]], str(public).replace(
            s.run_id, "run"
        ).replace(s.world_id, "world")

    assert run_whisper() == run_whisper()
    assert run_public() == run_public()


def test_public_join(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "talk", B)
        if c.minute == 422 and c.actor_id == B:
            return "accept"
        if c.minute == 423 and c.actor_id == C:
            return "join"
        if "turn" in c.reasons:
            return "say"

    e = setup(cfg, policy, (A, B, C), (421, 423))
    e.execute("advance", target=432)
    speech = rows(e, "utterance")
    assert [a for _, a, _ in speech] == [A, B, C] * 2
    assert [t for t, _, _ in speech] == list(range(423, 429))
    assert rows(e, "conversation")[-1][-1]["reason"] == "limit"
    assert rows(e, "joined")[0][:2] == (423, C)


def test_late_listener(cfg):
    from eden.models import Item

    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "talk", B)
        if c.minute == 422 and c.actor_id == B:
            return "accept"
        if "turn" in c.reasons:
            return "say"

    e = setup(cfg, policy, (A, B, C))
    plan = e.planner.plan_day

    def late(m):
        p = plan(m)
        if m.profile.identity.resident_id == C:
            p.items.insert(
                0, Item(goal="sleep", room=m.home, earliest=420, latest=424, duration=4)
            )
        return p

    e.planner.plan_day = late
    e.execute("create")
    e.execute("social", actors=[A, B, C])
    e.execute("advance", target=429)
    assert [t for t, a, x in rows(e, "utterance") if C in x["receivers"]] == [
        425,
        426,
        427,
        428,
    ]
    assert not rows(e, "joined") and all(a != C for _, a, _ in rows(e, "utterance"))


@pytest.mark.parametrize("t", [421, 423])
def test_restore_walk(cfg, t):
    e = setup(cfg, walk)
    e.execute("advance", target=t)
    assert (
        e.state.social.pending
        if t == 421
        else e.state.position(A).destination_id == "GARDEN"
    )
    compare_restore(e, 40)


def test_restore_chat(cfg):
    marker = uuid4().hex
    e = marked(cfg, marker, [])
    e.execute("advance", target=423)
    assert next(iter(e.state.social.chats.values())).turns == 1
    compare_restore(e, 10)
    history = e.store.private_history(e.state.run_id)
    assert [x["ordinal"] for x in history] == list(range(1, e.state.audit_sequence + 1))
    assert sum(x["kind"] == "utterance" for x in history) == 4
    assert marker in str(history)


def test_reconnect(cfg):
    marker = uuid4().hex
    e = marked(cfg, marker, [])
    e.execute("advance", target=423)
    e.execute("restore", snapshot_id=save(e))
    with TestClient(app_for(cfg)) as client:
        with client.websocket_connect(WS) as ws:
            first = ws.receive_json()
            assert marker not in str(first)
            view, seq = first["payload"], first["sequence"]
            final = client.post(P + "/simulation/advance", json={"minutes": 35}).json()
            while True:
                m = ws.receive_json()
                assert marker not in str(m)
                if m["message_type"] == "TIME_SYNC":
                    view["time"] = m["payload"]
                    break
                seq += 1
                assert m["sequence"] == seq
                apply(view, m["payload"])
            assert final["payload"] == view and final["sequence"] == seq
        for path in ["/world/state", "/events?limit=1000", "/snapshots", "/residents"]:
            assert marker not in client.get(P + path).text
        with client.websocket_connect(WS) as ws:
            assert ws.receive_json() == final


def visit_world(cfg, mode):
    def policy(c):
        if c.minute == 423 and c.actor_id == A:
            return "knock"
        if c.minute == 424 and c.actor_id == B and mode != "silent":
            return "allow"
        if (
            c.minute == 425
            and c.actor_id == A
            and mode != "silent"
            and any(o.choice == "enter" for o in c.options)
        ):
            return "enter"
        if "visit" in c.reasons:
            return "visit_stay"

    e = setup(cfg, policy, windows=(423,))
    plan = e.planner.plan_day

    def visits(m):
        p = plan(m)
        x = p.items[0]
        x.duration = 2 if m.profile.identity.resident_id == A else 1
        y = x.model_copy(
            update={
                "duration": 60,
                "room": L
                if m.profile.identity.resident_id == A or mode == "absent"
                else m.home,
            }
        )
        if mode == "absent" and m.profile.identity.resident_id == B:
            y.room = "GARDEN"
        if mode == "depart" and m.profile.identity.resident_id == B:
            y.duration = 1
            p.items.insert(1, y.model_copy(update={"room": L, "duration": 10}))
        p.items.insert(1, y)
        return p

    e.planner.plan_day = visits
    e.execute("create")
    e.execute("social", actors=[A, B])
    return e


def test_knock(cfg):
    e = visit_world(cfg, "allow")
    e.execute("remind", actor=B, minute=424)
    e.execute("advance", target=425)
    assert e.state.admissions[A].source == "knock" and e.state.admissions[A].request
    assert (
        e.state.position(B).current_activity == "read"
        and e.state.position(B).hunger == 0.0044
    )
    assert [x["reasons"] for t, a, x in rows(e, "decide") if t == 424 and a == B] == [
        ["reminder", "visitor"]
    ]
    compare_restore(e, 10)
    assert A not in e.state.admissions and not e.state.can_enter(A, "BEDROOM_A02")
    assert e.state.position(A).location_id == L


def test_door_feedback(cfg):
    for mode in ["absent", "silent"]:
        e = visit_world(cfg, mode)
        e.execute("advance", target=438)
        assert [
            x["fact"]["detail"] for t, a, x in rows(e, "personal_fact") if a == A
        ] == ["no_answer"]


def test_departure(cfg):
    e = visit_world(cfg, "depart")
    e.execute("advance", target=426)
    assert not e.state.admissions and not e.state.permissions
    assert e.state.position(B).location_id == L


def test_full_door(cfg):
    next(x for x in cfg.rooms if x.owner_id == B).capacity = 1
    e = visit_world(cfg, "allow")
    e.execute("advance", target=425)
    assert (
        not e.state.admissions
        and e.state.permissions["BEDROOM_A02"][A].source == "knock"
    )
    assert rows(e, "failure")[-1][-1]["code"] == "ROOM_FULL"


def test_revoke(cfg):
    e = visit_world(cfg, "allow")
    e.execute("advance", target=424)
    original = e.decider.decide

    def revoke(c):
        if c.actor_id == B:
            return {
                "decision_id": c.decision_id,
                "option_id": option(c, "revoke").option_id,
            }
        return original(c)

    e.decider.decide = revoke
    e.execute("step")
    assert not e.state.admissions and not e.state.permissions["BEDROOM_A02"]
    assert rows(e, "failure")[-1][-1]["code"] == "ACCESS_DENIED"


def test_exit_priority(cfg):
    def policy(c):
        if c.minute == 423 and c.actor_id == B:
            return "exit"
        return whisper(c)

    e = setup(cfg, policy, (A, B, C))
    e.execute("remind", actor=B, minute=423)
    e.execute("advance", target=423)
    assert not rows(e, "utterance")
    assert rows(e, "conversation")[-1][2]["reason"] == "exit"


def test_technical(cfg):
    e = setup(cfg, whisper, (A, B, C))
    e.execute("advance", target=422)
    good = e.decider.decide
    e.decider.decide = lambda c: (
        {"decision_id": c.decision_id, "option_id": "stale"}
        if c.actor_id == A
        else good(c)
    )
    e.execute("step")
    assert rows(e, "conversation")[-1][2]["reason"] == "technical"
    assert not rows(e, "utterance")


def test_social_sample():
    import json
    from pathlib import Path

    import jsonschema
    from eden.protocol import wire

    shared = Path(__file__).resolve().parents[2] / "shared"
    schema = json.loads((shared / "schemas/world.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)
    for run in json.loads((shared / "examples/activity/social.json").read_text()):
        for seq, m in enumerate(run, 1):
            validator.validate(m)
            wire.validate_python(m)
            assert m["sequence"] == seq
    assert {
        m["payload"]["payload"].get("activity")
        for run in json.loads((shared / "examples/activity/social.json").read_text())
        for m in run
    } >= {"talk", "walk"}
