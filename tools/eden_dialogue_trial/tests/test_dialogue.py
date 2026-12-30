from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from eden.pilot import Conflict, offline

from tools.eden_dialogue_trial import audit, control, menu, rehearse
from tools.eden_dialogue_trial import branch as b
from tools.eden_dialogue_trial import journal as j
from tools.eden_dialogue_trial.__main__ import main


@pytest.fixture(autouse=True)
def isolated():
    with offline():
        yield


@pytest.fixture(scope="module")
def start():
    with offline(), TemporaryDirectory() as tmp, b.world.runtime():
        try:
            with b.h.audit.j.locked() as (folder, _):
                log = b.prefix_only(folder)
        except (b.h.audit.j.Incomplete, FileNotFoundError):
            pytest.skip("private historical prefix absent")
        answers = {}
        day = b.h.replay.prefix(Path(tmp) / "test", log, answers)
        with b.h.replay.snapshot(day) as reset:
            yield day, reset, answers


@pytest.fixture(scope="module")
def cases(start):
    return rehearse.practice(*start)


def test_disabled():
    assert main([])["status"] == "disabled"
    assert main(["--verify"])["status"] == "not_run"


@pytest.mark.parametrize(
    "args",
    [
        ["--live", "4C"],
        ["--live", "--yes"],
        ["--key"],
        ["--resume"],
        ["--live", "--pick", "2"],
    ],
)
def test_no_other_entry(args):
    with pytest.raises(ValueError):
        main(args)


@pytest.mark.parametrize(
    "amount,ok", [(0, True), (200000, True), (200001, False), (44496, True)]
)
def test_dynamic_cap(amount, ok):
    assert j.fits(0, 0, amount) == ok
    assert j.fits(155504, 0, amount) == (amount <= 44496)


@pytest.mark.parametrize("n", [True, 0.1, -1, "0", None])
def test_integer(n):
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        j.fits(n, 0, 0)


def test_project():
    assert j.fits(0, 0, 1, 999999, 999999)
    assert not j.fits(0, 0, 2, 999999, 0)
    assert not j.fits(0, 0, 2, 0, 999999)
    assert not j.fits(0, 1, 1)


def test_semantic():
    assert (
        audit.endpoint(
            [{"sent": "A02", "form": "say"}, {"sent": "A03", "form": "bye"}],
            "complete",
            {"say", "share"},
        )
        is False
    )
    assert audit.endpoint([], "complete", {"say"}) is False
    assert audit.endpoint([], "observation_incomplete", {"say"}) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"unknown": [[1, {}]]},
        {"say": [[2, {}]]},
        {"pass": [[True, {}]]},
        {"stay": [[1, {}], [1, {}]]},
        {"relay": []},
    ],
)
def test_menus(bad):
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        menu.rows(bad)


def sample():
    return {
        "kind": "heard",
        "minute": 1,
        "episode": "local",
        "peer": "resident",
        "role": "listener",
        "channel": "public",
        "knowledge": "direct",
        "content": "fixture",
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("minute", 2),
        ("minute", 3),
        ("channel", "unknown"),
        ("role", "speaker"),
        ("knowledge", "experience"),
    ],
)
def test_visibility(field, value):
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        menu.relay_sources("A02", [(11, sample() | {field: value})], 2)


def test_relay_sources_excludes_whisper_in_mixed_memory():
    v = sample()
    mixed = [
        (10, v | {"channel": "whisper"}),
        (11, v | {"channel": "public", "episode": "pub"}),
    ]
    allowed = menu.relay_sources("A02", mixed, 2)
    assert len(allowed) == 1
    ((seq, view),) = allowed.values()
    assert seq == 11 and view["channel"] == "public"


def test_distinct():
    v = sample()
    a = menu.relay_sources(
        "A02",
        [
            (1, v),
            (2, v | {"episode": "second"}),
            (3, v | {"minute": 0}),
            (4, v | {"peer": "other"}),
        ],
        2,
    )
    assert len(a) == 4 and not set(a) & set(menu.relay_sources("A03", [(1, v)], 2))
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        menu.relay_sources("A02", [(1, v), (2, v)], 2)


