"""Sealed runs, ledger-backed offline verification and synthetic rehearsal."""

import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from ..p33_budget import readonly
from ..p33br_audit import DB
from ..p33br_budget import append, today
from ..p34a2_budget import read
from ..p34a2_fixture import Fixture
from ..p34a2_route import GROUPS
from ..p34a2_run import accounting, ledger, package
from ..p34a_budget import Adapter
from ..p34a_route import ROOT
from ..p34a_run import save
from ..pilot import offline, require
from ..projection import digest
from .budget import CAP, Stage, policy, terms
from .day import analysis, day, replay_day
from .fixture import artificial, sample
from .history import verify_db
from .probe import decide, plan, probe, summary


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


def check(folder, x, m, synthetic=False, *, archived=False):
    part = m["part"]
    current = terms()
    require(m["source"] == ("合成" if synthetic else "真实"))
    if archived and not synthetic and m["terms"] != current:
        # Only the sealed pre-publication build is eligible for read-only replay.
        # All experimental parameters must still match the published build.
        require(
            digest(m["terms"])
            == "47ad82e39bf06c106f49f88b642c75fbfa3c18e7f181639deee4f9bd0e67358b"
            and digest(current) == read(ROOT / "reports/p34a3/sample.json")["terms"]
            and m["terms"] | {"extension": current["extension"]} == current
        )
    else:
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
        require(part == "B" and m["plan"] == [])
        prefix = replay_day(cp, b)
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
            partial = summary(cp["results"])
        else:
            data, ev = prefix
            adopted = {
                r["execution"]: bills[r["execution"]]
                for r in data["decisions"]
                if r["route"] == "social"
            }
            partial = analysis(package(data, ev, adopted, None))
        return {
            "safe": False,
            "stop": "中断，仅核验完整前缀，账本可能领先",
            "gap": None,
            "cost": money(bills),
            "analysis": partial,
        }
    with closing(readonly(folder / DB)) as db:
        require(ledger(db) == b["bills"])
        scope = db.execute("SELECT scope FROM authorization").fetchone()[0]
    require(synthetic or scope == digest(m))
    complete = b["stop"] == ("完成八次" if part == "A" else "完整一天")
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
            require(complete == (len(b["results"]) == 8))
    return {
        "stop": b["stop"],
        "gap": b["gap"],
        "cost": money(b["bills"]),
        "analysis": b["analysis"],
        "safe": bool(complete or shortage),
    }


def execute(folder, x, m, stage, adapter):
    part = m["part"]
    try:
        b = probe(folder, x, m["run"], adapter) if part == "A" else day(folder, adapter)
    finally:
        adapter.secret = None
    require(not stage.policy.synthetic or not adapter.outbound)
    with offline():
        result = check(folder, x, m, stage.policy.synthetic)
    require(result and result["safe"] and result["cost"] == money(ledger(stage.db)))
    append(folder / "sealed.json", digest([m, b, read(folder / "checkpoint.json")]))
    return result


def dry(out, x=None):
    with offline(), TemporaryDirectory() as tmp:
        if x is None:
            x = sample(Path(tmp) / "fixture")
        out.mkdir()
        prior = (0, 0)
        reports = {}
        for part in CAP:
            folder = out / part
            folder.mkdir()
            m = {
                "part": part,
                "source": "合成",
                "run": "fixture-" + part,
                "terms": terms(),
                "date": today(),
                "plan": plan(x, "fixture-A")[0] if part == "A" else [],
            }
            save(folder / "manifest.json", m)
            s = Stage(folder / DB, part, prior)
            with closing(s.db):
                a = Adapter(s)
                if part == "B":
                    a = Fixture(s, GROUPS["G3"], "day", "continue")
                    a.transport = httpx.MockTransport(artificial)
                v = reports[part] = execute(folder, x, m, s, a)
                require(v["stop"] == ("完成八次" if part == "A" else "完整一天"))
                prior = v["cost"]["attempts"], v["cost"]["estimated"]
        save(out / "summary.json", reports)
        return reports


def public(reports):
    cells = reports["A"]["analysis"]["cells"]
    return {
        "来源": "合成夹具，912 分钟发起，913 分钟抽样。无真实请求。",
        "terms": digest(terms()),
        "A": {
            k: {n: v for n, v in cell.items() if n != "samples"}
            for k, cell in cells.items()
        },
        "B": {k: v for k, v in reports["B"]["analysis"].items() if k != "proposals"},
        "模拟微元": {k: r["cost"]["estimated"] for k, r in reports.items()},
    }
