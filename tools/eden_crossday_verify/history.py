"""Read-only verification of sealed 4E-R evidence and trusted 1860 handoff extraction."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eden.decisions import reference
from eden.memory import MemoryStore
from eden.p34a_route import ACTORS
from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_effects_trial import control as c4c
from tools.eden_effects_trial import ledger as disk
from tools.eden_encounter_audit.history import guarded, readonly
from tools.eden_encounter_followup import control as c4e
from tools.eden_encounter_followup import history as h4e
from tools.eden_encounter_followup import journal as j4e
from tools.eden_talk_opportunity.state import mutual

ROOT = Path(__file__).resolve().parents[2]

REPORT_4ER = "4bc3c0789ffa277f5b4e485881cfdaa2228d7a2d"
RELEASE_4ER = "e6f46f65dba0f952c45b3ef3fe7f845d9dc70d1b"
BASE_4E = h4e.BASE_4E

REVIEW_4ER = "c4dbb939f3373adf8bea102d77a04014043faeacc2d1984021aaac64e6f218bd"
MANIFEST_4ER = "531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01"
PROOF_HEAD_4ER = "77ebbc4cc2e8fc961baaf5ad9d7c7cb182f415ab00618809c599418b339e34cc"
STOP_RESULT_4ER = "c234e02f264ff49e1ddcadca77841b6c07b82546003d5c759c4582e163351e6e"
EXPECTED_4ER_EVENT_COUNT = 23

PRIOR_BEFORE_4ER = 287623
SETTLED_4ER = 1944
PRIOR_5A_PROJECT_PEAK = PRIOR_BEFORE_4ER + SETTLED_4ER  # 289567
PROJECT_LIMIT = 1000000
PROJECT_REMAINING = PROJECT_LIMIT - PRIOR_5A_PROJECT_PEAK  # 710433

EXPECTED_4ER_REPORT_DIFF = (
    "docs/P3_4B2C4E_R_LIVE_REPORT.md",
    "reports/p34b2c4e-r/live_summary.json",
)
ALLOWED_5A_PREFIXES = (
    "tools/eden_crossday_verify/",
    "reports/p34b2c5a/",
)


class Blocked(RuntimeError):
    """Raised when sealed historical evidence is missing, tampered, or unverifiable."""

    def __init__(self, reason, missing=None):
        super().__init__(reason)
        self.reason = reason
        self.missing = list(missing or [])


@contextmanager
def key_sentinel():
    """Forbid any real API key read or credential environment access during 5A."""
    calls = []

    def deny_key(*args, **kwargs):
        calls.append("c4c.key")
        raise PermissionError("5A forbids reading real API keys")

    with (
        patch.object(c4c, "key", deny_key),
        patch.dict(os.environ, {}, clear=False),
    ):
        yield calls


def allowed_5a_path(rel):
    if any(rel.startswith(prefix) for prefix in ALLOWED_5A_PREFIXES):
        return True
    return rel.startswith("docs/P3_4B2C5A_") and rel.endswith(".md")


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


def _private_inventory(folder: Path):
    disk.checked(folder, True)
    marker = disk.marker(folder)
    rows = [
        ("DIR", disk.checked(folder, True), ""),
        (marker.name, disk.checked(marker), sha256(marker.read_bytes()).hexdigest()),
    ]
    for p in sorted(folder.iterdir()):
        rows.append((p.name, disk.checked(p), sha256(p.read_bytes()).hexdigest()))
    return digest(rows)


def verify_git_lineage(root=ROOT):
    """Verify git lineage through 4E-R report commit and ensure 5A only touches 5A paths."""
    head = git("rev-parse", "HEAD", cwd=root)
    require(
        git("rev-parse", REPORT_4ER + "^", cwd=root) == RELEASE_4ER
        and git("rev-parse", RELEASE_4ER + "^", cwd=root) == BASE_4E
        and git("merge-base", REPORT_4ER, head, cwd=root) == REPORT_4ER
    )
    report_diff = sorted(
        line
        for line in git(
            "diff", "--name-only", RELEASE_4ER, REPORT_4ER, "--", ".", cwd=root
        ).splitlines()
        if line
    )
    require(report_diff == list(EXPECTED_4ER_REPORT_DIFF))
    committed_5a = [
        line
        for line in git(
            "diff", "--name-only", REPORT_4ER, head, "--", ".", cwd=root
        ).splitlines()
        if line
    ]
    if not all(allowed_5a_path(p) for p in committed_5a):
        bad = [p for p in committed_5a if not allowed_5a_path(p)]
        raise Blocked(f"disallowed_paths_since_4er_report:{bad}", missing=bad)
    return {
        "head": head,
        "report_4er": REPORT_4ER,
        "release_4er": RELEASE_4ER,
        "base_4e": BASE_4E,
        "committed_5a_paths": committed_5a,
        "protected_4er_unchanged": True,
    }


def verify_4er_isolated_checkout(root=ROOT):
    """Run unmodified 4E-R `control.verify()` in an isolated read-only checkout at REPORT_4ER."""
    real_proof = Path(root).resolve() / "data/p34b2c3b-r-private/observation.json"
    if not real_proof.is_file():
        raise Blocked(
            "missing_3br_proof_for_isolated_4er_verify", missing=["3br_proof"]
        )
    with TemporaryDirectory() as tmp:
        target = Path(tmp).resolve() / "report_4er"
        subprocess.run(
            ["git", "clone", "--shared", "--no-checkout", str(root), str(target)],
            cwd=root,
            check=True,
            capture_output=True,
            env={"PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0"},
        )
        subprocess.run(
            ["git", "checkout", "--detach", REPORT_4ER],
            cwd=target,
            check=True,
            capture_output=True,
            env={"PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0"},
        )
        script = f"""
