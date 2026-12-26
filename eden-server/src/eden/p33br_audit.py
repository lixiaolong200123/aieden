"""Read sealed ledgers without invoking any stage constructor."""

import json
import os
import re
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256

from .flash_budget import BJ, MODEL, VERSION, contract, estimate, price
from .memory import compact
from .p33 import read
from .p33_budget import readonly
from .p33_run import account, sample
from .p33b import EVIDENCE
from .p33b_budget import Scope, history, private
from .p33b_report import analyze, markdown
from .p33b_scene import manifest, validate
from .pilot import require
from .projection import digest

PLAN = "cc771ffbfd0afceefb843429c29ea66cd412428434d6419fd6b7cdb94a2dc28f"
KEY = "E7-10-H2"
DB = "stage.sqlite3"


def protect(path, synthetic):
    require(
        not path.is_symlink()
        and path.stat().st_uid == os.getuid()
        and (synthetic or not path.stat().st_mode & 0o077)
    )


def sql(db, query, args=()):
    return [tuple(x) for x in db.execute(query, args)]


def stamp(at):
    t = datetime.fromisoformat(at).replace(tzinfo=UTC)
    return {"UTC": t.isoformat(), "北京": t.astimezone(BJ).isoformat()}


def events(db):
    result = {}
    for key, state, at in sql(db, "SELECT * FROM transitions ORDER BY rowid"):
        result.setdefault(key, []).append([state, stamp(at)])
    return result


def receipts(db):
    require(not sql(db, "PRAGMA foreign_key_check"))
    expected = []
    for r in db.execute("SELECT * FROM charges ORDER BY rowid"):
        if r["status"] != "estimated":
            continue
        u = json.loads(r["usage"])
        require(
            price(u, "peak") == (r["cost"], False)
            and r["missing_split"] == 0
            and u["prompt_tokens"] <= r["input_bound"]
            and u["completion_tokens"] <= r["output_bound"]
        )
        fp = sha256(json.dumps([MODEL, u, "peak"], sort_keys=True).encode()).hexdigest()
        expected.append(
            (
                r["attempt"],
                "receipt",
                fp,
                compact({"matched": True, "usage": u, "cost": r["cost"], "faults": []}),
            )
        )
    require(sql(db, "SELECT * FROM evidence ORDER BY rowid") == expected)


def snapshot(first, synthetic):
    paths = [
        EVIDENCE / n for n in ("manifest.json", "pair_checks.json", "acceptance.json")
    ]
    for root in (
        first,
        first.with_name(".eden-p33-v1"),
        first.with_name(".eden-p33b-v1"),
    ):
        files = [root.with_suffix(".initialized"), root / DB]
        if root != first:
            files.extend([root / "manifest.json", root / "pair_checks.json"])
        if root.name == ".eden-p33b-v1":
            files.extend(
                root / n for n in ("summary.json", "decisions.jsonl", "report.md")
            )
        protect(root, synthetic)
        for path in files:
            protect(path, synthetic)
        for suffix in ("-wal", "-journal"):
            require(not os.path.lexists(root / (DB + suffix)))
        paths.extend(files)
    return digest([sha256(p.read_bytes()).hexdigest() for p in paths])


def verify_plan(m, checks):
    require(
        digest(m) == PLAN
        and digest(checks) == m["checks"]
        and read(EVIDENCE / "acceptance.json")
        == {"manifest": PLAN, "offline": "passed"}
    )
    validate(m["cases"])


def rebuild(folder, m, checks):
    new, pairs = manifest(folder)
    # The engine hash covers source files including the recovery implementation.
    # Preserve the frozen identity, bind current code separately in authorization.
    require(
        digest(new | {"engine_digest": m["engine_digest"]}) == PLAN
        and digest(pairs) == digest(checks)
    )


def verify_result(c, row, detail):
    require(
        all(row[k] == v for k, v in c.items())
        and row["visible"] == detail["history"]
        and detail["raw"] == c["quote"]["sha256"]
        and row["attempted"]
    )
    if c["sequence"] == 48:
        require(
            not any(
                row.get(k) is not None
                for k in (
                    "action",
                    "pick",
                    "display_pick",
                    "usage",
                    "http",
                    "response_model",
                    "replay",
                    "accepted",
                    "target",
                )
            )
            and not row["adopted"]
            and not row["valid"]
            and row["missing"]
        )
        return
    require(
        row["http"] == 200
        and row["response_model"] == MODEL
        and row["adopted"] is True
        and row["valid"] is True
        and not row["missing"]
        and re.fullmatch("[a-f0-9]{64}", row["replay"])
        and row["pick"] == c["mapping"][str(row["display_pick"])]
        and row["accepted"]
        == (row["action"] == "accept")
        == (row["display_pick"] in c["accept_ids"])
    )
    if row["accepted"]:
        pos = c["accept_ids"].index(row["display_pick"])
        require(
            row["position"] == pos + 1
            and row["target"] == c["order"][pos]
            and row["activity"] == c["activities"][row["target"]]
            and row["fulfillment"] == "completed"
        )
    else:
        require(
            {1: "continue", 2: "postpone"}.get(row["pick"], row["action"])
            == row["action"]
        )