@pytest.mark.parametrize("case", rehearse.CASES)
def test_branch(cases, case):
    x = cases[case]
    assert x["sealed"] and x["unknown"] == 0 and x["attempts"] <= 8
    assert x["holds"][0][2] == 44496
    assert x["timeline"][0]["before"] == "A03"
    assert all(row["engine_speech"] == int("sent" in row) for row in x["timeline"])
    assert (x["strict"] is None) == (x["status"] != "complete")


def test_relay(cases):
    log = cases["relay"]["timeline"]
    assert [x["turns"] for x in log] == [1, 2, 3, 4]
    assert len(log[1]["menus"]["A02"]) == 18
    assert log[1]["links"]["A02"] == [[1300, "direct"]]
    assert log[2]["links"]["A03"] == [[1301, "reported"]]
    assert len(log[3]["links"]["A02"]) == 2
    assert log[-1]["next_boundary"][0] == 1304
    assert log[-1]["finish"] == "limit"


def test_metrics(cases):
    assert cases["ordinary"]["strict"] is cases["ordinary"]["ordinary"] is True
    assert cases["farewell_reverse"]["strict"] is True
    assert cases["farewell_reverse"]["ordinary"] is False
    assert not cases["schedule"]["directions"]
    assert cases["one"]["strict"] is False
    assert cases["late_farewell"]["strict"] is None


@pytest.mark.parametrize("case", rehearse.FAULTS)
def test_fault(cases, case):
    x = cases[case]
    assert x["strict"] is None
    if case == "fallback":
        assert x["fallback"] == x["attempts"]
    elif case == "timeout4":
        assert x["commits"] == 1 and x["attempts"] == 4
    else:
        assert x["commits"] == 0 and x["attempts"] <= 2
    if case == "timeout2":
        assert (x["peak_estimate"], x["unknown"], x["abandoned_valid"]) == (
            264,
            22420,
            1,
        )
    if case == "invalid":
        assert x["peak_estimate"] > 0
    if case == "timeout1":
        assert x["unsent_released"] == 22420


def trial(tmp_path):
    folder = tmp_path / "synthetic"
    return j.Trial(
        folder,
        {"mode": "synthetic"},
        lambda: None,
        simulate=rehearse.fixture("ordinary"),
    )


def test_duplicate(tmp_path):
    trial(tmp_path)
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        trial(tmp_path)


def test_permission(tmp_path):
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        j.Trial(
            tmp_path / "synthetic", {"mode": "live"}, lambda: None, secret="fixture"
        )
    assert not control.active(control.directory(), {"mode": "live"}, "fixture")


def test_deletion(tmp_path):
    x = trial(tmp_path)
    x.record("commit", point="a")
    (x.folder / "001").write_text("{}")
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        x.check()


@pytest.mark.parametrize("failure", ["adopt", "proof", "receipt"])
def test_durable_prefix(start, tmp_path, failure):
    x = trial(tmp_path)
    write = j.disk.write

    def fault(path, data):
        if path.name == failure or data.get("kind") == failure:
            raise OSError
        write(path, data)

    with patch.object(j.disk, "write", fault), pytest.raises(OSError):
        j.execute(x, *start)
    result = j.prefix_report(x.folder)
    assert result["strict"] is None and result["resume"] is False
    if failure == "receipt":
        assert result["unknown"] == 22076
    elif failure == "adopt":
        assert result["commits"] == 0 and result["peak_estimate"] == 528
    else:
        assert result["commits"] == 4
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        j.Trial(x.folder, x.m, lambda: None, replay=True)


def test_tamper_replay(start, tmp_path):
    x = trial(tmp_path)
    j.execute(x, *start)
    y = j.Trial(x.folder, x.m, lambda: None, replay=True)
    y.saved[0]["binding"] = "changed"
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        j.execute(y, *start)


