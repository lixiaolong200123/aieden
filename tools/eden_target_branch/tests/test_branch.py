import json
import os
import sqlite3
import subprocess
import sys
from copy import deepcopy
from unittest.mock import patch

import pytest
from eden.core import Conflict
from eden.p34b1.run import runtime
from eden.pilot import offline
from eden.projection import digest

from tools.eden_encounter_audit.history import guarded, root
from tools.eden_target_branch import fixtures, world
from tools.eden_target_branch.evidence import checkpoint, prefix
from tools.eden_target_branch.ledger import Stop, capacity, journal
from tools.eden_target_branch.observe import strict
from tools.eden_target_probe.freeze import capture


@pytest.fixture(scope="module")
def expected(tmp_path_factory):
    if not (root("B") / "checkpoint.json").is_file():
        pytest.skip("本机封存缺失")
    with guarded():
        with runtime():
            sample = capture(tmp_path_factory.mktemp("ref") / "sample", checkpoint())
        return world.attest(sample)


@pytest.mark.parametrize(
    "count,spent,ok",
    [(22, 85448, True), (23, 0, False), (24, 0, False), (0, 85449, False)],
)
def test_capacity(tmp_path, count, spent, ok):
    with journal(tmp_path / "case", "token", "neither") as log:
        log.commit(1218, "prefix", [])
        log.sent, log.spent = count, spent
        rows = [{"quote": {"estimated_cost": cost}} for cost in (19284, 15268)]
        if ok:
            assert len(log.freeze(rows)) == 2
            with pytest.raises(Conflict):
                log.freeze(rows)
        else:
            with pytest.raises(Stop, match="budget"):
                log.freeze(rows)
            assert not log.pending and log.cursor == 2


@pytest.mark.parametrize("kind", ["project", "daily"])
def test_accounts(kind):
    assert not capacity(0, 0, [34552], **{kind: 965449})
    assert capacity(0, 0, [34552], **{kind: 965448})


def test_exclusive_and_consumed(tmp_path):
    with journal(tmp_path / "one", "id", "zhou") as log:
        log.commit(1218, "prefix", [])
        with pytest.raises(BlockingIOError), journal(tmp_path / "two", "id", "zhou"):
            pytest.fail()
        with pytest.raises(Conflict):
            log.freeze([{"quote": {"estimated_cost": 10}}] * 2)
    with pytest.raises(FileExistsError), journal(tmp_path / "one", "id", "zhou"):
        pytest.fail()
    with pytest.raises(Conflict), journal(tmp_path / "one", "changed", "zhou", True):
        pytest.fail()


def test_credential():
    with pytest.raises(Conflict), offline():
        os.getenv("DEEPSEEK_API_KEY")


def test_locked():
    cmd = [sys.executable, "-m", "tools.eden_target_branch"]
    assert (
        subprocess.check_output(cmd + ["--replay", "B"]).decode().strip()
        == "新 B 未运行"
    )
    assert b"--live" not in subprocess.check_output(cmd)
    assert (
        subprocess.run(
            cmd + ["--live", "B"], check=False, capture_output=True
        ).returncode
        == 2
    )


def test_strict():
    def speech(a, b, heard):
        return {
            "speaker": a,
            "members": [a, b],
            "receivers": [b],
            "listeners": [b] if heard else [],
        }

    left = speech("A02", "A03", True)
    right = speech("A03", "A02", True)
    assert not any(all(strict([s]).values()) for s in (left, right))
    assert not all(strict([left, speech("A03", "A02", False)]).values())
    assert all(strict([left, right]).values())


def test_cut(expected):
    with guarded():
        cp = prefix()
        assert max(x["minute"] for x in cp["decisions"]) == 1169
        assert cp["commands"][-1][1]["target"] == 1218
        assert [x["quote"]["wire_bytes"] for x in expected[1]] == [3797, 2793]


def test_isolation(expected, tmp_path):
    bodies = []
    saved = world.rows_for

    def check(s, c, r, k):
        if s.current_time == 1219:
            bodies.append(json.dumps(r["A03"].body, ensure_ascii=False).encode())
        return saved(s, c, r, k)

    with guarded(), patch.object(world, "rows_for", check):
        for case in ("zhou", "mutual"):
            with journal(tmp_path / case, "id", case) as log:
                world.run(log, expected)
    assert len(bodies) == 4 and len(set(bodies)) == 1


