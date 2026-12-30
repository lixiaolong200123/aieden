"""Offline read-only verification against the immutable 77079c5 baseline checkout."""

import json
import os
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.pilot import require

BASELINE = "77079c548b3968f5efbc652e7a6b4a37a88b6d9f"
PRIOR_BASE = "86118aa1dfe6a6b2fa56cf46f1cca9beb6e554a5"
OLD_REVIEW = "69e6f114e0588c2c77865eabbfeadb3801ae338b839eea8d10e1a83573917935"

_PRIVACY_SCRIPT = """
import json
from eden.pilot import offline
from tools.eden_dialogue_trial import privacy
with offline():
    print(json.dumps({
        "private_relay_to_public": privacy.whisper_in_public(),
        "dispatch": False,
    }))
"""

_HANDOFF_SCRIPT = """
import json
from hashlib import sha256
from eden.pilot import offline, require
from eden.projection import digest
from tools.eden_dialogue_trial import branch as b
from tools.eden_dialogue_trial import control as c
from tools.eden_dialogue_trial import privacy

with offline():
    opening = c.preflight()
    baseline_privacy = {
        "private_relay_to_public": privacy.whisper_in_public(),
        "dispatch": False,
    }
    def capture(day, reset, answers):
        reset()
        require(not answers and day.e._state.current_time == 1299)
        return b.world.point(day)
    with b.h.audit.j.locked() as (folder, inv_3br):
        point_1299 = c.start(folder, capture)
    f4c = c.prior.directory()
    evidence_content = digest([
        c.prior.old.originals(),
        inv_3br,
        sha256(b.h.audit.PROOF.read_bytes()).hexdigest(),
        [
            (x.name, c.disk.checked(x)[2], sha256(x.read_bytes()).hexdigest())
            for x in [c.disk.marker(f4c), *sorted(f4c.iterdir())]
        ],
    ])
    design = json.loads(c.pin.read_bytes())
    v4c = c.prior.verify()
    print(json.dumps({
        "baseline_commit": c.git("rev-parse", "HEAD"),
        "baseline_source": design["source"],
        "baseline_review": digest(design),
        "baseline_privacy": baseline_privacy,
        "evidence_content": evidence_content,
        "inventory_3br": inv_3br,
        "opening": opening,
        "point_1299": point_1299,
        "verified_4c": {
            "status": v4c["status"],
            "valid": v4c["valid"],
            "complete_pairs": v4c["complete_pairs"],
            "sealed": v4c["sealed"],
            "risk": v4c["risk"],
            "settled": v4c["settled"],
        },
        "past_scope": b.h.audit.published()["recovery_status"],
    }, ensure_ascii=False))
"""


def _git(root, *args):
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env={"PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0"},
    )


def _checkout(root, tmp_dir, commit=BASELINE, copy_proof=False):
    target = Path(tmp_dir).resolve() / "baseline"
    _git(root, "clone", "--shared", "--no-checkout", str(root), str(target))
    _git(target, "checkout", "--detach", commit)
    actual = _git(target, "rev-parse", "HEAD").stdout.decode().strip()
    require(actual == commit)
    if copy_proof:
        src = Path(root) / "data" / "p34b2c3b-r-private"
        obs = src / "observation.json"
        if not obs.is_file():
            raise FileNotFoundError(obs)
        dst = target / "data" / "p34b2c3b-r-private"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.mkdir(mode=0o700)
        shutil.copyfile(obs, dst / "observation.json")
        os.chmod(dst / "observation.json", 0o600)
        require(
            sha256((dst / "observation.json").read_bytes()).hexdigest()
            == sha256(obs.read_bytes()).hexdigest()
        )
        # Historical 3B-3 source seal hashed existing local ignored .ruff_cache dirs;
        # mirror them read-only into the disposable checkout without touching old tools.
        for rel in (
            "eden-server/src/eden/.ruff_cache",
            "eden-server/src/eden/p34b2/.ruff_cache",
        ):
            cache_src = Path(root) / rel
            if cache_src.is_dir():
                shutil.copytree(cache_src, target / rel)
    return target


def _run_in(checkout, script):
    env = {
        "PATH": os.defpath,
        "PYTHONPATH": str(checkout / "eden-server/src"),
        "HOME": os.environ.get("HOME", ""),
        "USER": os.environ.get("USER", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        if "Incomplete" in proc.stderr or "FileNotFoundError" in proc.stderr:
            raise FileNotFoundError("baseline historical input unavailable")
        raise RuntimeError(f"baseline subprocess failed ({proc.returncode})")
    return json.loads(proc.stdout)


def baseline_privacy(root, commit=BASELINE):
    """Run baseline 77079c5 --privacy in an isolated read-only checkout and interpreter."""
    with TemporaryDirectory() as tmp:
        checkout = _checkout(root, tmp, commit=commit, copy_proof=False)
        out = _run_in(checkout, _PRIVACY_SCRIPT)
        require(out["private_relay_to_public"] is True and out["dispatch"] is False)
        return {
            "baseline_commit": commit,
            "baseline_private_relay_to_public": out["private_relay_to_public"],
            "baseline_dispatch": out["dispatch"],
        }


def baseline_handoff(root, commit=BASELINE):
    """Verify historical 3B-R/4A/4B/4C on baseline 77079c5 and return pure-JSON handoff."""
    with TemporaryDirectory() as tmp:
        checkout = _checkout(root, tmp, commit=commit, copy_proof=True)
        data = _run_in(checkout, _HANDOFF_SCRIPT)
        require(
            data["baseline_commit"] == commit
            and data["baseline_review"] == OLD_REVIEW
            and data["baseline_privacy"]
            == {"private_relay_to_public": True, "dispatch": False}
            and data["verified_4c"]["status"] == "complete"
            and data["verified_4c"]["valid"] == 12
            and data["verified_4c"]["complete_pairs"] == 6
            and data["verified_4c"]["sealed"] is True
            and data["verified_4c"]["risk"] == 0
            and data["verified_4c"]["settled"] == 5560
            and data["past_scope"] == "recovered_unsealed"
        )
        return data
