"""P3.4B-2B-R only. Reserve at peak, never assume a cache hit."""

import hashlib
import json
from datetime import UTC, datetime

from .. import deepseek
from ..flash_budget import RATES, applicable, contract, price
from ..flash_budget import VERSION as PRICE_VERSION
from ..memory import compact
from ..p34a_budget import Adapter as Original
from ..pilot import quote, require
from ..projection import digest

VERSION = "p34b2b-r-v1"
# Ordered (minute, observer, cell, HTTP body digest) from the v1 private dry run.
FROZEN = "1f67287ca74457d8f79ca972d50c475be6a6ff535266a1bbdb3555da556b012f"
STRATEGY = {
    "bound_mode": "conservative_estimate_v1",
    "verified_upper_bound": None,
    "hard_bound_verified": False,
    "scope": VERSION,
    "input_estimate": "2 * UTF8_bytes(final_body) + 1024",
    "reserve_microyuan": "2 * input_estimate + 256 * 8",
    "settlement": "usage at peak for budget; report time-of-day estimate separately; missing split = all miss",
    "A": "one serial hold per request",
    "B": "one atomic hold per simultaneous batch",
    "rate_version": PRICE_VERSION,
    "hundredths_per_token": {k: list(v) for k, v in RATES.items()},
}


def validate_quote(q):
    require(
        RATES == {"peak": (4, 200, 800), "idle": (2, 100, 400)}
        and q["model"] == deepseek.MODEL == "deepseek-flash"
        and q["rate_version"] == PRICE_VERSION
        and q["verified_upper_bound"] is None
        and q["output_limit"] == deepseek.OUTPUT == 256
        and q["input_estimate"] == 2 * q["wire_bytes"] + 1024
        and q["estimated_cost"] == q["input_estimate"] * 2 + 256 * 8
    )


def estimate(body):
    wire = compact(body).encode("utf-8")
    q = quote(body)
    require(
        q["wire_bytes"] == len(wire) and q["sha256"] == hashlib.sha256(wire).hexdigest()
    )
    validate_quote(q)
    return q


def frozen(rows):
    return digest(
        [[x["minute"], x["actor"], x["cell"], x["quote"]["sha256"]] for x in rows]
    )


def normalize(usage):
    u = usage.copy()
    h, m = "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"
    n = u["prompt_tokens"]
    missing = u.get(h) is None or u.get(m) is None
    details = u.get("prompt_tokens_details", {})
    require(isinstance(details, dict))
    if missing:
        for value in [u.get(h), u.get(m), details.get("cached_tokens")]:
            require(value is None or type(value) is int and 0 <= value <= n)
        u[h], u[m] = 0, n
        details = details | {"cached_tokens": 0}
    u["prompt_tokens_details"] = details
    price(u, "peak")
    return u, missing


class Adapter(Original):
    """Keep the original wire, network limits, transport, receipts and pick parser."""

    async def exchange(self, key, body):
        require(estimate(body) == self.quotes[key])
        status, raw = await super().exchange(key, body)
        packet = deepseek.strict(raw.decode("utf-8"))
        require(
            status == 200
            and packet.get("model") == deepseek.MODEL
            and self.secret.encode() not in raw
            and self.secret not in compact(packet)
        )
        u, missing = normalize(packet["usage"])
        q = self.quotes[key]
        # Preserve a measurable breach even if the returned choice is also invalid.
        breach = (
            u["prompt_tokens"] > q["input_estimate"]
            or u["completion_tokens"] > 256
            or price(u, "peak")[0] > q["estimated_cost"]
        )
        if not breach:
            require(
                packet.get("object") == "chat.completion"
                and "error" not in packet
                and isinstance(packet.get("id"), str)
                and packet["id"].strip()
                and type(packet.get("created")) is int
                and packet["created"] > 0
                and isinstance(packet.get("system_fingerprint"), str)
                and u["completion_tokens"] > 0
                and isinstance(packet["choices"], list)
                and type(packet["choices"][0]["index"]) is int
                and packet["choices"][0]["index"] == 0
            )
            try:
                deepseek.parse(packet, len(self.request.view.ids))
            except (KeyError, ValueError, TypeError, IndexError, AttributeError):
                with self.stage.write():
                    self.stage.db.execute("INSERT INTO invalid_picks VALUES(?)", (key,))
                raise
        if missing:
            with self.stage.write():
                self.stage.db.execute("INSERT INTO all_miss VALUES(?)", (key,))
        packet["usage"] = u
        return status, compact(packet).encode()


def settle(db, key):
    """Called inside the receipt transaction. The peak ledger independently guards spending."""
    times = {
        state: datetime.fromisoformat(stamp).replace(tzinfo=UTC)
        for state, stamp in db.execute(
            "SELECT state,at FROM transitions WHERE attempt=?", (key,)
        )
    }
    rate = applicable(times["sent"], times["http_200"], holiday=False)
    row = db.execute(
        "SELECT usage,reserved FROM charges WHERE attempt=?", (key,)
    ).fetchone()
    cost = price(json.loads(row["usage"]), rate)[0]
    db.execute(
        "INSERT INTO settlements VALUES(?,?,?,?)",
        (key, rate, cost, row["reserved"] - cost),
    )