@pytest.mark.parametrize("call", [2, 3, 5, 8])
def test_drift(start, tmp_path, call):
    x = trial(tmp_path)

    def changed():
        changed.n += 1
        if changed.n == call:
            raise RuntimeError

    changed.n = 0
    x.guard = changed
    report = j.execute(x, *start)
    assert report["status"] == "guard" and report["commits"] == (1 if call == 8 else 0)
    assert report == j.execute(
        j.Trial(x.folder, x.m, lambda: None, replay=True), *start
    )


def test_crash_before_world(start, tmp_path):
    x = trial(tmp_path)
    with patch.object(x, "commit", side_effect=OSError), pytest.raises(OSError):
        j.execute(x, *start)
    assert j.prefix_report(x.folder)["commits"] == 0
    assert [e["kind"] for e in x.events][-1] == "adopt"
    with pytest.raises((Conflict, ValueError, KeyError, FileNotFoundError)):
        trial(tmp_path)


def test_integrity():
    assert control.git("rev-parse", control.base + "^") == control.prior_base
    assert control.git("rev-parse", control.prior_base + "^^") == b.plan.BASE
    assert not control.active(control.prior.directory(), {}, None)


def test_secretless():
    assert control.verify()["usage"] is None


def test_private_to_public_blocked_before_owner_console():
    from tools.eden_dialogue_trial import baseline, privacy

    # Baseline 77079c5 still reproduces the original defect in an isolated checkout.
    base_res = baseline.baseline_privacy(control.root)
    assert base_res["baseline_private_relay_to_public"] is True
    assert base_res["baseline_dispatch"] is False
    # Fixed current engine clears the privacy gate.
    assert not privacy.whisper_in_public()
    privacy.clear()
    # Fault injection: if a leak ever reappears, clear() still blocks before key entry.
    with (
        patch.object(privacy, "whisper_in_public", return_value=True),
        patch.object(control.prior, "key") as entry,
        pytest.raises(Conflict),
    ):
        privacy.clear()
    entry.assert_not_called()


def test_duplicate_consumer_race(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2)

    def claim(_):
        barrier.wait(timeout=5)
        try:
            trial(tmp_path)
        except (FileExistsError, Conflict):
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(claim, range(2))) == 1


def test_budget_one_short(start, tmp_path):
    x = trial(tmp_path)
    with patch.object(j, "LIMIT", 44495):
        result = j.execute(x, *start)
    assert (
        result["status"] == "budget"
        and not result["commits"]
        and not result["attempts"]
    )


def test_budget_exact(start, tmp_path):
    x = trial(tmp_path)
    with patch.object(j, "LIMIT", 44496):
        result = j.execute(x, *start)
    assert (
        result["status"] == "budget"
        and result["attempts"] == 2
        and result["commits"] == 1
    )


def test_relay_evidence(cases):
    speech = cases["relay"]["timeline"]
    assert speech[0]["memory"][1]["next"]["relay"]
    assert speech[0]["memory"][1]["next"]["retrieved"]
    assert speech[1]["memory"][1]["next"]["episode"]
    assert speech[1]["memory"][1]["knowledge"] == "reported"
    assert not speech[-1]["memory"][-1].get("next")


def test_wire_change(start, tmp_path):
    x = trial(tmp_path)

    def drift(t, packet):
        def change():
            packet["A03"][0].body["messages"][1]["content"] += " "

        x.guard = change
        return x.exchange(t, packet)

    with pytest.raises(Conflict):
        b.run(*start, drift, None)
    assert not x.sent and not x.commits


def test_changed_sources():
    with (
        patch.object(control, "git", side_effect=["a", "stale"]),
        pytest.raises(Conflict),
    ):
        control.release()


def test_reject_alien_batch():
    with pytest.raises(Conflict):
        j.reserve({"A01": None})


def test_aggregate_visibility(cases):
    from eden.memory import fit

    log = cases["relay"]["timeline"]
    assert log[1]["last"]["A02"][1] == 1
    assert not log[0]["memory"][1]["next"]["people_field"]
    # The engine may omit an available hit at projection time.
    views = [{"kind": "heard", "minute": 1, "peer": "local", "content": "greeting"}]
    assert fit(views, 1) == ([], True) and len(views) == 1


