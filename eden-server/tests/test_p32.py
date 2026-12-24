import json

import pytest
from eden.core import Conflict
from eden.decisions import MockDecider, reference
from eden.engine import Engine
from test_social import A, B, C, option, rows, setup
from test_world import save


@pytest.mark.parametrize("sender", [A, C])
def test_parallel(cfg, sender):
    parallel(cfg, sender)


def parallel(cfg, sender):
    who = A

    def policy(c):
        if c.minute == 421 and c.actor_id == who:
            return option(c, "invite", B, "walk")
        if c.minute == 422 and c.actor_id == B:
            return option(c, "accept", who)

    e = setup(cfg, policy, (A, B, C))
    sid = save(e)
    good = e.decider.decide
    cache = []

    def inject(c):
        reply = good(c)
        if c.minute == 422 and c.actor_id == B:
            cache.append((reply, len(c.options)))
            assert cache[0][1] == len(c.options)
            assert (
                cache[0][0]["option_id"].split("/")[-1]
                == reply["option_id"].split("/")[-1]
            )
            return cache[0][0]
        return reply

    e.decider.decide = inject
    e.execute("advance", target=422)
    assert e.state.social.meetings
    e.execute("restore", snapshot_id=sid)
    who = sender
    e.execute("step")
    before = e.state
    with pytest.raises(Conflict):
        e.execute("step")
    assert e.state == before and not e.state.social.meetings
    mismatch = e.gateway.ledger.rows(
        "SELECT reason FROM attempts WHERE run=? AND reason='mismatch'",
        (e.state.run_id,),
    )
    assert len(mismatch) == 1
    assert all(r["status"] == "pending" for _, _, r in rows(e, "proposal"))
    e.decider.decide = good
    e.execute("step")
    assert [m.proposal.sender for m in e.state.social.meetings.values()] == [sender]
    return {
        "candidates": cache[0][1],
        "old": mismatch[0]["reason"],
        "meetings_after_retry": len(e.state.social.meetings),
    }


def crowded(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "invite", B, "walk")
        if "invitation" in c.reasons:
            return "accept"
        if "appointment" in c.reasons:
            return "go"
        if "turn" in c.reasons:
            return "say"
        if c.actor_id == A and any(o.choice == "talk" for o in c.options):
            return "talk"
        if not any(
            o.choice in ("stay", "quiet", "continue", "wait") for o in c.options
        ):
            return next(
                o for o in c.options if o.option_id == MockDecider().decide(c).option_id
            )

    e = setup(cfg, policy, (A, B), (1, 240, 421, 440, 500, 800, 1000, 1200))
    e.execute("advance", minutes=7 * 1440)
    speech = rows(e, "utterance")
    assert len(speech) >= 26 and speech[5][2]["turn"] == 6
    return Engine(cfg, reopen=True)


def test_crowded(cfg):
    e = crowded(cfg)
    peer = reference(B, A)
    views = e.recall(B, peer)
    assert any(v.get("outcome") == "completed" for v in views)
    result = e.recall(B, peer, query="latest_shared_activity")
    assert len(result) == 1
    v = result[0]
    assert [v[k] for k in ("peer", "activity", "place", "start", "end", "outcome")] == [
        peer,
        "walk",
        "GARDEN",
        424,
        439,
        "completed",
    ]
    assert not e.recall(B, reference(A, B), query="latest_shared_activity")


def test_projection(cfg):
    from eden.decisions import bind
    from eden.projection import project
    from test_social import walk

    cfg.residents[0].identity.name = cfg.residents[2].identity.name = '中文"\\☃' * 30
    e = setup(cfg, walk)
    captured = []
    old = e.decider.decide

    def capture(c):
        captured.append(c)
        return old(c)

    e.decider.decide = capture
    e.execute("advance", target=423)
    for c in captured:
        p = project(e.state, c.actor_id, c)
        assert "BEDROOM_" not in p.payload and "actor_id" not in p.payload
        indices = [
            row[0]
            for group in json.loads(p.payload)["data"]["options"].values()
            for row in group
        ]
        assert sorted(indices) == list(range(1, len(c.options) + 1))
        for i, o in enumerate(c.options, 1):
            assert bind(c, p.decode(c, {"pick": i})) == o
        for bad in (
            {"pick": 0},
            {"pick": True},
            {"pick": 999},
            {"pick": 1, "peer": "x"},
            {"pick": 1, "recall": "unknown"},
        ):
            with pytest.raises(ValueError):
                p.decode(c, bad)
        with pytest.raises(Conflict):
            project(e.state, c.actor_id, c, 10)
        for field, value in [
            ("room", "STUDY"),
            ("deadline", 999),
            ("content", "新内容"),
            ("proposal_version", 7),
            ("peer", "new"),
        ]:
            changed = c.model_copy(deep=True)
            setattr(changed.options[-1], field, value)
            assert project(e.state, c.actor_id, changed).semantic != p.semantic
            with pytest.raises(Conflict):
                p.decode(changed, {"pick": len(c.options)})
        changed = c.model_copy(deep=True)
        changed.options.reverse()
        assert project(e.state, c.actor_id, changed).semantic != p.semantic


