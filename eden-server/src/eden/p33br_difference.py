"""Owner-approved hourly subtraction, scoped to the single A timeout."""

import csv
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import StringIO

from .flash_budget import MODEL, RATES, VERSION, price
from .p33br_audit import KEY
from .pilot import require
from .projection import digest

SOURCE = "供应商汇总差额核算"
FIELDS = ("input_cache_hit_tokens", "input_cache_miss_tokens", "output_tokens")
LOCAL = ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "completion_tokens")


def hourly(raw, start, end):
    reader = csv.DictReader(StringIO(raw.decode("utf-8-sig")), strict=True)
    rows = list(reader)
    require(
        rows
        and len(reader.fieldnames) == len(set(reader.fieldnames))
        and all(
            None not in r and r["model"] == MODEL and r["name"] == MODEL for r in rows
        )
    )
    selected = []
    for r in rows:
        lo, hi = map(datetime.fromisoformat, (r["start_time_iso"], r["end_time_iso"]))
        require(lo < hi)
        if lo < end and hi > start:
            require(lo == start and hi == end)
            selected.append(r)
    return selected


def difference(a, amount, cost):
    start = datetime.fromisoformat(a.events[KEY][1][1]["北京"]).replace(
        minute=0, second=0, microsecond=0
    )
    end = start + timedelta(hours=1)
    require(a.synthetic or start.isoformat() == "2026-12-25T15:00:00+08:00")
    require(
        len(a.rows) == 48
        and all(
            start <= datetime.fromisoformat(a.events[k][1][1]["北京"]) < end
            for k in a.rows
        )
    )
    rows = hourly(amount, start, end)
    (paid,) = hourly(cost, start, end)
    require(
        paid["wallet_type"] == "Paid"
        and paid["currency"] == "CNY"
        and paid["user_id"]
        and all(r["user_id"] == paid["user_id"] for r in rows)
    )
    for field in ("api_key_name", "api_key", "project_id"):
        require(len({r[field] for r in rows}) == 1 and rows[0][field])
    by = {r["type"]: r for r in rows}
    require(
        len(rows) == len(by) == 4
        and set(by) == {*FIELDS, "request_count"}
        and by["request_count"]["amount"] == "48"
        and not by["request_count"]["price"]
    )
    rates = RATES["peak"]
    totals = []
    for field, rate in zip(FIELDS, rates, strict=True):
        r = by[field]
        require(
            Decimal(r["price"]) == Decimal(rate) / 100000000 and r["amount"].isdigit()
        )
        totals.append(int(r["amount"]))
    # All arithmetic in hundredths of a microyuan until final rounding.
    gross = sum(n * p for n, p in zip(totals, rates, strict=True))
    require(Decimal(paid["cost"]) == Decimal(gross) / 100000000)
    known = [r["usage"] for k, r in a.rows.items() if k != KEY]
    hit, miss, out = [
        n - sum(u[field] for u in known) for n, field in zip(totals, LOCAL, strict=True)
    ]
    usage = dict(zip(LOCAL, (hit, miss, out), strict=True))
    usage.update(prompt_tokens=hit + miss, total_tokens=hit + miss + out)
    rounded, missing = price(usage, "peak")
    exact = sum(n * p for n, p in zip((hit, miss, out), rates, strict=True))
    q = a.pending["quote"]
    require(
        not missing
        and 0 < out <= q["output_limit"]
        and hit + miss <= q["input_estimate"]
        and rounded <= a.pending["reserved"]
        and (a.synthetic or (hit, miss, out, exact) == (1536, 176, 5, 45344))
    )
    return {
        "source": SOURCE,
        "case_id": KEY,
        "currency": "CNY",
        "status": "estimated",
        "amount": rounded,
        "hundredths_microyuan": exact,
        "usage": usage,
        "rate": VERSION + "/peak",
        "window": start.isoformat(),
        "owner_exclusive": True,
        "faults": [],
        "reference": digest(
            [a.seal, sha256(amount).hexdigest(), sha256(cost).hexdigest()]
        ),
    }


def supplied(a):
    require(not a.synthetic)
    span = "2026-12-25_2026-12-25"
    folder = a.first.parent / "Downloads" / ("usage_data_" + span)
    paths = [folder / (name + "-" + span + ".csv") for name in ("amount", "cost")]
    require(
        not folder.is_symlink()
        and all(not p.is_symlink() and p.is_file() for p in paths)
    )
    return difference(a, *(p.read_bytes() for p in paths))
