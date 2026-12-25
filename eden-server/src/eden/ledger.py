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
CREATE TABLE IF NOT EXISTS replay_sources(
 attempt TEXT PRIMARY KEY REFERENCES attempts, source_attempt TEXT NOT NULL REFERENCES attempts);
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
        if self.policy.provider == "replay":
            source = self.policy.source
            adopted = self.world.query(
                "SELECT adopted_attempt_id FROM adoptions WHERE run_id=? AND logical=? AND context=?",
                (source, r.logical, r.context),
            )
            if len(adopted) != 1:
                raise Conflict("回放来源缺失或输入不符")
            cached = self.rows(
                "SELECT * FROM attempts WHERE run=? AND attempt=? AND status='completed' AND mode!='replay'",
                (source, adopted[0]["adopted_attempt_id"]),
            )
            if not cached:
                raise Conflict("回放来源错配")
        else:
            cached = self.rows(
                "SELECT * FROM attempts WHERE execution=? AND run=? AND status='completed'",
                (r.execution, r.run),
            )
        if not cached:
            return None
        row = cached[0]
        if (
            row["request"]
            != (
                digest(r.view.payload)
                if row["mode"] == "live_flash"
                else r.view.payload
            )
            or row["logical"] != r.logical
            or row["context"] != r.context
            or row["binding"] != binding(row, row["response"])
        ):
            raise Conflict("历史记录错配")
        if self.policy.provider == "replay":
            prior = self.rows(
                "SELECT * FROM attempts WHERE execution=? AND status='completed' AND mode='replay'",
                (r.execution,),
            )
            if prior:
                copy = prior[0]
                link = self.rows(
                    "SELECT source_attempt FROM replay_sources WHERE attempt=?",
                    (copy["attempt"],),
                )
                if link != [{"source_attempt": row["attempt"]}]:
                    raise Conflict("回放引用错配")
                if (
                    copy["response"] != row["response"]
                    or copy["binding"] != binding(copy, copy["response"])
                    or copy["request"] != row["request"]
                ):
                    raise Conflict("回放副本错配")
                return copy
        return row

    def reserve(self, r, *, source_attempt=None, live=False, attempt_id=None):
        p = self.policy
        attempt = attempt_id or uuid4().hex
        fixture = p.provider == "fixture"
        mode = p.provider
        if r.body and mode != "replay":
            mode = "live_flash" if live else "flash"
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
                    mode,
                    r.day,
                    RATE if fixture else None,
                    reserve,
                    digest(r.view.payload) if live else r.view.payload,
                    os.getpid(),
                ),
            )
            if source_attempt:
                db.execute(
                    "INSERT INTO replay_sources VALUES(?,?)", (attempt, source_attempt)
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
            cost = None if row["mode"] == "live_flash" else 0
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

    def report(self, day=None, required=1):
        rows = self.rows("SELECT mode,day,status,reserved,cost FROM attempts")
        live = any(r["mode"] == "live_flash" for r in rows)
        sim = [r for r in rows if r["mode"] == "fixture"]
        settled = sum(r["cost"] or 0 for r in sim)
        held = sum(r["reserved"] for r in sim if r["cost"] is None)
        p = self.policy
        if day is None:
            day = max((r["day"] for r in sim), default=0)
        today = [r for r in sim if r["day"] == day]
        over = [
            r["cost"] - r["reserved"] for r in sim if (r["cost"] or 0) > r["reserved"]
        ]
        limits = {
            "total": (settled + held, p.total),
            "phase": (settled + held, p.phase),
            "daily": (
                sum(r["reserved"] if r["cost"] is None else r["cost"] for r in today),
                p.daily,
            ),
            "attempts": (len(today), p.attempts),
        }
        reasons = [
            k
            for k, (v, n) in limits.items()
            if v + (1 if k == "attempts" else required) > n
        ]
        if over:
            reasons.append("overrun")
        if any(r["status"] == "unknown" for r in sim):
            reasons.append("unknown")
        if sum(r["status"] == "held" for r in sim) >= p.concurrency:
            reasons.append("concurrency")
        near = [k for k, (v, n) in limits.items() if v >= n * p.warning]
        warning = bool(near or reasons)
        return {
            "blocked": bool(reasons),
            "block_reasons": reasons,
            "near_limit": near,
            "overrun_count": len(over),
            "overrun_microyuan": sum(over),
            "reconciliation_required": bool(over or "unknown" in reasons),
            "network_attempts": None if live else 0,
            "real_calls": None if live else 0,
            "real_microyuan": None if live else 0,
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
