"""Verify the untouched B-2 capsule including its original scripts glob."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import pilot_local
from ..p33br_audit import Prefix
from ..p34a2_budget import read
from ..p34a_route import ROOT
from ..p34a_run import save
from ..p34b1.run import runtime
from ..p34b2 import budget
from ..p34b2.__main__ import inspect, stamp
from ..p34b2.history import audit, fingerprint
from ..pilot import require
from ..projection import digest
from .engine import Day
from .regression import history
from .report import historical
from .reproduce import reproduce

SCRIPTS = {"p34b2a_acceptance.sh", "run_p34b2a_local.zsh"}


def seals(prefix):
    return digest([fingerprint(prefix), stamp("A"), stamp("B")])


def verify(path, prefix):
    before = seals(prefix)
    h, x = audit(path, prefix)
    peer = None
    prior = [0, 0]
    bills = {}
    parts = sorted(
        budget.CAP,
        key=lambda p: read(budget.root(p) / "manifest.json")["peer"] is not None,
    )
    with TemporaryDirectory() as tmp:
        # The old *p34b2* glob includes the new entrypoints. Recreate its
        # exact file set, leaving every byte of the old verifier unchanged.
        target = Path(tmp) / "scripts"
        target.mkdir()
        for src in (ROOT / "scripts").glob("*p34b2*"):
            if src.name not in SCRIPTS:
                (target / src.name).write_bytes(src.read_bytes())
        with patch.object(budget, "ROOT", Path(tmp)):
            for part in parts:
                m = read(budget.root(part) / "manifest.json")
                require(m["prior"] == prior and m["peer"] == peer)
                v = inspect(part, h, x)
                cost = v["cost"]
                require(
                    v["safe"]
                    and not v["ledger_ahead"]
                    and not cost["held"]
                    and not cost["unknown"]
                    and [cost["attempts"], cost["estimated"]]
                    == {"A": [27, 13528], "B": [13, 7069]}[part]
                )
                bills[part] = cost
                prior = [prior[0] + cost["attempts"], prior[1] + cost["estimated"]]
                peer = stamp(part)
    require(before == seals(prefix) and h["project"] + prior[1] == 235676)
    return {
        "seal": before,
        "project": 235676,
        "available": min(764324, h["available"] - prior[1]),
        "order": parts,
        "bills": bills,
    }


def diagnose(path, prefix=None):
    prefix = prefix or Prefix(pilot_local.directory())
    h = verify(path, prefix)
    old = reproduce()
    save(path / "before.json", {str(k): v for k, v in old.items()})
    record = history()
    with runtime():
        for end in (500, 725):
            test = Day(path / f"direct-{end}", record)
            test.execute("advance", target=end)
            got = (
                test.g.people["A01"].snapshot()["values"]
                if end == 500
                else {x["actor"]: x["fields"] for x in test.g.trace[-1]["outbound"]}
            )
            require(got == old["True", end] and got != old["False", end])
    cut = max(x["minute"] for x in record["inner"] if x["minute"] < 1155)
    with runtime():
        d = Day(path / "diagnose", record)
        d.execute("advance", target=cut)
        h.update(cut=cut, prefix=d.signature(), world=d.points[-1][1])
        d.execute("advance", target=1860)
        d.finish()
        require(len(d.g.trace) == len(record["inner"]))
        for row, saved in zip(d.g.trace, record["inner"], strict=True):
            require(all(row[k] == v for k, v in saved.items()))
        r = historical(d)
        require(len(r["检查"]) == 6)
        save(path / "history.json", r)
        save(path / "evidence.json", h)
    return h
