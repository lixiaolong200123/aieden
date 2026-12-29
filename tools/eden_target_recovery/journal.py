"""Read-only inventory and a journal state machine independent of world.run."""

import json
import os
import re
import sqlite3
import stat
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime
from hashlib import sha256

from eden.flash_budget import BJ, applicable, price
from eden.memory import compact
from eden.p33br_audit import Prefix, protect
from eden.p33br_budget import exclusive
from eden.p34b2b.budget import validate_quote
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.history import guarded, readonly
from tools.eden_target_branch.ledger import capacity
from tools.eden_target_live import control as c

BASELINE = "7c804194e0635f6934607c8385b44d1812bb8be2"
RELEASE = "746d4b4f3d8fd19de756da8f6a32ae2dae0a833b"
CODE = "b5adf717b9d95b7cee84d74c885c560bbea770483516f7ba6f3849140d779bfa"
MANIFEST = "0ef13d54c38f778875c37634a8815aed0c43629f5170889a4019ee589cd21cab"


class Failure(Exception):
    pass


class Incomplete(Failure):
    pass


def checked(p, folder=False):
    protect(p, False)
    s = p.lstat()
    require(s.st_mode == (stat.S_IFDIR | 0o700 if folder else stat.S_IFREG | 0o600))
    require(folder or s.st_nlink == 1)
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def inventory(folder):
    require(folder.resolve() == folder)
    result = [checked(folder, True)]
    for p in [folder.with_suffix(".consumed"), *sorted(folder.iterdir())]:
        result.append([p.name, checked(p), sha256(p.read_bytes()).hexdigest()])
    if {p.name for p in folder.iterdir()} - {
        "manifest.json",
        "audit.sqlite3",
        "sealed",
    }:
        raise Incomplete("unexpected files or SQLite sidecars")
    return digest(result)


@contextmanager
def locked():
    f = c.directory()
    with guarded(), readonly([f, c.marker()]):
        if c.fresh():
            raise Incomplete("missing private records")
        prefix = Prefix(c.pilot_local.directory())
        with exclusive(prefix):
            before = inventory(f)
            try:
                yield f, before
            finally:
                require(inventory(f) == before and prefix.unchanged())


def identity(folder):
    require(
        c.git("rev-parse", BASELINE + "^") == RELEASE
        and c.git("rev-parse", RELEASE + "^") == c.BASE
    )
    require(c.git("merge-base", BASELINE, c.release()) == BASELINE)
    require(
        c.code()
        == CODE
        == c.git("show", RELEASE + ":reports/p34b2c3b-live/source.sha256")
    )
    raw = (folder / "manifest.json").read_bytes()
    m = json.loads(raw)
    require(raw == (compact(m) + "\n").encode() and digest(m) == MANIFEST)
    marker(folder.with_suffix(".consumed").read_bytes(), m)
    require(
        m["release"] == RELEASE and m["date"] == "2026-12-28" and m["mode"] == "live"
    )
    require(
        m["terms"] == c.TERMS_LIVE
        and m["design"] == c.DESIGN
        and m["base"] == c.BASE
        and m["acceptance"] == c.EVIDENCE
    )
    return m


def marker(raw, m):
    require(raw == (compact(digest(m)) + "\n").encode())


def read_rows(folder):
    uri = (folder / "audit.sqlite3").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("pragma query_only=on")
        require(db.execute("pragma integrity_check").fetchall() == [("ok",)])
        return list(db.execute("select rowid,body,hash from journal order by rowid"))


def seal_status(folder, head):
    p = folder / "sealed"
    if not os.path.lexists(p):
        return "missing"
    checked(p)
    if p.read_bytes() != (compact(head) + "\n").encode():
        raise Failure("original seal mismatch")
    return "matched"


def scan(m, rows):
    head = digest(m)
    counts = Counter()
    tokens = Counter()
    seen = set()
    held = []
    picks = []
    totals = []
    bills = []
    point = start = batch = previous = None
    last = spent = timed = peak = 0
    for i, (ordinal, body, h) in enumerate(rows, 1):
        try:
            require(i == ordinal and not counts["stop"] and digest([head, body]) == h)
            kind, v = json.loads(body)
            require(compact([kind, v]) == body)
            if kind == "hold":
                prev, keys, requests = v
                require(point and prev == point and not held and not picks and requests)
                require(keys == [digest([head, point, r]) for r in requests])
                require(len(set(keys)) == len(keys) and not seen.intersection(keys))
                require(len({r["actor"] for r in requests}) == len(keys))
                batch = requests[0]["minute"]
                require(
                    batch > last
                    and all(
                        r["minute"] == batch and r["phase"] == "decide"
                        for r in requests
                    )
                )
                for r in requests:
                    validate_quote(r["quote"])
                holds = [r["quote"]["estimated_cost"] for r in requests]
                require(capacity(len(bills), spent, holds))
                totals.append(sum(holds))
                peak = max(peak, spent + sum(holds))
                held = list(zip(keys, requests, strict=True))
                seen.update(keys)
            elif kind == "sent":
                key, when = v
                require(not start and held[0][0] == key)
                start = datetime.fromisoformat(when)
                require(
                    str(start.astimezone(BJ).date()) == m["date"]
                    and (not previous or start >= previous)
                )
            elif kind == "receipt":
                key, when, data = v
                expected, r = held.pop(0)
                end = datetime.fromisoformat(when)
                require(start and key == expected and end >= start)
                require(
                    set(data) == {"usage", "fallback", "pick", "receipt", "id_hash"}
                    and data["fallback"] is False
                )
                for ident in (data["receipt"], data["id_hash"]):
                    require(re.fullmatch("[0-9a-f]{64}", ident) and ident not in seen)
                    seen.add(ident)
                u = data["usage"]
                require(
                    set(u)
                    == {
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                        "prompt_cache_hit_tokens",
                        "prompt_cache_miss_tokens",
                    }
                )
                cost = price(u, "peak")[0]
                estimate = price(u, applicable(start, end, holiday=False))[0]
                require(
                    0 < u["completion_tokens"] <= 256
                    and u["prompt_tokens"] <= r["quote"]["input_estimate"]
                    and cost <= r["quote"]["estimated_cost"]
                )
                n = data["pick"]
                require(type(n) is int and n in [x[0] for x in r["menu"]])
                tokens.update(u)
                picks.append([r["actor"], n])
                spent += cost
                timed += estimate
                bills.append([batch, r["actor"], n, cost, estimate])
                start, previous = None, end
            elif kind == "commit":
                t, point, decisions, _trace = v
                require(not held and not start and decisions == picks and t > last)
                require((last or t == 1218) and (batch is None or batch == t))
                require(re.fullmatch("[0-9a-f]{64}", point))
                last, batch, picks = t, None, []
            elif kind == "stop":
                require(
                    not held
                    and not picks
                    and not start
                    and v == ["complete", []]
                    and last == 1860
                )
            else:
                raise ValueError
            counts[kind] += 1
            head = h
        except Exception as exc:
            raise Failure(f"journal row {i}") from exc
    if not counts["stop"] or not totals:
        raise Incomplete(f"journal row {len(rows) + 1} missing")
    return (
        head,
        dict(counts),
        dict(tokens),
        bills,
        {
            "first": totals[0],
            "largest": max(totals),
            "flow": sum(totals),
            "peak": peak,
            "settled": spent,
            "time_estimate": timed,
            "sent": len(bills),
            "adopted": len(bills),
            "last": last,
        },
    )
