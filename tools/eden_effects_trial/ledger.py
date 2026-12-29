"""One exclusive claim, one whole-plan hold. Durable append-only prefix per user."""

import os
from datetime import UTC, datetime

from eden import deepseek
from eden.flash_budget import BJ, applicable, price
from eden.memory import compact
from eden.pilot import require
from eden.projection import digest

from tools.eden_target_recovery.journal import checked

from .plan import LIMIT, PAST, PRICES, budget, schedule


def stamp():
    return datetime.now(UTC).isoformat()


def sync(folder):
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, value):
    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write((compact(value) + "\n").encode())
        f.flush()
        os.fsync(f.fileno())
    sync(path.parent)
    require(read(path) == value)


def read(path):
    checked(path)
    raw = path.read_bytes()
    obj = deepseek.strict(raw.decode())
    require(raw == (compact(obj) + "\n").encode())
    return obj


def marker(folder):
    return folder.with_suffix(".consumed")


def fresh(folder):
    return not any(os.path.lexists(p) for p in (folder, marker(folder)))


def hold(folder, m):
    require(fresh(folder))
    write(marker(folder), {"binding": digest(m)})
    folder.mkdir(mode=0o700)
    sync(folder.parent)
    checked(folder, True)
    write(folder / "hold", m)


def receipt(data, q, seen, start, end, count):
    """Recompute billing independently of selection validity."""
    if "usage" not in data:
        require(
            data["error"]
            in ("http", "transport", "timeout", "unknown_usage", "model", "malformed")
        )
        return {"error": data["error"]}
    u = data["usage"]
    cost = price(u, "peak")[0]
    timed = price(u, applicable(start, end, holiday=False))[0]
    require(
        type(data["fallback"]) is bool
        and (not data["fallback"] or not u["prompt_cache_hit_tokens"])
    )
    result = {
        "peak": cost,
        "time_estimate": timed,
        "usage": u,
        "fallback": data["fallback"],
    }
    if "error" in data:
        require(data["error"] == "invalid_receipt")
        return result | {"error": data["error"]}
    require(
        set(data) == {"id_hash", "receipt", "usage", "fallback", "pick"}
        and u["completion_tokens"] > 0
    )
    for field in ("id_hash", "receipt"):
        ident = data[field]
        require(len(ident) == 64 and len(bytes.fromhex(ident)) == 32)
        if ident in seen:
            return {"error": "duplicate"}
        seen.add(ident)
    n = data["pick"]
    require(type(n) is int and 1 <= n <= count)
    if (
        u["prompt_tokens"] > q["input_estimate"]
        or u["completion_tokens"] > 256
        or cost > q["estimated_cost"]
    ):
        return result | {"error": "overrun"}
    return result | {"pick": n}


def scan(m, events):
    d = m["plan"]
    require(
        m["design"] == digest(d)
        and d["slots"] == schedule(d["quotes"])
        and d["budget"] == budget(PAST, PAST)
    )
    require(len(d["slots"]) == 12 and len(d["quotes"]) == 4)
    for k, q in d["quotes"].items():
        require(
            tuple(q[t] for t in ("wire_bytes", "input_estimate", "estimated_cost"))
            == PRICES[k[:3]][int(k[-1])]
        )
    rows = []
    seen = set()
    pending = None
    stop = None
    previous = None
    cancelled = False
    for e in events:
        require(not stop)
        if e["kind"] == "stop":
            stop = e["reason"]
            require(stop in ("complete", "fault", "blocked") and not pending)
            break
        require(not cancelled)
        if e["kind"] == "cancel":
            require(pending and e["slot"] == len(rows))
            rows.pop()
            pending = None
            cancelled = True
        elif e["kind"] == "attempt":
            require(
                not pending and len(rows) < 12 and (not rows or "error" not in rows[-1])
            )
            slot = d["slots"][len(rows)]
            require(e["slot"] == slot["slot"] and e["key"] == digest([digest(m), slot]))
            pending = datetime.fromisoformat(e["time"])
            require(
                str(pending.astimezone(BJ).date()) == m["date"]
                and (not previous or previous <= pending)
            )
            rows.append(
                slot | {"error": "uncertain", "confirmed": False, "received": False}
            )
        else:
            require(e["kind"] == "result" and pending and e["slot"] == len(rows))
            end = datetime.fromisoformat(e["time"])
            require(end >= pending)
            row = rows[-1]
            q = d["quotes"][row["body"]]
            data = e["facts"]
            confirmed = data.get("error") not in ("timeout", "transport")
            paid = receipt(
                data, q, seen, pending, end, 11 if row["actor"] == "A02" else 8
            )
            row.pop("error")
            row.update(
                paid,
                confirmed=confirmed,
                received=confirmed and data.get("error") != "http",
            )
            previous = end
            pending = None
    valid = sum("pick" in r for r in rows)
    if stop:
        require(events[-1] == e and sum(x["kind"] == "stop" for x in events) == 1)
        require(
            (stop == "complete") == (valid == 12)
            and (not cancelled or stop == "blocked")
            and (stop == "fault") == bool(rows and "error" in rows[-1])
        )
    peak = sum(r.get("peak", 0) for r in rows)
    unknown = sum(r["reserve"] for r in rows if "peak" not in r)
    unused = LIMIT - sum(r["reserve"] for r in rows)
    require(
        peak + unknown + unused <= LIMIT
        or rows[-1].get("error") in ("overrun", "invalid_receipt")
    )
    return {
        "rows": rows,
        "stop": stop,
        "planned": 12,
        "attempted": len(rows),
        "confirmed": sum(r["confirmed"] for r in rows),
        "receipts": sum(r["received"] for r in rows),
        "valid": valid,
        "missing": 12 - valid,
        "unsent": 12 - len(rows),
        "reserved": LIMIT,
        "cancelled_before_send": cancelled,
        "over_budget": peak + unknown > LIMIT or PAST + peak + unknown > 1000000,
        "settled": peak,
        "time_estimate": sum(r.get("time_estimate", 0) for r in rows),
        "risk": unknown,
        "released": unused if stop else 0,
        "occupied": peak + unknown + (0 if stop else unused),
        "supplier_debit": None,
    }


def inspect(folder, expected=None):
    checked(folder, True)
    m = read(folder / "hold")
    head = digest(m)
    require(
        read(marker(folder)) == {"binding": head}
        and (expected is None or m == expected)
    )
    paths = sorted(p for p in folder.iterdir() if p.name not in ("hold", "seal"))
    events = []
    for i, p in enumerate(paths, 1):
        require(p.name == f"{i:02}")
        item = read(p)
        require(item["prior"] == head)
        head = digest(item)
        events.append(item["event"])
    state = scan(m, events)
    sealed = os.path.lexists(folder / "seal")
    if sealed:
        require(state["stop"] and read(folder / "seal") == {"head": head})
    return state | {"sealed": sealed, "head": head, "length": len(events)}


class Journal:
    def __init__(self, folder, m):
        self.folder = folder
        self.m = m
        hold(folder, m)
        self.state = inspect(folder, m)

    def check(self):
        require(inspect(self.folder, self.m) == self.state and not self.state["stop"])

    def append(self, kind, **fields):
        self.check()
        path = self.folder / f"{self.state['length'] + 1:02}"
        write(path, {"prior": self.state["head"], "event": dict(kind=kind, **fields)})
        self.state = inspect(self.folder, self.m)

    def finish(self, reason):
        self.append("stop", reason=reason)
        write(self.folder / "seal", {"head": self.state["head"]})
        require(inspect(self.folder, self.m) == self.state | {"sealed": True})
