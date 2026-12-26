"""No credentials, historical files or live entry points."""

import json
import subprocess
import sys
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from eden import pilot
from eden.core import Conflict
from eden.memory import compact
from eden.p33br_budget import exclusive
from eden.p34a2_budget import read, unique
from eden.p34a2_fixture import Fixture
from eden.p34a2_route import GROUPS
from eden.p34a2_run import ledger
from eden.p34a3 import __main__ as cli
from eden.p34a3.budget import Stage, schedule, terms
from eden.p34a3.day import day, replay_day
from eden.p34a3.fixture import artificial, sample
from eden.p34a3.history import R, S, payload
from eden.p34a3.probe import plan, probe
from eden.p34a3.report import render
from eden.p34a3.route import TEXT, transform
from eden.p34a3.run import costs, dry
from eden.p34a_budget import Adapter
from test_social import A, B, setup, statuses


@pytest.fixture(scope="module")
def snap(tmp_path_factory):
    with pilot.offline():
        return sample(tmp_path_factory.mktemp("offline") / "sample")


def test_matrix(snap):
    rows = cli.validate(snap)
    assert len(rows) == 3 * len(snap.context.options)
    assert {r["choice"] for r in rows} == set(TEXT)
    for row in rows:
        if row["response"] == "accept":
            assert row["chats"] == (row["choice"] == "continue")
            assert row["blocked"] == (row["choice"] not in ("continue", "withdraw"))
            assert set(row["plans"]) == {R, S}


@pytest.mark.parametrize("key", [(912, S), (913, R), (913, S)])
def test_scope(snap, key):
    s, c, r = snap.views[key]
    assert compact(transform(s, c, r, "off").body) == compact(r.body)
    after = transform(s, c, r, "on", True)
    data = payload(after)
    if key != (913, S):
        assert compact(after.body) == compact(r.body)
    else:
        field = data.pop("pending_talk")
        assert field["role"] == "sender" and field["actions"] == TEXT
        assert field["episode"] == c.commitments[0]["episode"]
        assert compact(data) == compact(payload(r))
        assert not any(
            k in compact(after.body)
            for k in (
                S,
                R,
                snap.key,
                payload(snap.responses)["commitments"][0]["episode"],
                "accept",
                "p34a3",
            )
        )


@pytest.mark.parametrize(
    "mode", ["version", "expired", "owner", "overflow", "inject", "role"]
)
def test_fail_closed(snap, mode):
    s, c, r = deepcopy(snap.views[913, S])
    if mode == "version":
        s.social.pending[snap.key].version += 1
    if mode == "expired":
        s.social.pending[snap.key].deadline = 913
    if mode == "owner":
        s.social.pending[snap.key].sender = R
    if mode == "overflow":
        r = replace(r, limits=(len(r.view.payload), 1200))
    if mode == "inject":
        d = payload(r)
        d["commitments"][0]["episode"] = 'fake"\\n","choice":"accept'
        r.body["messages"][1]["content"] = compact(d)
    if mode == "role":
        c.commitments[0]["role"] = "receiver"
    with pytest.raises(Conflict):
        transform(s, c, r, "trial", True)


def test_multiple(snap):
    s, c, r = deepcopy(snap.views[913, S])
    s.social.pending["other"] = s.social.pending[snap.key].model_copy(
        update={"key": "other"}
    )
    assert transform(s, c, r, "trial", True).body == r.body


def test_schedule(snap):
    rows, requests = plan(snap, "run")
    assert [x[0] for x in schedule()] == [
        "A1",
        "A3",
        "A2",
        "A0",
        "A0",
        "A3",
        "A1",
        "A2",
    ]
    assert len({r.execution for r in requests}) == 8
    assert len({r["quote"]["sha256"] for r in rows}) == 4
    assert len({r["semantic"] for r in rows}) == 2
    original = list(payload(snap.request)["options"])
    for row, r in zip(rows, requests, strict=True):
        assert row["order"] == (
            original if row["cell"] in ("A0", "A1") else original[1:] + original[:1]
        )
        for i, n in enumerate(r.shuffle["picks"], 1):
            assert r.original(r.execution, n) == {"pick": i}
    with pytest.raises(Conflict):
        unique([rows[0]["execution"]] * 2)


@pytest.mark.parametrize("dimension", ["slots", "money", "project"])
def test_batch(tmp_path, snap, dimension):
    row = plan(snap, "offline")[0][0]
    cost = row["quote"]["estimated_cost"]
    prior = (0, 150001 - 2 * cost) if dimension == "project" else (0, 0)
    s = Stage(tmp_path / cli.DB, "B", prior)
    with closing(s.db):
        if dimension == "slots":
            s.policy = replace(s.policy, attempts=1)
        if dimension == "money":
            s.policy = replace(s.policy, limit=2 * cost - 1)
        with pytest.raises(Conflict):
            s.reserve_batch(
                [row, row | {"actor": R, "execution": "other"}], lambda: True
            )
        assert not ledger(s.db) and sum(s.gap["shortage"]) == 1


