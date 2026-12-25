"""One exclusive stage, with two sealed predecessor ledgers."""

import json
import os
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime

from . import p33_budget as old
from .flash_budget import BJ, MODEL, VERSION, Stage, contract, price
from .memory import compact
from .p33 import read
from .p33b_scene import OLD, SCOPE, TARGET
from .pilot import require
from .projection import digest


def private(root, synthetic=False):
    for p in (
        root,
        root.with_suffix(".initialized"),
        root / "stage.sqlite3",
        root / "manifest.json",
        root / "pair_checks.json",
    ):
        require(
            not p.is_symlink()
            and p.stat().st_uid == os.getuid()
            and (synthetic or not p.stat().st_mode & 0o077)
        )


def history(first, synthetic=False):
    prior = old.legacy(first, synthetic)
    root = first.with_name(".eden-p33-v1")
    private(root, synthetic)
    m = read(root / "manifest.json")
    require(
        m == read(OLD / "manifest.json")
        and digest(read(root / "pair_checks.json")) == m["checks"]
    )
    scope = digest([m, prior, 1000000, synthetic])
    require(scope == root.with_suffix(".initialized").read_text())
    policy = old.Scope(synthetic)
    charges = {"pilot/" + k: v for k, v in prior["charges"].items()}
    with closing(old.readonly(root / "stage.sqlite3")) as db:

        def rows(sql):
            return [tuple(x) for x in db.execute(sql)]

        require(
            rows("SELECT * FROM experiments") == [(policy.experiment, int(synthetic))]
            and rows("SELECT scope,manifest,legacy FROM authorization")
            == [(scope, digest(m), compact(prior))]
            and rows("SELECT state FROM transitions WHERE attempt='batch'")
            == [("清单结束",)]
        )
        results = {k: json.loads(v) for k, v in rows("SELECT * FROM results")}
        require(len(results) == 24)
        for c, r in zip(
            m["cases"], db.execute("SELECT * FROM charges ORDER BY rowid"), strict=True
        ):
            k = c["case_id"]
            item = results[k]
            q = item["actual_quote"]
            usage = json.loads(r["usage"])
            meta = {
                "scope": scope,
                "manifest": digest(m),
                "case_id": k,
                "context": item["context"],
                "quote": q,
            }
            if c["round"] == 2:
                branch = str(results[c["block"] + "-1"]["pick"])
                require(
                    item["context"] == c["branch_contexts"][branch]
                    and q["estimated_cost"] == c["branch_costs"][branch]
                )
            else:
                require(q == c["quote"] and item["context"] == c["context"])
            require(
                r["attempt"] == item["case_id"] == k
                and r["experiment"] == policy.experiment
                and r["metadata"] == compact(meta)
                and r["binding"] == contract(policy, r["metadata"])
                and r["status"] == "estimated"
                and r["actual_model"] == MODEL
                and r["rate"] == VERSION + "/peak"
                and r["valid"] == 1
                and item["valid"]
                and item["adopted"]
                and item["replay"]
                and not item["missing"]
                and not r["faults"]
                and r["confirmed"] is None
                and r["reason"] == "http_200"
                and r["input_bound"] == q["input_estimate"]
                and r["output_bound"] == q["output_limit"] == 256
                and r["reserved"]
                == q["estimated_cost"]
                == old.estimate(r["input_bound"], 256)
                and usage == item["usage"]
                and price(usage, "peak") == (r["cost"], False)
                and item["usage_cost"] == r["cost"] <= r["reserved"]
                and [
                    x[0]
                    for x in db.execute(
                        "SELECT state FROM transitions WHERE attempt=? ORDER BY rowid",
                        (k,),
                    )
                ]
                == ["reserved", "sent", "http_200", "estimated", "valid"]
            )
            charges["p33/" + k] = {
                "day": r["day"],
                "estimated": r["cost"],
                "reserved": r["reserved"],
            }
    require(len(charges) == 26)
    return {
        "scope": scope,
        "charges": charges,
        "used": sum(x["estimated"] for x in charges.values()),
        "unconfirmed": len(charges),
        "unknown": 0,
    }


@dataclass(frozen=True)
class Scope(old.Scope):
    experiment = SCOPE
    attempts = 100
    limit = TARGET


class Batch(old.Batch):
    _attempt_cap = 100

    def __init__(self, path, policy, m, h, guard):
        require(
            type(policy) is Scope
            and m["version"] == SCOPE
            and m["target"] == TARGET
            and m["attempts"] == len(m["cases"]) == 100
        )
        self.manifest = m
        self.history = h
        self.guard = guard
        self.scope = digest([m, h, policy.daily, policy.synthetic])
        Stage.__init__(self, path, policy)
        with self.write() as db:
            db.execute(
                "CREATE TABLE authorization(scope TEXT PRIMARY KEY, manifest TEXT, legacy TEXT, approved TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute(
                "INSERT INTO authorization(scope,manifest,legacy) VALUES(?,?,?)",
                (self.scope, digest(m), compact(h)),
            )
            db.execute("CREATE TABLE results(id TEXT PRIMARY KEY, body TEXT)")
        self.binding = None

    def report(self, *args, **kwargs):
        report = super().report(*args, **kwargs)
        report["remaining_target"] = TARGET - report["used"]
        return report

    def hold(self, case, q, context):
        require(
            case["quote"] == q
            and case["context"] == context
            and case["cost"] == q["estimated_cost"]
            and q["output_limit"] == 256
        )
        key = case["case_id"]
        meta = {
            "scope": self.scope,
            "manifest": digest(self.manifest),
            "case_id": key,
            "context": context,
            "quote": q,
        }
        with self.write() as db:
            n = db.execute("SELECT count(*) FROM results").fetchone()[0]
            require(
                n < 100
                and self.manifest["cases"][n] == case
                and not self.report(case["cost"])["blocked"]
            )
            require(
                db.execute("SELECT count(*) FROM charges").fetchone()[0]
                == n
                == db.execute(
                    "SELECT count(*) FROM charges WHERE valid=1 AND status='estimated'"
                ).fetchone()[0]
            )
            self._hold(key, q["input_estimate"], 256, meta, datetime.now(BJ))
            self.binding = compact(meta)

    def _dispatch_blocks(self, row):
        reasons = super()._dispatch_blocks(row)
        if (
            row["day"] != str(datetime.now(BJ).date())
            or row["attempt"] != json.loads(self.binding)["case_id"]
        ):
            reasons.append("binding")
        return reasons
