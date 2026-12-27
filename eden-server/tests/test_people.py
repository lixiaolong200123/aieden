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


def test_rolling_final_wire_release_and_isolation(tmp_path, sample):
    from contextlib import closing
    from hashlib import sha256

    from eden.p33_budget import readonly
    from eden.p34a_budget import neutral
    from eden.p34b2b.analysis import markdown
    from eden.p34b2b.budget import STRATEGY

    f = tmp_path / "A"
    m = manifest("A", sample, True)
    assert sum(x["quote"]["estimated_cost"] for x in m["plan"]) > 60000
    seen = []

    def dispatch(req):
        q = m["plan"][len(seen)]["quote"]
        assert q["sha256"] == sha256(req.content).hexdigest()
        assert q["estimated_cost"] == (2 * len(req.content) + 1024) * 2 + 256 * 8
        assert q["verified_upper_bound"] is None
        with closing(readonly(f / "stage.sqlite3")) as db:
            rows = list(
                db.execute("select status,cost,valid from charges order by rowid")
            )
            assert len(rows) == len(seen) + 1 and rows[-1]["status"] == "sent"
            assert all(tuple(r) == ("estimated", 2040, 1) for r in rows[:-1])
        seen.append(q)
        packet = neutral(req).json()
        u = packet["usage"]
        u.update(prompt_tokens=1000, prompt_cache_miss_tokens=1000, total_tokens=1005)
        return httpx.Response(200, json=packet)

    execute(f, m, sample, handler=dispatch)
    result = replay(f, sample, True)
    assert len(seen) == 18 and result["cost"]["estimated"] == 36720
    assert result["cost"]["held"] == 0 and result["strategy"] == STRATEGY
    assert not (tmp_path / "B").exists() and not (tmp_path / "B.consumed").exists()
    with pytest.raises(Conflict):
        markdown(result)


def test_insufficient_sends_nothing_more(tmp_path, sample):
    from eden.p34a_budget import neutral

    f = tmp_path / "A"
    m = manifest("A", sample, True)
    seen = []

    def dispatch(req):
        seen.append(1)
        return neutral(req)

    execute(f, m, sample, handler=dispatch)
    result = replay(f, sample, True)
    n = len(seen)
    assert (
        n < 18
        and result["cost"]["attempts"] == n
        and result["stop"] == "逐笔余额不足，未完成"
    )
    assert 3040 * n <= 60000 < 3040 * n + m["plan"][n]["quote"]["estimated_cost"]
    assert sum(x["缺失"] for x in result["analysis"]["counts"].values()) == 18 - n
    with pytest.raises(Conflict):
        execute(f, m, sample, handler=dispatch)
    assert len(seen) == n


@pytest.mark.parametrize(
    "case", ["cost", "input", "output", "usage", "wrong_model", "invalid_choice"]
)
def test_breach_and_unknown_audit(tmp_path, sample, case):
    f = tmp_path / "A"
    m = manifest("A", sample, True)
    q = m["plan"][0]["quote"]
    calls = []

    def bad(req):
        calls.append(1)
        packet = cached(req).json()
        u = packet["usage"]
        if case in ("input", "cost"):
            n = 40000 if case == "cost" else q["input_estimate"] + 1
            hit = n if case == "input" else 0
            u.update(
                prompt_tokens=n,
                total_tokens=n + 5,
                prompt_cache_hit_tokens=hit,
                prompt_cache_miss_tokens=n - hit,
                prompt_tokens_details={"cached_tokens": hit},
            )
        if case == "output":
            u.update(completion_tokens=257, total_tokens=1757)
        if case == "usage":
            del packet["usage"]
        if case == "wrong_model":
            packet["model"] = "other"
        if case == "invalid_choice":
            packet["choices"][0]["message"]["content"] = "{}"
        return httpx.Response(200, json=packet)

    with pytest.raises(Conflict):
        execute(f, m, sample, handler=bad)
    with pytest.raises(Conflict):
        execute(f, m, sample, handler=bad)
    result = replay(f, sample, True)
    assert len(calls) == result["cost"]["attempts"] == 1
    if case == "cost":
        assert (
            result["cost"]["estimated"] == 80040
            and result["cost"]["over_budget"] == 20040
        )
        assert "estimate_overrun" in result["details"][0]["faults"]
    elif case in ("input", "output"):
        assert case + "_bound" in result["details"][0]["faults"]
        assert result["cost"]["estimated"] < q["estimated_cost"]
    else:
        assert (
            result["cost"]["unknown"] == q["estimated_cost"]
            and not result["cost"]["estimated"]
        )
    assert replay(f, sample, True) == result


@pytest.mark.parametrize("missing", ["both", "one"])
def test_no_cache_assumption(tmp_path, sample, missing):
    f = tmp_path / "A"
    m = manifest("A", sample, True)

    def respond(req):
        packet = cached(req).json()
        u = packet["usage"]
        del u["prompt_cache_miss_tokens"]
        if missing == "both":
            del u["prompt_cache_hit_tokens"]
        return httpx.Response(200, json=packet)

    execute(f, m, sample, handler=respond)
    r = replay(f, sample, True)
    assert all(x["assume_all_miss"] and x["peak_cost"] == 3040 for x in r["details"])


