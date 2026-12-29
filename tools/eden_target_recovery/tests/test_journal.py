import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from eden.core import Conflict
from eden.memory import compact
from eden.projection import digest

from tools.eden_target_live import control
from tools.eden_target_recovery import audit
from tools.eden_target_recovery import journal as j
from tools.eden_target_recovery.__main__ import cli
from tools.eden_target_recovery.synthetic import encode, fixture


@pytest.mark.parametrize("case", ["normal", "missing", "wrong"])
def test_seal(case, tmp_path):
    m, events = fixture()
    head, *_ = j.scan(m, encode(m, events))
    path = tmp_path / "sealed"
    if case != "missing":
        path.write_text(compact(head if case == "normal" else "wrong") + "\n")
        path.chmod(0o600)
    if case == "wrong":
        with pytest.raises(j.Failure):
            j.seal_status(tmp_path, head)
    else:
        assert j.seal_status(tmp_path, head) == (
            "matched" if case == "normal" else "missing"
        )
    assert path.exists() == (case != "missing")


@pytest.mark.parametrize(
    "case,line",
    [
        ("truncated", 9),
        ("tamper", 4),
        ("reorder", 3),
        ("duplicate", 6),
        ("extra", 10),
        ("unadopted", 7),
        ("early", 9),
        ("no_stop", 7),
        ("bad_key", 2),
        ("wrong_pick", 4),
        ("usage", 4),
        ("gap", 5),
        ("unknown", 6),
    ],
)
def test_failure(case, line):
    m, e = fixture()
    if case == "truncated":
        e.pop()
    if case == "reorder":
        e[2], e[3] = e[3], e[2]
    if case == "duplicate":
        e[5][1][2]["id_hash"] = e[3][1][2]["id_hash"]
    if case == "extra":
        e.append(e[-1])
    if case == "unadopted":
        e[6][1][2].pop()
    if case == "early":
        e[7][1][0] = 1300
    if case == "no_stop":
        e = e[:6]
    if case == "bad_key":
        e[1][1][1][0] = "bad"
    if case == "wrong_pick":
        e[3][1][2]["pick"] = 2
    if case == "usage":
        e[3][1][2]["usage"]["total_tokens"] = 3
    if case == "unknown":
        e.pop(5)
    rows = encode(m, e)
    if case == "tamper":
        rows[3] = (4, rows[3][1] + " ", rows[3][2])
    if case == "gap":
        rows.pop(4)
    with pytest.raises(j.Failure, match=f"row {line}"):
        j.scan(m, rows)


def test_marker():
    m, _ = fixture()
    raw = (compact(digest(m)) + "\n").encode()
    j.marker(raw, m)
    with pytest.raises(Conflict):
        j.marker(raw, m | {"date": "other"})


def test_exclusive_proof(tmp_path):
    path = tmp_path / "private"
    old = os.umask(0o077)
    try:
        audit.attest(path, {"tail": "a"}, True)
        audit.attest(path, {"tail": "a"}, False)
        with pytest.raises(FileExistsError):
            audit.attest(path, {"tail": "b"}, True)
        with pytest.raises(Conflict):
            audit.attest(path, {"tail": "b"}, False)
        audit.attest(path, {"tail": "a"}, False)
    finally:
        os.umask(old)


def test_permissions(tmp_path):
    p = tmp_path / "copy"
    p.touch()
    p.chmod(0o644)
    with pytest.raises(Conflict):
        j.checked(p)
    p.chmod(0o600)
    link = tmp_path / "alias"
    link.symlink_to(p)
    with pytest.raises(Conflict):
        j.checked(link)


def test_no_private_substitution(tmp_path, capsys):
    with (
        patch.object(control, "directory", return_value=tmp_path / "absent"),
        pytest.raises(SystemExit),
    ):
        cli(["--audit", "B"])
    assert json.loads(capsys.readouterr().out)["recovery_status"] == "incomplete"


def test_no_write_after_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(audit, "PROOF", tmp_path / "out")
    with (
        patch.object(audit, "audit", side_effect=j.Failure("journal row 2")),
        pytest.raises(SystemExit),
    ):
        cli(["--write-recovery", "B"])
    assert not audit.PROOF.exists()


def test_offline():
    import socket

    from eden import deepseek

    for fn in (
        lambda: socket.create_connection(("invalid.invalid", 1)),
        deepseek.credential,
    ):
        with pytest.raises(Conflict), j.guarded():
            fn()


def test_synthetic():
    with patch.object(control, "directory", side_effect=AssertionError), j.guarded():
        assert cli(["--synthetic"])["synthetic"] == "passed"
    with pytest.raises(SystemExit):
        cli(["--dispatch", "B"])


def test_public():
    path = Path("reports/p34b2c3b-r/summary.json")
    report = json.loads(path.read_text())
    audit.public_check(report)
    assert (
        report["ledger"]["settled"] == 15148
        and report["ledger"]["time_estimate"] == 7575
    )
    assert (
        report["business"]["strict"] is False
        and report["original_seal_status"] == "missing"
    )
