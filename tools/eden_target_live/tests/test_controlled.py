import json
import os
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from eden.core import Conflict
from eden.p34b1.run import runtime
from eden.projection import digest

from tools.eden_encounter_audit.history import guarded, root
from tools.eden_target_branch.evidence import checkpoint
from tools.eden_target_branch.fixtures import exchange
from tools.eden_target_branch.world import attest
from tools.eden_target_live import control, runner, transport
from tools.eden_target_probe.freeze import capture


@pytest.fixture(autouse=True)
def isolate():
    old = os.umask(0o077)
    try:
        with (
            guarded(),
            patch.object(
                runner.pilot_local, "read_credential", side_effect=AssertionError
            ),
        ):
            yield
    finally:
        os.umask(old)


@pytest.fixture(scope="module")
def expected(tmp_path_factory):
    if not (root("B") / "checkpoint.json").is_file():
        pytest.skip("需要本机历史 B 封存")
    with guarded():
        with runtime():
            sample = capture(tmp_path_factory.mktemp("old") / "ref", checkpoint())
        pair = attest(sample)
        assert digest([control.SOURCE, pair]) == control.DESIGN
        return pair


def test_no_authority():
    with pytest.raises(Conflict):
        runner.authority(None)


def test_refuse_nonterminal():
    with (
        patch.object(control.pilot_local, "terminal", return_value=False),
        patch("builtins.input", side_effect=AssertionError),
        pytest.raises(Conflict),
    ):
        control.stable({"mode": "live"}, SimpleNamespace(closed=False))


def test_expired():
    with (
        patch.object(control, "environment", return_value=True),
        pytest.raises(Conflict),
    ):
        control.stable(
            {"mode": "live", "date": "expired"}, SimpleNamespace(closed=False)
        )


def test_no_review():
    with (
        patch.object(control, "stable"),
        patch("builtins.input", return_value="拒绝"),
        pytest.raises(Conflict),
    ):
        control.confirm({"date": "test", "release": "offline"}, None)


def test_no_resume(tmp_path):
    folder = tmp_path / "B"
    with patch.object(control, "directory", return_value=folder):
        assert runner.replay() == "新 B 未运行"
        folder.with_suffix(".consumed").touch()
        assert not control.fresh()
        assert "禁止重发" in runner.replay()


def test_manifest():
    base = control.manifest("seal", "head", "date", "live")
    for key in ("mode", "design", "release", "date", "code", "originals", "terms"):
        assert digest(base) != digest(base | {key: None})


@pytest.mark.parametrize(
    "case,reason",
    [
        ("neither", "complete"),
        ("zhou", "complete"),
        ("mutual", "complete"),
        ("timeout", "timeout"),
        ("model", "model"),
        ("http", "http"),
        ("usage", "unknown_usage"),
        ("invalid", "invalid_receipt"),
        ("overrun", "overrun"),
        ("heavy", "budget"),
        ("fallback", "complete"),
        ("mid_chat", "timeout"),
    ],
)
def test_full_path(case, reason, expected, tmp_path):
    m = control.manifest("test", "offline", "day", case)
    path = tmp_path / case
    with patch.object(transport.fixtures, "exchange", wraps=exchange) as fake:
        runner.execute(path, m, expected)
        count = fake.call_count
    with patch.object(transport, "exchange", side_effect=AssertionError):
        result = runner.audit(path, m, expected)
    l = result["ledger"]
    assert result["sealed"] and l["stop"] == reason and count == l["sent"] <= 24
    assert l["first"] == 34552
    if case == "timeout":
        assert [l["last"], l["adopted"], l["staged"], l["settled"], l["unknown"]] == [
            1218,
            0,
            1,
            2596,
            15268,
        ]
    if case == "overrun":
        assert l["settled"] == 140064
    if case == "mid_chat":
        assert result["business"]["strict"] is None and l["last"] == 1220
    if case == "fallback":
        assert l["fallback"] == count
    if reason == "complete":
        assert l["last"] == 1860 and l["sent"] == l["adopted"]
        assert result["business"]["strict"] == (case != "neither")
    if reason == "budget":
        assert l["last"] == 1221 and l["denied"] == [1222, 2, 36760]
    with pytest.raises(FileExistsError):
        runner.execute(path, m, expected)
    with sqlite3.connect(path / "audit.sqlite3") as db:
        db.execute("update journal set hash='bad' where rowid=1")
    with pytest.raises(Conflict):
        runner.audit(path, m, expected)


def test_interrupted(tmp_path, expected):
    m = control.manifest("test", "offline", "day", "zhou")
    path = tmp_path / "crash"
    with (
        patch.object(transport.fixtures, "exchange", side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        runner.execute(path, m, expected)
    result = runner.audit(path, m, expected)
    l = result["ledger"]
    assert not result["sealed"] and l["last"] == 1218 and l["stop"] == "interrupted"
    assert l["unknown"] == 19284 and l["unreleased"] == 15268


def test_duplicate(tmp_path, expected):
    m = control.manifest("test", "offline", "day", "zhou")
    path = tmp_path / "duplicate"

    def same(case, row, index):
        return exchange(case, row, 1)

    with patch.object(transport.fixtures, "exchange", same):
        runner.execute(path, m, expected)
    result = runner.audit(path, m, expected)
    l = result["ledger"]
    assert l["stop"] == "duplicate" and l["sent"] == 2 and l["adopted"] == 0


def test_redaction(expected):
    row = expected[1][0]
    status, raw = exchange("zhou", row, 1)
    record = transport.facts(status, raw.encode(), "example", len(row["menu"]))
    assert record["pick"] and "offline-" not in json.dumps(record)
    assert "choices" not in record
    assert transport.facts(status, raw.encode(), "offline-1", 18) == {
        "error": "unknown_usage"
    }


def test_bad_quote():
    m = {"date": "offline", "release": "reviewed-test"}
    with (
        patch.object(control, "stable"),
        patch(
            "builtins.input",
            side_effect=[m["release"] + " " + control.DESIGN, "不匹配"],
        ),
        pytest.raises(Conflict),
    ):
        control.confirm(m, None)


def test_no_secret_on_failed_review(expected, tmp_path):
    m = control.manifest("test", "offline", "day", "live")
    folder = tmp_path / "denied"
    with (
        patch.object(control, "directory", return_value=folder),
        patch.object(control, "stable"),
        patch("builtins.input", return_value=""),
        pytest.raises(Conflict),
    ):
        runner.execute(folder, m, expected, SimpleNamespace(closed=False))
    assert not folder.exists() and not folder.with_suffix(".consumed").exists()


def test_first_answer_not_published(tmp_path, expected):
    m = control.manifest("test", "offline", "day", "zhou")
    path = tmp_path / "crash_after_receipts"
    commit = runner.Chain.commit

    def crash(log, t, *args):
        if t == 1219:
            raise KeyboardInterrupt
        return commit(log, t, *args)

    with patch.object(runner.Chain, "commit", crash), pytest.raises(KeyboardInterrupt):
        runner.execute(path, m, expected)
    result = runner.audit(path, m, expected)
    assert not result["sealed"]
    l = result["ledger"]
    assert (
        l["adopted"] == 0
        and l["staged"] == 2
        and l["last"] == 1218
        and l["settled"] == 4522
    )
