"""Independent read-only historical verifier, formal project lock lease, and 1301 handoff."""

import json
import os
import random
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from eden import pilot_local
from eden.decisions import reference
from eden.flash_budget import BJ, applicable, price
from eden.memory import MemoryStore
from eden.p33br_audit import Prefix
from eden.p33br_budget import exclusive
from eden.p34a_route import ACTORS
from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_dialogue_trial import branch as b4d
from tools.eden_dialogue_trial import control as c4d
from tools.eden_dialogue_trial import journal as j4d
from tools.eden_effects_trial import control as c4c
from tools.eden_effects_trial import ledger as disk
from tools.eden_encounter_audit.history import guarded, readonly
from tools.eden_talk_opportunity.state import mutual
from tools.eden_target_live import control as c3b
from tools.eden_target_recovery import journal as j3b

ROOT = Path(__file__).resolve().parents[2]

BASE_4E = "630a1bc23c90e0a772f4705a1f519646eb6a6643"
OLD_4E_REVIEW = "d27e41ea1b8aff69b0f4ddbd9478208179f10ca37d78ac64c2e679ef9a78aa63"

REPORT_4DR = "60829370c55a7d08afad38f1fe84e733cfc7f8b4"
RELEASE_4DR = "83d9d9b577b079b0a5e6d856786c8915a983d896"
BASE_4D = "77079c548b3968f5efbc652e7a6b4a37a88b6d9f"
REPORT_4C = "86118aa1dfe6a6b2fa56cf46f1cca9beb6e554a5"
RELEASE_4C = "ae206b79fd13971f1584068c00c46c21766a7ff9"

REVIEW_4DR = "33f00d9291ca12a6351a2d1a4886263a9bfacf60b6fb810a0f0f1245025f299e"
MANIFEST_4DR = "bc46da4ff3f3a55b1c816d2709e1e3c9a826103bdad4702fa9533b32d564eb96"
PROOF_HEAD_4DR = "642844b8c57536ffb1c43f0463d0901ea7f9e230eddb52ad0bd70f437db79fbf"
STOP_RESULT_4DR = "66a4e75a38e7379fe65ca337f664b9261cac993caaa1b89fe1c67ef549dc6784"
POINT_1299 = "37126e0471cc263df4231aae6d11cfced0ca93a2546665d437bad5535f644bf2"
SOURCE_4DR = "9d54852fcc2384812fbf776245558c4a1d43448af65d8e8adc7b695db125f0db"

PAST_BEFORE_4DR = 286681
SETTLED_4DR = 942
PAST_4E = PAST_BEFORE_4DR + SETTLED_4DR  # 287623

EXPECTED_4DR_DIFF = (
    "docs/P3_4B2C4D_R_LIVE_REPORT.md",
    "reports/p34b2c4d-r/live_summary.json",
)
EXPECTED_4DR_EVENT_KINDS = [
    "batch",
    "dispatch",
    "receipt",
    "dispatch",
    "receipt",
    "adopt",
    "commit",
    "commit",
    "stop",
]

ALLOWED_4E_PREFIXES = (
    "tools/eden_encounter_followup/",
    "reports/p34b2c4e/",
)
ALLOWED_4ER_PREFIXES = (
    "tools/eden_encounter_followup/",
    "reports/p34b2c4e-r/",
)

Incomplete = j3b.Incomplete
Failure = j3b.Failure

_LEASE_TOKEN = object()


class ProjectLockLease:
    """Scope-owned, non-forgeable proof that this process holds the project exclusive lock."""

    def __init__(self, token, prefix, handle, lock_path, dev_ino):
        require(token is _LEASE_TOKEN)
        self._token = token
        self.prefix = prefix
        self._handle = handle
        self.lock_path = lock_path
        self.dev_ino = dev_ino
        self.owner_pid = os.getpid()
        self.active = True

    def verify(self):
        """Fail closed if unlocked, closed, expired, replaced, wrong PID, or drifted."""
        expected_path = pilot_local.directory().with_suffix(".initialized")
        require(
            self._token is _LEASE_TOKEN
            and self.active
            and self.owner_pid == os.getpid()
            and self._handle is not None
            and not self._handle.closed
            and self.lock_path == expected_path
            and not self.lock_path.is_symlink()
        )
        fd_st = os.fstat(self._handle.fileno())
        path_st = self.lock_path.lstat()
        require(
            (fd_st.st_dev, fd_st.st_ino) == self.dev_ino
            and (path_st.st_dev, path_st.st_ino) == self.dev_ino
            and self.prefix.unchanged()
        )
        return True

    def _release(self):
        self.active = False


