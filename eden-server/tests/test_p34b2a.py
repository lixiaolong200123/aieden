from contextlib import closing
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest
from eden.core import Conflict
from eden.p34a2_run import ledger
from eden.p34a_route import ACTORS
from eden.p34b1.run import runtime
from eden.p34b2.state import INITIAL
from eden.p34b2a import __main__ as cli
from eden.p34b2a import experiment, review
from eden.p34b2a.engine import Day
from eden.p34b2a.experiment import Stage
from eden.p34b2a.report import metrics
from eden.p34b2a.validation import invariant, strategy
from eden.pilot import offline, quote
from test_p34b2 import reference


@pytest.fixture(autouse=True)
def isolated():
    with offline(), runtime():
        yield


def synthetic(path, level=0, strategy=None):
    def choose(c, r):
        keys = ["accept", "stay", "say", "continue"]
        if c.minute == 725:
            keys.insert(0, "talk")
        return {
            "pick": next(
                (i for k in keys for i, o in enumerate(c.options, 1) if o.choice == k),
                1,
            )
        }

    return Day(
        path,
        {"ids": ["a" * 32, "b" * 32], "condition": ["fixed", True], "decisions": []},
        cut=420,
        strategy=strategy or choose,
        level=level,
    )


@pytest.mark.parametrize("at", [727, 728, 731])
def test_independent_minutes_and_reopen(tmp_path, at):
    d = synthetic(tmp_path)
    d.e.execute("advance", target=at)
    cold = Day.reopen(tmp_path / "cold", d.checkpoint())
    cold.g.cut = at + 1
    cold.g.strategy = d.g.strategy
    cold.execute("advance", target=1860)
    d.execute("advance", minutes=1860 - at)
    assert d.finish() == cold.finish()
    assert sum(len(x["speech"]) for x in d.g.trace) == 4
    for a, p in d.g.people.items():
        v = INITIAL
        done = []
        for x in d.g.trace[2:]:
            row = x["people"][a]
            z = row["interval"]
            en, hu = z["units"]
            for _ in range(z["start"], z["end"]):
                v = reference(
                    v,
                    Fraction(p.e),
                    en,
                    hu,
                    z["goal"] == "sleep",
                    bool(z["member"]),
                    z["alone"],
                )
                en, hu = [
                    min(60000, max(0, i + j))
                    for i, j in zip((en, hu), z["rates"], strict=True)
                ]
            v = list(v)
            v[3] = min(100, v[3] + min(20, len(row["fresh"]) * 11))
            assert v == list(map(Fraction, row["pre"]["values"]))
            if row["exchange"]:
                done.append(x["minute"])
                v[0] -= 12
                v[3] -= 4
            assert v == list(map(Fraction, row["post"]["values"]))
        assert done == ([728] if a != "A03" else [])


def test_offsets_and_order():
    assert list(review.SLOTS) == [1155, 1162, 1169, 1290, 1297, 1304]
    assert list(review.SLOTS.values()) == ["A02", "A01", "A03", "A01", "A03", "A02"]
    assert experiment.ORDER == ["G0", "G1"]


@pytest.mark.parametrize("group", ["G0", "G1"])
def test_limits(tmp_path, group):
    s = Stage(tmp_path / "budget", group)
    with closing(s.db):
        n, cost = experiment.CAP[group]
        assert not s.report(cost, slots=n)["blocked"]
        assert s.report(cost + 1, slots=n)["block_reasons"] == ["experiment"]
        assert s.report(cost, slots=n + 1)["block_reasons"] == ["experiment_attempts"]
        s.policy = replace(s.policy, daily=cost - 1)
        assert s.report(cost)["block_reasons"] == ["daily"]
        s.prior = (40, 150000)
        assert "共享余额不足" in s.report(1)["block_reasons"]


def test_whole_batch(tmp_path):
    s = Stage(tmp_path / "ledger", "G0")
    with closing(s.db):
        q = quote({"model": "deepseek-flash", "max_tokens": 256})
        s.policy = replace(s.policy, limit=2 * q["estimated_cost"] - 1)
        rows = [
            {
                "actor": a,
                "minute": 1155,
                "quote": q,
                "execution": a,
                "context": a,
                "logical": a,
            }
            for a in ACTORS[:2]
        ]
        with pytest.raises(Conflict):
            s.reserve_batch(rows, lambda: True)
        assert not ledger(s.db) and not s.batch