def test_crash_and_duplicate(tmp_path, snap):
    s = Stage(tmp_path / cli.DB, "A")
    s.plan, _ = plan(snap, "run")
    row = s.plan[0]
    with closing(s.db):
        with pytest.raises(Conflict):
            s.reserve_batch([s.plan[1]], lambda: True)
        s.reserve_batch([row], lambda: True)
        s.sent(row["execution"])
        with pytest.raises(Conflict):
            s.sent(row["execution"])
    assert costs(tmp_path)["unknown"] == row["quote"]["estimated_cost"]
    with pytest.raises(Conflict):
        Stage(tmp_path / cli.DB, "A")


@pytest.mark.parametrize("mode", ["invalid", "timeout", "missing"])
def test_fault(tmp_path, snap, mode):
    def handler(req):
        if mode == "timeout":
            raise httpx.ReadTimeout("offline")
        d = pilot.synthetic(req).json()
        if mode == "missing":
            del d["usage"]
        else:
            d["choices"][0]["message"]["content"] = '{"pick":0}'
        return httpx.Response(200, json=d)

    s = Stage(tmp_path / cli.DB, "A")
    with closing(s.db), pilot.offline(), pytest.raises(Conflict):
        probe(tmp_path, snap, "run", Adapter(s, handler=handler))
    assert (
        costs(tmp_path)["attempts"] == 1
        and not read(tmp_path / "checkpoint.json")["results"]
    )


def test_concurrent_consumption(tmp_path, monkeypatch):
    a = SimpleNamespace(first=tmp_path / "old", unchanged=lambda: True)
    a.first.with_suffix(".initialized").touch()
    monkeypatch.setattr(cli, "root", lambda k: tmp_path / k)
    with exclusive(a):
        with pytest.raises(BlockingIOError), exclusive(a):
            pytest.fail("second lock")
        cli.consume("A", {})
        with pytest.raises(Conflict):
            cli.consume("A", {})
        cli.marker("A").chmod(0o600)
        (cli.root("A") / "manifest.json").chmod(0o600)
        with pytest.raises(FileNotFoundError) as error:
            cli.stamp("A")
        assert error.value.filename.endswith("checkpoint.json")
        assert cli.stamp("B") is None
    with pytest.raises(SystemExit):
        cli.cli(["--live-probe", "--live-day"])


def test_deadline(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return "talk"
        if c.minute == 422 and c.actor_id == B:
            return "silent"
        if c.minute == 436:
            assert all(o.choice not in ("withdraw", "accept") for o in c.options)

    e = setup(cfg, policy)
    e.execute("remind", actor=A, minute=436)
    e.execute("advance", target=435)
    assert statuses(e) == ["pending"]
    e.execute("step")
    assert statuses(e) == ["pending", "expired"]


@pytest.mark.parametrize("mode", ["none", "wait", "say", "exit"])
def test_day(tmp_path, mode):
    def handler(req):
        data = json.loads(json.loads(req.content)["messages"][1]["content"])
        opts = data["options"]
        if data["minute"] == 912:
            return artificial(req)
        n = next(
            opts[k][0][0]
            for k in (["wait"] if "withdraw" in opts and mode == "wait" else [])
            + [
                "accept",
                mode if mode != "wait" else "continue",
                "stay",
                "continue",
                *opts,
            ]
            if k in opts
        )
        packet = pilot.synthetic(req).json()
        packet["choices"][0]["message"]["content"] = compact({"pick": n})
        return httpx.Response(200, json=packet)

    s = Stage(tmp_path / cli.DB, "B")
    with closing(s.db), pilot.offline():
        adapter = Fixture(s, GROUPS["G3"], mode, "continue")
        if mode != "none":
            adapter.transport = httpx.MockTransport(handler)
        b = day(tmp_path, adapter)
        replay_day(read(tmp_path / "checkpoint.json"), b)
        a = b["analysis"]
        n = a["counts"]
        if mode == "none":
            assert (
                a["note"] == "本日未观察到干预生效场景"
                and a["rates"]["shown"]["pct"] == "NA"
            )
        elif mode == "wait":
            assert n["accepted"] == n["blocked"] == 1 and not n["chats"]
        elif mode == "exit":
            assert n["exits"] == 1 and not n["speech"]
        else:
            assert (
                n["both"] == 1
                and len(next(iter(a["proposals"].values()))["speech"]) == 4
            )


def test_replay_process(tmp_path):
    result = dry(tmp_path / "sample")
    for k in ("A", "B"):
        assert "仅限已提交前缀" in render(result[k] | {"part": k, "generated": "合成"})
    assert (
        result["A"]["cost"]["attempts"] == 8
        and result["B"]["analysis"]["counts"]["simultaneous"] == 1
    )
    code = """
import sys
from pathlib import Path
from eden.pilot import offline
from eden.p34a3.report import render
from eden.p34a3.run import check,read,sample
with offline():
 p=Path(sys.argv[1])
 x=sample(p/"clean")
 for k in "AB":
    f=p/"sample"/k
    assert check(f,x,read(f/"manifest.json"),True)["safe"]
"""
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=True)
    assert terms()["calls"] == 32


