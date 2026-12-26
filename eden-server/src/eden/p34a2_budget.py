"""One four-world authorization, independent immutable group ceilings."""

import json
import os
from contextlib import closing
from hashlib import sha256
from random import Random

from . import p34a, pilot_local
from .flash_budget import contract, estimate
from .p33_budget import readonly
from .p33br_audit import DB, protect, receipts
from .p33br_budget import today
from .p34a2_route import GROUPS, ORDER
from .p34a_budget import Dynamic, Policy, history, manifest
from .p34a_route import config
from .pilot import require
from .projection import digest
from .world import Draft, create

VERSION = "p34a2-v1"
PRIOR = "90ad24552d78d17fb1e142b843713e60f91aae4d50ef2b79fad1d7a226c47065"


def root():
    return pilot_local.directory().with_name(".eden-" + VERSION)


def read(p):
    return json.loads(p.read_text())


def terms():
    c = config()
    s = create(c)
    Draft(s, c).emit("WORLD_CREATED", control=True)
    order = list(GROUPS)
    Random(3402).shuffle(order)
    return manifest() | {
        "stage": VERSION,
        "conditions": {k: list(v) for k, v in GROUPS.items()},
        "initial": digest(s.model_dump(exclude={"run_id", "world_id"})),
        "scheduling_seed": 3402,
        "order": order,
        "group_order": ORDER,
        "calls": 96,
        "target": 400000,
        "group_calls": 24,
        "group_limit": 100000,
        "daily": 1000000,
        "metrics": "F=committed face incl join; face/F; active/any; remote/remote-only; continue position conditional; pp; common prefix only",
        "stop": "group-only shortage: skip remainder; any other failure: stop all; no retry or resume",
    }


def unique(keys):
    require(len(keys) == len(set(keys)))


def audit(a):
    old = p34a.root()
    marker = old.with_suffix(".consumed")
    paths = [
        marker,
        *[
            old / n
            for n in (
                DB,
                "approval.json",
                "checkpoint.json",
                "run_manifest.json",
                "decisions.jsonl",
                "interactions.jsonl",
                "opportunities.jsonl",
                "summary.json",
                "report.md",
                "edges.csv",
            )
        ],
    ]
    for p in [old, *paths]:
        protect(p, False)
    require(not any(os.path.lexists(old / (DB + s)) for s in ("-wal", "-journal")))
    base = history(a)
    approval = read(old / "approval.json")
    m = read(old / "run_manifest.json")
    require(
        digest(approval) == read(marker) == PRIOR
        and approval == m["terms"]
        and approval["history"]["digest"] == base["digest"]
        and base["project"] == 118132
    )
    saved = [
        json.loads(line)["entry"]
        for line in (old / "decisions.jsonl").read_text().splitlines()
    ]
    paid = [r for r in saved if r["route"] == "social"]
    cp = read(old / "checkpoint.json")
    require(
        cp["digest"] == digest(cp["data"])
        and cp["data"]["decisions"] == saved
        and cp["world"] == m["record"]["world"]
        and cp["data"]["end"] == 1860
    )
    with closing(readonly(old / DB)) as db:
        receipts(db)
        require(
            [tuple(x) for x in db.execute("SELECT * FROM authorization")] == [(PRIOR,)]
            and [tuple(x) for x in db.execute("SELECT * FROM experiments")]
            == [("p34a-v1", 0)]
        )
        rows = [dict(x) for x in db.execute("SELECT * FROM charges ORDER BY rowid")]
        require(
            len(rows) == len(paid) == 7
            and set(m["bills"]) == {x["attempt"] for x in rows}
        )
        unique([x["attempt"] for x in rows] + list(a.history["charges"]) + list(a.rows))
        for x, r in zip(rows, paid, strict=True):
            meta = json.loads(x["metadata"])
            require(
                all(
                    meta[k] == r[k]
                    for k in (
                        "actor",
                        "minute",
                        "logical",
                        "context",
                        "execution",
                        "quote",
                    )
                )
                and meta["scope"] == PRIOR
                and x["attempt"] == r["execution"]
                and x["experiment"] == "p34a-v1"
                and x["binding"] == contract(Policy(False), x["metadata"])
                and x["actual_model"] == "deepseek-flash"
                and x["status"] == "estimated"
                and x["valid"]
                and not x["faults"]
                and x["confirmed"] is None
                and x["cost"] == m["bills"][x["attempt"]]["cost"]
                and x["reason"] == "http_200"
                and x["reserved"]
                == r["quote"]["estimated_cost"]
                == estimate(x["input_bound"], 256)
                and x["day"] == "2026-12-26"
                and x["output_bound"] == 256
            )
        require(
            [
                tuple(x)
                for x in db.execute(
                    "SELECT attempt,state FROM transitions ORDER BY rowid"
                )
            ]
            == [
                (r["attempt"], state)
                for r in rows
                for state in ("reserved", "sent", "http_200", "estimated", "valid")
            ]
            + [("run", "完整一天")]
        )
    used = sum(x["cost"] for x in rows)
    require(used == 16142)
    return {
        "project": base["project"] + used,
        "available": base["available"] - used,
        "seal": digest([base, *[sha256(p.read_bytes()).hexdigest() for p in paths]]),
    }, paid


class GroupStage(Dynamic):
    def __init__(self, path, group, prior=(0, 0), **kwargs):
        require(group in GROUPS)
        self.group = group
        self.prior = prior
        self.gap = None
        self.local_stop = False
        super().__init__(path, **kwargs)

    def directory(self, approval):
        return root() / approval["run"] / self.group

    def policy_for(self, synthetic):
        return Policy(synthetic, VERSION + "/" + self.group, 100000, 24)

    def verified_terms(self):
        return self.approval["date"] == today() and self.approval["terms"] == terms()

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        report = super().report(required, now, slots=slots, exclude=exclude)
        why = report["block_reasons"]
        left = [
            self.policy.attempts - report["attempts"],
            self.policy.limit - report["used"],
        ]
        cap = (
            min(400000, self.approval["history"]["available"])
            if self.approval
            else 400000
        )
        shared = [
            96 - self.prior[0] - report["attempts"],
            cap - self.prior[1] - report["used"],
        ]
        if slots > shared[0] or required > shared[1]:
            why.append("共享额度不足")
        if why and slots:
            self.local_stop = set(why) <= {"experiment", "experiment_attempts"}
            need = [slots, required]
            self.gap = {
                "need": need,
                "group": left,
                "shared": shared,
                "shortage": [
                    max(0, n - min(g, s)) for n, g, s in zip(need, left, shared)
                ],
                "reasons": why,
            }
        report["blocked"] = bool(why)
        return report
