"""Two inventory views. No change to legacy stat, checked, inventory or time."""

import json
import os
import stat
from copy import deepcopy
from hashlib import sha256

from eden.pilot import offline, require
from eden.projection import digest
from scope import PINS, PROOF, ROOT, check

from tools.eden_encounter_followup import control as c4e
from tools.eden_encounter_followup import history as h
from tools.eden_encounter_followup.history import (
    MANIFEST_4DR,
    PAST_4E,
    PROOF_HEAD_4DR,
    RELEASE_4DR,
    REVIEW_4DR,
    SETTLED_4DR,
    STOP_RESULT_4DR,
    _verify_4dr_ledger_rows,
    b4d,
    c4c,
    j4d,
)
from tools.eden_target_branch import evidence as branch

OLD = 1798508729118019204
NEW = 1798701770440697009
HIST = "1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c"
OBS = "0eb67a3828f2560a230d860374eee09fd13495b2d5ea2e65ab2d9e5c1f9e0ea4"
SHA = "dadf1d175d32d55a1b5b1bec8387b102583d30bdb4c30320f9d32f4777f008c2"
INV = "fea391ff26ee70fcfcb186286b9ea5a3deb3609c16304486c18a5dd879289a4c"
MAN = "531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01"
REVIEW = "c4dbb939f3373adf8bea102d77a04014043faeacc2d1984021aaac64e6f218bd"
META = [116129987, 921, 1798508729118019204]
POLICY = {
    "id": "5C-R/001",
    "validator_version": 1,
    "scope": "offline-2105-first-batch-only",
    "sources": PINS,
    "design_4dr": REVIEW_4DR,
    "design_4er": REVIEW,
    "manifest_4er": MAN,
    "inventory_4er": INV,
    "target": PROOF,
    "sha256": SHA,
    "inode_size_mtime": META,
    "mode": "100600",
    "nlink": 1,
    "allowed_diff": [{"path": PROOF, "field": "ctime_ns", "before": OLD, "after": NEW}],
    "historical_evidence": HIST,
    "observed_evidence": OBS,
}


def anchor():
    value = {"policy": POLICY, "migration_digest": digest(POLICY)}
    check(value["migration_digest"] == PIN, "policy")
    return value


def validate_anchor(obj):
    check(obj == anchor() and digest(obj) == digest(anchor()), "anchor")


def identity(s):
    return [
        s.st_dev,
        s.st_ino,
        s.st_size,
        s.st_mtime_ns,
        s.st_ctime_ns,
        s.st_mode,
        s.st_nlink,
        s.st_uid,
    ]


def sample(p):
    check(p.resolve(strict=True) == p, "canonical")
    parents = [(q, q.lstat().st_dev, q.lstat().st_ino) for q in p.parents]
    before = identity(p.lstat())
    folder = stat.S_ISDIR(before[5])
    check(
        before[7] == os.getuid()
        and (folder or stat.S_ISREG(before[5]) and before[6] == 1),
        "file_type",
    )
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        check(identity(os.fstat(fd)) == before, "open_identity")
        hasher = sha256()
        if not folder:
            while chunk := os.read(fd, 1048576):
                hasher.update(chunk)
        check(before == identity(os.fstat(fd)) == identity(p.lstat()), "read_identity")
        check(
            all(
                (q.lstat().st_dev, q.lstat().st_ino) == (dev, ino)
                for q, dev, ino in parents
            )
            and p.resolve(strict=True) == p,
            "parent_identity",
        )
        return [before, hasher.hexdigest() if not folder else ""]
    finally:
        os.close(fd)


def inventory(folder):
    marker = h.disk.marker(folder)
    return [[p.name, *sample(p)] for p in [folder, marker, *sorted(folder.rglob("*"))]]


def snapshot(host):
    proof = host["proof_3br"]
    check(
        proof == ROOT / PROOF and list(proof.parent.iterdir()) == [proof], "proof_path"
    )
    folders = [
        host["f3b"],
        host["f4c"],
        host["f4d"],
        c4e.directory(),
        branch.send.directory(),
        branch.root("A"),
        branch.root("B"),
    ]
    return [
        sample(proof),
        [inventory(f) for f in folders],
        sample(proof.parent),
        sample(h.pilot_local.directory().with_suffix(".initialized")),
    ]


def calculate(rows):
    (meta, content), b, c, prior = rows
    b_digest = digest([b[0][1][:5], *[[n, s[:5], v] for n, s, v in b[1:]]])
    mid = digest([prior, b_digest, meta[:5], content])
    return mid, digest([mid, [[n, s[2], v] for n, s, v in c[1:]]])


def reconcile(rows, original, observed):
    meta, content = rows[0]
    check(meta[1:4] == META and meta[5:7] == [0o100600, 1] and content == SHA, "target")
    now = calculate(rows)
    if meta[4] == OLD:
        check(now[1] == original, "original")
        return now, now, None
    check(meta[4] == NEW and now[1] == observed, "observed")
    past = deepcopy(rows)
    past[0][0][4] = OLD
    historical = calculate(past)
    check(historical[1] == original and rows[0][0][4] == NEW, "historical")
    return now, historical, True


