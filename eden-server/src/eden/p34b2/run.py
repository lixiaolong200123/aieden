"""Sealed runs, ledger-backed offline verification and synthetic rehearsal."""

import json
from contextlib import closing
from functools import partial
from unittest.mock import patch

from ..p33_budget import readonly
from ..p33br_audit import DB
from ..p33br_budget import append
from ..p34a2_budget import read
from ..p34a2_run import accounting, ledger, package
from ..p34a3 import day as legacy
from ..p34a3.history import archive, verify_db
from ..p34a_budget import Adapter
from ..p34b1.run import runtime
from ..pilot import offline, require
from ..projection import digest
from .budget import policy, terms
from .engine import simulate
from .probe import decide, plan, probe, summary
from .report import analysis


def money(bills):
    return accounting(bills) | {
        "供应商确认微元": sum(
            x["confirmed"] or 0 for x in bills.values() if x["status"] != "unsent"
        )
        if any(
            x["confirmed"] is not None and x["status"] != "unsent"
            for x in bills.values()
        )
        else "未确认"
    }


def costs(folder):
    with closing(readonly(folder / DB)) as db:
        return money(ledger(db))


def check(folder, x, m, synthetic=False, *, mode="DYN"):
    part = m["part"]
    current = terms()
    require(m["source"] == ("合成" if synthetic else "真实"))
    require(m["terms"] == current)
    cp = read(folder / "checkpoint.json")
    b = read(folder / "bundle.json") if (folder / "bundle.json").exists() else None
    if part == "A":
        rows, requests = plan(x, m["run"])
        require(m["plan"] == rows and cp["digest"] == digest(cp["results"]))
        for i, v in enumerate(cp["results"]):
            require(v == decide(x, rows[i], requests[i], v["action"]))
        if b:
            require(
                cp["results"] == b["results"] and summary(b["results"]) == b["analysis"]
            )
            require(list(b["bills"]) == [r["execution"] for r in b["results"]])
            for row in b["results"]:
                meta = json.loads(b["bills"][row["execution"]]["metadata"])
                require(
                    all(
                        row[k] == meta[k]
                        for k in (
                            "actor",
                            "minute",
                            "logical",
                            "execution",
                            "context",
                            "quote",
                        )
                    )
                )
    else:
        require(
            part == "B"
            and m["plan"] == []
            and cp["binding"]
            == digest([cp["digest"], cp["world"], cp["inner"][-1]["digest"]])
        )
        with (
            runtime(),
            patch.object(
                legacy, "simulate", partial(simulate, mode=mode, expected=cp["inner"])
            ),
            patch.object(legacy, "analysis", analysis),
        ):
            if b:
                require(b["record"]["inner"] == cp["inner"])
            prefix = legacy.replay_day(cp, b)
    if not b:
        with closing(readonly(folder / DB)) as db:
            bills = ledger(db)
            require(
                synthetic
                or db.execute("SELECT scope FROM authorization").fetchone()[0]
                == digest(m)
            )
        if part == "A":
            for row in cp["results"]:
                bill = bills[row["execution"]]
                require(
                    bill["valid"]
                    and json.loads(bill["metadata"])["quote"] == row["quote"]
                )
            prefix_analysis = summary(cp["results"])
        else:
            data, ev = prefix
            adopted = {
                r["execution"]: bills[r["execution"]]
                for r in data["decisions"]
                if r["route"] == "social"
            }
            prefix_analysis = analysis(package(data, ev, adopted, None))
        return {
            "safe": False,
            "stop": "中断，仅核验完整前缀，账本可能领先",
            "ledger_ahead": len(bills)
            - (len(cp["results"]) if part == "A" else len(adopted)),
            "gap": None,
            "cost": money(bills),
            "analysis": prefix_analysis,
        }
    with closing(readonly(folder / DB)) as db:
        require(ledger(db) == b["bills"])
        scope = db.execute("SELECT scope FROM authorization").fetchone()[0]
    require(synthetic or scope == digest(m))
    complete = b["stop"] == ("完成27次" if part == "A" else "完整一天")
    shortage = (
        b["stop"].startswith("整批停止 ")
        and b["gap"]
        and set(b["gap"]["reasons"])
        <= {
            "experiment",
            "experiment_attempts",
            "可用额度不足",
            "共享余额不足",
            "daily",
            "phase",
        }
    )
    if complete or shortage:
        verify_db(
            folder, scope, policy(part, synthetic), b["bills"], b["stop"], m["date"]
        )
        if part == "B":
            require(
                set(b["bills"])
                == {
                    r["execution"]
                    for r in b["record"]["decisions"]
                    if r["adopted"] and r["route"] == "social"
                }
            )
        else:
            require(complete == (len(b["results"]) == 27))
    if part == "B" and (complete or shortage):
        record = b["record"]
        archive(
            folder,
            record | {"decisions": [r for r in record["decisions"] if r["adopted"]]},
            True,
        )
    committed = (
        len(b["results"])
        if part == "A"
        else sum(
            r["route"] == "social" and r["adopted"] for r in b["record"]["decisions"]
        )
    )
    return {
        "ledger_ahead": len(b["bills"]) - committed,
        "stop": b["stop"],
        "gap": b["gap"],
        "cost": money(b["bills"]),
        "analysis": b["analysis"],
        "safe": bool(complete or shortage),
    }


def execute(folder, x, m, stage, adapter, mode="DYN"):
    require(stage.policy.synthetic or (mode == "DYN" and type(adapter) is Adapter))
    part = m["part"]
    try:
        if part == "A":
            b = probe(folder, x, m["run"], adapter)
        else:
            with (
                runtime(),
                patch.object(legacy, "simulate", partial(simulate, mode=mode)),
                patch.object(legacy, "analysis", analysis),
            ):
                b = legacy.day(folder, adapter)
    finally:
        adapter.secret = None
    require(not stage.policy.synthetic or not adapter.outbound)
    with offline():
        result = check(folder, x, m, stage.policy.synthetic, mode=mode)
    require(result and result["safe"] and result["cost"] == money(ledger(stage.db)))
    append(folder / "sealed.json", digest([m, b, read(folder / "checkpoint.json")]))
    return result


def replay(folder, x=None, synthetic=False, mode="DYN"):
    m = read(folder / "manifest.json")
    v = check(folder, x, m, synthetic, mode=mode)
    if (folder / "sealed.json").exists():
        require(
            read(folder / "sealed.json")
            == digest(
                [m, read(folder / "bundle.json"), read(folder / "checkpoint.json")]
            )
        )
    else:
        v["safe"] = False
    return v
