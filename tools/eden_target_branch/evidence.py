"""Sealed evidence is consumed here. Only pre-cut decisions reach the new world."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from eden import deepseek
from eden.p34b2b.budget import STRATEGY
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.history import (
    ROOT,
    guarded,
    read,
    readonly,
    root,
    seals,
)
from tools.eden_target_probe import send
from tools.eden_target_probe.freeze import SEAL, freeze

VERSION = "p34b2c3b-target-v1"
CUT = 1219
END = 1860
LIMIT = 120000
CALLS = 24
PROJECT = 265973
TERMS = {
    "version": VERSION,
    "model": "deepseek-flash",
    "service": send.SERVICE,
    "endpoint": "https://api.deepseek.com/chat/completions",
    "contract": "pick-v1",
    "connect": 4,
    "total": 60,
    "retries": 0,
    "output": 256,
    "pricing": {k: v for k, v in STRATEGY.items() if k not in ("scope", "A")},
    "calls": CALLS,
    "limit": LIMIT,
    "project": 1000000,
    "daily": 1000000,
    "seed": 1,
    "policy": "TARGET",
    "window": "fixed",
    "mode": "M",
    "begin": 1155,
    "cut": CUT,
    "end": END,
    "paid": False,
}


def fingerprint():
    path = Path(__file__).parent
    return digest(
        [
            send.source(),
            {
                str(p.relative_to(path)): sha256(p.read_bytes()).hexdigest()
                for p in sorted(path.rglob("*"))
                if p.is_file()
                and "__pycache__" not in p.parts
                and p.name != ".DS_Store"
            },
            [
                read(ROOT / "reports" / name / "summary.json")
                for name in ("p34b2c1", "p34b2c2", "p34b2c3")
            ],
            TERMS,
        ]
    )


def originals():
    f = send.directory()
    files = [f.with_suffix(".consumed"), *sorted(f.rglob("*"))]
    for p in files:
        send.protect(p, False)
    return digest(
        [
            seals(),
            [
                [p.name, sha256(p.read_bytes()).hexdigest()]
                for p in files
                if p.is_file()
            ],
        ]
    )


@contextmanager
def isolated():
    f = send.directory()
    with guarded(), readonly([f, f.with_suffix(".consumed")]):
        before = originals()
        try:
            yield
        finally:
            require(originals() == before)


def checkpoint():
    cp = read(root("B") / "checkpoint.json")
    require(
        cp["binding"]
        == "d66dee4338177f4d1afcea8d93bcd42de20ca2aab2cf46f14cd70e8a497e1f75"
        == digest({k: v for k, v in cp.items() if k != "binding"})
    )
    return cp


def prefix():
    cp = checkpoint()
    return {
        k: cp[k] for k in ("ids", "branch", "condition", "scope", "level", "mode")
    } | {
        "commands": [x for x in cp["commands"] if x[1].get("target", 0) < CUT],
        "decisions": [x for x in cp["decisions"] if x["minute"] < CUT],
    }


def verify_history():
    samples = freeze()
    require(seals() == SEAL and send.verified(send.manifest(samples, False), samples))
    a = send.replay(send.directory(), samples, False)
    require(
        a["complete"]
        and a["dispatches"] == 6
        and not a["pending"]
        and [x[1] for x in a["sequence"]] == [1, 2, 2, 2, 1, 1]
        and a["peak"] == 4696
        and 261277 + a["peak"] == PROJECT
        and a["remaining"] == 734027
    )
    require(
        deepseek.URL == TERMS["endpoint"]
        and deepseek.MODEL == TERMS["model"]
        and deepseek.CONTRACT == TERMS["contract"]
    )
    return samples["B"]