def design(stage, rev, expected):
    rel = f"reports/p34b2c{stage}-r/design.json"
    pin = json.loads(h.git("show", rev + ":" + rel))
    check(
        digest(pin) == expected and json.loads((h.ROOT / rel).read_bytes()) == pin,
        "design",
    )
    return pin


def derived(host, inv, code):
    d = digest(
        {
            "inv_before_4dr": inv,
            "inv_4d": host["inv_4d"],
            "content_4d": host["content_4d"],
            "manifest_4dr": MANIFEST_4DR,
            "proof_head_4dr": PROOF_HEAD_4DR,
        }
    )
    return {
        "host_inventory_digest": d,
        "evidence_binding": digest([d, code]),
        "code_evidence_digest": code,
    }


def verify(lease, root=h.ROOT):
    require(root == h.ROOT and isinstance(lease, h.ProjectLockLease))
    lease.verify()
    folder = c4e.directory()
    with (
        offline(),
        h.read_host_evidence(lease) as host,
        h.readonly([folder, h.disk.marker(folder)]),
    ):
        snap = snapshot(host)
        current, prior, migrated = reconcile(
            [snap[0], *snap[1][:2], h.c3b.originals()], HIST, OBS
        )
        policy = anchor() if migrated else None
        check(current == (c4c.evidence(), h.c4d.inventory()), "native_inventory")
        check(
            prior[0] == h.disk.read(host["f4c"] / "hold")["originals"], "4c_originals"
        )
        check(
            prior[1] == design("4d", RELEASE_4DR, REVIEW_4DR)["evidence"],
            "4dr_evidence",
        )
        pin = design("4e", PINS["E"], REVIEW)
        m, events = c4e.journal.read(folder, sealed=True)
        check(
            digest(m) == MAN
            and m["design"] == pin
            and len(events) == 23
            and h._dir_inventory(folder) == INV,
            "4er",
        )
        code = digest(h.verify_4dr_code_isolated(root))
        historical, observed = [derived(host, x[1], code) for x in (prior, current)]
        check(all(pin[k] == v for k, v in historical.items()), "historical_binding")
        v4c = c4c.verify()
        require(
            v4c["status"] == "complete"
            and v4c["valid"] == 12
            and v4c["complete_pairs"] == 6
            and v4c["sealed"] is True
            and v4c["risk"] == 0
            and v4c["settled"] == 5560
        )

        m4d, events4d = j4d.read(host["f4d"], sealed=True)
        v4d = _verify_4dr_ledger_rows(m4d, events4d, host["f4d"])

        pub_4dr = json.loads(
            (root / "reports/p34b2c4d-r/live_summary.json").read_bytes()
        )
        require(
            pub_4dr["status"] == "complete"
            and pub_4dr["release"] == RELEASE_4DR
            and pub_4dr["review"] == REVIEW_4DR
            and pub_4dr["manifest_digest"] == MANIFEST_4DR
            and pub_4dr["audit"]["proof_head"] == PROOF_HEAD_4DR
            and pub_4dr["audit"]["stop_result_digest"] == STOP_RESULT_4DR
            and pub_4dr["accounting"]["peak_estimate_microyuan"] == SETTLED_4DR
            and pub_4dr["accounting"]["project_after_peak_microyuan"] == PAST_4E
            and pub_4dr["accounting"]["daily_remaining_microyuan"] == 1000000 - PAST_4E
            and pub_4dr["endpoints"]["strict"] is False
            and pub_4dr["endpoints"]["ordinary"] is False
        )

        verify_b(b4d.h.audit.published())
        # End-of-lease checks
        check(
            snap == snapshot(host) and h.c4d.inventory() == current[1], "snapshot_drift"
        )
        lease.verify()
        return {
            "host_4c": {
                k: v4c[k]
                for k in (
                    "status",
                    "valid",
                    "complete_pairs",
                    "sealed",
                    "risk",
                    "settled",
                )
            },
            "host_4dr": v4d,
            "host_inventory_digest": historical["host_inventory_digest"],
            "proof": {
                "historical_evidence": HIST,
                "observed_evidence": current[1],
                "reconstructed_historical_evidence": prior[1],
                "historical": historical,
                "observed": observed,
                "inventory": digest(snap),
                "migration_digest": policy and policy["migration_digest"],
            },
        }


PIN = "734c648a880b99c87ffb24cd9c1b1d43be1eaaf189bcee51ae27a310fe487a97"


def verify_b(pub_3br):
    require(
        pub_3br["recovery_status"] == "recovered_unsealed"
        and pub_3br["original_seal_status"] == "missing"
        and pub_3br["original_seal_verified"] is False
        and pub_3br["official_replay_passed"] is False
    )
