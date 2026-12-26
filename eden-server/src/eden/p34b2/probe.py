from random import Random

from ..core import Conflict
from ..decisions import bind
from ..p34a2_budget import unique
from ..p34a2_run import ledger
from ..p34a_route import CONTACT, targets
from ..p34a_run import save
from ..pilot import quote, require
from ..projection import digest
from .engine import MODES, transform


def nodes(samples):
    selected = sorted(
        [
            (c, r, v)
            for c, r, v in samples
            if any(o.choice == "talk" for o in c.options)
        ],
        key=lambda x: (x[0].minute, x[0].actor_id, x[1].logical),
    )
    require(
        len(selected) == 9
        and sum(o.choice == "talk" for c, _, _ in selected for o in c.options) == 10
    )
    return selected


def plan(samples, run):
    order = list(enumerate(nodes(samples)))
    Random(34021).shuffle(order)
    rows = []
    requests = []
    for i, (idx, (c, original, values)) in enumerate(order):
        pos = i % 3
        for cell in MODES[pos:] + MODES[:pos]:
            r = transform(original, cell, values, ["A", run, idx])
            requests.append(r)
            rows.append(
                {
                    "node": idx,
                    "cell": cell,
                    "actor": c.actor_id,
                    "minute": c.minute,
                    "logical": r.logical,
                    "context": r.context,
                    "execution": r.execution,
                    "quote": quote(r.body),
                    "order": r.shuffle["presentation"]["order"],
                }
            )
    unique([r.execution for r in requests] + [r.execution for _, r, _ in samples])
    return rows, requests


def decide(x, row, r, action):
    c = nodes(x)[row["node"]][0]
    opt = bind(c, r.view.decode(c, action))
    pick = r.shuffle["picks"][action["pick"] - 1]
    require(r.original(r.execution, pick) == action)
    return row | {
        "action": action,
        "pick": pick,
        "choice": opt.choice,
        "peer": targets(c).get(opt.peer),
    }


def summary(results):
    groups = [{r["cell"]: r for r in results if r["node"] == i} for i in range(9)]
    complete = [g for g in groups if len(g) == 3]
    contrasts = {}
    for a, b in (("DYN", "N"), ("N", "H"), ("DYN", "H")):
        counts = {}
        for k in ("talk", "active", "continue", "quiet", "solitude", "postpone"):
            options = CONTACT if k == "active" else {k}
            cells = [0] * 4
            for g in complete:
                cells[
                    2 * int(g[a]["choice"] not in options)
                    + int(g[b]["choice"] not in options)
                ] += 1
            counts[k] = {
                "both": cells[0],
                "first": cells[1],
                "second": cells[2],
                "neither": cells[3],
                "difference": (cells[1] - cells[2]) / len(complete)
                if complete
                else "NA",
            }
        pairs = [(g[a], g[b]) for g in complete if g[a]["peer"] and g[b]["peer"]]
        changed = sum(x["peer"] != y["peer"] for x, y in pairs)
        counts["target_change"] = {
            "n": changed,
            "d": len(pairs),
            "rate": changed / len(pairs) if pairs else "NA",
        }
        contrasts[a + "-" + b] = counts
    return {
        "complete": len(complete),
        "missing": {
            str(i): sorted(set(MODES) - g.keys())
            for i, g in enumerate(groups)
            if len(g) < 3
        },
        "comparisons": contrasts,
        "nodes": [
            {
                "node": i,
                "choices": {
                    k: {f: r[f] for f in ("minute", "actor", "choice", "peer", "pick")}
                    for k, r in g.items()
                },
                "same": g["N"]["quote"] == g["DYN"]["quote"]
                if {"N", "DYN"} <= g.keys()
                else "NA",
                "discordant": any(
                    x["quote"] == y["quote"] and x["pick"] != y["pick"]
                    for x in g.values()
                    for y in g.values()
                ),
            }
            for i, g in enumerate(groups)
        ],
        "note": "仅完整三元组。每格一次，同人及时点重复，采样有波动，无法拆分单维作用或推断显著性、心理机制与因果。",
    }


def probe(folder, x, run, adapter):
    stage = adapter.stage
    stage.plan, requests = plan(x, run)
    results = []
    stop = "完成27次"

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
