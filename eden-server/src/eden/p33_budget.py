"""Single-use authorization and a read-only checkpoint of the sealed pilot."""

import json
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime

from . import pilot
from .flash_budget import (
    BJ,
    MODEL,
    RATES,
    VERSION,
    Policy,
    Stage,
    contract,
    estimate,
    price,
)
from .memory import compact
from .pilot import require
from .projection import digest

TARGET = 300000
SCOPE = "p33-v1"


def readonly(path):
    require(not path.is_symlink() and path.is_file())
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    require(db.execute("PRAGMA integrity_check").fetchall()[0][0] == "ok")
    return db


def legacy(root, synthetic=False):
    path = root / "stage.sqlite3"
    marker = root.with_suffix(".initialized")
    for p in (root, marker, path):
        require(
            not p.is_symlink()
            and p.stat().st_uid == os.getuid()
            and (synthetic or not p.stat().st_mode & 0o077)
        )
    with closing(readonly(path)) as db:
        (experiment,) = db.execute("SELECT * FROM experiments").fetchall()
        require(experiment["synthetic"] == synthetic)
        policy = Policy(experiment["id"], pilot.TARGET, 2, synthetic)
        (scope,) = db.execute("SELECT scope FROM pilot").fetchall()
        (outcome,) = db.execute("SELECT result FROM outcome").fetchall()
        saved = json.loads(outcome[0])
        require(
            saved["stopped"]
            and saved["adoptions"] == 1
            and saved["replay"]["trace"] == saved["replay"]["replayed"]
            and saved["experiment"] == policy.experiment
            and saved["transport_entries"] == list(pilot.KEYS)
        )
        rows = list(db.execute("SELECT * FROM charges ORDER BY attempt"))
        require([r["attempt"] for r in rows] == list(pilot.KEYS))
        quotes = {r["attempt"]: json.loads(r["metadata"]) for r in rows}
        require(
            marker.read_text()
            == scope[0]
            == digest(
                [
                    pilot.PHASE,
                    policy.experiment,
                    pilot.KEYS,
                    quotes,
                    pilot.TARGET,
                    VERSION,
                    RATES,
                    pilot.CHECKED,
                ]
            )
            and quotes["T1"] == pilot.quote(pilot.PROBE)
            and quotes["T2"]["sha256"] == pilot.AUDITED
        )
        charges = {}
        for r in rows:
            k = r["attempt"]
            q = quotes[k]
            u = json.loads(r["usage"])
            events = [
                x[0]
                for x in db.execute(
                    "SELECT state FROM transitions WHERE attempt=? ORDER BY rowid", (k,)
                )
            ]
            require(
                events == ["reserved", "sent", "http_200", "estimated", "valid"]
                and r["experiment"] == policy.experiment
                and r["valid"] == 1
                and not r["faults"]
                and r["actual_model"] == MODEL
                and r["status"] == "estimated"
                and r["confirmed"] is None
                and r["rate"] == VERSION + "/peak"
                and r["binding"] == contract(policy, r["metadata"])
                and r["reserved"]
                == q["estimated_cost"]
                == estimate(q["input_estimate"], q["output_limit"])
                and price(u, "peak") == (r["cost"], False)
                and r["cost"] <= r["reserved"]
                and saved["requests"][k]["usage"] == u
                and saved["requests"][k]["usage_cost"] == r["cost"]
            )
            charges[k] = {
                "day": r["day"],
                "estimated": r["cost"],
                "reserved": r["reserved"],
            }
        return {
            "scope": scope[0],
            "charges": charges,
            "used": sum(x["estimated"] for x in charges.values()),
            "unconfirmed": 2,
        }


@dataclass(frozen=True)
class Scope:
    synthetic: bool
    daily: int = 1000000
    experiment = SCOPE
    attempts = 24
    limit = TARGET

    def __post_init__(self):
        require(
            type(self.synthetic) is bool
            and type(self.daily) is int
            and 0 < self.daily <= 1000000
        )