def test_once_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "root", lambda: tmp_path / "run")
    cli.consume({"run": "test"})
    with pytest.raises(Conflict):
        cli.consume({"run": "second"})


@pytest.mark.parametrize("mode", [[], ["--live", "--status"], ["--invalid"]])
def test_cli_no_authority(mode, capsys):
    if mode:
        with pytest.raises(SystemExit):
            cli.cli(mode)
    else:
        cli.cli(mode)
        assert "--live" in capsys.readouterr().out


def test_cold_and_cancel(tmp_path):
    d = synthetic(tmp_path, 2, strategy("public"))
    d.execute("advance", target=1155)
    cp = d.checkpoint()
    assert len(d.checks) == 1 and len(d.travel) == 1
    with pytest.raises(Conflict):
        Day.reopen(tmp_path / "wrong", cp | {"level": 1})
    c = Day.reopen(tmp_path / "cold", cp)
    c.g.cut = 1156
    c.g.strategy = strategy("public")
    c.execute("step")
    assert len(c.checks) == 1 and not c.travel and c.journeys[-1]["original"]
    assert not any(x.get("origin") == review.ARRIVAL for x in c.decisions)
    d.travel["A02"]["version"] += 1
    d.execute("step")
    assert not d.travel and d.journeys[-1]["status"] == "失效"


def test_wait_and_cooldown(tmp_path):
    d = synthetic(tmp_path, 0, strategy("continue"))
    d.execute("advance", target=1290)
    s = d.e.state
    a = "A01"
    cfg = d.e._config.simulation.physiology
    assert review.eligible(s, a, {}, cfg) is None
    assert review.eligible(s, a, {a: None}, cfg) == "原决定优先"
    r = s.routines[a]
    r.cooldown["LIVING_ROOM"] = 1291
    assert review.eligible(s, a, {}, cfg)
    r.cooldown.clear()
    r.activity.end -= 1
    assert review.eligible(s, a, {}, cfg) == "非日程空档"


def test_menu_personal_and_local_only(tmp_path):
    d = synthetic(tmp_path, 2, strategy("continue"))
    d.execute("advance", target=1154)
    s = d.e._state
    s.social.known["A02"] = {}
    d.execute("step")
    row = d.decisions[-1]
    assert row["origin"] == review.REVIEW and row["route"] == "social"
    assert set(row["options"]) == {"continue", "postpone"}
    assert all(
        not s.rooms[o["item"]["room"]].owner_id for o in row["menu"] if o.get("attempt")
    )
    assert sorted(row["mapping"]["inverse"]) == list(range(1, len(row["menu"]) + 1))


def test_failure_prefix(tmp_path):
    def fail(c, r):
        if c.minute == 1155:
            raise Conflict("simulated")
        return strategy("continue")(c, r)

    d = synthetic(tmp_path, 2, fail)
    with pytest.raises(Conflict):
        d.execute("advance", target=1860)
    assert not d.checks and not d.travel and d.e._state.current_time < 1155
    assert (
        Day.reopen(tmp_path / "recovered", d.checkpoint()).signature() == d.signature()
    )


def test_neutrality_and_pause(tmp_path):
    a, b = [synthetic(tmp_path / str(i), i, strategy("continue")) for i in (0, 2)]
    a.execute("advance", target=1860)
    b.execute("advance", target=1155)
    for cmd in ("pause", "snapshot", "resume"):
        b.execute(cmd)
    b.execute("advance", target=1860)
    assert invariant(a) == invariant(b)
    assert len(a.checks) == len(b.checks) == 6
    assert not any(x["shown"] for x in a.checks)


@pytest.mark.parametrize("change", ["version", "late", "pass", "moving"])
def test_invalid_arrival(change):
    mark = {
        "version": 1,
        "minute": 1155,
        "dest": "garden",
        "item": None,
        "target": None,
    }
    f = SimpleNamespace(location_id="garden", destination_id=None)
    if change == "version":
        mark["version"] = 2
    elif change == "pass":
        f.location_id = "living"
    elif change == "moving":
        f.destination_id = "garden"
    d = SimpleNamespace(travel={"A01": mark})
    b = SimpleNamespace(
        t=1165 if change == "late" else 1156,
        s=SimpleNamespace(
            position=lambda a: f, routines={"A01": SimpleNamespace(version=1)}
        ),
    )
    new = {}
    review.arrivals(d, b, {}, new)
    assert not new and bool(d.travel) == (change == "moving")