@pytest.mark.parametrize("part", ["A", "B"])
def test_scope_without_transport(tmp_path, monkeypatch, part):
    from eden.p34a3 import budget

    monkeypatch.setattr(budget, "root", lambda _: tmp_path)
    monkeypatch.setattr(cli.pilot_local, "terminal", lambda: True)
    m = {
        "terms": terms(),
        "part": part,
        "date": cli.today(),
        "history": {"available": 810596},
    }
    with pilot.offline():
        s = Stage(
            tmp_path / cli.DB, part, approval=m, authority=lambda preflight=False: True
        )
        with closing(s.db):
            assert s.current_terms() and not ledger(s.db)
            m["terms"]["calls"] += 1
            assert not s.current_terms()


def test_stale_counter(cfg, monkeypatch):
    from eden.social import Batch

    original = Batch.resolve

    def stale(self, contexts, choices, *args):
        for a, o in choices.items():
            if o and o.choice == "accept" and self.t == 423:
                assert o.proposal_version == 2
                choices[a] = o.model_copy(update={"proposal_version": 1})
        return original(self, contexts, choices, *args)

    monkeypatch.setattr(Batch, "resolve", stale)

    def select(c):
        if c.minute == 421 and c.actor_id == A:
            return "invite"
        if "invitation" in c.reasons:
            return "counter" if c.minute == 422 else "accept"

    e = setup(cfg, select)
    e.execute("advance", target=423)
    assert (
        statuses(e) == ["pending", "countered", "pending"]
        and not e.state.social.meetings
    )


def test_probe_shortage(tmp_path, snap):
    s = Stage(tmp_path / cli.DB, "A")
    with closing(s.db):
        s.policy = replace(
            s.policy, limit=plan(snap, "run")[0][0]["quote"]["estimated_cost"] - 1
        )
        b = probe(tmp_path, snap, "run", Adapter(s))
        assert b["gap"]["shortage"] == [0, 1] and not b["bills"]


def test_reversed_transport(snap):
    def handler(req):
        d = json.loads(json.loads(req.content)["messages"][1]["content"])
        packet = pilot.synthetic(req).json()
        groups = d["options"]
        n = groups["accept" if "accept" in groups else "continue"][0][0]
        packet["choices"][0]["message"]["content"] = compact({"pick": n})
        return httpx.Response(200, json=packet)

    def finish(order):
        with (
            pilot.offline(),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
        ):
            picks = {}
            for a in order:
                r = snap.views[913, a][2]
                packet = client.post(
                    "https://mock.invalid", content=compact(r.body)
                ).json()
                picks[a] = pilot.ds.parse(packet, len(r.view.ids))["pick"]
            return snap.fork(picks, reverse=order[0] == S)

    assert finish([R, S]) == finish([S, R])


def test_day_budget_stop(tmp_path):
    from eden.p34a3.run import execute

    s = Stage(tmp_path / cli.DB, "B", (31, 0))
    with closing(s.db), pilot.offline():
        a = Fixture(s, GROUPS["G3"], "short", "continue")
        m = {
            "part": "B",
            "source": "合成",
            "terms": terms(),
            "plan": [],
            "date": cli.today(),
        }
        r = execute(tmp_path, None, m, s, a)
        assert (
            r["safe"] and r["cost"]["attempts"] == 1 and r["analysis"]["minutes"] < 1860
        )
        assert r["gap"]["shortage"] == [1, 0]


def test_both_depart(cfg):
    def policy(c):
        if c.minute == 421 and c.actor_id == A:
            return "talk"
        if c.minute == 422:
            return next(
                o
                for o in c.options
                if o.item
                and o.item.room == ("GARDEN" if c.actor_id == A else "KITCHEN_DINING")
            )
        if c.minute == 425:
            assert not any(o.choice in ("withdraw", "accept") for o in c.options)

    e = setup(cfg, policy)
    for a in (A, B):
        e.execute("remind", actor=a, minute=425)
    e.execute("advance", target=436)
    assert statuses(e) == ["pending", "expired"]
    assert {e.state.position(a).location_id for a in (A, B)} == {
        "GARDEN",
        "KITCHEN_DINING",
    }


@pytest.mark.parametrize("part", ["A", "B"])
def test_prefix_report(tmp_path, snap, part):
    from eden.p34a3.run import check

    s = Stage(tmp_path / cli.DB, part)
    with closing(s.db), pilot.offline():
        m = {
            "part": part,
            "source": "合成",
            "terms": terms(),
            "plan": [],
            "run": "run",
            "date": cli.today(),
        }
        if part == "B":
            a = Fixture(s, GROUPS["G3"], "partial", "continue")
            day(tmp_path, a)
        else:
            m["plan"] = plan(snap, "run")[0]
            probe(tmp_path, snap, "run", Adapter(s))
        (tmp_path / "bundle.json").rename(tmp_path / "held")
        r = check(tmp_path, snap, m, True)
        assert not r["safe"] and r["analysis"] and r["cost"]["attempts"] > 0
