"""Separate, single-use B journal. The original prefix never acquires validity."""

import fcntl
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from threading import RLock

from . import deepseek as ds
from .flash_budget import BJ, MODEL, RATES, VERSION, Stage, contract, price
from .memory import compact
from .p33_budget import readonly
from .p33b_budget import Scope
from .p33br_audit import KEY, PLAN, protect, sql
from .pilot import require
from .projection import digest

SERVICE = "DeepSeek-V4.1-Flash-1214"


def today():
    return str(datetime.now(BJ).date())


def code():
    return digest(
        {p.name: p.read_text() for p in sorted(Path(__file__).parent.glob("*.py"))}
    )


def evidence(a, kind, reference, amount, model=MODEL, usage=None):
    require(
        kind in ("账单", "未扣费", "迟到用量")
        and len(reference.strip()) >= 6
        and type(amount) is int
        and 0 <= amount <= 10**12
    )
    require((kind != "账单" or amount > 0) and (kind != "未扣费" or amount == 0))
    q = a.pending["quote"]
    faults = []
    if amount > q["estimated_cost"]:
        faults.append("超预留")
    data = {
        "case_id": KEY,
        "source": kind,
        "reference": digest(reference.strip()),
        "currency": "CNY",
        "amount": amount,
        "status": "estimated" if kind == "迟到用量" else "confirmed",
        "faults": faults,
    }
    if kind == "迟到用量":
        data.update(matched=model == MODEL, receipt=digest([model, usage]))
        if model != MODEL:
            faults.append("模型不符")
        try:
            cost, missing = price(usage, "peak")
            if missing or cost != amount or not usage["completion_tokens"]:
                faults.append("计价异常")
            if (
                usage["prompt_tokens"] > q["input_estimate"]
                or usage["completion_tokens"] > 256
            ):
                faults.append("用量越界")
            data.update(
                cost=cost,
                rate=VERSION + "/peak",
                usage={
                    k: usage[k]
                    for k in (
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                        "prompt_cache_hit_tokens",
                        "prompt_cache_miss_tokens",
                    )
                },
            )
        except (ValueError, KeyError, TypeError):
            faults.append("用量不完整")
    return data


def settlement(a, records):
    items = [x["data"] for x in records]
    faults = [f for x in items for f in x["faults"]]
    if not items:
        faults.append("第48笔待核账")
    if len({(x["amount"], x["status"], x.get("receipt")) for x in items}) > 1:
        faults.append("核账证据冲突")
    confirmed = [x["amount"] for x in items if x["status"] == "confirmed"]
    amount = (
        max(confirmed)
        if confirmed
        else a.pending["reserved"]
        if faults
        else items[0]["amount"]
    )
    status = (
        "冲突待查" if faults and items else items[0]["status"] if items else "unknown"
    )
    return {
        "original": "unknown",
        "effective": status,
        "amount": amount,
        "confirmed": max(confirmed, default=None),
        "estimated": amount if status == "estimated" else None,
        "held": amount if not confirmed and faults else 0,
        "faults": faults,
        "records": records,
    }


def limits(a, bill, extra=(), daily=1000000):
    day = today()
    base = a.estimated + bill["amount"]
    daily_used = sum(
        x["estimated"] for x in a.history["charges"].values() if x["day"] == day
    )
    for k, r in a.rows.items():
        if a.events[k][1][1]["北京"][:10] == day:
            daily_used += bill["amount"] if k == KEY else r["usage_cost"]
    for r in extra:
        if r["status"] != "unsent":
            amount = next(
                r[k] for k in ("confirmed", "cost", "reserved") if r[k] is not None
            )
            base += amount
            if r["day"] == day:
                daily_used += amount
    shared = base + a.history["used"]
    return {
        "used": base,
        "project": shared,
        "remaining_target": 500000 - base,
        "remaining_shared": 1000000 - shared,
        "remaining_daily": daily - daily_used,
        "available": min(500000 - base, 1000000 - shared, daily - daily_used),
    }


@contextmanager
def exclusive(a):
    with a.first.with_suffix(".initialized").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(a.unchanged())
        yield lock


def append(path, value, mode="x"):
    with path.open(mode) as f:
        f.write(compact(value) + "\n")
        f.flush()
        os.fsync(f.fileno())


def identity(a):
    return {
        "plan": PLAN,
        "snapshot": a.seal,
        "scope": a.scope,
        "synthetic": a.synthetic,
    }


