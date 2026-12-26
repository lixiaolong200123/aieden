"""Fresh samples. Each response is adjudicated in its own disposable copy."""

from ..core import Conflict
from ..decisions import bind
from ..memory import compact
from ..p34a2_budget import unique
from ..p34a2_report import rate
from ..p34a2_run import ledger
from ..p34a_run import save
from ..pilot import quote, require
from ..projection import digest
from .budget import schedule
from .history import S, payload
from .route import transform


def plan(x, run):
    requests = []
    rows = []
    for cell, n in schedule():
        r = transform(
            x.world,
            x.context,
            x.request,
            ["A", run, cell, n],
            cell in ("A1", "A3"),
            cell in ("A2", "A3"),
        )
        meta = r.shuffle["presentation"]
        require(
            meta["eligibility"] == "符合"
            and len(meta["order"]) == 6
            and r.shuffle["inverse"] == x.request.shuffle["inverse"]
        )
        requests.append(r)
        rows.append(
            {
                "cell": cell,
                "sample": n,
                "actor": S,
                "minute": x.minute,
                "logical": r.logical,
                "context": r.context,
                "execution": r.execution,
                "quote": quote(r.body),
                "order": meta["order"],
                "semantic": meta["semantic"],
            }
        )
    unique([r.execution for r in requests] + [x.request.execution])
    by = {v["cell"]: r for v, r in zip(rows, requests, strict=True)}
    require(
        len({v["quote"]["sha256"] for v in rows}) == 4
        and compact(by["A0"].body) == compact(x.request.body)
        and all(
            compact(r.body) == compact(by[v["cell"]].body)
            for v, r in zip(rows, requests, strict=True)
        )
    )
    for k, j in (("A0", "A1"), ("A2", "A3")):
        data = payload(by[j])
        del data["pending_talk"]
        require(compact(data) == by[k].body["messages"][1]["content"])
    return rows, requests


def decide(x, row, r, action):
    opt = bind(x.context, r.view.decode(x.context, action))
    pick = r.shuffle["picks"][action["pick"] - 1]
    require(r.original(r.execution, pick) == action)
    return row | {
        "action": action,
        "pick": pick,
        "choice": opt.choice,
        "rank": row["order"].index(opt.choice) + 1,
        "adjudication": x.fork({S: pick}),
    }


def summary(results):
    cells = {}
    for cell in ("A0", "A1", "A2", "A3"):
        group = [r for r in results if r["cell"] == cell]
        counts = {
            k: sum(r["choice"] == k for r in group)
            for k in ("withdraw", "continue", "wait")
        }
        cells[cell] = counts | {
            "other": len(group) - sum(counts.values()),
            "withdraw_rate": rate(counts["withdraw"], len(group)),
            "same_pick": len({r["pick"] for r in group}) == 1
            if len(group) == 2
            else "NA",
            "samples": [
                {k: r[k] for k in ("sample", "choice", "rank", "pick", "adjudication")}
                for r in group
            ],
        }
    return {"说明": "固定对方接受的离线推演，每格至多两次，仅作描述", "cells": cells}


def probe(folder, x, run, adapter):
    stage = adapter.stage
    stage.plan, requests = plan(x, run)
    results = []
    stop = "完成八次"

    def checkpoint():
        save(
            folder / "checkpoint.json", {"results": results, "digest": digest(results)}
        )

    checkpoint()
    for row, r in zip(stage.plan, requests, strict=True):
        try:
            stage.reserve_batch([row], lambda: True)
            action = adapter.choose(r)
            result = decide(x, row, r, action)
            with stage.adoption([r.execution]):
                results.append(result)
                checkpoint()
            stage.batch = {}
        except Conflict as exc:
            if not str(exc).startswith("整批停止 "):
                stage.abort()
                raise
            stop = str(exc)
            break
        except ValueError:
            stage.abort()
            raise Conflict("非法返回，停止") from None
    with stage.write():
        stage.event("run", stop)
    b = {
        "results": results,
        "stop": stop,
        "gap": stage.gap,
        "bills": ledger(stage.db),
        "analysis": summary(results),
    }
    save(folder / "bundle.json", b)
    return b