def audit(db, m, policy, scope):
    """Verify even a stopped prefix. An unfinished 'sent' still holds its full quote."""
    require(
        [tuple(r) for r in db.execute("SELECT * FROM experiments")]
        == [(policy.experiment, int(policy.synthetic))]
    )
    require([tuple(r) for r in db.execute("SELECT * FROM authorization")] == [(scope,)])
    fallback = {r[0] for r in db.execute("SELECT attempt FROM all_miss")}
    invalid = {r[0] for r in db.execute("SELECT attempt FROM invalid_picks")}
    settlements = []
    details = []
    expected = []
    pending = None
    events = {}
    for key, state, stamp in db.execute("SELECT * FROM transitions ORDER BY rowid"):
        if key in ("batch", "run"):
            continue
        states = events.setdefault(key, {})
        require(state not in states)
        if state == "reserved":
            require(not states and pending is None)
        if state == "sent":
            require(pending is None and list(states) == ["reserved"])
            pending = key
        if state == "valid":
            require(
                pending == key
                and list(states) == ["reserved", "sent", "http_200", "estimated"]
            )
            pending = None
        states[state] = datetime.fromisoformat(stamp).replace(tzinfo=UTC)
    for i, r in enumerate(db.execute("SELECT * FROM charges ORDER BY rowid")):
        k = r["attempt"]
        meta = json.loads(r["metadata"])
        q = meta["quote"]
        validate_quote(q)
        states = events.pop(k)
        require(
            r["binding"] == contract(policy, r["metadata"])
            and r["day"] == m["date"]
            and r["experiment"] == policy.experiment
            and meta["scope"] == scope
            and meta["execution"] == k
            and meta["strategy"] == STRATEGY
            and r["reserved"] == q["estimated_cost"]
            and r["input_bound"] == q["input_estimate"]
            and r["output_bound"] == 256
            and bool(r["valid"]) == ("valid" in states)
            and r["status"] in states
        )
        if m["part"] == "A":
            row = m["plan"][i]
            require(
                all(
                    meta[j] == row[j]
                    for j in (
                        "minute",
                        "actor",
                        "context",
                        "execution",
                        "logical",
                        "quote",
                    )
                )
                and meta["batch"] == digest([row])
            )
        if r["status"] != "estimated":
            require(
                r["status"] in ("unknown", "sent", "reserved", "unsent")
                and not r["valid"]
                and (r["cost"] == 0 if r["status"] == "unsent" else r["cost"] is None)
            )
            if r["status"] in ("unknown", "sent"):
                details.append(
                    {
                        "index": i + 1,
                        "unknown": r["reserved"],
                        "reason": "invalid_pick"
                        if k in invalid
                        else r["reason"] or "sent",
                    }
                )
            continue
        u = json.loads(r["usage"])
        cost, missing = price(u, "peak")
        require(
            not missing
            and cost == r["cost"]
            and r["actual_model"] == deepseek.MODEL
            and r["reason"] == "http_200"
            and r["confirmed"] is None
            and r["rate"] == PRICE_VERSION + "/peak"
        )
        faults = []
        if u["prompt_tokens"] > r["input_bound"]:
            faults.append("input_bound")
        if u["completion_tokens"] > 256:
            faults.append("output_bound")
        if cost > r["reserved"]:
            faults.append("estimate_overrun")
        require(
            sorted(faults) == (r["faults"] or "").split()
            and not (faults and r["valid"])
        )
        fp = hashlib.sha256(
            json.dumps([deepseek.MODEL, u, "peak"], sort_keys=True).encode()
        ).hexdigest()
        expected.append(
            (
                k,
                "receipt",
                fp,
                compact(
                    {
                        "matched": True,
                        "usage": u,
                        "cost": cost,
                        "faults": sorted(faults),
                    }
                ),
            )
        )
        rate = applicable(states["sent"], states["http_200"], holiday=False)
        charge = price(u, rate)[0]
        settlements.append((k, rate, charge, r["reserved"] - charge))
        if k in fallback:
            require(u["prompt_cache_hit_tokens"] == 0)
        details.append(
            {
                "index": i + 1,
                "estimate": r["input_bound"],
                "actual_minus_estimate": u["prompt_tokens"] - r["input_bound"],
                "usage": u,
                "assume_all_miss": k in fallback,
                "reserve": r["reserved"],
                "peak_cost": cost,
                "rate": rate,
                "rate_cost": charge,
                "faults": faults,
            }
        )
    require(
        not events
        and fallback <= {r[0] for r in db.execute("SELECT attempt FROM charges")}
    )
    require(
        [tuple(r) for r in db.execute("SELECT * FROM evidence ORDER BY rowid")]
        == expected
    )
    require(
        [tuple(x) for x in db.execute("SELECT * FROM settlements ORDER BY rowid")]
        == settlements
    )
    require(
        invalid
        <= {
            x[0]
            for x in db.execute(
                "SELECT attempt FROM charges WHERE status IN ('unknown','sent')"
            )
        }
    )
    return details