def exists(a):
    return any(os.path.lexists(p) for p in (a.marker, a.root, a.spent))


def journal(a, db):
    for p in (a.root, a.marker, a.path):
        protect(p, a.synthetic)
    records = [
        {"data": json.loads(x), "at": t}
        for x, t in sql(db, "SELECT * FROM bills ORDER BY rowid")
    ]
    auth = [json.loads(x) for (x,) in sql(db, "SELECT body FROM approval")]
    require(
        len(auth) <= 1
        and records
        and not sql(db, "PRAGMA foreign_key_check")
        and sql(db, "SELECT * FROM experiments") == [("p33br-v1", int(a.synthetic))]
    )
    chain = [identity(a)] + [digest(records[: i + 1]) for i in range(len(records))]
    if auth:
        protect(a.spent, a.synthetic)
        require(
            json.loads(a.spent.read_text()) == digest(auth[0])
            and auth[0]["bill"] == digest(records)
            and auth[0]["identity"] == identity(a)
        )
        chain.append(digest(auth[0]))
    else:
        require(
            not os.path.lexists(a.spent)
            and all(
                not sql(db, "SELECT 1 FROM " + t)
                for t in ("charges", "results", "evidence", "transitions")
            )
        )
    require([json.loads(line) for line in a.marker.read_text().splitlines()] == chain)
    return records, auth


class Policy(Scope):
    experiment = "p33br-v1"
    attempts = 52


