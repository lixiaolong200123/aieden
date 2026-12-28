"""One writer, durable pre-send consumption. Only a commit row publishes a world."""

import fcntl
import json
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime

from eden import deepseek
from eden.flash_budget import applicable, price
from eden.memory import compact
from eden.p33_budget import readonly
from eden.p33br_budget import append
from eden.p34b2b.budget import estimate, normalize
from eden.pilot import require
from eden.projection import digest

from . import fixtures
from .evidence import CALLS, LIMIT, PROJECT, TERMS


class Stop(Exception):
    pass


def capacity(count, spent, holds, *, daily=PROJECT, project=PROJECT):
    # In rehearsal count the entire historic spend against today as well.
    required = sum(holds)
    return (
        0 < len(holds) <= CALLS - count
        and all(type(v) is int and v > 0 for v in holds)
        and spent + required <= LIMIT
        and max(project, daily) + spent + required <= 1000000
    )


@contextmanager
def journal(folder, design, case, replay=False):
    require(case in fixtures.CASES + fixtures.FAULTS and not TERMS["paid"])

    def identity(nonce):
        return digest(["offline", design, case, nonce])

    marker = folder / "consumed"
    file = folder / "audit.sqlite3"
    if replay:
        nonce, token = json.loads(marker.read_text())
        require(token == identity(nonce))
        with closing(readonly(file.absolute())) as db:
            rows = list(db.execute("select body,hash from journal order by rowid"))
            log = Log(None, token, case, rows)
            yield log
            require(log.cursor == len(rows))
            if log.reason not in (None, "interrupted", "seal"):
                require((folder / "sealed").is_file())
            if (folder / "sealed").exists():
                require(json.loads((folder / "sealed").read_text()) == log.head)
        return
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder.parent / "branch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        nonce = secrets.token_hex(16)
        token = identity(nonce)
        append(marker, [nonce, token])
        require(not file.exists())
        with closing(sqlite3.connect(file)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("create table journal(body text,hash text unique)")
            log = Log(db, token, case, [])
            yield log
            if log.reason not in (None, "interrupted", "seal"):
                append(folder / "sealed", log.head)


class Log:
    def __init__(self, db, token, case, rows):
        self.db, self.head, self.case, self.rows = db, token, case, rows
        self.cursor = self.sent = self.adopted = 0
        self.spent = self.timed = self.fallback = 0
        self.peak = self.last = 0
        self.tokens = [0, 0]
        self.totals = []
        self.pending = {}
        self.consumed = set()
        self.picks = []
        self.reason = None
        self.denied = None
        self.attempts = []
        self.point = None

    def next_row(self):
        if self.cursor >= len(self.rows):
            raise Stop("interrupted")
        return json.loads(self.rows[self.cursor][0])

    def write(self, kind, data):
        body = compact([kind, data])
        head = digest([self.head, body])
        if self.db is None:
            self.next_row()
            require(tuple(self.rows[self.cursor]) == (body, head))
        else:
            with self.db:
                self.db.execute("insert into journal values(?,?)", (body, head))
        self.head = head
        self.cursor += 1

    def freeze(self, rows):
        require(
            not self.pending and not self.picks and self.point and self.reason is None
        )
        holds = [r["quote"]["estimated_cost"] for r in rows]
        if not capacity(self.sent, self.spent, holds):
            self.denied = [rows[0].get("minute"), len(holds), sum(holds)]
            self.write("denied", self.denied)
            raise Stop("budget")
        keys = [digest([self.head, self.point, row]) for row in rows]
        require(len(set(keys)) == len(rows) and not self.consumed.intersection(keys))
        self.write("hold", [self.point, keys, rows])
        self.pending = dict(zip(keys, holds, strict=True))
        self.totals.append(sum(holds))
        self.peak = max(self.peak, self.spent + sum(holds))
        return keys

    def receipt(self, key, row):
        require(key in self.pending and key not in self.consumed)
        self.write("sent", key)
        self.consumed.add(key)
        self.sent += 1
        item = [row["minute"], row["actor"], None]
        self.attempts.append(item)
        if self.db is None:
            kind, data = self.next_row()
            if kind == "stop":
                raise Stop(data[0])
            require(kind == "receipt" and data[0] == key)
            _, start, end, status, raw = data
        else:
            start = datetime.now(UTC).isoformat()
            try:
                status, raw = fixtures.exchange(self.case, row, self.sent)
            except TimeoutError:
                raise Stop("timeout") from None
            end = datetime.now(UTC).isoformat()
        self.write("receipt", [key, start, end, status, raw])
        if status != 200:
            raise Stop("http")
        packet = deepseek.strict(raw)
        if packet.get("model") != deepseek.MODEL:
            raise Stop("model")
        if "usage" not in packet:
            raise Stop("usage")
        u, missing = normalize(packet["usage"])
        cost = price(u, "peak")[0]
        rate = applicable(
            datetime.fromisoformat(start), datetime.fromisoformat(end), holiday=False
        )
        timed = price(u, rate)[0]
        self.write("charge", [key, cost, rate, timed, missing])
        self.tokens[0] += u["prompt_tokens"]
        self.tokens[1] += u["completion_tokens"]
        self.spent += cost
        self.timed += timed
        self.fallback += missing
        held = self.pending.pop(key)
        if (
            cost > held
            or u["prompt_tokens"] > row["quote"]["input_estimate"]
            or u["completion_tokens"] > 256
        ):
            raise Stop("overrun")
        require(
            packet["object"] == "chat.completion"
            and "error" not in packet
            and packet["id"] == f"offline-{self.sent}"
            and packet["created"] > 0
            and isinstance(packet["system_fingerprint"], str)
            and packet["choices"][0]["index"] == 0
            and u["completion_tokens"] > 0
        )
        try:
            pick = deepseek.parse(packet, len(row["menu"]))["pick"]
        except (ValueError, TypeError, KeyError, IndexError):
            raise Stop("invalid") from None
        self.write("staged", [key, pick])
        item[2] = pick
        self.picks.append([row["actor"], pick])
        return pick

    def batch(self, rows, requests):
        require(len({x["actor"] for x in rows}) == len(rows))
        require(all(estimate(requests[x["actor"]].body) == x["quote"] for x in rows))
        frozen = digest(rows)
        keys = self.freeze(rows)
        if self.case == "tamper":
            rows[0]["quote"]["sha256"] = ""
        result = {}
        for key, row in zip(keys, rows, strict=True):
            r = requests[row["actor"]]
            if frozen != digest(rows) or estimate(r.body) != row["quote"]:
                raise Stop("tamper")
            pick = self.receipt(key, row)
            result[row["actor"]] = r.original(r.execution, pick)
            if self.case == "ledger":
                raise Stop("ledger")
        if self.case == "before_commit":
            raise Stop("before_commit")
        return result

    def commit(self, t, point, decisions, trace=None):
        require(not self.pending and self.picks == decisions)
        self.write("commit", [t, point, decisions, trace])
        self.point = point
        self.last = t
        self.adopted += len(decisions)
        self.picks = []
        if self.case == "seal" and t == 1219:
            raise Stop("seal")

    def stop(self, reason):
        if reason != "interrupted":
            release = [k for k in self.pending if k not in self.consumed]
            self.write("stop", [reason, release])
            for key in release:
                del self.pending[key]
        self.reason = reason

    def report(self):
        return {
            "stop": self.reason,
            "last": self.last,
            "sent": self.sent,
            "adopted": self.adopted,
            "denied": self.denied,
            "not_adopted": self.attempts[self.adopted :],
            "staged": len(self.picks),
            "settled": self.spent,
            "tokens": self.tokens,
            "time_estimate": self.timed,
            "unknown": sum(v for k, v in self.pending.items() if k in self.consumed),
            "unreleased": sum(
                v for k, v in self.pending.items() if k not in self.consumed
            ),
            "fallback": self.fallback,
            "first": self.totals[0] if self.totals else None,
            "largest": max(self.totals, default=0),
            "flow": sum(self.totals),
            "peak": self.peak,
            "supplier_verified": False,
        }
