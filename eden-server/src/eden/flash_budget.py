"""One persistent Flash stage across all experiments. Monetary limits in microyuan."""

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import RLock

from .core import Conflict
from .memory import compact

BJ = timezone(timedelta(hours=8))
MODEL = "deepseek-flash"
VERSION = "flash-2026-12-24/V4.1-Flash-1214/exact-v1"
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


def price(usage, rate, rates=RATES):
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
    details = usage.get("prompt_tokens_details", {})
    if not isinstance(details, dict) or usage.get("server_tool_use"):
        raise ValueError
    if "cached_tokens" in details and (
        type(details["cached_tokens"]) is not int or details["cached_tokens"] != hit
    ):
        raise ValueError
    a, b, c = rates[rate]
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


def estimate(bound, output):
    return price(
        {
            "prompt_tokens": bound,
            "completion_tokens": output,
            "total_tokens": bound + output,
        },
        "peak",
    )[0]


def contract(policy, metadata):
    return compact(
        {
            "request": MODEL,
            "response": MODEL,
            "version": VERSION,
            "rates": RATES,
            "scope": [
                policy.experiment,
                policy.limit,
                policy.attempts,
                policy.daily,
                policy.synthetic,
            ],
            "metadata_sha256": hashlib.sha256(metadata.encode()).hexdigest(),
        }
    )