def test_deep_turn_limit(cases):
    x = cases["pass"]
    assert (
        x["attempts"] == 8 and x["timeline"][-1]["turns"] == 2 and x["strict"] is None
    )
    assert cases["silent"]["attempts"] == 4


def test_offline_parse_no_owner():
    with patch.object(control.prior, "key", side_effect=PermissionError) as read:
        assert main([])["outbound"] == 0
        assert main(["--privacy"])["dispatch"] is False
        read.assert_not_called()


def test_forbidden_scope(start):
    day, reset, answers = start

    def change(batch, actor, chat):
        if "A01" not in chat.members:
            chat.members.append("A01")
        return saved(batch, actor, chat)

    saved = b.parallel.Batch.chat_options
    with patch.object(b.parallel.Batch, "chat_options", change):
        rows, status = b.run(
            day, reset, answers, lambda *_: pytest.fail("out of scope"), None
        )
    assert rows == [] and status == "observation_incomplete"


@pytest.mark.parametrize("action", ["stay", "relay", "say", "pass"])
def test_invalid_label(action):
    bad = {"effects": {"1": "wrong"}, "options": {action: [[1, {}]]}}
    from copy import deepcopy

    from eden.memory import compact

    m = {"messages": [{}, {"content": compact(bad)}]}
    r = deepcopy(m)
    bad.pop("effects")
    r["messages"][1]["content"] = compact(bad)
    with pytest.raises((Conflict, menu.p.Unsupported)):
        menu.p.validate(r, m, {1: "expected"})


def test_witness_does_not_bypass_privacy():
    res = main(["--privacy"])
    assert res["baseline_commit"] == control.base
    assert res["baseline_private_relay_to_public"] is True
    assert res["private_relay_to_public"] is False
    assert all(res["current"].values())
    assert res["dispatch"] is False and res["outbound"] == 0


def test_one_claim_never_uses_predecessor(tmp_path):
    x = trial(tmp_path)
    assert not j.disk.fresh(x.folder)
    assert control.directory() != control.prior.directory()
    with pytest.raises(Conflict):
        j.Trial(x.folder, x.m, lambda: None, simulate=x.simulate, secret="never")


def test_snapshot_stable(start):
    day, reset, answers = start
    seen = []

    class Frozen(Exception):
        pass

    def inspect(t, p):
        seen.append(b.signature(p))
        raise Frozen()

    for _ in range(2):
        with pytest.raises(Frozen):
            b.run(day, reset, answers, inspect, None)
    assert len(set(seen)) == 1 and not answers


@pytest.mark.parametrize(
    "bad", ["peer", "origin", "projection", "truncated", "swapped"]
)
def test_wrong_links_fail_closed(start, bad):
    from copy import deepcopy

    from eden.deepseek import strict
    from eden.memory import compact

    _day, _reset, _answers = start
    original = menu.freeze

    def corrupt(day, s, a, c, r, batch, first):
        if a == "A02" and not first:
            body = deepcopy(r.body)
            msg = body["messages"][1]
            view = strict(msg["content"])
            if bad == "truncated":
                view["options"]["say"].pop()
            elif bad == "swapped":
                view["options"]["relay"][0][0] = view["options"]["say"][0][0]
            elif bad == "projection":
                view["effects"] = {"99": "extra"}
            else:
                view["options"]["relay"][0][1][bad] = "foreign"
            msg["content"] = compact(view)
            from dataclasses import replace

            r = replace(r, body=body)
        return original(day, s, a, c, r, batch, first)

    calls = []

    def reply(t, packet):
        calls.append(t)
        return {
            a: next(i for i, v in m.items() if v[0] == "stay" or v[1] == "greeting")
            for a, (_, m, _) in packet.items()
        }

    from tools.eden_dialogue_trial.audit import Audit

    with patch.object(menu, "freeze", corrupt):
        lines, status = b.run(*start, reply, Audit().commit)
    assert calls == [1300] and len(lines) == 1 and status == "menu_rejected"


