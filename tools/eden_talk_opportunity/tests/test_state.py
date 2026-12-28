import json
from dataclasses import asdict
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from eden.core import Conflict

from tools.eden_talk_opportunity import engine
from tools.eden_talk_opportunity.engine import check
from tools.eden_talk_opportunity.state import Ledger, pair

A, B, C = "a", "b", "c"
W = 1080
K = pair(A, B)


def previous(gap=30, mode="REUNION", settled=1):
    d = Ledger(mode)
    d.interval(K, W, W + settled, W, True, True)
    d.record(W, W, A, [B], {}, False)
    d.interval(K, W + settled, W + settled + gap, W, False, False)
    return d


@pytest.mark.parametrize(
    "gap,expected", [(1, "short"), (29, "short"), (30, "reunion"), (31, "reunion")]
)
def test_minutes(gap, expected):
    d = previous(gap)
    assert d.reason(A, B, W + 1 + gap, W) == expected
    assert d.reason(B, A, W + 1 + gap, W) == "target"


@pytest.mark.parametrize("minutes", [0, 1, 5])
def test_reentry(minutes):
    d = previous(20)
    d.interval(K, 1101, 1101 + minutes, W, True, True)
    d.interval(K, 1101 + minutes, 1121 + minutes, W, False, False)
    assert d.reason(A, B, 1121 + minutes, W) != "reunion"


@pytest.mark.parametrize(
    "mode,expected",
    [("BASE", "disabled"), ("TARGET", "shown"), ("REUNION", "no_prior")],
)
def test_instant(mode, expected):
    d = previous(60, mode, 0)
    assert d.reason(A, B, 1140, W) == expected


def test_pair_not_actor():
    d = previous(mode="TARGET")
    assert d.reason(A, C, 1111, W) == "target"
    assert d.reason(A, B, 1111, W) == "shown"
    d.refused[f"{W}/{K}"] = True
    assert d.reason(B, A, 1111, W) == "refusal"


def test_quota_order():
    def run(order):
        d = previous()
        d.record(W, W, B, [A], {}, False)
        chosen = {(a, b): d.reason(a, b, 1111, W) for a, b in order}
        assert set(chosen.values()) == {"reunion"}
        for _ in range(2):
            for a, b in order:
                d.record(1111, W, a, [b], {b: chosen[a, b]}, True)
        assert d.added == {"0": 2} and len(d.reunions) == 1
        for t in (1111, 1142):
            d.interval(K, t, t + 1, W, True, True)
            d.interval(K, t + 1, t + 31, W, False, False)
            assert d.reason(A, B, t + 31, W) == "pair_cap"
        return d.signature()

    assert run([(A, B), (B, A)]) == run([(B, A), (A, B)])


def test_merge_and_reuse():
    d = Ledger("REUNION")
    d.record(1101, W, A, [B, C], {B: "target", C: "target"}, False)
    assert len(d.shown) == 2 and d.decisions == {"1080/a": 1} and not d.added
    d.record(1150, W, A, [B], {B: "reunion"}, True)
    assert d.reason(A, C, 1151, W) == "personal_cap"
    assert d.admit(1160, range(5)) and not d.admit(1160, range(6))
    assert d.admit(2520, range(6))
    assert d.reason(A, B, 2521, W + 1440) == "target"


def test_same_room():
    d = Ledger("TARGET")
    for t, v in ((1070, True), (1090, False), (1100, True)):
        d.interval(K, t, t + 1, W, v or t == 1090, v)
    assert d.reason(A, B, 1101, W) == "continuous"
    assert d.reason(B, A, 2521, W + 1440) == "continuous"


def test_version():
    x = asdict(previous())
    b = Ledger(**json.loads(json.dumps(x)))
    b.shown.clear()
    assert x["shown"]
    with pytest.raises(Conflict):
        Ledger(**(x | {"version": "v0"}))


@pytest.mark.parametrize(
    "kind",
    ["cooldown", "busy", "life", "visibility", "invalid", "priority", "original", None],
)
def test_constraints(kind):
    b = NS(
        t=1100,
        room=lambda a: "R",
        s=None,
        cfg=NS(reply_minutes=5),
        busy={B} if kind == "busy" else set(),
        talkable=lambda a: True,
        must_leave=lambda a: kind == "life" and a == B,
        cool=lambda a, p, k: (a, p),
        z=NS(cooldown={(B, A)} if kind == "cooldown" else {}),
    )
    c = NS(
        options=[
            NS(
                choice={"priority": "accept", "original": "talk"}.get(kind, "continue"),
                peer=engine.reference(A, B),
            )
        ]
    )
    fields = {
        "activity": "talk",
        "room": "R",
        "window": [1101, 1105 + int(kind == "invalid")],
    }
    with (
        patch.object(engine, "mutual", return_value=kind != "visibility"),
        patch.object(engine.review, "busy", return_value=False),
    ):
        assert check(b, A, B, fields, c) == kind


@pytest.mark.parametrize("kind", ["invite", "whisper", "join", "seek", "knock"])
def test_face_only(kind):
    w = engine.Windows("fixed")
    z = NS(window_state={A: {"1080": "face"}}, used={A: 660})
    b = NS(
        cfg=NS(windows=[660, 840, 1080]),
        z=z,
        previous={B},
        t=1100,
        extra={A: [(kind, C, {})]},
        filtered={},
    )
    peers = [B] if kind in ("seek", "knock") else [B, C]
    raw = list(b.extra[A])
    w.filter(b, A, W, peers, ["new_peer"])
    engine.removed(w, b, A, W, peers, ["new_peer"], raw, [])
    assert (
        not b.filtered
        and not b.extra[A]
        and z.used[A] == 660
        and z.window_state[A]["1080"] == "face"
    )


def test_only_new():
    b = NS(t=1100, cfg=NS(windows=[1080]), extra={A: []}, previous={B}, filtered={})
    raw = [("talk", B, {}), ("talk", C, {})]
    w = NS(mode="fixed", pending=[{"reason": "spent_face"}])
    engine.removed(w, b, A, W, [B, C], ["new_peer"], raw, [])
    assert set(b.filtered) == {(A, C)}


@pytest.mark.parametrize("goal", ["eat", "rest", "read", "chore", "sleep", "move"])
def test_parallel(goal):
    b = object.__new__(engine.parallel.Batch)
    b.busy = {}
    b.room = lambda x: "room"
    b.s = NS(
        position=lambda a: NS(
            current_activity=goal, destination_id="dest" if goal == "move" else None
        ),
        routines={A: NS(activity=NS(interruptible=goal in {"read", "chore"}))},
    )
    assert bool(b.available(A)) == (goal in {"read", "chore"})
    assert bool(b.talkable(A)) == (goal in {"read", "chore", "eat", "rest"})


@pytest.mark.parametrize("location,minutes", [(None, 30), ("garden", 30), ("room", 0)])
def test_movement(location, minutes):
    s = NS(
        current_time=1100,
        routines=[A, B],
        position=lambda x: NS(location_id=location if x == A else "room"),
    )
    d = Ledger("REUNION")
    with patch("tools.eden_talk_opportunity.state.mutual", return_value=False):
        d.settle(s, 1130, [660, 840, 1080])
    assert d.encounters[K]["gap"] == minutes