class Stage:
    _attempt_cap = 6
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
        CREATE TABLE IF NOT EXISTS evidence(
          attempt TEXT,kind TEXT,fingerprint TEXT,summary TEXT,
          PRIMARY KEY(attempt,kind,fingerprint));
        CREATE TABLE IF NOT EXISTS transitions(attempt TEXT,state TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        with self.write() as db:
            columns = {r["name"] for r in db.execute("PRAGMA table_info(charges)")}
            for name, kind in {
                "input_bound": "INTEGER",
                "output_bound": "INTEGER",
                "binding": "TEXT",
                "faults": "TEXT",
                "valid": "INTEGER DEFAULT 0",
            }.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE charges ADD COLUMN {name} {kind}")
            db.execute("""UPDATE charges SET faults='estimate_overrun'
                WHERE binding IS NULL AND faults IS NULL AND cost>reserved""")
            # D-0 recorded invalid usage only in the transition log.
            db.execute("""UPDATE charges SET faults=trim(coalesce(faults,'') || ' invalid_usage')
                WHERE instr(' ' || coalesce(faults,'') || ' ', ' invalid_usage ')=0
                AND attempt IN (SELECT attempt FROM transitions WHERE state='invalid_usage')""")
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

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        day = (now or datetime.now(BJ)).astimezone(BJ).date().isoformat()
        with self.lock:
            rows = list(self.db.execute("SELECT * FROM charges"))
        checks = len(rows)
        rows = [r for r in rows if r["status"] != "unsent"]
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
            "attempts": (len(rows), self._attempt_cap),
            "experiment_attempts": (len(own), p.attempts),
        }
        reasons = [
            k
            for k, (v, n) in limits.items()
            if v + (slots if k.endswith("attempts") else required) > n
        ]
        faults = {f for r in rows for f in (r["faults"] or "").split()}
        reasons.extend(sorted(faults))
        if any(
            r["binding"] is None and r["status"] in ("reserved", "sent", "unknown")
            for r in rows
        ):
            reasons.append("legacy_unverified")
        if unknown:
            reasons.append("unknown")
        if over:
            reasons.append("overrun")
        if any(
            r["status"] in ("reserved", "sent") and r["attempt"] not in exclude
            for r in rows
        ):
            reasons.append("concurrency")
        near = [k for k, (v, n) in limits.items() if v * 5 >= 4 * n]
        return {
            "blocked": bool(reasons),
            "block_reasons": reasons,
            "warning": bool(near or reasons),
            "near_limit": near,
            "reconciliation_required": bool(unknown or over or held or faults),
            "held": held,
            "unknown": unknown,
            "overrun_count": len(over),
            "overrun_microyuan": sum(over),
            "local_checks": checks,
            "unsent": checks - len(rows),
            "reserved_count": sum(r["status"] == "reserved" for r in rows),
            "in_flight": sum(r["status"] == "sent" for r in rows),
            "dispatched": sum(r["status"] != "reserved" for r in rows),
            "valid_responses": sum(r["valid"] for r in rows),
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
        if not self.policy.synthetic:
            raise Conflict("D-0 不可发送")
        if type(bound) != int or not 0 < bound <= 10**9 - OUTPUT:
            raise Conflict("不可发送，缺少可信上界")
        if metadata.get("model") != MODEL or not re.fullmatch(
            "[a-f0-9]{64}", str(metadata.get("body", ""))
        ):
            raise Conflict("缺少请求绑定")
        now = (now or datetime.now(BJ)).astimezone(BJ)
        worst = estimate(bound, OUTPUT)
        with self.write():
            report = self.report(worst, now)
            if report["blocked"]:
                raise Conflict("不可发送 " + ",".join(report["block_reasons"]))
            self._hold(key, bound, OUTPUT, metadata, now)
        return worst

    def _pricing(self, metadata, bound, output):
        return VERSION, contract(self.policy, metadata), estimate(bound, output)

    def _hold(self, key, bound, output, metadata, now):
        version, binding, amount = self._pricing(compact(metadata), bound, output)
        self.db.execute(
            """INSERT INTO charges(attempt,experiment,day,reserved,status,metadata,rate,input_bound,output_bound,binding)
              VALUES(?,?,?,?,'reserved',?,?,?,?,?)""",
            (
                key,
                self.policy.experiment,
                str(now.date()),
                amount,
                compact(metadata),
                version,
                bound,
                output,
                binding,
            ),
        )
        self.event(key, "reserved")

    def unsent(self, key):
        with self.write() as db:
            if db.execute(
                "UPDATE charges SET status='unsent',cost=0,confirmed=0 WHERE attempt=? AND experiment=? AND status='reserved'",
                (key, self.policy.experiment),
            ).rowcount:
                self.event(key, "unsent")
                return True
            return False

    def _dispatch_blocks(self, row):
        day = datetime.fromisoformat(row["day"]).replace(tzinfo=BJ)
        reasons = self.report(0, day, slots=0, exclude=(row["attempt"],))[
            "block_reasons"
        ]
        if not self.policy.synthetic or row["output_bound"] != OUTPUT:
            reasons.append("scope")
        return reasons

    def sent(self, key):
        with self.write() as db:
            row = db.execute(
                "SELECT * FROM charges WHERE attempt=? AND experiment=? AND status='reserved'",
                (key, self.policy.experiment),
            ).fetchone()
            if not row or self.dispatched_row(key):
                raise Conflict("重复派发")
            reasons = self._dispatch_blocks(row)
            version, binding, amount = self._pricing(
                row["metadata"] or "", row["input_bound"] or 0, row["output_bound"] or 0
            )
            if (
                row["binding"] != binding
                or row["rate"] != version
                or not row["input_bound"]
                or not row["output_bound"]
                or row["reserved"] != amount
                or row["confirmed"] is not None
                or row["cost"] is not None
            ):
                reasons.append("binding")
            if reasons:
                db.execute(
                    "UPDATE charges SET status='unsent',cost=0,confirmed=0,reason=? WHERE attempt=?",
                    (",".join(reasons), key),
                )
                self.event(key, "unsent")
            else:
                db.execute("UPDATE charges SET status='sent' WHERE attempt=?", (key,))
                self.event(key, "sent")
        if reasons:
            raise Conflict("派发冻结")

    def check_clear(self):
        if self.report(0, slots=0)["blocked"]:
            raise Conflict("阶段冻结")

    @contextmanager
    def adoption(self, keys):
        # Hold the stage writer lock across the independent world commit.
        with self.write() as db:
            self.check_clear()
            for key in keys:
                if not db.execute(
                    "SELECT 1 FROM charges WHERE attempt=? AND experiment=? AND valid=1 AND status='estimated'",
                    (key, self.policy.experiment),
                ).fetchone():
                    raise Conflict("无采纳凭证")
            yield

    def dispatched_row(self, key):
        # D-0 could confirm even a reservation. Require independent dispatch history.
        return self.db.execute(
            """
            SELECT * FROM charges WHERE attempt=? AND EXISTS
            (SELECT 1 FROM transitions WHERE attempt=? AND state='sent')
        """,
            (key, key),
        ).fetchone()

    def record(self, key, kind, summary, identity):
        fingerprint = hashlib.sha256(
            json.dumps(
                identity, sort_keys=True, default=lambda obj: type(obj).__name__
            ).encode()
        ).hexdigest()
        return self.db.execute(
            "INSERT OR IGNORE INTO evidence VALUES(?,?,?,?)",
            (key, kind, fingerprint, compact(summary)),
        ).rowcount

    def receipt(
        self, key, usage, model=None, reason="received", *, late=False, rate="peak"
    ):
        if (
            type(reason) is not str
            or reason
            not in {
                "malformed",
                "transport",
                "received",
                "failure",
                "cancelled",
                "timeout",
                "connect",
            }
            and not re.fullmatch(r"http_[1-5][0-9]{2}", str(reason))
        ):
            reason = "failure"
        with self.write() as db:
            row = self.dispatched_row(key)
            if (
                not row
                or not row["binding"]
                or row["status"]
                not in ("sent", "unknown", "estimated", "late", "confirmed")
            ):
                return False
            if row["status"] == "unknown" and not late:
                return False
            contract = json.loads(row["binding"])
            faults = set((row["faults"] or "").split())
            matched = type(model) is str and model == contract["response"]
            has_response = (
                model is not None
                or usage is not None
                or reason in ("http_200", "received")
            )
            if not matched and has_response:
                faults.add("model_mismatch")
            fields = {}
            safe = {}
            if isinstance(usage, dict):
                for field in (
                    "prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                    "prompt_cache_hit_tokens",
                    "prompt_cache_miss_tokens",
                ):
                    if field not in usage:
                        continue
                    value = usage[field]
                    fields[field] = value
                    if type(value) is int and 0 <= value <= 10**9:
                        safe[field] = value
            try:
                if not matched:
                    cost = missing = None
                else:
                    cost, missing = price(usage, rate, contract["rates"])
            except (TypeError, KeyError, ValueError):
                cost = missing = None
                faults.add("invalid_usage")
            if safe.get("prompt_tokens", 0) > row["input_bound"]:
                faults.add("input_bound")
            if safe.get("completion_tokens", 0) > row["output_bound"]:
                faults.add("output_bound")
            if cost is not None and cost > row["reserved"]:
                faults.add("estimate_overrun")
            previous = set((row["faults"] or "").split())
            if not has_response and row["status"] != "sent":
                return False
            if has_response:
                summary = {
                    "matched": matched,
                    "usage": safe,
                    "cost": cost,
                    "faults": sorted(faults - previous),
                }
                if not self.record(
                    key,
                    "receipt",
                    summary,
                    [model, fields if isinstance(usage, dict) else usage, rate],
                ):
                    return False
                # Keep the original priced receipt authoritative, including D-0 rows.
                if row["cost"] is not None:
                    if (
                        matched
                        and cost == row["cost"]
                        and safe == json.loads(row["usage"] or "{}")
                        and row["rate"] == contract["version"] + "/" + rate
                    ):
                        return False
                    faults.add("receipt_conflict")
                elif "model_mismatch" in previous or "invalid_usage" in previous:
                    faults.add("receipt_conflict")
            self.event(key, reason)
            for fault in sorted(faults - previous):
                self.event(key, fault)
            if row["cost"] is not None or "model_mismatch" in previous:
                db.execute(
                    "UPDATE charges SET faults=? WHERE attempt=?",
                    (" ".join(sorted(faults)), key),
                )
                return False
            audit_only = late or row["status"] != "sent"
            state = (
                "unknown" if cost is None else ("late" if audit_only else "estimated")
            )
            db.execute(
                """UPDATE charges SET status=CASE WHEN confirmed IS NULL THEN ? ELSE status END,cost=?,missing_split=?,usage=coalesce(?,usage),
                actual_model=?,rate=?,reason=?,faults=? WHERE attempt=?""",
                (
                    state,
                    cost,
                    missing,
                    compact(safe) if safe else None,
                    model if matched else None,
                    contract["version"] + ("/" + rate if cost is not None else ""),
                    reason,
                    " ".join(sorted(faults)),
                    key,
                ),
            )
            self.event(
                key,
                state
                if cost is not None or row["confirmed"] is None
                else "late_unpriced",
            )
            # True for a newly priced late receipt denotes accounting only.
            return (
                cost is not None
                and (late or not audit_only)
                and not (faults - {"invalid_usage", "receipt_conflict"})
            )

    def valid_response(self, key):
        with self.write() as db:
            self.check_clear()
            if not db.execute(
                "UPDATE charges SET valid=1 WHERE attempt=? AND experiment=? AND status='estimated' AND faults='' AND valid=0",
                (key, self.policy.experiment),
            ).rowcount:
                raise Conflict("回执失效")
            self.event(key, "valid")

    def confirm(self, key, microyuan):
        # Trusted supplier invoice only. This never releases an action.
        if type(microyuan) != int or not 0 <= microyuan <= 10**12:
            raise Conflict("无效金额")
        with self.write() as db:
            row = self.dispatched_row(key)
            if not row or row["status"] not in (
                "unknown",
                "estimated",
                "late",
                "confirmed",
            ):
                return False
            if row["confirmed"] is not None:
                if row["confirmed"] != microyuan and self.record(
                    key, "invoice_conflict", {"microyuan": microyuan}, microyuan
                ):
                    faults = set((row["faults"] or "").split()) | {"invoice_conflict"}
                    db.execute(
                        "UPDATE charges SET faults=? WHERE attempt=?",
                        (" ".join(sorted(faults)), key),
                    )
                    self.event(key, "invoice_conflict")
                return False
            db.execute(
                "UPDATE charges SET confirmed=?,status='confirmed' WHERE attempt=?",
                (microyuan, key),
            )
            self.event(key, "confirmed")
            return True