def crowded_input(cfg):
    from eden.gateway import Fixture
    from test_p32_gateway import synthetic

    e = crowded(cfg)
    count = len(rows(e, "utterance"))
    cfg.llm.provider = "fixture"
    e = Engine(cfg, reopen=True)
    peer = reference(B, A)
    seen = []

    def adapter(payload):
        d = json.loads(payload)["data"]
        reply = synthetic(payload)
        if "options" in d and any(v["peer"] == peer for v in d["episodes"]):
            seen.append(d)
            if len(seen) == 1:
                return Fixture(
                    {
                        **reply.data,
                        "recall": peer,
                        "recall_query": "latest_shared_activity",
                    },
                    reply.usage,
                )
        return reply

    e.gateway.fixture = adapter
    for n in (1, 2, 60, 120):
        e.execute("remind", actor=B, minute=e.state.current_time + n)
    e.execute("advance", minutes=240)
    assert len(seen) >= 2
    assert (
        seen[1]["episodes"][0] == e.recall(B, peer, query="latest_shared_activity")[0]
    )
    assert len(e.recall(B, peer, query="recent_dialogue")) >= 1
    return count, seen[1]["episodes"][0]


def test_actual_input(cfg):
    crowded_input(cfg)


def test_same_minute(cfg):
    from eden.memory import MemoryRetriever, MemoryStore
    from eden.world import Draft
    from test_social import walk

    e = setup(cfg, walk)
    e.execute("advance", target=440)
    peer = reference(B, A)

    def add(key, outcome, knowledge="experience"):
        s = e.state
        d = Draft(s, cfg)
        d.memory = MemoryStore(e.store, s)
        d.memory.append(
            d,
            B,
            key,
            A,
            "shared_activity",
            "sender",
            "receiver",
            knowledge,
            activity="read",
            start=439,
            end=440,
            outcome=outcome,
        )
        pending = MemoryRetriever(d.memory).query(
            B, 440, "latest_shared_activity", peer
        )
        e.store.commit(
            s, cfg, d.events, d.saves, (s.run_id, s.world_version), None, d.audit
        )
        return pending

    outer = save(e)
    assert add("new", "completed")[0]["activity"] == "read"
    e = Engine(cfg, reopen=True)
    inner = save(e)
    add("future", "completed")
    e.execute("restore", snapshot_id=inner)
    assert len(e.recall(B, peer, kind="shared_activity", outcome="completed")) == 2
    for n, outcome in enumerate(["started", "countered", "cancelled", "completed"]):
        v = add(str(n), outcome, "reported" if n == 3 else "experience")
        e = Engine(cfg, reopen=True)
        assert v == e.recall(B, peer, query="latest_shared_activity")
        assert v[0]["activity"] == "read" and v[0]["knowledge"] == "experience"
    sid = save(e)
    add("later", "completed")
    e.execute("restore", snapshot_id=sid)
    assert e.recall(B, peer, query="latest_shared_activity") == v
    e.execute("restore", snapshot_id=outer)
    assert e.recall(B, peer, query="latest_shared_activity")[0]["activity"] == "walk"


def test_minimal_memory():
    from eden.memory import compact, fit

    v = {
        "peer": "p",
        "kind": "heard",
        "minute": 440,
        "knowledge": "direct",
        "content": "很长" * 900,
    }
    values, truncated = fit([v], 1200)
    assert (
        truncated
        and values[0]["truncated"]
        and values[0]["peer"] == "p"
        and len(compact(values)) <= 1200
    )


def test_same_name_options(cfg):
    from eden.decisions import bind
    from eden.projection import project

    cfg.residents[0].identity.name = cfg.residents[2].identity.name = '同名"\\🌿' * 40
    captured = []

    def policy(c):
        if c.minute == 421 and c.actor_id != B:
            return option(c, "invite", B, "walk")
        if c.minute == 422 and c.actor_id == B:
            captured.append(c)
            return option(c, "accept", C)

    e = setup(cfg, policy, (A, B, C))
    e.execute("advance", target=422)
    c = captured[0]
    view = project(e.state, B, c)
    data = json.loads(view.payload)["data"]
    assert len({x["name"] for x in data["peers"]}) == 1
    offers = data["options"]["accept"]
    assert (
        len(offers)
        == len({fields["request"] for _, fields in offers})
        == len({fields["peer"] for _, fields in offers})
        == 2
    )
    for i, o in enumerate(c.options, 1):
        assert bind(c, view.decode(c, {"pick": i})) == o


def test_replay_changed_inviter(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return option(c, "invite", B, "walk")
        if c.minute == 422 and c.actor_id == B:
            return "accept"

    e = setup(cfg, policy, (A, B, C))
    sid = save(e)
    source = e.state.run_id
    e.execute("advance", target=422)
    cfg.llm.provider = "replay"
    cfg.llm.source = source
    replay = Engine(cfg)
    replay.execute("restore", snapshot_id=sid)
    replay.execute("advance", target=422)
    assert [m.proposal.sender for m in replay.state.social.meetings.values()] == [A]
    e.execute("restore", snapshot_id=sid)

    def other(c):
        choice = (
            option(c, "invite", B, "walk") if c.actor_id == C else option(c, "quiet")
        )
        return {"decision_id": c.decision_id, "option_id": choice.option_id}

    e.decider.decide = other
    e.execute("step")
    replay.execute("restore", snapshot_id=save(e))
    with pytest.raises(Conflict, match="回放"):
        replay.execute("step")
    assert not replay.state.social.meetings and replay.state.current_time == 421
