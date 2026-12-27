"""Version-pinned, offline-only evidence views."""

import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import pilot_local
from ..p34a_route import ROOT
from ..pilot import offline, require
from ..projection import digest

OLD = "fee0a9b0d8d666f1a7fb336892f1e81637ffa4e7"
BASE = "eead79ebde2fee0240f9ac4ea87ec7f0b1be4370"
STAGES = [
    "flash-stage",
    "p33-v1",
    "p33b-v1",
    "p33br-v1",
    "p34a-v1",
    "p34a2-v1",
    "p34a3-v1-A",
    "p34a3-v1-B",
    "p34b1-v1",
    "p34b2-v1-A",
    "p34b2-v1-B",
    "p34b2a-v1",
]
SCRIPTS = {"eden_people_acceptance.sh", "run_eden_people_local.zsh"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def sources():
    def files(version):
        return {
            name: info
            for line in git(
                "ls-tree",
                "-r",
                version,
                "eden-server",
                "scripts",
                "configs",
                "shared",
                "reports",
                "pytest.ini",
            )
            .decode()
            .splitlines()
            for info, name in [line.split("\t")]
        }

    old, new = files(OLD), files(BASE)
    require(
        old.items() <= new.items()
        and all("p34b2a" in p for p in new.keys() - old.keys())
    )
    for name, info in new.items():
        p = ROOT / name
        require(
            p.is_file()
            and not p.is_symlink()
            and os.access(p, os.X_OK) == info.startswith("100755")
        )
    require(
        git("hash-object", "--", *new).decode().splitlines()
        == [v.split()[-1] for v in new.values()]
    )
    for folder in ("scripts", "eden-server/src/eden"):
        for p in (ROOT / folder).rglob("*"):
            if {"__pycache__", ".ruff_cache"}.intersection(p.parts):
                continue
            require(not p.is_symlink())
            if p.is_dir() or p.name == ".DS_Store":
                continue
            require(
                str(p.relative_to(ROOT)) in new
                or p.parent == Path(__file__).parent
                or (p.parent == ROOT / "scripts" and p.name in SCRIPTS)
            )
    return digest(new)


def inventory(home, copy=None):
    rows = {}

    def visit(p):
        require(not p.is_symlink() and p.stat().st_uid == os.getuid())
        rel = p.relative_to(home)
        if p.name == ".DS_Store" and (
            str(rel.parent) in (".eden-p34a2-v1", ".eden-p34b2a-v1")
            or (len(rel.parts) == 3 and rel.parts[0] == ".eden-p34a2-v1")
        ):
            require(p.is_file() and p.stat().st_nlink == 1)
            return
        if p.is_dir():
            require(not p.stat().st_mode & 0o077)
        dest = copy / rel if copy else None
        if p.is_dir():
            rows[str(rel)] = "dir"
            if dest:
                dest.mkdir(mode=0o700)
            for child in p.iterdir():
                visit(child)
        else:
            require(p.is_file())
            rows[str(rel)] = sha256(p.read_bytes()).hexdigest()
            if dest:
                shutil.copy2(p, dest)

    for name in STAGES:
        root = home / (".eden-" + name)
        visit(root)
        for suffix in (".initialized", ".consumed"):
            marker = root.with_suffix(suffix)
            if os.path.lexists(marker):
                visit(marker)
    return digest(rows)


SEAL = "171da1fd1a5f70eb4b109ff18f6435b469b8a36d7e8846ab955436038189bbf7"


@contextmanager
def view():
    home = pilot_local.directory().parent
    with offline(), TemporaryDirectory() as tmp:
        target = Path(tmp)
        require(sources() and inventory(home, target) == SEAL == inventory(target))
        try:
            with patch.object(
                pilot_local, "directory", lambda: target / ".eden-flash-stage"
            ):
                yield target
        finally:
            require(inventory(home) == SEAL == inventory(target) and sources())


def versioned(version, *, acceptance=False):
    require(version in (OLD, BASE) and (not acceptance or version == BASE))
    with view() as home:
        work = home / "tree"
        work.mkdir()
        env = dict(
            {k: os.environ[k] for k in ("PATH", "LANG") if k in os.environ},
            GIT_DIR=git("rev-parse", "--absolute-git-dir").decode().strip(),
            GIT_WORK_TREE=str(work),
            GIT_INDEX_FILE=str(home / "index"),
            TMPDIR=str(home),
            HOME=str(home),
        )

        def run(*cmd):
            subprocess.run(cmd, cwd=work, env=env, check=True)

        run("git", "read-tree", version)
        run("git", "checkout-index", "--all")
        # Old zsh launchers replace PYTHONPATH. Inject only the private
        # evidence root in this disposable interpreter shim.
        bin = work / ".venv/bin"
        bin.mkdir(parents=True)
        (bin / "ruff").symlink_to(ROOT / ".venv/bin/ruff")
        (home / "sitecustomize.py").write_text(
            "from pathlib import Path\nfrom eden import pilot_local\npilot_local.directory=lambda:Path(__file__).parent/'.eden-flash-stage'\n"
        )
        exe = bin / "python"
        exe.write_text(
            f'#!/bin/bash\nexport PYTHONPATH="$TMPDIR:$PYTHONPATH"\nexec "{sys.executable}" "$@"\n'
        )
        exe.chmod(0o700)
        if acceptance:
            run("bash", "scripts/p34b2a_acceptance.sh")
        script = "run_p34b2_local.zsh" if version == OLD else "run_p34b2a_local.zsh"
        run("./scripts/" + script, "--replay")


def verified(tmp):
    from ..p33br_audit import Prefix
    from ..p34a2_budget import read
    from ..p34b2a.experiment import pair, root
    from ..p34b2a.history import diagnose, history

    with view():
        h = diagnose(tmp, Prefix(pilot_local.directory()))
        f = root()
        m = read(f / "manifest.json")
        require(
            m["source"] == "真实"
            and digest(m) == read(f.with_suffix(".consumed"))
            and h == m["history"]
            and h["cut"] == 1135
        )
        result = pair(f, m, None, replay=True)
        require(result == read(f / "comparison.json"))
        costs = list(result["费用"].values())
        require(all(not x["unknown"] and not x["held"] for x in costs))
        spent = sum(x["estimated"] for x in costs)
        return (
            history(),
            [read(f / g / "checkpoint.json") for g in ("G0", "G1")],
            {
                "cut": h["cut"],
                "prefix": h["prefix"],
                "world": h["world"],
                "project": h["project"] + spent,
                "available": h["available"] - spent,
                "seal": SEAL,
            },
        )


if __name__ == "__main__":
    versioned(OLD)
    versioned(BASE, acceptance=True)