@contextmanager
def project_lock(prefix=None):
    """Acquire the real OS project exclusive lock once and yield a scoped ProjectLockLease."""
    pfx = prefix if prefix is not None else Prefix(pilot_local.directory())
    lock_path = pfx.first.with_suffix(".initialized")
    expected_path = pilot_local.directory().with_suffix(".initialized")
    require(lock_path == expected_path and not lock_path.is_symlink())
    with exclusive(pfx) as handle:
        fd_st = os.fstat(handle.fileno())
        path_st = lock_path.lstat()
        dev_ino = (fd_st.st_dev, fd_st.st_ino)
        require((path_st.st_dev, path_st.st_ino) == dev_ino)
        lease = ProjectLockLease(_LEASE_TOKEN, pfx, handle, lock_path, dev_ino)
        try:
            lease.verify()
            yield lease
        finally:
            lease._release()


def allowed_4e_path(rel):
    if any(rel.startswith(prefix) for prefix in ALLOWED_4E_PREFIXES):
        return True
    return rel.startswith("docs/P3_4B2C4E_") and rel.endswith(".md")


def allowed_4er_path(rel):
    if any(rel.startswith(prefix) for prefix in ALLOWED_4ER_PREFIXES):
        return True
    return rel.startswith("docs/P3_4B2C4E_R_") and rel.endswith(".md")


def git(*args, cwd=ROOT):
    return (
        subprocess.check_output(
            ["git", *args],
            cwd=cwd,
            stderr=subprocess.DEVNULL,
            env={"PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0"},
        )
        .decode()
        .strip()
    )


def _dir_inventory(folder):
    disk.checked(folder, True)
    marker = disk.marker(folder)
    rows = [
        ("DIR", disk.checked(folder, True), ""),
        (marker.name, disk.checked(marker), sha256(marker.read_bytes()).hexdigest()),
    ]
    for p in sorted(folder.iterdir()):
        rows.append((p.name, disk.checked(p), sha256(p.read_bytes()).hexdigest()))
    return digest(rows)


def _content_inventory(folder):
    disk.checked(folder, True)
    marker = disk.marker(folder)
    rows = [
        (
            marker.name,
            disk.checked(marker)[2],
            sha256(marker.read_bytes()).hexdigest(),
        ),
    ]
    for p in sorted(folder.iterdir()):
        rows.append((p.name, disk.checked(p)[2], sha256(p.read_bytes()).hexdigest()))
    return digest(rows)


def _4dr_checkout_script():
    return """
import json
from hashlib import sha256
from pathlib import Path
from eden.pilot import offline, require
from eden.projection import digest
from tools.eden_dialogue_trial import control as c

with offline():
    head = c.git("rev-parse", "HEAD")
    pin = json.loads(c.pin.read_bytes())
    src = c.sources()
    prot = digest(c.protocol.read_text())
    deps = c.git("rev-parse", c.base + "^{tree}")
    prod = c.production_digests()
    require(
        head == "83d9d9b577b079b0a5e6d856786c8915a983d896"
        and pin["source"] == src
        and pin["rules"] == prot
        and pin["dependencies"] == deps
        and pin["production_digests"] == prod
        and digest(pin) == "33f00d9291ca12a6351a2d1a4886263a9bfacf60b6fb810a0f0f1245025f299e"
        and c.release() == head
    )
    print(json.dumps({
        "commit": head,
        "source": src,
        "review": digest(pin),
        "rules": prot,
        "dependencies": deps,
        "production_digests": prod,
        "old_cli_release_ok": True,
    }, ensure_ascii=False))
"""