def reconcile(a, item):
    with exclusive(a):
        if not exists(a):
            append(a.marker, identity(a))
            a.root.mkdir(mode=0o700)
            stage = Stage(a.path, Policy(a.synthetic))
            with closing(stage.db) as db:
                db.executescript("""
                 CREATE TABLE bills(data TEXT UNIQUE, at TEXT DEFAULT CURRENT_TIMESTAMP);
                 CREATE TABLE approval(body TEXT UNIQUE);
                 CREATE TABLE results(id TEXT PRIMARY KEY,body TEXT);
                """)
        else:
            with closing(readonly(a.path)) as db:
                _, auth = journal(a, db)
                require(not auth)
        with closing(sqlite3.connect(a.path.as_uri() + "?mode=rw", uri=True)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                require(a.unchanged())
                if db.execute(
                    "INSERT OR IGNORE INTO bills(data) VALUES(?)", (compact(item),)
                ).rowcount:
                    records = [
                        {"data": json.loads(x), "at": t}
                        for x, t in sql(db, "SELECT * FROM bills ORDER BY rowid")
                    ]
                    append(a.marker, digest(records), "a")
            return settlement(a, journal(a, db)[0])


def estimate(c, rates):
    return (c["quote"]["input_estimate"] * rates[1] + 256 * rates[2] + 99) // 100


def terms(a, records, rates=RATES["peak"], daily=1000000):
    require(
        len(rates) == 3
        and all(type(n) is int and 0 < n <= 10**7 for n in rates)
        and rates[0] <= rates[1]
    )
    Policy(a.synthetic, daily)
    return {
        "identity": identity(a),
        "bill": digest(records),
        "code": code(),
        "service": SERVICE,
        "model": MODEL,
        "date": today(),
        "peak": list(rates),
        "daily": daily,
        "first": 49,
        "last": 100,
        "max_attempts": 52,
        "total_timeout": 60,
        "connect": 4,
        "original_version": VERSION,
        "quotes": [estimate(c, rates) for c in a.cases[48:]],
    }


class Recovery(Stage):
    _attempt_cap = 52
    total_timeout = 60

    def __init__(self, a, approval, lock):
        self.a = a
        self.owner = os.getpid()
        self.lease = lock
        self.lock = RLock()
        self.policy = Policy(a.synthetic, approval["daily"])
        self.manifest = a.m | {"cases": a.cases[48:]}
        self.approval = approval
        self.scope = digest(approval)
        self.db = sqlite3.connect(
            a.path.as_uri() + "?mode=rw", uri=True, check_same_thread=False
        )
        self.db.row_factory = sqlite3.Row
        self.version = sql(self.db, "PRAGMA data_version")
        self.inode = a.path.stat().st_ino
        try:
            with self.write() as db:
                records, auth = journal(a, db)
                self.bill = settlement(a, records)
                require(
                    not auth
                    and not self.bill["faults"]
                    and self.current_terms()
                    and approval
                    == terms(a, records, approval["peak"], self.policy.daily)
                    and self.authority()
                    and sql(db, "PRAGMA integrity_check") == [("ok",)]
                    and limits(a, self.bill, daily=self.policy.daily)["available"]
                    >= sum(approval["quotes"][:2])
                )
                append(a.spent, self.scope)
                append(a.marker, self.scope, "a")
                db.execute("INSERT INTO approval VALUES(?)", (compact(approval),))
        except BaseException:
            self.db.close()
            raise

    def authority(self):
        return (
            self.owner == os.getpid()
            and not self.lease.closed
            and self.a.unchanged()
            and self.inode == self.a.path.stat().st_ino
            and sql(self.db, "PRAGMA data_version") == self.version
            and self.scope == digest(self.approval)
            and code() == self.approval["code"]
        )

    def current_terms(self):
        return (
            self.approval["date"] == today()
            and self.approval["service"] == SERVICE
            and ds.URL == "https://api.deepseek.com/chat/completions"
            and ds.CONNECT == 4
            and MODEL == ds.MODEL == "deepseek-flash"
            and (self.policy.synthetic or self.total_timeout == 60)
        )

    def amount(self, c):
        return self.approval["quotes"][c["sequence"] - 49]

    def _pricing(self, metadata, bound, output):
        rates = self.approval["peak"]
        version = SERVICE + "/" + self.approval["date"] + "/" + digest(rates)
        binding = json.loads(contract(self.policy, metadata))
        binding.update(version=version, rates={"peak": rates})
        return (
            version,
            compact(binding),
            (rates[1] * bound + rates[2] * output + 99) // 100,
        )

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        b = super().report(required, now, slots=slots, exclude=exclude)
        why = b["block_reasons"]
        db = self.db
        money = limits(
            self.a, self.bill, db.execute("SELECT * FROM charges"), self.policy.daily
        )
        for k in ("remaining_target", "remaining_shared", "remaining_daily"):
            if money[k] < required:
                why.append(k)
        if (
            not self.current_terms()
            or not self.authority()
            or journal(self.a, db) != (self.bill["records"], [self.approval])
        ):
            why.append("授权或账本变化")
        if sql(db, "SELECT 1 FROM transitions WHERE attempt='batch'"):
            why.append("已经结束")
        b.update(money, blocked=bool(why))
        return b

    def prefix(self):
        done = sql(self.db, "SELECT id,body FROM results ORDER BY rowid")
        require(len(done) < 52)
        for c, (k, body) in zip(self.manifest["cases"], done):
            r = json.loads(body)
            require(
                k == r["case_id"] == c["case_id"]
                and r["replay"]
                and r["adopted"]
                and r["valid"]
                and not r["missing"]
            )
        require(
            sql(
                self.db,
                "SELECT attempt FROM charges WHERE status='estimated' AND valid=1 ORDER BY rowid",
            )
            == [(k,) for k, _ in done]
        )
        return self.manifest["cases"][len(done)]

    def hold(self, c, q, context):
        with self.write() as db:
            require(
                c == self.prefix() == self.a.cases[c["sequence"] - 1]
                and q == c["quote"]
                and context == c["context"]
                and len(sql(db, "SELECT attempt FROM charges")) == c["sequence"] - 49
            )
            block = [
                x
                for x in self.manifest["cases"]
                if x["block"] == c["block"] and x["sequence"] >= c["sequence"]
            ]
            require(
                not self.report(sum(map(self.amount, block)), slots=len(block))[
                    "blocked"
                ]
            )
            meta = {
                "scope": self.scope,
                "manifest": PLAN,
                "case_id": c["case_id"],
                "context": context,
                "quote": q,
                "current": self.amount(c),
            }
            self.binding = compact(meta)
            self._hold(c["case_id"], q["input_estimate"], 256, meta, datetime.now(BJ))

    def _dispatch_blocks(self, row):
        c = self.prefix()
        reasons = self.report(0, slots=0, exclude=(row["attempt"],))["block_reasons"]
        if (
            row["attempt"] != c["case_id"]
            or row["metadata"] != self.binding
            or row["day"] != today()
            or row["reserved"] != self.amount(c)
            or row["input_bound"] != c["quote"]["input_estimate"]
            or row["output_bound"] != 256
        ):
            reasons.append("请求绑定异常")
        return reasons
