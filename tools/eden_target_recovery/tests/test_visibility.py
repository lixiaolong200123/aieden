from copy import deepcopy
from types import SimpleNamespace

import pytest

from tools.eden_target_branch import observe
from tools.eden_target_recovery.journal import Failure, Incomplete
from tools.eden_target_recovery.synthetic import sample
from tools.eden_target_recovery.visibility import adapted, classify


def test_order_only():
    args = sample()
    assert classify(*args)[0] == "same_pass"
    args[3][0]["perception"]["observe"] = 6
    with pytest.raises(Failure):
        classify(*args)


@pytest.mark.parametrize(
    "change",
    [
        "other_first",
        "late_pending",
        "wrong_result",
        "wrong_room",
        "other_owner",
        "other_reader",
        "ambiguous",
        "missing",
        "future",
        "same_name",
        "hidden_target",
        "no_permission",
        "another_stage",
        "no_phase",
        "different_projection",
        "pre_read",
        "wrong_source",
        "observer",
    ],
)
def test_reject(change):
    args = sample()
    a, t, v, writes, reads, *_ = args
    w = writes[0]
    p = w["perception"]
    if change == "other_first":
        args[-1] = 4
    elif change == "late_pending":
        w["append"] = 7
    elif change == "wrong_result":
        p["peers"].append(p["target"])
    elif change == "wrong_room":
        p["room"] = "outside"
    elif change == "other_owner":
        w["owner"] = "other"
    elif change == "other_reader":
        reads[0] = (4, "other", t, 99, v)
    elif change == "ambiguous":
        writes.append(deepcopy(w) | {"ordinal": 100})
    elif change == "missing":
        writes.clear()
    elif change == "future":
        v["minute"] += 1
    elif change == "same_name":
        p.update(name="same", target="different-id")
        v["name"] = w["view"]["name"] = reads[0][-1]["name"] = "same"
    elif change == "hidden_target":
        p["target"] = "other"
    elif change == "no_permission":
        w["authorized"] = False
    elif change == "another_stage":
        v["kind"] = w["view"]["kind"] = reads[0][-1]["kind"] = "response"
    elif change == "no_phase":
        del w["perception"]
    elif change == "different_projection":
        v["outcome"] = "seen"
    elif change == "pre_read":
        reads[0] = (2, a, t, 99, v)
    elif change == "wrong_source":
        reads[0] = (4, a, t, 100, v)
    elif change == "observer":
        p["actor"] = "other"
    with pytest.raises(Failure):
        classify(*args)


def test_earlier_needs_commit():
    args = sample()
    args[1] += 1
    args[4][0] = (9, args[0], args[1], 99, args[2])
    args[5:] = [10, 11, 12]
    assert classify(*args)[0] == "earlier"
    args[3][0]["commit"] = 13
    with pytest.raises(Failure):
        classify(*args)


def test_no_stage_fallback():
    args = sample()
    args[3][0].pop("perception")
    with pytest.raises(Incomplete):
        classify(*args)


def test_legacy_normal_equality(monkeypatch):
    # Minimal completed trajectory with a single earlier invitation.
    a, t = "A02", 1221
    row = {
        "actor": a,
        "minute": t,
        "episodes": [["e", 1220, "invitation"]],
        "projected": [],
    }
    event = {
        "actor": a,
        "minute": 1220,
        "kind": "episode",
        "key": "p",
        "memory": {"episode": "e", "kind": "invitation"},
    }
    state = SimpleNamespace(current_time=1860, run_id=1)
    engine = SimpleNamespace(
        _state=state, store=SimpleNamespace(private_history=lambda _: [])
    )
    day = SimpleNamespace(
        e=engine,
        batches=[row],
        decisions=[{"actor": a, "minute": t, "choice": "wait", "display_pick": 1}],
        sightings=[],
        before_memory={},
        book=None,
        checks=[],
        ledger=SimpleNamespace(added={}),
    )
    monkeypatch.setattr(observe, "memory", lambda _: {})
    monkeypatch.setattr(observe, "comparison", lambda *_: {"branch": []})
    monkeypatch.setattr(observe, "events", lambda _: [event])
    assert observe.analyze(day) == adapted({(a, t, "e", 1220, "invitation")})(day)
