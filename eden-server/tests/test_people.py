"""No private history or provider transport is needed by this suite."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from eden.core import Conflict
from eden.decisions import Peer, reference
from eden.memory import compact
from eden.p33br_budget import exclusive
from eden.p34a3.history import payload
from eden.p34b1.run import runtime
from eden.p34b2.run import costs
from eden.p34b2.validation import cached
from eden.p34b2a.engine import Day
from eden.p34b2a.validation import synthetic
from eden.p34b2b import history
from eden.p34b2b.diagnose import ORDER, plan
from eden.p34b2b.experiment import Stage, execute, manifest, preflight, replay
from eden.p34b2b.people import Book, Observed, peers, variant
from eden.pilot import offline
from eden.projection import digest

A, B, C = "A01", "A02", "A03"
R = reference(A, B)


@pytest.fixture(autouse=True)
def no_provider():
    with offline():
        yield


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    path = tmp_path_factory.mktemp("synthetic")
    with offline(), runtime():
        original = synthetic(path / "plain", "continue", 2)
        cp = original.checkpoint()
        observed = Observed.reopen(path / "seen", cp)
        assert original.checkpoint() == observed.checkpoint()
        prefix = Day(path / "prefix", cp, cut=1155, level=2)
        prefix.execute("advance", target=1135)
        h = {
            "project": 0,
            "available": 1000000,
            "cut": 1135,
            "world": prefix.points[-1][1],
            "prefix": prefix.finish(),
        }
        report = {"nodes": [{"t": t, "old": 1, "items": []} for t in observed.nodes]}
        return cp, [cp, cp], h, observed.nodes, report


def test_interval_and_instant():
    b = Book()
    p = Peer(ref=R, name="同名", activity="read")
    b.contact(A, p, "X", True, 420, 420)
    b.contact(A, p, "X", True, 420, 420)
    r = b.lookup(A, R, 420, "M")
    assert r["co_present_min"] == r["last_seen_age_min"] == 0 and r["encounters"] == 1
    b.contact(A, p, "X", True, 420, 430)
    assert b.lookup(A, R, 450, "M")["last_seen_age_min"] == 21
    b.contact(A, p, "Y", False, 430, 432)
    b.active.clear()
    b.contact(A, p, "Y", False, 434, 435)
    r = b.lookup(A, R, 436, "M")
    assert (
        r["encounters"] == 3
        and r["co_present_min"] == 13
        and r["last_seen_room"] is None
    )


def test_observer_alias_and_unknown():
    b = Book()
    for a in (B, C):
        b.contact(
            A,
            Peer(ref=reference(A, a), name="同名", activity="read"),
            "X",
            True,
            420,
            421,
        )
    assert len(b.records[A]) == 2
    assert b.lookup(C, reference(C, B), 421, "I")["name"] is None
    with pytest.raises(Conflict):
        b.lookup(C, R, 421, "M")
    with pytest.raises(Conflict):
        b.contact(A, Peer(ref=R, name="错配", activity="read"), "X", True, 421, 422)


@pytest.mark.parametrize("outcome", ["accepted", "withdrawn", "declined", "expired"])
def test_delivery(outcome):
    b = Book()
    view = {"minute": 500, "kind": "invitation", "role": "sender", "peer": R}
    event = {"key": "x", "view": view}
    b.episode(A, event)
    b.episode(A, event)
    b.episode(
        B, {"key": "x", "view": view | {"role": "receiver", "peer": reference(B, A)}}
    )
    assert len(b.evidence) == 2 and not b.records[C]
    before = deepcopy(b)
    response = view | {
        "kind": "response",
        "by": "self",
        "outcome": outcome,
        "minute": 501,
    }
    b.episode(
        B,
        {"key": "x", "view": response | {"peer": reference(B, A), "role": "receiver"}},
    )
    assert b.lookup(A, R, 502, "M") == before.lookup(A, R, 502, "M")
    b.episode(A, {"key": "x", "view": response | {"by": "peer"}})
    last = b.lookup(A, R, 502, "M")["last_interaction"]
    assert last["kind"] == ("invitation" if outcome == "expired" else outcome)
    assert before.lookup(A, R, 501, "M")["last_interaction"]["direction"] == "sent"
    assert b.lookup(A, R, 502, "M")["bilateral_chats"] == 0


def test_members_and_delivery():
    b = Book()
    u = {
        "key": "private",
        "speaker": A,
        "members": [A, B],
        "receivers": [B, C],
        "listeners": [C],
    }
    b.speech(500, u)
    assert not b.evidence
    b.speech(501, u | {"listeners": [B, C]})
    assert b.lookup(A, R, 502, "M")["bilateral_chats"] == 0
    for t in (502, 502, 503):
        b.speech(t, u | {"speaker": B, "receivers": [A], "listeners": [A]})
    x = b.lookup(A, R, 504, "M")
    assert (
        not b.records[C]
        and x["bilateral_chats"] == 1
        and x["last_interaction"]["age_min"] == 1
    )
    with pytest.raises(Conflict):
        b.lookup(A, R, 503, "M")


def test_parallel_and_segments(tmp_path):
    with runtime():
        original = synthetic(tmp_path / "m", "mutual", 2)
        cp = original.checkpoint()
        d = Observed.reopen(tmp_path / "d", cp)
        e = Observed(tmp_path / "e", cp, level=2)
        for t in [725, 727, 728, 730, 1091, 1155, 1219, 1860]:
            e.execute("advance", target=t)
        assert e.finish() == d.finish()
        assert digest(vars(d.book)) == digest(vars(e.book))
        assert any(
            3 in r["sessions"].values()
            for p in e.book.records.values()
            for r in p.values()
        )
        assert any(
            len(
                {
                    v[2]
                    for v in e.book.evidence.values()
                    if v[0] == t and v[-2:] == ["invitation", "sent"]
                }
            )
            > 1
            for t in range(725, 1860)
        )


def test_wire_and_order(sample):
    nodes = sample[3]
    assert len(set(ORDER)) == 6
    for x, r in plan(nodes, "test"):
        c, h, b = nodes[x["minute"]]
        user = payload(r)
        people = user.pop("people", [])
        assert user == payload(h)
        if x["cell"] == "H":
            assert compact(r.body) == compact(h.body) and not people
        else:
            assert [p["peer"] for p in people] == peers(c, h)
            for p in people:
                assert p == b.lookup(c.actor_id, p["peer"], c.minute, x["cell"])
                if x["cell"] == "I":
                    assert set(p) == {"peer", "name"}
        if people:
            with pytest.raises(Conflict):
                variant(c, replace(h, limits=(1, 1)), b, "M")
        for reason in ("arrival_review", "ordinary"):
            assert variant(c.model_copy(update={"reasons": [reason]}), h, b, "M") is h


def test_hidden_and_fork(sample):
    c, r, b = next(n for n in sample[3].values() if len(peers(n[0], n[1])) == 2)
    other = deepcopy(b)
    hidden = next(a for a in (A, B, C) if a != c.actor_id)
    other.records[hidden].clear()
    assert compact(variant(c, r, b, "M").body) == compact(
        variant(c, r, other, "M").body
    )
    other.records[c.actor_id].clear()
    assert all(p["name"] is None for p in payload(variant(c, r, other, "I"))["people"])
    assert b.records[c.actor_id]


@pytest.mark.parametrize("part", ["A", "B"])
def test_mock_and_seal(tmp_path, sample, part):
    m = manifest(part, sample, True)
    f = tmp_path / part
    execute(f, m, sample)
    result = replay(f, sample, True)
    assert result["stop"] in ("完整配对", "完整晚间")
    with pytest.raises(Conflict):
        execute(f, m, sample)
    (f / "sealed.json").write_text("null")
    with pytest.raises(Conflict):
        replay(f, sample, True)
    with pytest.raises(Conflict):
        preflight(manifest(part, sample, False))


@pytest.mark.parametrize(
    "failure", ["timeout", "interrupt", "invalid", "network", "malformed"]
)
def test_no_retry(tmp_path, sample, failure):
    calls = []

    def fail(req):
        calls.append(1)
        if len(calls) == 1:
            return cached(req)
        if failure == "timeout":
            raise httpx.ReadTimeout("test")
        if failure == "network":
            raise httpx.ConnectError("test")
        if failure == "interrupt":
            raise KeyboardInterrupt
        if failure == "malformed":
            return httpx.Response(502, content=b"?")
        packet = cached(req).json()
        packet["choices"][0]["message"]["content"] = '{"pick":0}'
        return httpx.Response(200, json=packet)

    m = manifest("A", sample, True)
    f = tmp_path / "A"
    with pytest.raises((Conflict, ValueError)):
        execute(f, m, sample, handler=fail)
    with pytest.raises(Conflict):
        execute(f, m, sample, handler=fail)
    assert len(calls) == costs(f)["attempts"] == 2
    assert "冻结" in replay(f, sample, True)["stop"]
    if failure != "invalid":
        assert costs(f)["unknown"] > 0


def test_budget_lock(tmp_path, sample):
    a = SimpleNamespace(first=tmp_path / "lock", unchanged=lambda: True)
    a.first.with_suffix(".initialized").touch()
    with exclusive(a), pytest.raises(BlockingIOError), exclusive(a):
        pass
    m = manifest("B", sample, True)
    stage = Stage(tmp_path, m, None)
    try:
        assert stage.report(90001)["blocked"] and stage.report(1, slots=25)["blocked"]
        rows = [m["plan"][0] | {"actor": k, "execution": k} for k in (A, B)]
        stage.reserve_batch(rows, lambda: True)
        assert stage.report(0, slots=0)["reserved_count"] == 2
        with pytest.raises(Conflict):
            stage.reserve_batch(rows, lambda: True)
    finally:
        stage.db.close()


@pytest.mark.parametrize(
    "extra", [".DS_Store", "dir", "link", "unknown", ".other", "tamper"]
)
def test_inventory(tmp_path, extra):
    root = tmp_path / ".eden-p34a2-v1"
    root.mkdir(mode=0o700)
    data = root / "evidence"
    data.write_text("original")
    with patch.object(history, "STAGES", ["p34a2-v1"]):
        original = history.inventory(tmp_path)
        p = root / ".DS_Store"
        if extra in ("dir", "link"):
            if extra == "dir":
                p.mkdir()
            else:
                p.symlink_to(data)
            with pytest.raises(Conflict):
                history.inventory(tmp_path)
        else:
            (data if extra == "tamper" else root / extra).write_text("different")
            assert (history.inventory(tmp_path) == original) == (extra == ".DS_Store")


def test_shared_room_and_stale_information(sample):
    c, r, b = sample[3][1297]
    refs = peers(c, r)
    assert len(refs) == 2 and len([o for o in c.options if o.peer]) == 4
    book = deepcopy(b)
    for ref, t in zip(refs, (500, 1280), strict=True):
        book.records[c.actor_id][ref].update(room="GARDEN", last=t)
    rows = payload(variant(c, r, book, "M"))["people"]
    assert [x["last_seen_age_min"] for x in rows] == [797, 17]
    assert all(x["last_seen_room"] == "GARDEN" for x in rows)
    assert rows[0]["name"] != rows[1]["name"]


def test_hidden_world(tmp_path, sample):
    with runtime():
        d = Observed(tmp_path / "day", sample[0], level=2)
        d.execute("advance", target=1155)
        c, r, b = d.nodes[1155]
        a = c.actor_id
        state = d.e._state
        other = state.model_copy(deep=True)
        other.residents[A].identity.name = "不可见的别名"
        left, right = deepcopy(b), deepcopy(b)
        left.see(state, 1155)
        right.see(other, 1155)
        assert not c.observation.peers and a != A
        assert compact(variant(c, r, left, "M").body) == compact(
            variant(c, r, right, "M").body
        )


def test_checkpoint_and_failed_commit(tmp_path, sample):
    with runtime():
        d = Observed(tmp_path / "day", sample[0], level=2)
        d.execute("advance", target=1135)
        before = digest(vars(d.book))
        with (
            patch.object(d, "segment", side_effect=Conflict("stop")),
            pytest.raises(Conflict),
        ):
            d.execute("advance", target=1155)
        assert digest(vars(d.book)) == before
        d.execute("advance", target=1155)
        frozen = digest(vars(d.nodes[1155][2]))
        d.execute("advance", target=1860)
        assert digest(vars(d.nodes[1155][2])) == frozen


def test_fault_after_first_charge(tmp_path, sample):
    m = manifest("A", sample, True)
    f = tmp_path / "A"
    with (
        patch.object(Stage, "valid_response", side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        execute(f, m, sample)
    assert costs(f)["attempts"] == 1
    with pytest.raises(Conflict):
        execute(f, m, sample)
    assert costs(f)["attempts"] == 1


def test_partial_b(tmp_path, sample):
    m = manifest("B", sample, True)
    f = tmp_path / "B"

    def timeout(req):
        raise httpx.ReadTimeout("test")

    with pytest.raises(Conflict):
        execute(f, m, sample, handler=timeout)
    with pytest.raises(Conflict):
        execute(f, m, sample)
    result = replay(f, sample, True)
    assert result["cost"]["attempts"] == 1 and result["cost"]["unknown"] > 0
    assert 1135 <= result["analysis"]["end"] < 1155 and not result["analysis"]["slots"]


def test_wrong_source_or_missing_evidence(tmp_path):
    with (
        patch.object(
            history,
            "git",
            return_value=b"100644 blob fake\tscripts/unknown\n",
        ),
        pytest.raises(Conflict),
    ):
        history.sources()
    with (
        patch.object(
            history.pilot_local, "directory", return_value=tmp_path / "missing"
        ),
        pytest.raises(FileNotFoundError),
        history.view(),
    ):
        pass


def test_empty_menu_and_alias_mismatch(sample):
    c, r, b = sample[3][1155]
    r = deepcopy(r)
    data = payload(r)
    data["options"]["seek"][0][1]["peer"] = "unknown"
    r.body["messages"][1]["content"] = compact(data)
    with pytest.raises(Conflict):
        variant(c, r, b, "I")
    data["options"].pop("seek")
    r.body["messages"][1]["content"] = compact(data)
    assert variant(c, r, b, "I") is r


def test_whole_batch_rejected(tmp_path, sample):
    m = manifest("B", sample, True)
    stage = Stage(tmp_path, m, None)
    try:
        stage.policy = replace(stage.policy, limit=25000)
        rows = [m["plan"][0] | {"actor": k, "execution": k} for k in (A, B)]
        with pytest.raises(Conflict):
            stage.reserve_batch(rows, lambda: True)
        assert not stage.batch and not stage.report(0, slots=0)["attempts"]
    finally:
        stage.db.close()


def test_physical_visibility(tmp_path, sample):
    with runtime():
        d = Observed(tmp_path / "day", sample[0], level=2)
        d.execute("advance", target=1020)
        s = d.e._state.model_copy(deep=True)
        b = Book()
        b.cursor = 1020
        b.see(s, 1021)
        assert b.lookup(A, R, 1021, "M")["co_present_min"] == 1
        s.current_time = 1021
        s.residents[A].physical.current_activity = "sleep"
        b.see(s, 1022)
        assert b.lookup(B, reference(B, A), 1022, "M")["co_present_min"] == 1
        s.current_time = 1022
        s.residents[A].physical.current_activity = "read"
        b.see(s, 1023)
        assert b.lookup(A, R, 1023, "M")["encounters"] == 2
