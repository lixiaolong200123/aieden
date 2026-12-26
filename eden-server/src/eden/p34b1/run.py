"""One world, one authorization. Use the sealed batch and receipt implementation."""

import json
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from .. import p34a_run, pilot_local
from ..p33br_audit import DB
from ..p33br_budget import today
from ..p34a2_budget import read
from ..p34a3 import budget, day, run
from ..p34a3.history import archive
from ..p34a_budget import Policy
from ..p34a_route import ROOT
from ..p34a_run import events, save
from ..pilot import offline, require
from ..projection import digest
from .parallel import VERSION, installed
from .report import analysis

PUBLIC = ROOT / "reports/p34b1/sample.json"


def root():
    return pilot_local.directory().with_name(".eden-" + VERSION)


def terms():
    base = budget.terms()
    files = sorted(Path(__file__).parent.glob("*.py")) + sorted(
        (ROOT / "scripts").glob("*p34b1*")
    )
    return {k: v for k, v in base.items() if k not in ("caps", "order", "cells")} | {
        "stage": VERSION,
        "seed": 1,
        "baseline": "e45e56ba9119a6e7175bd58591050c0b451d1bb1",
        "policy": digest({p.name: p.read_text() for p in files}),
        "calls": 32,
        "target": 100000,
        "metrics": "talk / committed intervals",
        "stop": "整批不足零发送，首次故障停止，不重试、不恢复",
        "reserve": "最终请求 UTF-8 字节数×2+1024，全部未命中，输出256，整批预留",
    }


def policy(part, synthetic):
    require(part == "B")
    return Policy(synthetic, VERSION + "/B", 100000, 32)


class Stage(budget.Stage):
    def __init__(self, path, **kwargs):
        super().__init__(path, "B", **kwargs)

    def directory(self, approval):
        require(approval["part"] == "B")
        return root()

    def policy_for(self, synthetic):
        return policy(self.part, synthetic)

    def verified_terms(self):
        return self.approval["date"] == today() and self.approval["terms"] == terms()


def intervals(audit):
    ev = events(audit)
    pairs = {
        x["key"]: [x["sender"], x["receiver"]]
        for x in ev
        if x["kind"] == "proposal" and x["activity"] == "talk"
    }
    for row in audit:
        if row["kind"] == "interval":
            d = json.loads(row["body"])
            ev.append(
                dict(
                    kind="interval",
                    actor=row["owner_id"],
                    minute=row["minute"],
                    pair=pairs[d["key"]],
                    **d,
                )
            )
    return ev


@contextmanager
def runtime():
    original = p34a_run.start

    def open_world(*args, **kwargs):
        e = original(*args, **kwargs)
        connections.callback(e.gateway.ledger.db.close)
        return e

    with (
        ExitStack() as connections,
        patch.object(p34a_run, "start", open_world),
        installed(),
        patch.object(p34a_run, "events", intervals),
        patch.object(day, "simulate", p34a_run.run),
        patch.object(day, "analysis", analysis),
        patch.object(run, "analysis", analysis),
        patch.object(run, "terms", terms),
        patch.object(run, "policy", policy),
    ):
        yield


def execute(folder, m, stage, adapter):
    with runtime():
        return run.execute(folder, None, m, stage, adapter)


def replay(folder, synthetic=False):
    m = read(folder / "manifest.json")
    require(m["part"] == "B" and m["terms"] == terms())
    with runtime():
        v = run.check(folder, None, m, synthetic)
    if (folder / "sealed.json").exists():
        b = read(folder / "bundle.json")
        require(
            read(folder / "sealed.json")
            == digest([m, b, read(folder / "checkpoint.json")])
        )
        if v["safe"]:
            record = b["record"]
            archive(
                folder,
                record
                | {"decisions": [r for r in record["decisions"] if r["adopted"]]},
                True,
            )
    else:
        v["safe"] = False
    return v


def dry(out):
    from ..p34a2_fixture import Fixture
    from ..p34a2_route import GROUPS

    results = {}
    with offline():
        for strategy in ("continue", "once"):
            f = out / strategy
            f.mkdir(parents=True)
            m = {
                "part": "B",
                "source": "合成",
                "terms": terms(),
                "plan": [],
                "date": today(),
            }
            save(f / "manifest.json", m)
            stage = Stage(f / DB)
            with closing(stage.db):
                adapter = Fixture(stage, GROUPS["G3"], VERSION, strategy)
                v = execute(f, m, stage, adapter)
                require(v["stop"] == "完整一天" and not adapter.outbound)
                results[strategy] = v
        save(out / "summary.json", results)
    return results


def sample(results):
    return {
        "来源": "双策略合成日，真实请求 0",
        "条款": digest(terms()),
        **{
            k: dict(
                模拟请求=v["cost"]["attempts"],
                模拟微元=v["cost"]["estimated"],
                **v["analysis"]["分组"]["全部"],
            )
            for k, v in results.items()
        },
    }
