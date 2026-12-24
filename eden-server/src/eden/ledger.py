"""Local private sidecar v1. One world database is one experiment."""

import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from uuid import uuid4

from .core import Conflict
from .projection import digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts(
 attempt TEXT PRIMARY KEY, execution TEXT, logical TEXT, context TEXT, run TEXT,
 mode TEXT, day INTEGER, rate TEXT, reserved INTEGER, cost INTEGER, status TEXT,
 input_units INTEGER, output_units INTEGER, request TEXT, response TEXT, pid INTEGER, reason TEXT, binding TEXT);
CREATE INDEX IF NOT EXISTS recovery ON attempts(execution,status);
CREATE INDEX IF NOT EXISTS replay ON attempts(run,logical,context,status);
CREATE UNIQUE INDEX IF NOT EXISTS once_only ON attempts(execution) WHERE status='completed';
PRAGMA user_version=1;
"""
RATE = "fixture-v1:microyuan/1000-bytes:250,750"


def charge(incoming, outgoing):
    if any(type(n) != int or not 0 <= n <= 10**12 for n in (incoming, outgoing)):
        raise Conflict("用量待核对")
    return (incoming * 250 + outgoing * 750 + 999) // 1000


def binding(row, response):
    return digest(
        [row[k] for k in ("run", "execution", "logical", "context", "attempt", "mode")]
        + [response]
    )


class Ledger:
    def __init__(self, path, policy):
        self.policy = policy
        self.lock = RLock()
        self.db = sqlite3.connect(
            str(path) + ".gateway.sqlite3", check_same_thread=False, timeout=10
        )
        self.db.row_factory = sqlite3.Row
        if self.db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
            raise Conflict("账本版本不支持")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        with self.write() as db:
            db.execute(
                """UPDATE attempts SET status=CASE WHEN mode='fixture' THEN 'unknown' ELSE 'expired' END,
                reason='restart' WHERE status='held' AND pid!=?""",
                (os.getpid(),),
            )

    @contextmanager
    def write(self):
        with self.lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield self.db

    def rows(self, sql, args=()):
        with self.lock:
            return [dict(x) for x in self.db.execute(sql, args)]

    def lookup(self, r):
        cached = self.rows(
            "SELECT * FROM attempts WHERE execution=? AND status='completed'",
            (r.execution,),
        )
        if not cached and self.policy.provider == "replay":
            sql = """SELECT * FROM attempts WHERE run=? AND logical=? AND context=?
                 AND status='completed' AND mode!='replay'"""
            cached = self.rows(sql, (self.policy.source, r.logical, r.context))
            if len(cached) != 1:
                raise Conflict("回放来源缺失或输入不符")
        if not cached:
            return None
        row = cached[0]
        if (
            row["request"] != r.view.payload
            or row["logical"] != r.logical
            or row["context"] != r.context
            or row["binding"] != binding(row, row["response"])
        ):
            raise Conflict("历史记录错配")
        return row

    def reserve(self, r):
        p = self.policy
        attempt = uuid4().hex
        fixture = p.provider == "fixture"
        reserve = 0
        if fixture:
            if not p.max_output:
                raise Conflict("无可信上界")
            reserve = charge(len(r.view.payload.encode()), p.max_output)
        with self.write() as db:
            if db.execute(
                "SELECT 1 FROM attempts WHERE execution=? AND status IN ('held','unknown','completed')",
                (r.execution,),
            ).fetchone():
                raise Conflict("重复或待核对")
            if fixture:
                total, today, count, held, blocked = db.execute(
                    """
                  SELECT coalesce(sum(coalesce(cost,reserved)),0),
                  coalesce(sum(iif(day=?,coalesce(cost,reserved),0)),0),
                  count(*) FILTER(WHERE day=?),count(*) FILTER(WHERE status='held'),
                  count(*) FILTER(WHERE status='unknown' OR cost>reserved)
                  FROM attempts WHERE mode='fixture'""",
                    (r.day, r.day),
                ).fetchone()
                if blocked or held >= p.concurrency:
                    raise Conflict("并发受限或费用待核对")
                if (
                    total + reserve > min(p.total, p.phase)
                    or today + reserve > p.daily
                    or count >= p.attempts
                ):
                    raise Conflict("预算不足")
            db.execute(
                """INSERT INTO attempts(attempt,execution,logical,context,run,mode,day,rate,reserved,status,request,pid)
                      VALUES(?,?,?,?,?,?,?,?,?,'held',?,?)""",
                (
                    attempt,
                    r.execution,
                    r.logical,
                    r.context,
                    r.run,
                    p.provider,
                    r.day,
                    RATE if fixture else None,
                    reserve,
                    r.view.payload,
                    os.getpid(),
                ),
            )
        return attempt

    def finish(self, attempt, status, usage=None, response=None):
        with self.write() as db:
            row = db.execute(
                "SELECT * FROM attempts WHERE attempt=?", (attempt,)
            ).fetchone()
            if not row or row["status"] != "held":
                return False
            reason = status
            cost = 0
            if row["mode"] == "fixture" and status != "unsent":
                cost = charge(*usage) if usage is not None else None
                if cost is None:
                    status = "unknown"
            db.execute(
                """UPDATE attempts SET status=?,cost=?,input_units=?,output_units=?,response=?,reason=?,binding=?
                      WHERE attempt=?""",
                (
                    status,
                    cost,
                    *(usage or (None, None)),
                    response,
                    reason,
                    binding(row, response),
                    attempt,
                ),
            )
            return True

    def reconcile(self, attempt, usage):
        """Trusted late receipt or crash recovery. No business response is accepted."""
        cost = charge(*usage)
        with self.write() as db:
            return (
                db.execute(
                    """UPDATE attempts SET status='late',cost=?,input_units=?,output_units=?
                WHERE attempt=? AND mode='fixture' AND status IN ('unknown','held')""",
                    (cost, *usage, attempt),
                ).rowcount
                == 1
            )

    def report(self):
        rows = self.rows("SELECT mode,day,status,reserved,cost FROM attempts")
        sim = [r for r in rows if r["mode"] == "fixture"]
        settled = sum(r["cost"] or 0 for r in sim)
        held = sum(r["reserved"] for r in sim if r["cost"] is None)
        p = self.policy
        days = {r["day"] for r in sim}
        warning = settled + held >= min(p.phase, p.total) * p.warning or any(
            sum(
                r["reserved"] if r["cost"] is None else r["cost"]
                for r in sim
                if r["day"] == day
            )
            >= p.daily * p.warning
            or sum(r["day"] == day for r in sim) >= p.attempts * p.warning
            for day in days
        )
        return {
            "network_attempts": 0,
            "real_calls": 0,
            "real_microyuan": 0,
            "sim_attempts": len(sim),
            "reserved_total": sum(r["reserved"] for r in sim),
            "held": held,
            "settled": settled,
            "unknown": sum(r["status"] == "unknown" for r in sim),
            "warning": warning,
            "replay_hits": sum(
                r["mode"] == "replay" and r["status"] == "completed" for r in rows
            ),
        }