import json
from pathlib import Path
from tools.eden_chat_boundary_audit import audit
from tools.eden_encounter_followup import control
audit.PROOF = Path({str(real_proof)!r})
print(json.dumps(control.verify(), ensure_ascii=False))
"""
        env = {
            "PATH": os.defpath,
            "PYTHONPATH": f"{target / 'eden-server/src'}:{target}",
            "HOME": os.environ.get("HOME", ""),
            "USER": os.environ.get("USER", ""),
            "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=target,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise Blocked(
                f"isolated_4er_verify_failed:{proc.returncode}",
                missing=["4er_isolated_verify"],
            )
        report = json.loads(proc.stdout)
        require(
            report.get("status") == "complete"
            and report.get("real") is True
            and report.get("sealed") is True
            and report.get("no_resume") is True
            and report.get("last_committed_minute") == 1860
            and report.get("commits") == 18
            and report.get("valid") == 1
        )
        return report


def _check_4er_folder_and_seal(folder: Path):
    """Validate sealed 4E-R ledger files, chain, marker, and proof without writing."""
    missing = []
    if not folder.is_dir():
        missing.append("4er_private_dir")
    if not disk.marker(folder).is_file():
        missing.append("4er_consumed_marker")
    if not (folder / "hold").is_file():
        missing.append("4er_hold")
    if not (folder / "proof").is_file():
        missing.append("4er_proof")
    if missing:
        raise Blocked("missing_4er_sealed_originals", missing=missing)
    try:
        m, events = j4e.read(folder, sealed=True)
    except Exception as exc:
        raise Blocked(
            f"4er_seal_verification_failed:{exc}", missing=["4er_seal"]
        ) from exc

    manifest_digest = digest(m)
    proof = disk.read(folder / "proof")
    if (
        m.get("mode") != "live"
        or m.get("stage") != "P3.4B-2C-4E-R"
        or m.get("release") != RELEASE_4ER
        or m.get("review") != REVIEW_4ER
        or manifest_digest != MANIFEST_4ER
        or len(events) != EXPECTED_4ER_EVENT_COUNT
        or proof != {"count": EXPECTED_4ER_EVENT_COUNT, "head": PROOF_HEAD_4ER}
        or events[-1].get("kind") != "stop"
        or events[-1].get("result") != STOP_RESULT_4ER
    ):
        raise Blocked("4er_seal_digest_mismatch", missing=["4er_seal_binding"])
    return m, events, manifest_digest, proof


def _verify_1860_anchors(day, report_4er, handoff_1301):
    """Verify 1860 authoritative terminal state anchors against 4E-R sealed replay."""
    s = day.e._state
    require(
        report_4er["status"] == "complete"
        and report_4er["real"] is True
        and report_4er["sealed"] is True
        and report_4er["no_resume"] is True
        and report_4er["complete_window"] is True
        and report_4er["observation_incomplete"] is False
        and report_4er["commits"] == 18
        and report_4er["valid"] == 1
        and report_4er["batches"] == 1
        and report_4er["attempts"] == 1
        and report_4er["last_committed_minute"] == 1860
        and report_4er["peak_estimate"] == SETTLED_4ER
        and report_4er["project_after"] == PRIOR_5A_PROJECT_PEAK
        and report_4er["project_remaining"] == PROJECT_REMAINING
        and len(report_4er["model_decisions"]) == 1
        and report_4er["model_decisions"][0]["minute"] == 1304
        and report_4er["model_decisions"][0]["actor"] == "A02"
        and report_4er["model_decisions"][0]["pick"] == 3
        and report_4er["model_decisions"][0]["choice"] == "continue"
    )
    require(
        s.current_time == 1860
        and s.simulation_status == "finished"
        and s.seed == 1
        and not s.social.chats
        and not s.social.meetings
        and not s.social.pending
        and day.ledger.mode == "TARGET"
        and day.mode == "M"
        and day.g.windows.mode == "fixed"
        and not day.ledger.reunions
    )
    p1, p2, p3 = (s.position(a) for a in ACTORS)
    require(
        p1.location_id == "BEDROOM_A01"
        and p1.destination_id is None
        and p1.current_activity == "alone"
        and p2.location_id == "BEDROOM_A02"
        and p2.destination_id is None
        and p2.current_activity == "alone"
        and p3.location_id == "KITCHEN_DINING"
        and p3.destination_id is None
        and p3.current_activity == "eat"
        and not mutual(s, "A02", "A03")
    )

    store = MemoryStore(day.e.store, s)
    fw = handoff_1301["farewell_memories"]
    fw_1860 = {}
    for a in ("A02", "A03"):
        rec = store.recent(a, 1860, limit=8)
        raw = store.entry(fw[a]["ordinal"])
        require(raw is not None)
        rank = next(
            (idx + 1 for idx, (seq, _) in enumerate(rec) if seq == fw[a]["ordinal"]),
            None,
        )
        require(rank is not None)
        fw_1860[a] = {
            "ordinal": fw[a]["ordinal"],
            "source_utterance": fw[a]["source_utterance"],
            "minute": 1300,
            "kind": fw[a]["kind"],
            "role": fw[a]["role"],
            "knowledge": fw[a]["knowledge"],
            "raw_episode_present": True,
            "in_recent_8": True,
            "recent_8_rank": rank,
            "recent_8_count": len(rec),
        }

    # Cross-check public live_summary.json (cross-check only, never used to build world)
    pub = json.loads((ROOT / "reports/p34b2c4e-r/live_summary.json").read_bytes())
    require(
        pub["manifest_digest"] == MANIFEST_4ER
        and pub["release"] == RELEASE_4ER
        and pub["review"] == REVIEW_4ER
        and pub["audit"]["proof_head"] == PROOF_HEAD_4ER
        and pub["audit"]["stop_result_digest"] == STOP_RESULT_4ER
        and pub["accounting"]["peak_estimate_microyuan"] == SETTLED_4ER
        and pub["accounting"]["project_after_peak_microyuan"] == PRIOR_5A_PROJECT_PEAK
        and pub["timeline"] == report_4er["timeline"]
    )

    return {
        "current_time": 1860,
        "simulation_status": s.simulation_status,
        "world_version": s.world_version,
        "event_sequence": s.event_sequence,
        "audit_sequence": s.audit_sequence,
        "next_save": s.next_save,
        "config_digest": s.config_digest,
        "positions_1860": {
            a: {
                "location_id": s.position(a).location_id,
                "destination_id": s.position(a).destination_id,
                "current_activity": s.position(a).current_activity,
                "energy": round(s.position(a).energy, 4),
                "hunger": round(s.position(a).hunger, 4),
                "available_at": s.residents[a].runtime.available_at,
                "plan_version": s.routines[a].plan.version
                if s.routines[a].plan
                else None,
            }
            for a in ACTORS
        },
        "pending_events_1860": [
            {
                "minute": e.scheduled_minute,
                "type": e.event_type,
                "actor": e.actor_id,
                "target": e.target_id,
                "location": e.location_id,
                "priority": e.priority,
            }
            for e in s.pending_events
        ],
        "farewell_1860": fw_1860,
        "book_a02_a03_1861": day.book.lookup("A02", reference("A02", "A03"), 1861, "M"),
        "book_a03_a02_1861": day.book.lookup("A03", reference("A03", "A02"), 1861, "M"),
        "public_cross_check_passed": True,
    }


def verify_and_extract_1860(
    work=None,
    *,
    root=ROOT,
    folder_4er=None,
    run_isolated_checkout=True,
):
    """Verify sealed 4E-R evidence under offline + readonly + project_lock and hand off 1860."""
    lineage = verify_git_lineage(root)
    f4e = Path(folder_4er) if folder_4er is not None else c4e.directory()

    with offline(), guarded(), key_sentinel() as key_calls:
        with readonly([f4e, disk.marker(f4e)]), h4e.project_lock() as lease:
            m4e, events4e, manifest_digest, proof = _check_4er_folder_and_seal(f4e)
            inv_4er_before = _private_inventory(f4e)
            host_before = h4e.verify_host_evidence_under_lock(lease, root)

            def _replay_4er(day, reset_1301, answers, meta):
                trial = j4e.Trial(f4e, m4e, lambda: None, replay=True)
                report_4er = j4e.execute(
                    trial, day, reset_1301, answers, meta["handoff"]
                )
                require(j4e.read(f4e, sealed=True) == (m4e, events4e))
                anchors_1860 = _verify_1860_anchors(day, report_4er, meta["handoff"])
                handoff_clean = {
                    k: v for k, v in meta["handoff"].items() if k != "rng_digest"
                }
                extracted = {
                    "lineage": lineage,
                    "manifest_digest": manifest_digest,
                    "proof": proof,
                    "event_count": len(events4e),
                    "stop_result_digest": events4e[-1]["result"],
                    "report_4er_digest": digest(report_4er),
                    "point_1301": meta["point_1301"],
                    "handoff_1301": handoff_clean,
                    "anchors_1860": anchors_1860,
                    "past_scope": "recovered_unsealed",
                    "original_seal_status": "missing",
                    "original_seal_verified": False,
                    "official_replay_passed": False,
                    "key_reads": len(key_calls),
                }
                if work is not None:
                    extracted["work_result"] = work(
                        day, report_4er, meta["handoff"], anchors_1860
                    )
                return extracted, report_4er

            extracted, report_4er = h4e.handoff(
                _replay_4er, verify=False, root=root, lease=lease
            )

            inv_4er_after = _private_inventory(f4e)
            host_after = h4e.verify_host_evidence_under_lock(lease, root)
            require(inv_4er_before == inv_4er_after)
            require(
                host_before["host_inventory_digest"]
                == host_after["host_inventory_digest"]
            )
            extracted["inventory_4er_digest"] = inv_4er_after
            extracted["inventory_4er_unchanged"] = True
            extracted["host_inventory_digest"] = host_after["host_inventory_digest"]
            extracted["host_inventory_unchanged"] = True

        # Run unmodified 4E-R `--verify` in isolated checkout AFTER releasing project lock
        if run_isolated_checkout:
            iso_report = verify_4er_isolated_checkout(root)
            require(iso_report == report_4er)
            extracted["isolated_4er_verify_passed"] = True
            extracted["isolated_4er_verify_matches_inproc"] = True
        else:
            extracted["isolated_4er_verify_passed"] = None
            extracted["isolated_4er_verify_matches_inproc"] = None

        require(not key_calls)
        return extracted
