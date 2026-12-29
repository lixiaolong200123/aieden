"""Audit first. Only a successful, unchanged inventory may issue a new attestation."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from eden.memory import compact
from eden.pilot import require
from eden.projection import digest

from tools.eden_target_live import control

from . import journal as j
from .visibility import replay

PACKAGE = Path(__file__).resolve().parent
PROOF = control.ROOT / "data" / "p34b2c3b-r-private"
VERSION = "P3.4B-2C-3B-R.v1"
ZERO = {"new_outbound": 0, "new_cost_microyuan": 0}
LIMIT = "Post-hoc observations only. No proof of original sealing, prior immutability or supplier debit."


def fingerprint():
    files = {}
    for p in sorted(PACKAGE.rglob("*.py")):
        require(not p.is_symlink())
        files[str(p.relative_to(PACKAGE))] = sha256(p.read_bytes()).hexdigest()
    return digest(files)


def independent(m, rows, expected):
    # Anonymous pipes only. The parent retains the exclusive project lock.
    child = subprocess.run(
        [sys.executable, "-B", "-m", "tools.eden_target_recovery.worker"],
        cwd=control.ROOT,
        env={"PATH": os.defpath, "PYTHONPATH": "eden-server/src"},
        input=compact([m, rows, expected]),
        text=True,
        capture_output=True,
        check=False,
    )
    if child.returncode:
        raise j.Failure("segmented replay")
    return json.loads(child.stdout)


def compare(business, ledger, tokens, bills, totals):
    require(all(ledger[k] == v for k, v in totals.items()))
    require(
        ledger["stop"] == "complete"
        and not any(
            ledger[k]
            for k in (
                "unknown",
                "unreleased",
                "not_adopted",
                "staged",
                "fallback",
                "denied",
            )
        )
    )
    require(ledger["tokens"] == [tokens["prompt_tokens"], tokens["completion_tokens"]])
    require([x[:3] for x in bills] == [x[:3] for x in business["decisions"]])


def audit(progress):
    source = fingerprint()
    with j.locked() as (folder, inventory):
        progress["step"] = "manifest"
        m = j.identity(folder)
        progress["step"] = "journal"
        entries = j.read_rows(folder)
        head, counts, tokens, bills, totals = j.scan(m, entries)
        progress.update(
            journal_consistent=True,
            rows=len(entries),
            last=totals["last"],
            peak_cost=totals["settled"],
            step="original seal",
        )
        status = j.seal_status(folder, head)
        progress.update(original_seal_status=status, step="historical evidence")
        expected, history = control.preflight()
        require(
            history == m["originals"]
            and m["project"] == 265973
            and m["available"] + m["project"] == m["terms"]["project"]
        )
        rows = [x[1:] for x in entries]
        progress["step"] = "continuous replay"
        result, ledger, signature = replay(m, rows, expected, False)
        progress["step"] = "segmented replay"
        require(independent(m, rows, expected) == [result, ledger, signature])
        progress["step"] = "accounting"
        compare(result["business"], ledger, tokens, bills, totals)
        after = m["project"] + ledger["settled"]
        ledger.update(
            project_before=m["project"],
            project_after=after,
            remaining=m["terms"]["project"] - after,
            usage=tokens,
            per_request=bills,
        )
        progress["step"] = "post-check"
        require(
            fingerprint() == source
            and control.originals() == history
            and control.code() == j.CODE
            and control.fingerprint() == control.SOURCE
        )
        public = dict(
            stage=VERSION,
            branch="B",
            world_complete=True,
            journal_consistent=True,
            replay_matched=True,
            temporal_visibility_verified=True,
            accounting_reconciled=True,
            original_seal_status=status,
            original_seal_verified=status == "matched",
            recovery_status="recovered_unsealed"
            if status == "missing"
            else "recovered_sealed",
            official_replay_passed=False,
            rows=len(rows),
            counts=counts,
            ledger=ledger,
            order_basis="由固定代码和已验证日志确定性重建",
            limitations=LIMIT,
            **ZERO,
            **result,
        )
        proof = {
            "version": VERSION,
            "source": source,
            "manifest": digest(m),
            "inventory": inventory,
            "tail": head,
            "last": ledger["last"],
            "point": json.loads(rows[-2][0])[1][1],
            "trace": signature,
            "scope": [
                "journal",
                "continuous",
                "segmented",
                "visibility",
                "accounting",
                "outcome",
            ],
            "original_seal_status": status,
            "limitations": LIMIT,
            "report": digest(public),
        }
    return public, proof


def attest(folder, proof, write):
    require(folder.parent.resolve() == folder.parent and folder.resolve() == folder)
    path = folder / "observation.json"
    if write:
        folder.mkdir(mode=0o700)
        j.checked(folder, True)
        record = dict(observed_utc=datetime.now(UTC).isoformat(), **proof)
        with path.open("x") as f:
            f.write(compact([record, digest(record)]) + "\n")
            f.flush()
            os.fsync(f.fileno())
    j.checked(folder, True)
    require(list(folder.iterdir()) == [path])
    j.checked(path)
    raw = path.read_bytes()
    record, checksum = json.loads(raw)
    require(
        raw == (compact([record, checksum]) + "\n").encode()
        and checksum == digest(record)
    )
    require(
        datetime.fromisoformat(record.pop("observed_utc")).tzinfo == UTC
        and record == proof
    )


def public_check(report):
    l = report["ledger"]
    u = l["usage"]
    require(
        report["counts"]
        == {"hold": 6, "sent": 9, "receipt": 9, "commit": 36, "stop": 1}
    )
    require(sum(report["counts"].values()) == report["rows"] == 61)
    require(
        [
            l[k]
            for k in (
                "last",
                "settled",
                "time_estimate",
                "first",
                "largest",
                "flow",
                "peak",
                "project_after",
                "remaining",
            )
        ]
        == [1860, 15148, 7575, 34552, 45128, 167384, 50518, 281121, 718879]
    )
    require(
        [
            u[k]
            for k in (
                "prompt_tokens",
                "prompt_cache_hit_tokens",
                "prompt_cache_miss_tokens",
                "completion_tokens",
                "total_tokens",
            )
        ]
        == [9400, 2048, 7352, 45, 9445]
    )
    require(report["business"]["minutes"] == {"branch": 6, "history": 23})
    require(
        [
            report["business"]["legacy"][k]
            for k in ("submitted", "delivered", "accept", "opened", "speech", "both")
        ]
        == [2, 2, 1, 1, 0, 0]
    )
    require(
        report["heard"] == report["utterances"] == 0
        and report["business"]["strict"] is False
    )
    require(
        [x[:3] for x in l["per_request"]]
        == [
            [1219, "A02", 14],
            [1219, "A03", 2],
            [1290, "A01", 3],
            [1297, "A03", 6],
            [1298, "A03", 1],
            [1299, "A02", 1],
            [1299, "A03", 7],
            [1300, "A02", 11],
            [1300, "A03", 5],
        ]
    )
    require(
        u["prompt_cache_hit_tokens"] + u["prompt_cache_miss_tokens"]
        == u["prompt_tokens"]
    )
    require(u["prompt_tokens"] + u["completion_tokens"] == u["total_tokens"])
    require(
        l["project_before"] + l["settled"]
        == l["project_after"]
        == 1000000 - l["remaining"]
    )
    require(
        l["settled"] == sum(x[3] for x in l["per_request"])
        and l["time_estimate"] == sum(x[4] for x in l["per_request"])
    )
    require(len(report["requests"]) == l["sent"] == l["adopted"] == 9)
    require(
        sum(x["same_pass"] for x in report["requests"])
        == len(report["same_minute"])
        == 1
    )
    require(
        not any(
            x[k]
            for x in report["requests"]
            for k in ("future", "missing", "ambiguous", "unresolved", "same_rejected")
        )
    )
    require(all(report[k] == v for k, v in ZERO.items()))
