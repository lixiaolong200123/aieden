"""In-memory negatives and disposable fixtures only."""

import os
from copy import deepcopy
from unittest.mock import patch

import evidence as e
import pytest
from eden.core import Conflict
from eden.pilot import offline
from eden.projection import digest
from scope import PROOF, ROOT, barrier

from tools.eden_crossday_verify import history as history5a
from tools.eden_encounter_followup import history as h


def synthetic(t):
    meta = [1, *e.META, t, 0o100600, 1, 9]
    files = [
        ["dir", meta.copy(), ""],
        ["marker", meta.copy(), "a"],
        ["ledger", meta.copy(), "b"],
    ]
    for row in files:
        row[1][4] = 123
    return [[meta, e.SHA], files, deepcopy(files), "prior"]


def verify(rows):
    return e.reconcile(
        rows, e.calculate(synthetic(e.OLD))[1], e.calculate(synthetic(e.NEW))[1]
    )


def test_exact_and_original():
    for t in (e.OLD, e.NEW):
        r = synthetic(t)
        _, hist, changed = verify(r)
        assert hist == e.calculate(synthetic(e.OLD))
        assert bool(changed) == (t == e.NEW) and r == synthetic(t)


@pytest.mark.parametrize(
    "field",
    [
        "dev",
        "ino",
        "size",
        "mtime",
        "ctime",
        "mode",
        "nlink",
        "same_size_content",
        "other_ctime",
        "extra",
        "missing",
        "order",
        "rename",
        "prior",
        "other_content",
    ],
)
def test_drift(field):
    r = synthetic(e.NEW)
    fields = ["dev", "ino", "size", "mtime", "ctime", "mode", "nlink"]
    if field in fields:
        r[0][0][fields.index(field)] += 1
    elif field == "same_size_content":
        r[0][1] = "0" * 64
    elif field == "other_ctime":
        r[1][1][1][4] += 1
    elif field == "extra":
        r[1].append(r[1][-1])
    elif field == "missing":
        r[1].pop()
    elif field == "order":
        r[1].reverse()
    elif field == "prior":
        r[3] = "forged"
    elif field == "rename":
        r[1][1][0] = "other"
    else:
        r[2][1][2] = "changed"
    with pytest.raises(ValueError):
        verify(r)


@pytest.mark.parametrize(
    "k",
    [
        "historical_evidence",
        "observed_evidence",
        "target",
        "sources",
        "validator_version",
        "design_4dr",
        "design_4er",
        "manifest_4er",
        "migration_digest",
    ],
)
def test_anchor(k):
    value = deepcopy(e.anchor())
    if k == "migration_digest":
        value[k] = "changed"
    else:
        value["policy"][k] = "changed"
        value["migration_digest"] = digest(value["policy"])
    with pytest.raises(ValueError):
        e.validate_anchor(value)


def test_barrier_and_link(tmp_path):
    p = tmp_path.resolve() / "fixture"
    p.write_bytes(b"x")
    with pytest.raises(PermissionError):
        barrier("os.link", (p, p.with_suffix(".copy")))
    assert p.stat().st_nlink == 1
    with pytest.raises(PermissionError):
        barrier("open", (str(ROOT / PROOF), "wb", os.O_WRONLY))
    q = p.with_suffix(".symlink")
    q.symlink_to(p)
    with pytest.raises(ValueError):
        e.sample(q)
    with pytest.raises(FileNotFoundError):
        e.sample(tmp_path / "missing")


@pytest.mark.parametrize("replace", [True, False])
def test_toctou(tmp_path, replace):
    p = tmp_path.resolve() / "fixture"
    p.write_bytes(b"x")
    read = os.read

    def race(fd, n):
        if replace:
            q = p.with_suffix(".new")
            q.write_bytes(b"x")
            q.replace(p)
        else:
            p.write_bytes(b"yy")
        return read(fd, n)

    with patch.object(os, "read", race), pytest.raises(ValueError):
        e.sample(p)


def test_expired_lease():
    with pytest.raises(ArithmeticError), h.project_lock() as lease:
        lease.verify()
        raise ArithmeticError
    with pytest.raises(Conflict):
        lease.verify()
    with h.project_lock() as again:
        assert again.verify()


def test_unsealed():
    data = {
        "recovery_status": "recovered_unsealed",
        "original_seal_status": "missing",
        "original_seal_verified": False,
        "official_replay_passed": False,
    }
    e.verify_b(data)
    for k in data:
        with pytest.raises(Conflict):
            e.verify_b(data | {k: True})


@pytest.mark.parametrize(
    "field", ["receipt", "index", "prev", "proof", "design", "marker"]
)
def test_seal(tmp_path, field):
    f = tmp_path.resolve() / "trial"
    f.mkdir(mode=0o700)
    m = {"design": "synthetic"}
    row = {"index": 1, "prev": digest(m), "kind": "stop", "receipt": "fake"}
    files = {"hold": m, "001": row, "proof": {"count": 1, "head": digest(row)}}
    marker = {"binding": digest(m)}
    if field == "proof":
        files["proof"]["head"] = "wrong"
    elif field == "marker":
        marker["binding"] = "wrong"
    elif field == "design":
        m["design"] = "wrong"
    else:
        row[field] = "wrong"
    from eden.memory import compact

    for p, v in [(f / k, v) for k, v in files.items()] + [(h.disk.marker(f), marker)]:
        with os.fdopen(
            os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
        ) as out:
            out.write(compact(v) + "\n")
    with pytest.raises(Conflict):
        e.c4e.journal.read(f, sealed=True)


def test_dummy_send_and_key():
    import socket

    with history5a.key_sentinel() as calls, pytest.raises(PermissionError):
        h.c4c.key()
    assert calls == ["c4c.key"]
    with pytest.raises(Conflict), offline():
        socket.create_connection(("example.invalid", 1))


@pytest.mark.parametrize("field", ["point", "batch"])
def test_bad_binding(field):
    import compare

    with pytest.raises(ValueError):
        compare.binding(
            "bad" if field == "point" else compare.POINT,
            "bad" if field == "batch" else compare.BATCH,
        )