class Prefix:
    def __init__(self, first, synthetic=False):
        self.first, self.synthetic = first, synthetic
        self.root = first.with_name(".eden-p33br-v1")
        self.marker = self.root.with_suffix(".initialized")
        self.path = self.root / DB
        self.spent = self.root.with_suffix(".consumed")
        self.seal = snapshot(first, synthetic)
        self.history = h = history(first, synthetic)
        for old in (first, first.with_name(".eden-p33-v1")):
            with closing(readonly(old / DB)) as db:
                receipts(db)
        root = first.with_name(".eden-p33b-v1")
        private(root, synthetic)
        self.m = m = read(root / "manifest.json")
        self.checks = read(root / "pair_checks.json")
        verify_plan(m, self.checks)
        for name in ("manifest.json", "pair_checks.json"):
            require((root / name).read_bytes() == (EVIDENCE / name).read_bytes())
        self.scope = scope = digest([m, h, 1000000, synthetic])
        require(root.with_suffix(".initialized").read_text() == scope)
        self.cases = m["cases"]
        self.source = "模拟" if synthetic else "真实"
        saved = [
            json.loads(x) for x in (root / "decisions.jsonl").read_text().splitlines()
        ]
        require([r["case_id"] for r in saved] == [c["case_id"] for c in self.cases])
        policy = Scope(synthetic)
        with closing(readonly(root / DB)) as db:
            receipts(db)
            self.events = events(db)
            keys = [c["case_id"] for c in self.cases[:48]]
            require(
                sql(db, "SELECT * FROM experiments")
                == [(policy.experiment, int(synthetic))]
                and sql(db, "SELECT scope,manifest,legacy FROM authorization")
                == [(scope, PLAN, compact(h))]
                and list(self.events) == keys + ["batch"]
                and len(self.events["batch"]) == 1
                and self.events["batch"][0][0].replace(KEY + " " + KEY, KEY)
                == KEY + " timeout，回执待核对"
            )
            self.rows = {
                k: json.loads(v)
                for k, v in sql(db, "SELECT * FROM results ORDER BY rowid")
            }
            require(list(self.rows) == keys)
            for c, r, record in zip(
                self.cases[:48],
                db.execute("SELECT * FROM charges ORDER BY rowid"),
                saved[:48],
                strict=True,
            ):
                k = c["case_id"]
                q = c["quote"]
                meta = {
                    "scope": scope,
                    "manifest": PLAN,
                    "case_id": k,
                    "context": c["context"],
                    "quote": q,
                }
                states = [x[0] for x in self.events[k]]
                require(
                    r["attempt"] == k
                    and r["experiment"] == policy.experiment
                    and r["metadata"] == compact(meta)
                    and r["binding"] == contract(policy, r["metadata"])
                    and not r["faults"]
                    and r["confirmed"] is None
                    and r["day"] == self.events[k][1][1]["北京"][:10]
                    and r["input_bound"] == q["input_estimate"]
                    and r["output_bound"] == q["output_limit"] == 256
                    and r["reserved"] == c["cost"] == estimate(r["input_bound"], 256)
                    and record == self.rows[k]
                    and record["source"] == self.source
                )
                if k == KEY:
                    require(
                        states == ["reserved", "sent", "timeout", "unknown"]
                        and r["status"] == "unknown"
                        and r["rate"] == VERSION
                        and r["reason"] == "timeout"
                        and r["valid"] == 0
                        and all(
                            r[t] is None
                            for t in ("cost", "usage", "actual_model", "missing_split")
                        )
                    )
                else:
                    require(
                        states == ["reserved", "sent", "http_200", "estimated", "valid"]
                        and r["valid"] == 1
                        and r["status"] == "estimated"
                        and r["actual_model"] == MODEL
                        and r["reason"] == "http_200"
                        and r["rate"] == VERSION + "/peak"
                        and r["cost"] <= r["reserved"]
                    )
                verify_result(c, record, self.checks[c["block"]]["cases"][k])
            account(db, self.rows)
            require(
                list(self.rows.values()) == saved[:48]
                and len({r["execution"] for r in saved[:47]}) == 47
            )
        summary = read(root / "summary.json")
        require(
            all(digest(summary[k]) == digest(v) for k, v in analyze(saved).items())
            and summary["manifest"] == PLAN
            and summary["scope"] == scope
            and summary["stop"] == self.events["batch"][0][0]
            and markdown(summary, saved) == (root / "report.md").read_text()
        )
        self.pending = self.rows[KEY]
        self.estimated = sum(r["usage_cost"] for r in saved[:47])
        require(self.unchanged())

    def unchanged(self):
        return self.seal == snapshot(self.first, self.synthetic)

    def blank(self, c):
        return sample(c, self.source) | {"display_pick": None, "missing": "未派发"}
