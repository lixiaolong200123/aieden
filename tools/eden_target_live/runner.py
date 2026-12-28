"""Regenerate from committed history. A pending batch escapes only to its one writer."""

import json
import sqlite3
from contextlib import closing
from contextvars import ContextVar
from copy import deepcopy
from datetime import UTC, datetime

from eden import pilot_local
from eden.flash_budget import applicable, price
from eden.memory import compact
from eden.p33_budget import readonly
from eden.p33br_audit import Prefix, protect
from eden.p33br_budget import append, exclusive, today
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.history import guarded
from tools.eden_target_branch.fixtures import CASES
from tools.eden_target_branch.ledger import Log, Stop
from tools.eden_target_branch.world import run

from . import control, transport

_active = ContextVar("authorized_run", default=None)


class Ready(Exception):
    """World transaction must unwind before the first byte can leave."""


def entries(db):
    return [
        tuple(x) for x in db.execute("select body,hash from journal order by rowid")
    ]


class Chain(Log):
    def __init__(self, db, m, previous):
        super().__init__(db, digest(m), m["mode"], previous)
        self.scope = digest(m)
        self.date = m["date"]
        self.identifiers = set()
        self.starts = {}
        self.plan = None

    def integrity(self):
        require(
            self.db is not None
            and self.cursor == len(self.rows)
            and entries(self.db) == self.rows
        )

    def write(self, kind, data):
        if self.cursor < len(self.rows):
            body = compact([kind, data])
            head = digest([self.head, body])
            require(self.rows[self.cursor] == (body, head))
            self.cursor += 1
            self.head = head
        else:
            if self.db is None:
                raise Stop("interrupted")
            super().write(kind, data)
            self.rows.append((compact([kind, data]), self.head))

    def consume(self, key, row):
        require(key in self.pending and key not in self.consumed)
        start = (
            datetime.now(UTC).isoformat()
            if self.cursor == len(self.rows)
            else self.next_row()[1][1]
        )
        if (
            self.case == "live"
            and self.cursor == len(self.rows)
            and self.db is not None
        ):
            require(today() == self.date)
        self.write("sent", [key, start])
        self.starts[key] = start
        self.consumed.add(key)
        self.sent += 1
        self.attempts.append([row["minute"], row["actor"], None])

    def settle(self, key, row, receipt):
        require(receipt[0] == key and key in self.consumed and key in self.pending)
        self.write("receipt", receipt)
        _, end, data = receipt
        if "usage" not in data:
            raise Stop(data["error"])
        u = data["usage"]
        rate = applicable(
            datetime.fromisoformat(self.starts[key]),
            datetime.fromisoformat(end),
            holiday=False,
        )
        cost = price(u, "peak")[0]
        self.spent += cost
        self.timed += price(u, rate)[0]
        self.tokens[0] += u["prompt_tokens"]
        self.tokens[1] += u["completion_tokens"]
        self.fallback += data["fallback"]
        reserved = self.pending.pop(key)
        if (
            cost > reserved
            or u["prompt_tokens"] > row["quote"]["input_estimate"]
            or u["completion_tokens"] > 256
        ):
            raise Stop("overrun")
        if "error" in data:
            raise Stop(data["error"])
        ident = data["id_hash"]
        if ident in self.identifiers:
            raise Stop("duplicate")
        self.identifiers.add(ident)
        n = data["pick"]
        require(type(n) is int and n in [v[0] for v in row["menu"]])
        self.picks.append([row["actor"], n])
        self.attempts[-1][2] = n
        return n

    def batch(self, rows, requests):
        require(self.plan is None and len({r["actor"] for r in rows}) == len(rows))
        require(all(estimate(requests[r["actor"]].body) == r["quote"] for r in rows))
        new = self.cursor == len(self.rows)
        keys = self.freeze(rows)
        if new:
            if self.db is None:
                raise Stop("interrupted")
            self.plan = deepcopy(
                [
                    (key, row, requests[row["actor"]].body)
                    for key, row in zip(keys, rows, strict=True)
                ]
            )
            self.binding = digest(self.plan)
            raise Ready
        answers = {}
        for key, row in zip(keys, rows, strict=True):
            kind, data = self.next_row()
            if kind == "stop":
                raise Stop(data[0])
            require(kind == "sent")
            self.consume(key, row)
            kind, data = self.next_row()
            require(kind == "receipt")
            n = self.settle(key, row, data)
            r = requests[row["actor"]]
            answers[row["actor"]] = r.original(r.execution, n)
        return answers

    def dispatch(self):
        require(self.plan and self.db is not None and self.cursor == len(self.rows))
        for key, row, body in self.plan:
            if digest(self.plan) != self.binding or estimate(body) != row["quote"]:
                raise Stop("tamper")
            receipt = transport.exchange(self, key, row, body)
            self.settle(key, row, receipt)
        require(not self.pending)