class Batch(Stage):
    _attempt_cap = 24

    def __init__(self, path, policy, m, history, guard):
        require(
            type(policy) is Scope
            and m["version"] == SCOPE
            and m["target"] == TARGET
            and m["attempts"] == len(m["cases"]) == 24
        )
        self.manifest = m
        self.history = history
        self.guard = guard
        self.scope = digest([m, history, policy.daily, policy.synthetic])
        super().__init__(path, policy)
        with self.write() as db:
            db.execute(
                "CREATE TABLE authorization(scope TEXT PRIMARY KEY, manifest TEXT, legacy TEXT, approved TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute(
                "INSERT INTO authorization(scope,manifest,legacy) VALUES(?,?,?)",
                (self.scope, digest(m), compact(history)),
            )
            db.execute("CREATE TABLE results(id TEXT PRIMARY KEY, body TEXT)")
        self.binding = None

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        result = super().report(required, now, slots=slots, exclude=exclude)
        reasons = result["block_reasons"]
        day = str((now or datetime.now(BJ)).date())
        old = self.history
        daily = sum(v["estimated"] for v in old["charges"].values() if v["day"] == day)
        daily += self.db.execute(
            "SELECT coalesce(sum(coalesce(confirmed,cost,reserved)),0) FROM charges WHERE day=? AND status!='unsent'",
            (day,),
        ).fetchone()[0]
        shared = 1000000 - old["used"] - result["used"]
        if shared < required or self.policy.daily - daily < required:
            reasons.append("shared")
        if not self.policy.synthetic and not pilot.fresh():
            reasons.append("expired")
        auth = self.db.execute(
            "SELECT scope,manifest,legacy FROM authorization"
        ).fetchall()
        if (
            len(auth) != 1
            or tuple(auth[0]) != (self.scope, digest(self.manifest), compact(old))
            or self.scope
            != digest([self.manifest, old, self.policy.daily, self.policy.synthetic])
            or not self.guard()
        ):
            reasons.append("authorization")
        result.update(
            blocked=bool(reasons),
            remaining_shared=shared,
            remaining_daily=self.policy.daily - daily,
            remaining_target=TARGET - result["used"],
        )
        return result

    def hold(self, case, q, context):
        key = case["case_id"]
        require(
            q["output_limit"] == 256
            and q["estimated_cost"] <= case["cost"]
            and (
                case["quote"] == q and case["context"] == context or case["round"] == 2
            )
        )
        meta = {
            "scope": self.scope,
            "manifest": digest(self.manifest),
            "case_id": key,
            "context": context,
            "quote": q,
        }
        with self.write() as db:
            n = db.execute("SELECT count(*) FROM results").fetchone()[0]
            if case["round"] == 2:
                prior = self.manifest["cases"][n - 1]
                saved = json.loads(
                    db.execute(
                        "SELECT body FROM results WHERE id=?", (prior["case_id"],)
                    ).fetchone()[0]
                )
                branch = str(saved["pick"])
                require(
                    saved["replay"]
                    and saved["adopted"]
                    and context == case["branch_contexts"][branch]
                    and q["estimated_cost"] == case["branch_costs"][branch]
                )
            require(
                n < 24
                and self.manifest["cases"][n] == case
                and not self.report(q["estimated_cost"])["blocked"]
            )
            require(
                db.execute(
                    "SELECT count(*) FROM charges WHERE valid=1 AND status='estimated'"
                ).fetchone()[0]
                == db.execute("SELECT count(*) FROM charges").fetchone()[0]
            )
            self._hold(key, q["input_estimate"], 256, meta, datetime.now(BJ))
            self.binding = compact(meta)

    def _dispatch_blocks(self, row):
        reasons = self.report(0, slots=0, exclude=(row["attempt"],))["block_reasons"]
        if (
            row["metadata"] != self.binding
            or row["reserved"] != json.loads(self.binding)["quote"]["estimated_cost"]
            or row["output_bound"] != 256
        ):
            reasons.append("scope")
        return reasons
