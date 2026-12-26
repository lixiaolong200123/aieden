"""Separate stores, no restart path. Tape replay has no adapter."""

import json
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from .flash_budget import estimate, price
from .p33_budget import readonly
from .p33br_audit import DB, receipts
from .p34a2_budget import GroupStage, read, terms, unique
from .p34a2_fixture import Fixture
from .p34a2_report import aggregate, comparison, detail
from .p34a2_route import GROUPS
from .p34a_run import run, save
from .pilot import offline, require
from .projection import digest


def ledger(db):
    return {
        r["attempt"]: {
            k: r[k]
            for k in (
                "status",
                "valid",
                "reserved",
                "usage",
                "cost",
                "reason",
                "faults",
                "confirmed",
                "actual_model",
                "metadata",
            )
        }
        for r in db.execute("SELECT * FROM charges ORDER BY rowid")
    }


def accounting(bills):
    def total(field, statuses):
        return sum(x[field] or 0 for x in bills.values() if x["status"] in statuses)

    usage = Counter()
    for x in bills.values():
        if x["usage"]:
            usage.update(json.loads(x["usage"]))
    return {
        "attempts": sum(
            x["status"] not in ("unsent", "reserved") for x in bills.values()
        ),
        "usage": dict(usage),
        "estimated": sum(x["cost"] or 0 for x in bills.values()),
        "reserve_sum": sum(x["reserved"] for x in bills.values()),
        "unknown": total("reserved", ("sent", "unknown")),
        "held": total("reserved", ("reserved",)),
        "confirmed": sum(
            x["confirmed"] is not None and x["status"] != "unsent"
            for x in bills.values()
        ),
    }


def package(data, ev, bills, gap):
    rows, trace = detail(data, ev, bills)
    quotes = Counter()
    paid = {x["execution"]: x for x in data["decisions"] if x["route"] == "social"}
    require(set(bills) <= paid.keys())
    for key, r in paid.items():
        q = r["quote"]
        quotes[r["minute"]] += q["estimated_cost"]
        if r["adopted"]:
            x = bills[key]
            meta = json.loads(x["metadata"])
            require(
                x["status"] == "estimated"
                and x["valid"]
                and not x["faults"]
                and x["actual_model"] == "deepseek-flash"
                and x["reason"] == "http_200"
                and x["confirmed"] is None
                and price(json.loads(x["usage"]), "peak") == (x["cost"], False)
                and x["reserved"]
                == q["estimated_cost"]
                == estimate(q["input_estimate"], 256)
                and all(
                    meta[k] == r[k]
                    for k in (
                        "execution",
                        "context",
                        "logical",
                        "minute",
                        "actor",
                        "quote",
                    )
                )
            )
    b = {"record": data, "events": ev, "nodes": rows, "windows": trace, "bills": bills}
    b["summary"] = aggregate(b, data["end"]) | {
        "end": data["end"],
        "stop": data["stop"],
        "together": data["together"],
        "gap": gap,
        "max_batch": max(quotes.values(), default=0),
        "cost": accounting(bills),
    }
    b["summary"]["attempted"] = dict(
        Counter(
            "adopted"
            if r["adopted"]
            else "budget"
            if gap
            else "not_adopted"
            if r["valid"]
            else "failed"
            if r["sent"]
            else "unsent"
            for r in rows
            if r["route"] == "social"
        )
    )
    return b


def group(folder, group, stage, adapter):
    adapter.condition = GROUPS[group]
    with TemporaryDirectory() as tmp:
        # Preserve the transactional world itself if a paid process is interrupted.
        target = Path(tmp) if stage.policy.synthetic else folder / "world"
        data, ev = run(target, adapter, checkpoint=folder / "checkpoint.json")
    with stage.write():
        stage.event("run", data["stop"])
    require(not stage.policy.synthetic or not adapter.outbound)
    b = package(data, ev, ledger(stage.db), stage.gap)
    save(folder / "bundle.json", b)
    replay(folder)
    return b


def replay(folder):
    with offline(), TemporaryDirectory() as tmp:
        cp = read(folder / "checkpoint.json")
        require(cp["digest"] == digest(cp["data"]))
        path = folder / "bundle.json"
        if not path.exists():
            data, _ = run(Path(tmp), record=cp["data"], prefix=True)
            require(data["world"] == cp["world"])
            return None
        b = read(path)
        record = b["record"]
        require(record["condition"] == list(GROUPS[folder.name]))
        data, ev = run(Path(tmp), record=record)
        require(
            cp["world"] == data["world"]
            and all(data[k] == v for k, v in cp["data"].items())
        )
        bills = b["bills"]
        if (folder / DB).exists():
            with closing(readonly(folder / DB)) as db:
                require(ledger(db) == bills)
                if record["end"] == 1860:
                    receipts(db)
        require(package(record, ev, bills, b["summary"]["gap"]) == b)
        return b


def summary(source, bundles):
    unique([x["execution"] for b in bundles.values() for x in b["record"]["decisions"]])
    for b in bundles.values():
        state = b["record"]["initial_state"]
        require(
            digest({k: v for k, v in state.items() if k not in ("run_id", "world_id")})
            == terms()["initial"]
        )
    return {
        "source": source,
        "groups": {k: v["summary"] for k, v in bundles.items()},
        "comparison": comparison(bundles),
    }


def dry(out, strategy):
    with offline():
        out.mkdir()
        save(out / "manifest.json", {"source": "合成/" + strategy, "terms": terms()})
        bundles = {}
        prior = (0, 0)
        for g in terms()["order"]:
            folder = out / g
            folder.mkdir()
            stage = GroupStage(folder / DB, g, prior)
            with closing(stage.db):
                adapter = Fixture(stage, GROUPS[g], g, strategy)
                b = bundles[g] = group(folder, g, stage, adapter)
                cost = b["summary"]["cost"]
                prior = prior[0] + cost["attempts"], prior[1] + cost["estimated"]
                require(b["record"]["end"] == 1860 or stage.local_stop)
        s = summary("合成/" + strategy, bundles)
        if strategy == "continue":
            for a, b in (("G0", "G2"), ("G1", "G3")):
                require(
                    bundles[a]["record"]["trajectory"]
                    == bundles[b]["record"]["trajectory"]
                    and bundles[a]["events"] == bundles[b]["events"]
                )
        save(out / "summary.json", s)
        return s