def test_stale_seek_and_supplement(tmp_path):
    d = synthetic(tmp_path, 2, strategy("seek"))
    d.execute("advance", target=1860)
    m = metrics(d)
    assert m["目标命中"] == [1, 5] and m["补充"] == 1
    assert m["居民"]["A01"]["主睡眠延迟分钟"] == 0
    assert len({x["source"] for x in d.journeys}) == 5
    assert all(
        x.get("missing") and not x.get("original")
        for x in d.journeys
        if x.get("supplement")
    )


def test_spent_and_talk(tmp_path):
    d = synthetic(tmp_path, 2, strategy("mutual"))
    d.execute("advance", target=1860)
    m = metrics(d)
    assert m["补充"] == 2 and m["实际发言"] == 4
    assert all(
        set(x["options"]) == {"continue", "talk"}
        for x in d.decisions
        if x.get("origin") == review.ARRIVAL
    )
    assert any(x["both"] and len(x["satisfied"]) == 2 for x in m["提议"])
    assert any(x["reason"] == "双向重叠" for x in metrics(d, 420)["重叠"])


def test_no_fabricated_contacts_or_private_moves(tmp_path):
    d = synthetic(tmp_path, 0, strategy("continue"))
    d.execute("advance", target=1155)
    s = d.e.state
    a = "A02"
    s.social.known[a] = {"A01": "BEDROOM_A01", "A03": "GARDEN"}
    s.social.cooldown[review.social.Batch.cool(a, "A03", "seek")] = 1200
    c = review.menu(s, a)
    assert not any(o.peer for o in c.options)
    assert all(not s.rooms[o.item.room].owner_id for o in c.options if o.attempt)
    s.social.cooldown.clear()
    c = review.menu(s, a)
    assert [o.room for o in c.options if o.choice == "seek"] == ["GARDEN"]
    s.routines[a].plan.items[-1].earliest = 1156
    assert review.menu(s, a) is None


def test_different_person_same_boundary(tmp_path, monkeypatch):
    # Force the review clock onto an existing event, never change a resident.
    monkeypatch.setattr(review, "SLOTS", {1158: "A02"})
    a, b = [synthetic(tmp_path / str(i), i, strategy("continue")) for i in (0, 2)]
    for d in (a, b):
        d.execute("advance", target=1160)
    assert len(b.checks) == 1 and b.checks[0]["shown"]
    assert invariant(a) == invariant(b)


def test_reverse_batch_and_tampered_map(tmp_path, monkeypatch):
    d = synthetic(tmp_path)
    d.execute("advance", target=731)
    expected = d.signature()
    e = synthetic(tmp_path / "reverse")
    original = e.g.invoke_batch

    def reversed_order(*args):
        return dict(reversed(list(original(*args).items())))

    monkeypatch.setattr(e.g, "invoke_batch", reversed_order)
    e.execute("advance", target=731)
    assert e.signature() == expected
    cp = d.checkpoint()
    row = next(x for x in cp["decisions"] if x["route"] == "social")
    row["quote"]["sha256"] = "0" * 64
    from eden.projection import digest

    cp["binding"] = digest({k: v for k, v in cp.items() if k != "binding"})
    with pytest.raises(ValueError, match="语义映射不符 725 A01"):
        Day.reopen(tmp_path / "tampered", cp)


def test_review_crash_after_freeze(tmp_path, monkeypatch):
    d = synthetic(tmp_path, 2, strategy("public"))
    d.execute("advance", target=1154)
    saved = d.checkpoint()

    def crash(*args, **kwargs):
        raise OSError("disk")

    monkeypatch.setattr(d.e.store, "commit", crash)
    with pytest.raises(OSError):
        d.execute("step")
    assert saved == d.checkpoint() and not d.travel and not d.checks


def test_project_lock(tmp_path):
    from eden.p33br_budget import exclusive

    a = SimpleNamespace(first=tmp_path / "stage", unchanged=lambda: True)
    a.first.with_suffix(".initialized").touch()
    with exclusive(a), pytest.raises(BlockingIOError), exclusive(a):
        pytest.fail("second lock acquired")