def drive(db, m, expected):
    previous = []
    require(not entries(db))
    while True:
        log = Chain(db, m, previous)
        try:
            with guarded():
                business = run(log, expected)
        except Ready:
            try:
                log.dispatch()
            except Stop as stop:
                log.stop(str(stop))
                return log
            log.integrity()
            previous = log.rows
            continue
        require(business is not None and log.reason in ("budget", "complete"))
        log.integrity()
        return log


def audit(folder, m, expected):
    for p in (
        folder,
        folder / "manifest.json",
        folder / "audit.sqlite3",
        folder.with_suffix(".consumed"),
    ):
        protect(p, False)
    require(
        json.loads((folder / "manifest.json").read_text()) == m
        and json.loads(folder.with_suffix(".consumed").read_text()) == digest(m)
    )
    with guarded(), closing(readonly((folder / "audit.sqlite3").absolute())) as db:
        rows = entries(db)
        log = Chain(None, m, rows)
        try:
            business = run(log, expected, split=True)
        except Stop as exc:
            require(str(exc) == "interrupted")
            log.stop("interrupted")
            business = None
        require(log.cursor == len(rows))
        seal = folder / "sealed"
        if seal.exists():
            protect(seal, False)
            require(
                json.loads(seal.read_text()) == log.head and log.reason != "interrupted"
            )
        return {
            "mode": m["mode"],
            "sealed": seal.exists(),
            "ledger": log.report(),
            "business": business,
        }


def execute(folder, m, expected, lock=None):
    live = m["mode"] == "live"
    secret = None
    if live:
        require(folder == control.directory() and lock is not None)
        require(digest([control.SOURCE, expected]) == control.DESIGN)
        control.confirm(m, lock)
        secret = pilot_local.read_credential()
        control.stable(m, lock)
    else:
        require(
            m["mode"]
            in CASES
            + ("timeout", "usage", "invalid", "overrun", "model", "http", "mid_chat")
            and folder != control.directory()
        )
    try:
        if folder.exists() or folder.is_symlink():
            raise FileExistsError
        append(folder.with_suffix(".consumed"), digest(m))
        folder.mkdir(mode=0o700)
        append(folder / "manifest.json", m)
        with closing(sqlite3.connect(folder / "audit.sqlite3")) as db:
            db.execute("pragma synchronous=FULL")
            db.execute("create table journal(body text,hash text unique)")
            session = _active.set((db, m, lock, secret) if live else None)
            try:
                log = drive(db, m, expected)
            finally:
                _active.reset(session)
            log.integrity()
            append(folder / "sealed", log.head)
    finally:
        secret = None


def authority(log):
    active = _active.get()
    require(active is not None)
    db, m, lock, secret = active
    require(db is log.db and log.scope == digest(m) and m["mode"] == "live")
    control.stable(m, lock, True)
    return secret


def launch():
    require(control.environment() and control.fresh())
    head = control.release()
    with guarded():
        prefix = Prefix(pilot_local.directory())
    with exclusive(prefix) as lock:
        expected, seal = control.preflight()
        m = control.manifest(seal, head, today(), "live")
        execute(control.directory(), m, expected, lock)
        return audit(control.directory(), m, expected)


def replay():
    if control.fresh():
        return "新 B 未运行"
    folder = control.directory()
    if not (folder / "audit.sqlite3").exists():
        return "授权或目录异常，禁止重发"
    with guarded():
        m = json.loads((folder / "manifest.json").read_text())
        expected, seal = control.preflight()
        require(control.manifest(seal, m["release"], m["date"], "live") == m)
        return audit(folder, m, expected)