def test_4a_matrix_entry(cases):
    for case, picks in zip(
        ("schedule", "farewell", "pass", "reply"),
        ([11, 5], [6, 5], [6, 8], [6, 2]),
        strict=True,
    ):
        assert list(cases[case]["timeline"][0]["choices"].values()) == picks


def test_after_marker_does_not_commit(cases):
    row = cases["late_farewell"]["timeline"][-1]
    assert (
        row["finish"] == "natural"
        and row["next_boundary"][2][0] == "natural"
        and not row["end"]
    )
    assert row["minute"] == 1303 and cases["late_farewell"]["attempts"] == 8


def test_shared_peer_memory(cases):
    x = cases["ordinary"]
    assert x["timeline"][2]["last"]["A03"][1] == 1
    assert x["timeline"][1]["memory"][0]["owner"] == "A02"
    assert x["timeline"][0]["memory"][0]["owner"] == "A03"


def test_private_gate_holds():
    from tools.eden_dialogue_trial import privacy

    assert not privacy.whisper_in_public()
    with (
        patch.object(control, "review", return_value={}),
        patch.object(privacy, "whisper_in_public", return_value=True),
        patch.object(control, "release") as head,
        pytest.raises(Conflict),
    ):
        control.manifest()
    head.assert_not_called()


def test_directory_avoids_eden_prefix():
    name = control.directory().name
    assert name == ".aieden-dialogue-4d-v1" and not name.startswith(".eden-")


def test_third_person_join_stops_with_scope_changed(start):
    from eden import life

    day, reset, answers = start
    original_resolve = b.parallel.Batch.resolve_chats
    original_minute = b.parallel.Batch.chat_minute

    def place_bystander(batch, order):
        s = batch.s
        old_room = s.position("A01").location_id
        if s.routines["A01"].activity:
            life.stop(batch.d, "A01", True)
        if old_room != "GARDEN":
            if old_room:
                s.rooms[old_room].occupants.remove("A01")
            if "A01" not in s.rooms["GARDEN"].occupants:
                s.rooms["GARDEN"].occupants.append("A01")
            s.residents["A01"].physical.location_id = "GARDEN"
        s.residents["A01"].physical.destination_id = None
        batch.moves.pop("A01", None)
        return original_resolve(batch, order)

    def inject_join(batch, chat):
        res = original_minute(batch, chat)
        if "A01" not in chat.members:
            from eden.models import Item

            chat.members.append("A01")
            batch.busy["A01"] = chat
            batch.handled.add("A01")
            batch.starts["A01"] = (
                Item(
                    goal="talk",
                    room=chat.room,
                    earliest=batch.t,
                    latest=batch.t + 1,
                    duration=1,
                ),
                False,
            )
            batch.d.note("A01", "joined", key=chat.key)
        return res

    calls = []

    def pick_greeting(t, packet):
        calls.append(t)
        return {
            a: next(i for i, v in m.items() if v[0] == "stay" or v[1] == "greeting")
            for a, (_, m, _) in packet.items()
        }

    with (
        patch.object(b.parallel.Batch, "resolve_chats", place_bystander),
        patch.object(b.parallel.Batch, "chat_minute", inject_join),
    ):
        lines, status = b.run(day, reset, answers, pick_greeting, audit.Audit().commit)
    assert calls == [1300] and len(lines) == 1 and status == "scope_changed"
    assert lines[0]["bystanders"] == ["A01"]
    assert any(
        m["owner"] == "A01" and m["role"] == "bystander" for m in lines[0]["memory"]
    )
    summary = audit.summarize(lines, status)
    assert summary["strict"] is None and summary["ordinary"] is None


def test_no_historical_or_4c_answer_leak(start):
    day, reset, answers = start
    seen = []

    def check_clean(t, packet):
        assert t == 1300 and not answers
        assert set(packet) == {"A02", "A03"}
        seen.append(t)
        return {"A02": 6, "A03": 2}

    lines, _ = b.run(
        day,
        reset,
        answers,
        lambda t, p: check_clean(t, p) if t == 1300 else {"A02": 10, "A03": 1},
        audit.Audit().commit,
    )
    assert seen == [1300] and list(lines[0]["choices"].values()) == [6, 2]