@pytest.mark.parametrize("case", fixtures.CASES + fixtures.FAULTS)
def test_process(case, expected, tmp_path):
    path = tmp_path / case
    with guarded():
        with journal(path, digest(expected), case) as log:
            result = world.run(log, expected)
            cost = log.report()
        with (
            patch.object(fixtures, "exchange", side_effect=AssertionError),
            journal(path, digest(expected), case, True) as audit,
        ):
            assert result == world.run(audit, expected, split=True)
            assert audit.report() == cost and audit.point == log.point
    assert cost["first"] == 34552 and cost["sent"] <= 24
    if case in fixtures.FAULTS:
        assert cost["stop"] == {"mid_chat": "timeout"}.get(case, case)
        if case == "seal":
            assert (
                cost["last"] == 1219 and cost["adopted"] == 2 and result["incomplete"]
            )
        elif case == "mid_chat":
            assert (
                cost["last"] == 1220
                and cost["adopted"] == 4
                and result["strict"] is None
            )
        else:
            assert (
                cost["last"] == 1218
                and cost["adopted"] == 0
                and not result["decisions"]
            )
        if case == "timeout":
            assert (
                cost["staged"] == 1
                and cost["sent"] == 2
                and cost["unknown"] == 15268
                and cost["settled"] > 0
            )
        if case == "before_commit":
            assert cost["staged"] == 2 and not cost["unknown"]
        if case == "overrun":
            assert cost["settled"] > 120000
        if case == "tamper":
            assert not cost["sent"]
        return
    if case == "heavy":
        assert cost["stop"] == "budget" and cost["last"] < 1860 and result["incomplete"]
        return
    assert cost["last"] == 1860 and cost["sent"] == cost["adopted"]
    assert len(result["checks"]) == 6 and result["added"] == {"0": 1}
    assert any(x[1] == "A01" for x in result["decisions"])
    assert result["comparison"]["first"][:3] == [1219] * 3
    old = result["legacy"]
    if case in ("zhou", "chen", "mutual", "fallback"):
        assert result["strict"] and old["opened"] == 1 and old["speech"] == 4
        assert all(x["both"] == 1 for x in result["after"].values())
        assert any("heard" in x[4] and x[0] > 1250 for x in result["decisions"])
        if case == "mutual":
            assert old["submitted"] == 2 and old["blocked"] == 1
        if case == "fallback":
            assert cost["fallback"] == cost["sent"]
    else:
        assert not result["strict"]
        if case == "neither":
            assert old["response_rate"] == "N/A"
        elif case == "depart":
            assert (
                old["expired"]
                and result["instant_only"]
                and not result["chains"][0]["menus"]
            )
        elif case in ("decline", "silent", "withdraw"):
            assert old["withdrawn" if case == "withdraw" else case]
        else:
            assert any(x[3] == case for x in result["decisions"])


def test_tampered_journal(tmp_path):
    path = tmp_path / "fixture"
    with journal(path, "id", "chen") as log:
        log.commit(1218, "prefix", [])
    with sqlite3.connect(path / "audit.sqlite3") as db:
        db.execute("update journal set hash='changed'")
    with pytest.raises(Conflict), journal(path, "id", "chen", True) as audit:
        audit.commit(1218, "prefix", [])


def test_prefix_no_future(expected):
    cp = deepcopy(checkpoint())
    for r in cp["decisions"]:
        if r["minute"] >= 1219:
            r["action"] = None
    with patch("tools.eden_target_branch.evidence.checkpoint", return_value=cp):
        assert all(r["action"] for r in prefix()["decisions"])


def test_interrupted_readonly(expected, tmp_path):
    path = tmp_path / "lost"
    with (
        guarded(),
        pytest.raises(KeyboardInterrupt),
        journal(path, "id", "zhou") as log,
        patch.object(fixtures, "exchange", side_effect=KeyboardInterrupt),
    ):
        world.run(log, expected)
    with guarded(), journal(path, "id", "zhou", True) as log:
        world.run(log, expected)
        cost = log.report()
        assert cost["last"] == 1218 and cost["stop"] == "interrupted"
        assert cost["unknown"] == 19284 and cost["unreleased"] == 15268
    with pytest.raises(FileExistsError), journal(path, "id", "zhou"):
        pytest.fail()


def test_storage_failure(expected, tmp_path):
    path = tmp_path / "disk"
    with (
        guarded(),
        pytest.raises(sqlite3.IntegrityError),
        journal(path, "id", "zhou") as log,
    ):
        log.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON journal
            WHEN json_extract(NEW.body,'$[0]')='charge'
            BEGIN SELECT RAISE(ABORT,'disk'); END""")
        world.run(log, expected)
    with guarded(), journal(path, "id", "zhou", True) as audit:
        world.run(audit, expected)
        assert (
            audit.last == 1218
            and audit.adopted == 0
            and audit.report()["unknown"] == 19284
        )


def test_bystander():
    from eden.decisions import reference
    from eden.p34b2b.people import Book

    book = Book()
    speech = {
        "members": ["A02", "A03"],
        "speaker": "A02",
        "key": "synthetic",
        "receivers": ["A01", "A03"],
        "listeners": ["A01"],
    }
    book.speech(1221, speech)
    assert not book.evidence
    speech["listeners"].append("A03")
    book.speech(1222, speech)
    assert not book.records["A01"]
    assert book.records["A03"][reference("A03", "A02")]["interaction"] == [
        1222,
        "speech",
        "received",
    ]
