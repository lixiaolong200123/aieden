"""One persistent Flash stage across all experiments. Monetary limits in microyuan."""

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import RLock

from .core import Conflict
from .memory import compact

BJ = timezone(timedelta(hours=8))
VERSION = "flash-2026-12-24"
# hundredths of a microyuan per token (hit, miss, output)
RATES = {"peak": (4, 200, 800), "idle": (2, 100, 400)}
OUTPUT = 256


def period(t, holiday=None):
    local = t.astimezone(BJ)
    if holiday is None:
        return "peak"
    return (
        "peak"
        if not holiday
        and local.weekday() < 5
        and (9 <= local.hour < 12 or 14 <= local.hour < 18)
        else "idle"
    )


def applicable(start, end, holiday=None):
    if (
        end < start
        or (end - start).total_seconds() > 60
        or period(start, holiday) != period(end, holiday)
        or start.astimezone(BJ).date() != end.astimezone(BJ).date()
    ):
        return "peak"
    return period(start, holiday)


def price(usage, rate):
    i, o, n = (usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
    h, m = "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"
    estimate = h not in usage and m not in usage
    hit, miss = (0, i) if estimate else (usage[h], usage[m])
    if (
        any(type(x) != int or not 0 <= x <= 10**9 for x in (i, o, n, hit, miss))
        or i + o != n
        or hit + miss != i
        or not i
    ):
        raise ValueError
    a, b, c = RATES[rate]
    return (hit * a + miss * b + o * c + 99) // 100, estimate


@dataclass(frozen=True)
class Policy:
    experiment: str
    limit: int
    attempts: int
    synthetic: bool = True
    daily: int = 1_000_000

    def __post_init__(self):
        if (
            type(self.limit) != int
            or type(self.attempts) != int
            or type(self.daily) != int
            or not 0 < self.daily <= 1_000_000
            or not self.experiment
            or not 0 < self.limit <= 1_000_000
            or not 0 < self.attempts <= 6
        ):
            raise Conflict("缺少有效授权范围")


class Stage:
    def __init__(self, path, policy):
        self.policy = policy
        self.lock = RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,synthetic INTEGER);
        CREATE TABLE IF NOT EXISTS charges(
          attempt TEXT PRIMARY KEY,experiment TEXT,day TEXT,reserved INTEGER,
          cost INTEGER,confirmed INTEGER,status TEXT,reason TEXT,rate TEXT,usage TEXT,
          missing_split INTEGER,metadata TEXT,actual_model TEXT);
        CREATE TABLE IF NOT EXISTS transitions(attempt TEXT,state TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        with self.write() as db:
            if db.execute(
                "SELECT 1 FROM experiments WHERE id=? OR synthetic!=?",
                (policy.experiment, policy.synthetic),
            ).fetchone():
                raise Conflict("实验标识重复或账本类型不符")
            db.execute(
                "INSERT INTO experiments VALUES(?,?)",
                (policy.experiment, policy.synthetic),
            )

    @contextmanager
    def write(self):
        with self.lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield self.db

    def report(self, required=1, now=None):
        day = (now or datetime.now(BJ)).astimezone(BJ).date().isoformat()
        with self.lock:
            rows = list(self.db.execute("SELECT * FROM charges"))
        p = self.policy

        def amount(r):
            return next(
                r[k] for k in ("confirmed", "cost", "reserved") if r[k] is not None
            )

        total = sum(map(amount, rows))
        daily = sum(amount(r) for r in rows if r["day"] == day)
        own = [r for r in rows if r["experiment"] == p.experiment]
        held = sum(
            r["reserved"] for r in rows if r["cost"] is None and r["confirmed"] is None
        )
        unknown = sum(r["status"] == "unknown" for r in rows)
        over = [amount(r) - r["reserved"] for r in rows if amount(r) > r["reserved"]]
        limits = {
            "total": (total, 30_000_000),
            "phase": (total, 1_000_000),
            "daily": (daily, p.daily),
            "experiment": (sum(map(amount, own)), p.limit),
            "attempts": (len(rows), 6),
            "experiment_attempts": (len(own), p.attempts),
        }
        reasons = [
            k
            for k, (v, n) in limits.items()
            if v + (1 if k.endswith("attempts") else required) > n
        ]
        if unknown:
            reasons.append("unknown")
        if over:
            reasons.append("overrun")
        if any(r["status"] in ("reserved", "sent") for r in rows):
            reasons.append("concurrency")
        near = [k for k, (v, n) in limits.items() if v * 5 >= 4 * n]
        return {
            "blocked": bool(reasons),
            "block_reasons": reasons,
            "warning": bool(near or reasons),
            "near_limit": near,
            "reconciliation_required": bool(unknown or over or held),
            "held": held,
            "unknown": unknown,
            "overrun_count": len(over),
            "overrun_microyuan": sum(over),
            "attempts": len(rows),
            "used": total,
            "all_miss_estimates": sum(r["missing_split"] or 0 for r in rows),
            "estimated": sum(r["cost"] or 0 for r in rows),
            "confirmed": sum(r["confirmed"] or 0 for r in rows),
            "unconfirmed": sum(r["confirmed"] is None for r in rows),
            "synthetic": p.synthetic,
        }

    def event(self, key, state):
        self.db.execute(
            "INSERT INTO transitions(attempt,state) VALUES(?,?)", (key, state)
        )

    def reserve(self, key, bound, metadata, now=None):
        if type(bound) != int or not 0 < bound <= 10**9:
            raise Conflict("不可发送，缺少可信上界")
        now = (now or datetime.now(BJ)).astimezone(BJ)
        worst = price(
            {
                "prompt_tokens": bound,
                "completion_tokens": OUTPUT,
                "total_tokens": bound + OUTPUT,
            },
            "peak",
        )[0]
        with self.write() as db:
            report = self.report(worst, now)
            if report["blocked"]:
                raise Conflict("不可发送 " + ",".join(report["block_reasons"]))
            db.execute(
                """INSERT INTO charges(attempt,experiment,day,reserved,status,metadata,rate)
              VALUES(?,?,?,?,'reserved',?,?)""",
                (
                    key,
                    self.policy.experiment,
                    str(now.date()),
                    worst,
                    compact(metadata),
                    VERSION,
                ),
            )
            self.event(key, "reserved")
        return worst

    def unsent(self, key):
        with self.write() as db:
            if db.execute(
                "UPDATE charges SET status='unsent',cost=0,confirmed=0 WHERE attempt=? AND status='reserved'",
                (key,),
            ).rowcount:
                self.event(key, "unsent")
                return True
            return False

    def sent(self, key):
        with self.write() as db:
            if not db.execute(
                "UPDATE charges SET status='sent' WHERE attempt=? AND status='reserved'",
                (key,),
            ).rowcount:
                raise Conflict("重复派发")
            self.event(key, "sent")

    def receipt(
        self, key, usage, model=None, reason="received", *, late=False, rate="peak"
    ):
        with self.write() as db:
            row = db.execute(
                "SELECT status FROM charges WHERE attempt=?", (key,)
            ).fetchone()
            if not row or row[0] not in (
                ("unknown", "sent", "reserved") if late else ("sent",)
            ):
                return False
            self.event(key, reason)
            try:
                cost, missing = price(usage, rate)
                safe = {
                    k: usage[k]
                    for k in (
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                        "prompt_cache_hit_tokens",
                        "prompt_cache_miss_tokens",
                    )
                    if k in usage
                }
            except (TypeError, KeyError, ValueError):
                db.execute(
                    "UPDATE charges SET status='unknown',reason=? WHERE attempt=?",
                    (reason, key),
                )
                self.event(key, "unknown")
                return False
            state = "late" if late else "estimated"
            db.execute(
                """UPDATE charges SET status=?,cost=?,missing_split=?,usage=?,actual_model=coalesce(?,actual_model),rate=?,reason=? WHERE attempt=?""",
                (
                    state,
                    cost,
                    missing,
                    compact(safe),
                    model,
                    VERSION + "/" + rate,
                    reason,
                    key,
                ),
            )
            self.event(key, state)
            return True

    def confirm(self, key, microyuan):
        # Trusted supplier invoice only. This never releases an action.
        if type(microyuan) != int or not 0 <= microyuan <= 10**12:
            raise Conflict("无效金额")
        with self.write() as db:
            if not db.execute(
                "UPDATE charges SET confirmed=?,status='confirmed' WHERE attempt=? AND confirmed IS NULL",
                (microyuan, key),
            ).rowcount:
                return False
            self.event(key, "confirmed")
            return True