def test_cross_process_lock_and_consumed(tmp_path, sample):
    import os
    import subprocess
    import sys

    f = tmp_path / "A"
    a = SimpleNamespace(first=tmp_path / "lock", unchanged=lambda: True)
    a.first.with_suffix(".initialized").touch()
    m = manifest("A", sample, True)

    def timeout(req):
        raise httpx.ReadTimeout("test")

    with pytest.raises(Conflict):
        execute(f, m, sample, handler=timeout)
    with exclusive(a):
        subprocess.run(
            [
                sys.executable,
                "-c",
                """
from pathlib import Path
from types import SimpleNamespace
from eden.p33br_budget import exclusive
from eden.p34b2b.experiment import fresh
assert not fresh(Path("A"))
try:
    with exclusive(SimpleNamespace(first=Path("lock"),unchanged=lambda:True)):
        raise AssertionError
except BlockingIOError:
    pass
""",
            ],
            cwd=tmp_path,
            env={
                "PYTHONPATH": str(history.ROOT / "eden-server/src"),
                "PATH": os.environ["PATH"],
            },
            check=True,
        )
    assert (
        costs(f)["attempts"] == 1
        and costs(f)["unknown"] == m["plan"][0]["quote"]["estimated_cost"]
    )


def test_legacy_isolation_and_manifest(sample, tmp_path):
    from eden import deepseek, pilot, pilot_local
    from eden.p34b2b.budget import STRATEGY, VERSION

    m = manifest("A", sample, False)
    assert manifest("A", sample, False) == m
    assert m["terms"]["version"] == VERSION != "p34b2b-v1"
    assert m["terms"]["strategy"] == STRATEGY and not STRATEGY["hard_bound_verified"]
    assert deepseek.trusted_bound() is None
    assert all(pilot.quote(r.body) == x["quote"] for x, r in plan(sample[3], m["run"]))
    with patch.object(pilot_local, "read_credential") as read_key:
        with pytest.raises(Conflict):
            execute(tmp_path / "A", m, sample)
        read_key.assert_not_called()
    old = deepcopy(m)
    old["terms"]["version"] = "p34b2b-v1"
    with pytest.raises(Conflict):
        preflight(old)


def test_before_send_reject_wrong_order(tmp_path, sample):
    m = manifest("A", sample, True)
    stage = Stage(tmp_path, m, None)
    try:
        with pytest.raises(Conflict):
            stage.reserve_batch([m["plan"][1]], lambda: True)
        assert not stage.report(0, slots=0)["attempts"]
    finally:
        stage.db.close()


@pytest.mark.parametrize(
    "price", ["unaudited", "deepseek-flash DeepSeek-V4.1-Flash-1214 0.04 2 8 0.02 1 4"]
)
def test_price_or_confirmation_failure_never_reads(sample, price):
    from eden import pilot_local
    from eden.p34b2b.experiment import authorize

    m = manifest("A", sample, False)
    with (
        patch.object(pilot_local, "terminal", return_value=True),
        patch.object(pilot_local, "read_credential") as credential,
        patch("builtins.input", side_effect=[price, "wrong digest"]),
        pytest.raises(Conflict),
    ):
        authorize(m, lambda: True)
    credential.assert_not_called()


def test_receipt_transaction_and_tamper(tmp_path, sample):
    import sqlite3
    from contextlib import closing

    f = tmp_path / "A"
    m = manifest("A", sample, True)
    execute(f, m, sample)
    result = replay(f, sample, True)
    with closing(sqlite3.connect(f / "stage.sqlite3")) as db:
        rows = db.execute(
            "select usage_cost,reserve_minus_cost from settlements order by rowid"
        ).fetchall()
        assert len(rows) == 18
        assert sum(x for x, _ in rows) == result["cost"]["time_rate_estimate"]
        assert all(
            x + y == r["quote"]["estimated_cost"]
            for (x, y), r in zip(rows, m["plan"], strict=True)
        )
        db.execute("update settlements set usage_cost=0 where rowid=1")
        db.commit()
    with pytest.raises(Conflict):
        replay(f, sample, True)


def test_reject_altered_wire(tmp_path, sample):
    from eden.p34b2b.budget import Adapter

    m = manifest("A", sample, True)
    stage = Stage(tmp_path, m, None)
    try:
        x, r = next(plan(sample[3], "mock"))
        stage.reserve_batch([x], lambda: True)
        adapter = Adapter(stage)
        r.body["max_tokens"] = 128
        with pytest.raises(Conflict):
            adapter.choose(r)
        assert adapter.transports == [] and stage.report(0, slots=0)["dispatched"] == 0
    finally:
        stage.db.close()