def verify_4dr_code_isolated(root=ROOT):
    """Verify immutable 4D-R release code in an isolated read-only checkout at 83d9d9b."""
    with TemporaryDirectory() as tmp:
        target = Path(tmp).resolve() / "release_4dr"
        subprocess.run(
            ["git", "clone", "--shared", "--no-checkout", str(root), str(target)],
            cwd=root,
            check=True,
            capture_output=True,
            env={"PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0"},
        )
        subprocess.run(
            ["git", "checkout", "--detach", RELEASE_4DR],
            cwd=target,
            check=True,
            capture_output=True,
            env={"PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0"},
        )
        env = {
            "PATH": os.defpath,
            "PYTHONPATH": str(target / "eden-server/src"),
            "HOME": os.environ.get("HOME", ""),
            "USER": os.environ.get("USER", ""),
            "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [sys.executable, "-B", "-c", _4dr_checkout_script()],
            cwd=target,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise Failure(f"4D-R isolated code verification failed ({proc.returncode})")
        data = json.loads(proc.stdout)
        for rel, expected_sha in data["production_digests"].items():
            require(sha256((root / rel).read_bytes()).hexdigest() == expected_sha)
        current_pin = json.loads((root / "reports/p34b2c4d-r/design.json").read_bytes())
        require(digest(current_pin) == REVIEW_4DR == data["review"])
        return data


def verify_git_lineage(root=ROOT):
    """Verify exact git ancestry through 4E (630a1bc) and zero protected source drift."""
    head = git("rev-parse", "HEAD", cwd=root)
    require(
        git("rev-parse", BASE_4E + "^", cwd=root) == REPORT_4DR
        and git("rev-parse", REPORT_4DR + "^", cwd=root) == RELEASE_4DR
        and git("rev-parse", RELEASE_4DR + "^", cwd=root) == BASE_4D
        and git("rev-parse", BASE_4D + "^", cwd=root) == REPORT_4C
        and git("rev-parse", REPORT_4C + "^", cwd=root) == RELEASE_4C
        and git("merge-base", BASE_4E, head, cwd=root) == BASE_4E
    )
    report_diff = sorted(
        line
        for line in git(
            "diff", "--name-only", RELEASE_4DR, REPORT_4DR, "--", ".", cwd=root
        ).splitlines()
        if line
    )
    require(report_diff == list(EXPECTED_4DR_DIFF))

    # Original 4E commit (REPORT_4DR..BASE_4E) must only touch original 4E paths
    committed_4e = [
        line
        for line in git(
            "diff", "--name-only", REPORT_4DR, BASE_4E, "--", ".", cwd=root
        ).splitlines()
        if line
    ]
    if not committed_4e or not all(allowed_4e_path(p) for p in committed_4e):
        bad = [p for p in committed_4e if not allowed_4e_path(p)]
        raise Failure(f"disallowed committed paths in 4E baseline: {bad}")

    # 4E-R changes (BASE_4E..HEAD) must ONLY touch allowed 4E-R paths (never original 4E docs/reports!)
    committed_4er = [
        line
        for line in git(
            "diff", "--name-only", BASE_4E, head, "--", ".", cwd=root
        ).splitlines()
        if line
    ]
    if not all(allowed_4er_path(p) for p in committed_4er):
        bad = [p for p in committed_4er if not allowed_4er_path(p)]
        raise Failure(f"disallowed committed paths since 4E baseline: {bad}")

    # Protected sources and original 4E docs/reports must have zero working-tree drift
    protected_roots = (
        "eden-server/src",
        "eden-server/tests",
        "configs",
        "shared",
        "tools/eden_dialogue_trial",
        "tools/eden_effects_trial",
        "tools/eden_action_effects",
        "tools/eden_chat_boundary_audit",
        "tools/eden_encounter_audit",
        "tools/eden_talk_opportunity",
        "tools/eden_target_branch",
        "tools/eden_target_live",
        "tools/eden_target_probe",
        "tools/eden_target_recovery",
        "reports/p34b2c4e",
        "reports/p34b2c4d-r",
        "reports/p34b2c4d",
        "reports/p34b2c4c",
        "docs/P3_4B2C4E_PROTOCOL.md",
        "docs/P3_4B2C4E_VALIDATION.md",
    )
    dirty_protected = git(
        "status", "--porcelain", "-uall", "--", *protected_roots, cwd=root
    )
    if dirty_protected:
        raise Failure(f"protected source drift detected: {dirty_protected}")

    # Confirm original 4E design.json still equals OLD_4E_REVIEW (preserved as 10-cap reference)
    old_4e_pin = json.loads((root / "reports/p34b2c4e/design.json").read_bytes())
    require(digest(old_4e_pin) == OLD_4E_REVIEW)

    try:
        c4d.release()
        old_cli_on_head = "passed"
    except Exception:  # noqa: BLE001
        old_cli_on_head = "blocked_by_head_version_lock"

    return {
        "head": head,
        "base_4e": BASE_4E,
        "report_4dr": REPORT_4DR,
        "release_4dr": RELEASE_4DR,
        "base_4d": BASE_4D,
        "report_4c": REPORT_4C,
        "report_4dr_diff": report_diff,
        "committed_4e_paths_count": len(committed_4e),
        "committed_4er_paths": committed_4er,
        "protected_drift": False,
        "old_4dr_cli_on_head": old_cli_on_head,
    }


def _verify_4dr_ledger_rows(m, events, folder):
    """Independently verify 4D-R manifest, 9-event chain, proof head, slots, and billing."""
    require(
        m["mode"] == "live"
        and m["stage"] == "P3.4B-2C-4D-R"
        and m["release"] == RELEASE_4DR
        and m["review"] == REVIEW_4DR
        and digest(m) == MANIFEST_4DR
        and m["limit"] == j4d.LIMIT
        and m["prior"] == PAST_BEFORE_4DR
        and m["day_prior"] == PAST_BEFORE_4DR
    )
    pin_4dr = json.loads((ROOT / "reports/p34b2c4d-r/design.json").read_bytes())
    require(m["design"] == pin_4dr and digest(pin_4dr) == REVIEW_4DR)

    marker_obj = disk.read(disk.marker(folder))
    require(marker_obj == {"binding": MANIFEST_4DR})

    require(len(events) == 9)
    kinds = [e["kind"] for e in events]
    require(kinds == EXPECTED_4DR_EVENT_KINDS)

    head = digest(m)
    for i, ev in enumerate(events, 1):
        require(ev["index"] == i and ev["prev"] == head)
        head = digest(ev)

    proof = disk.read(folder / "proof")
    require(proof == {"count": 9, "head": head} and head == PROOF_HEAD_4DR)

    batch_ev = events[0]
    require(batch_ev["minute"] == 1300 and batch_ev["actors"] == ["A02", "A03"])
    quotes = batch_ev["quotes"]
    counts = batch_ev["counts"]
    require(counts == [11, 8] and len(quotes) == 2)

    seen_ids = set()
    id_hashes = set()
    receipt_hashes = set()
    peak_total = 0
    timed_total = 0
    fallback_total = 0
    valid_count = 0
    picks_by_actor = {}
    slot_records = []

    for idx, (disp_ev, rec_ev) in enumerate(
        ((events[1], events[2]), (events[3], events[4]))
    ):
        actor = batch_ev["actors"][idx]
        q = quotes[idx]
        count = counts[idx]
        slot = idx + 1
        expected_key = digest([MANIFEST_4DR, batch_ev["binding"], actor, slot])
        require(disp_ev["slot"] == slot and disp_ev["key"] == expected_key)
        require(rec_ev["slot"] == slot)
        start_dt = datetime.fromisoformat(disp_ev["time"])
        end_dt = datetime.fromisoformat(rec_ev["time"])
        require(end_dt >= start_dt and str(start_dt.astimezone(BJ).date()) == m["date"])

        bill = disk.receipt(rec_ev["facts"], q, seen_ids, start_dt, end_dt, count)
        require("error" not in bill and "peak" in bill and "pick" in bill)
        id_hashes.add(rec_ev["facts"]["id_hash"])
        receipt_hashes.add(rec_ev["facts"]["receipt"])
        u = bill["usage"]
        require(
            u["prompt_cache_hit_tokens"] + u["prompt_cache_miss_tokens"]
            == u["prompt_tokens"]
            and u["prompt_tokens"] + u["completion_tokens"] == u["total_tokens"]
        )
        re_peak = price(u, "peak")[0]
        re_timed = price(u, applicable(start_dt, end_dt, holiday=False))[0]
        require(re_peak == bill["peak"] and re_timed == bill["time_estimate"])
        peak_total += re_peak
        timed_total += re_timed
        fallback_total += int(bill["fallback"])
        valid_count += 1
        picks_by_actor[actor] = bill["pick"]
        slot_records.append(
            {
                "slot": slot,
                "actor": actor,
                "pick": bill["pick"],
                "peak_microyuan": re_peak,
                "time_estimate_microyuan": re_timed,
                "reserve_microyuan": q["estimated_cost"],
                "wire_bytes": q["wire_bytes"],
                "fallback": bill["fallback"],
            }
        )

    require(len(id_hashes) == 2 and len(receipt_hashes) == 2)
    require(
        picks_by_actor == {"A02": 6, "A03": 5}
        and peak_total == SETTLED_4DR
        and timed_total == SETTLED_4DR
        and fallback_total == 0
        and valid_count == 2
    )

    adopt_ev = events[5]
    require(
        adopt_ev["binding"] == batch_ev["binding"]
        and adopt_ev["picks"] == {"A02": 6, "A03": 5}
    )
    commit_1300, commit_1301 = events[6], events[7]
    require(commit_1300["minute"] == 1300 and commit_1301["minute"] == 1301)

    stop_ev = events[8]
    require(stop_ev["reason"] == "complete" and stop_ev["result"] == STOP_RESULT_4DR)

    return {
        "manifest_digest": MANIFEST_4DR,
        "review_digest": REVIEW_4DR,
        "release": RELEASE_4DR,
        "date_beijing": m["date"],
        "event_count": 9,
        "event_kinds": kinds,
        "proof_head": head,
        "stop_reason": stop_ev["reason"],
        "stop_result_digest": stop_ev["result"],
        "valid_picks": valid_count,
        "commits": 2,
        "picks": picks_by_actor,
        "distinct_id_hashes": len(id_hashes),
        "distinct_receipt_digests": len(receipt_hashes),
        "peak_microyuan": peak_total,
        "time_estimate_microyuan": timed_total,
        "unknown_risk_microyuan": 0,
        "fallback": fallback_total,
        "slots": slot_records,
        "strict": False,
        "ordinary": False,
    }


@contextmanager
def read_host_evidence(lease):
    """Read-only host evidence access strictly under an already-held ProjectLockLease."""
    require(isinstance(lease, ProjectLockLease))
    lease.verify()

    f3b = c3b.directory()
    f4c = c4c.directory()
    f4d = c4d.directory()
    proof_3br = b4d.h.audit.PROOF

    missing = []
    if c3b.fresh():
        missing.append("3b_ledger")
    if not proof_3br.is_file():
        missing.append("3br_proof")
    if disk.fresh(f4c):
        missing.append("4c_ledger")
    if disk.fresh(f4d) or not (f4d / "proof").is_file():
        missing.append("4d_r_ledger")
    if missing:
        raise Incomplete(f"missing historical evidence: {','.join(missing)}")

    protected_paths = [
        f3b,
        c3b.marker(),
        proof_3br,
        f4c,
        disk.marker(f4c),
        f4d,
        disk.marker(f4d),
    ]
    with guarded(), readonly(protected_paths):
        lease.verify()
        inv_3b_before = j3b.inventory(f3b)
        inv_4c_before = _dir_inventory(f4c)
        inv_4d_before = _dir_inventory(f4d)
        proof_before = (
            j3b.checked(proof_3br),
            sha256(proof_3br.read_bytes()).hexdigest(),
        )
        try:
            yield {
                "f3b": f3b,
                "f4c": f4c,
                "f4d": f4d,
                "proof_3br": proof_3br,
                "inv_3b": inv_3b_before,
                "inv_4c": inv_4c_before,
                "inv_4d": inv_4d_before,
                "content_4c": _content_inventory(f4c),
                "content_4d": _content_inventory(f4d),
                "proof_sha": proof_before[1],
            }
        finally:
            require(
                j3b.inventory(f3b) == inv_3b_before
                and _dir_inventory(f4c) == inv_4c_before
                and _dir_inventory(f4d) == inv_4d_before
                and (
                    j3b.checked(proof_3br),
                    sha256(proof_3br.read_bytes()).hexdigest(),
                )
                == proof_before
            )
            lease.verify()


@contextmanager
def host_evidence_lock(lease=None):
    """Acquire project_lock() once if no lease is supplied, else verify and reuse lease."""
    if lease is not None:
        with read_host_evidence(lease) as host:
            yield host
    else:
        with project_lock() as owned_lease, read_host_evidence(owned_lease) as host:
            yield host


def verify_host_evidence_under_lock(lease, root=ROOT):
    """Fast read-only host evidence & ledger verification using an active ProjectLockLease."""
    require(isinstance(lease, ProjectLockLease))
    lease.verify()
    with offline(), read_host_evidence(lease) as host:
        inv_before_4dr = c4d.inventory()
        pin_4dr = json.loads((root / "reports/p34b2c4d-r/design.json").read_bytes())
        require(inv_before_4dr == pin_4dr["evidence"])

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

        pub_3br = b4d.h.audit.published()
        require(
            pub_3br["recovery_status"] == "recovered_unsealed"
            and pub_3br["original_seal_status"] == "missing"
            and pub_3br["original_seal_verified"] is False
            and pub_3br["official_replay_passed"] is False
        )

        host_digest = digest(
            {
                "inv_before_4dr": inv_before_4dr,
                "inv_4d": host["inv_4d"],
                "content_4d": host["content_4d"],
                "manifest_4dr": MANIFEST_4DR,
                "proof_head_4dr": PROOF_HEAD_4DR,
            }
        )
        return {
            "host_4c": {
                "status": v4c["status"],
                "valid": v4c["valid"],
                "complete_pairs": v4c["complete_pairs"],
                "sealed": v4c["sealed"],
                "risk": v4c["risk"],
                "settled": v4c["settled"],
            },
            "host_4dr": v4d,
            "host_inventory_digest": host_digest,
        }


def verify_history(root=ROOT, *, lease=None):
    """Independent read-only verification binding isolated 4D-R code and host evidence."""
    with offline():
        lineage = verify_git_lineage(root)
        code_4dr = verify_4dr_code_isolated(root)

        if lease is not None:
            host_res = verify_host_evidence_under_lock(lease, root)
        else:
            with project_lock() as owned_lease:
                host_res = verify_host_evidence_under_lock(owned_lease, root)

        code_digest = digest(code_4dr)
        evidence_binding = digest([host_res["host_inventory_digest"], code_digest])

        return {
            "status": "verified",
            "independent_verifier": "passed",
            "old_4dr_cli_on_head": lineage["old_4dr_cli_on_head"],
            "old_4dr_cli_at_release": "passed",
            "evidence_boundary": {
                "local_storage_trust": True,
                "third_party_signature": False,
                "past_scope": "recovered_unsealed",
                "original_seal_status": "missing",
                "original_seal_verified": False,
                "official_replay_passed": False,
                "4dr_seal_scope": "4D-R_single_branch_only",
            },
            "lineage": lineage,
            "code_4dr": code_4dr,
            "host_4c": host_res["host_4c"],
            "host_4dr": host_res["host_4dr"],
            "host_inventory_digest": host_res["host_inventory_digest"],
            "code_evidence_digest": code_digest,
            "evidence_binding": evidence_binding,
            "budget_before_4e": {
                "prior_before_4dr": PAST_BEFORE_4DR,
                "settled_4dr": SETTLED_4DR,
                "prior_4e_total": PAST_4E,
                "estimated_balance": 1000000 - PAST_4E,
                "prior_4dr_hold_reused": False,
            },
        }


def _verify_1301_anchors(day, report_4dr, answers):
    """Validate all handoff anchors at 1301 committed end state."""
    require(
        not answers
        and report_4dr["status"] == "complete"
        and report_4dr["valid"] == 2
        and report_4dr["commits"] == 2
        and report_4dr["strict"] is False
        and report_4dr["ordinary"] is False
        and report_4dr["peak_estimate"] == SETTLED_4DR
        and report_4dr["unknown"] == 0
    )
    tl = report_4dr["timeline"]
    require(
        len(tl) == 2
        and tl[0]["minute"] == 1300
        and tl[0]["choices"] == {"A02": 6, "A03": 5}
        and tl[0]["selected"] == {"A02": "stay", "A03": "bye"}
        and tl[0]["sent"] == "A03"
        and tl[0]["form"] == "bye"
        and tl[0]["audible"] is True
        and tl[1]["minute"] == 1301
        and tl[1]["end"] == ["natural"]
    )
    s = day.e._state
    require(
        s.current_time == 1301
        and s.seed == 1
        and not s.social.chats
        and day.ledger.mode == "TARGET"
        and day.mode == "M"
        and day.g.windows.mode == "fixed"
        and not day.ledger.reunions
    )
    p1, p2, p3 = (s.position(a) for a in ACTORS)
    require(
        p1.location_id == "BEDROOM_A01"
        and p1.destination_id is None
        and p1.current_activity == "rest"
        and p2.location_id == "GARDEN"
        and p2.destination_id is None
        and p2.current_activity == "read"
        and p3.location_id is None
        and p3.destination_id == "LIVING_ROOM"
        and p3.current_activity == "move"
        and not mutual(s, "A02", "A03")
    )

    store = MemoryStore(day.e.store, s)
    priv = day.e.store.private_history(s.run_id)
    utts_1300 = [
        (r["ordinal"], r["owner_id"], json.loads(r["body"]))
        for r in priv
        if r["minute"] == 1300 and r["kind"] == "utterance"
    ]
    require(len(utts_1300) == 1)
    utt_seq, utt_owner, utt_body = utts_1300[0]
    require(
        utt_owner == "A03"
        and utt_body["form"] == "bye"
        and utt_body["target"] == "A02"
        and not utt_body["private"]
        and utt_body["receivers"] == ["A02"]
    )
    p2_key = utt_body["key"]

    a02_recent = store.recent("A02", 1301, limit=8)
    a03_recent = store.recent("A03", 1301, limit=8)
    a02_farewell = [
        (seq, v)
        for seq, v in a02_recent
        if v["minute"] == 1300
        and v["kind"] == "heard"
        and v["knowledge"] == "direct"
        and v["role"] == "listener"
    ]
    a03_farewell = [
        (seq, v)
        for seq, v in a03_recent
        if v["minute"] == 1300
        and v["kind"] == "speech"
        and v["knowledge"] == "experience"
        and v["role"] == "speaker"
    ]
    require(len(a02_farewell) == 1 and len(a03_farewell) == 1)
    a02_seq, a02_view = a02_farewell[0]
    a03_seq, a03_view = a03_farewell[0]

    a02_raw = json.loads(store.entry(a02_seq)["body"])
    a03_raw = json.loads(store.entry(a03_seq)["body"])
    require(
        a02_raw["source"] == utt_seq
        and a03_raw["source"] == utt_seq
        and a02_raw["key"] == p2_key
        and a03_raw["key"] == p2_key
    )

    rel_23 = day.book.lookup("A02", reference("A02", "A03"), 1302, "M")
    rel_32 = day.book.lookup("A03", reference("A03", "A02"), 1302, "M")
    require(
        rel_23["bilateral_chats"] == 0
        and rel_32["bilateral_chats"] == 0
        and rel_23["last_interaction"]
        == {"kind": "speech", "direction": "received", "age_min": 2}
        and rel_32["last_interaction"]
        == {"kind": "speech", "direction": "sent", "age_min": 2}
    )

    return {
        "point_1301": b4d.world.point(day),
        "p2_key": p2_key,
        "utterance_1300_ordinal": utt_seq,
        "farewell_memories": {
            "A02": {
                "ordinal": a02_seq,
                "episode": a02_view["episode"],
                "minute": 1300,
                "kind": "heard",
                "role": "listener",
                "knowledge": "direct",
                "peer": a02_view["peer"],
                "content": a02_view["content"],
                "source_utterance": utt_seq,
                "key": p2_key,
            },
            "A03": {
                "ordinal": a03_seq,
                "episode": a03_view["episode"],
                "minute": 1300,
                "kind": "speech",
                "role": "speaker",
                "knowledge": "experience",
                "peer": a03_view["peer"],
                "content": a03_view["content"],
                "source_utterance": utt_seq,
                "key": p2_key,
            },
        },
        "positions_1301": {
            a: {
                "location_id": s.position(a).location_id,
                "destination_id": s.position(a).destination_id,
                "current_activity": s.position(a).current_activity,
            }
            for a in ACTORS
        },
        "mutual_a02_a03": False,
        "answers_cleared": True,
        "rng_digest": digest(repr(random.getstate())),
        "book_digest": digest(vars(day.book)),
        "ledger_signature": day.ledger.signature(),
        "audit_cutoff": s.audit_sequence,
        "window_state": dict(s.social.window_state or {}),
    }


def handoff(work, *, verify=True, root=ROOT, lease=None):
    """Read-only replay of 4D-R to 1301 and in-place handoff into `work`.

    Historical reading & 1299->1301 replay execute strictly under `offline()` and
    `host_evidence_lock(lease=lease)` (zero nested lock when `lease` is supplied),
    then exit both read-only guards BEFORE invoking `work(day, reset_1301, answers, meta)`.
    """
    hist = verify_history(root, lease=lease) if verify else None

    with TemporaryDirectory() as tmp, b4d.world.runtime():
        with offline(), host_evidence_lock(lease=lease) as host:
            log_1299 = b4d.prefix_only(host["f3b"])
            m4d, events4d = j4d.read(host["f4d"], sealed=True)
            _verify_4dr_ledger_rows(m4d, events4d, host["f4d"])
            f4d = host["f4d"]

            answers = {}
            day = b4d.h.replay.prefix(Path(tmp) / "world", log_1299, answers)
            require(
                not answers
                and log_1299.cursor == len(log_1299.rows)
                and day.e._state.current_time == 1299
                and b4d.world.point(day) == POINT_1299
            )
            with b4d.h.replay.snapshot(day) as reset_1299:
                trial = j4d.Trial(f4d, m4d, lambda: None, replay=True)
                report_4dr = j4d.execute(trial, day, reset_1299, answers)
                require(not answers and day.e._state.current_time == 1301)

            anchors = _verify_1301_anchors(day, report_4dr, answers)

        meta = {
            "history": hist,
            "handoff": anchors,
            "point_1299": POINT_1299,
            "point_1301": anchors["point_1301"],
        }
        with b4d.h.replay.snapshot(day) as reset_1301:
            return work(day, reset_1301, answers, meta)


def verify_two_process_handoff(root=ROOT):
    """Spawn two independent offline Python processes and prove identical 1301 + 1304."""
    script = """
import json
from eden.pilot import offline
from tools.eden_encounter_followup import history, menu, branch
with offline():
    def capture(day, reset, answers, meta):
        first = branch.capture_first_boundary(day, reset, answers, meta["handoff"])
        return {
            "point_1301": meta["point_1301"],
            "first_1304_digest": first["signature"],
            "first_1304_quote": first["quote"],
            "native_matches_minute_by_minute": first["native_matches_minute_by_minute"],
        }
    print(json.dumps(history.handoff(capture, verify=False), ensure_ascii=False))
"""
    env = {
        "PATH": os.defpath,
        "PYTHONPATH": f"{root / 'eden-server/src'}:{root}",
        "HOME": os.environ.get("HOME", ""),
        "USER": os.environ.get("USER", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    outputs = []
    for _ in range(2):
        proc = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise Failure(f"independent handoff process failed: {proc.stderr.strip()}")
        outputs.append(json.loads(proc.stdout))
    require(outputs[0] == outputs[1])
    return {
        "processes": 2,
        "exact_match": True,
        **outputs[0],
    }
