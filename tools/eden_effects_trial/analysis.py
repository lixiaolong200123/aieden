"""Read only. Never infer a pair from independent group frequencies."""

from collections import Counter

from eden.pilot import require

from .plan import L, h


def events(pairs):
    counts = Counter(x["event"] for x in pairs)
    return dict(
        complete=len(pairs),
        farewell=sum(x["farewell"] for x in pairs),
        **{k: counts[k] for k in ("pre", "parent", "heard", "pass")},
    )


def analyze(state=None):
    public = h.public()
    cells = {tuple(c["picks"]): c for c in public["cells"]}
    origins = {
        c["picks"][1]: c["own_source"]
        for c in public["cells"]
        if c["actions"][1] == "share"
    }
    menus = public["menus"]
    groups = {}
    records = []
    pairs = []
    for version in ("V0", "V1"):
        for actor, menu in menus.items():
            groups[actor + version] = {
                "valid": 0,
                "actions": dict.fromkeys([r[1] for r in menu], 0),
                "numbers": {str(r[0]): 0 for r in menu},
            }
    result = {
        "status": "not_run",
        "planned": 12,
        "attempted": None,
        "confirmed": None,
        "receipts": None,
        "valid": None,
        "missing": None,
        "complete_pairs": None,
        "groups": None,
        "records": None,
        "pairs": None,
        "by_version": None,
        "charges": None,
        "unsent": None,
        "reserved": None,
        "released": None,
        "occupied": None,
        "time_estimate": None,
        "sealed": None,
        "over_budget": None,
        "stop": None,
        "simulation": None,
        "stay_delta": None,
        "share_delta": None,
        "settled": None,
        "risk": None,
        "supplier_debit": None,
    }
    if state is None:
        return result
    for row in state["rows"]:
        if "pick" not in row:
            continue
        group = groups[row["body"]]
        n = row["pick"]
        (entry,) = [x for x in menus[row["actor"]] if x[0] == n]
        group["valid"] += 1
        group["numbers"][str(n)] += 1
        group["actions"][entry[1]] += 1
        records.append(
            {
                "slot": row["slot"],
                "actor": row["actor"],
                "version": row["version"],
                "round": row["round"],
                "pick": n,
                "action": entry[1],
                "form": entry[2],
                "origin_kind": origins[n] if entry[1] == "share" else None,
                "goal": entry[3],
                "room": entry[4],
            }
        )
    for i in range(0, len(records) - 1, 2):
        left, right = records[i : i + 2]
        # Even batches reverse the speaker/listener send order.
        batch = left["slot"] // 2 + 1
        if batch % 2 == 0:
            left, right = right, left
        cell = cells[left["pick"], right["pick"]]
        require(cell["actions"] == [left["action"], right["action"]])
        event = cell["block"] or ("heard" if cell["effective"] else "pass")
        pairs.append(
            {
                "batch": batch,
                "version": state["rows"][i]["version"],
                "event": event,
                "farewell": cell["farewell"],
            }
        )
    for group in groups.values():
        if not group["valid"]:
            group.update(actions=None, numbers=None)
    full = state["sealed"] and state["stop"] == "complete"
    if full:
        delta = (
            groups[L + "V1"]["actions"]["stay"] - groups[L + "V0"]["actions"]["stay"]
        )
        result.update(stay_delta=delta, share_delta=delta / 3)
    return (
        result
        | {k: v for k, v in state.items() if k not in ("head", "rows", "length")}
        | {
            "status": "complete" if full else "partial",
            "groups": groups,
            "charges": [
                {
                    k: v
                    for k, v in r.items()
                    if k
                    in (
                        "slot",
                        "reserve",
                        "confirmed",
                        "received",
                        "peak",
                        "time_estimate",
                        "error",
                        "usage",
                        "fallback",
                    )
                }
                for r in state["rows"]
            ],
            "records": records,
            "complete_pairs": len(pairs),
            "pairs": pairs,
            "by_version": {
                v: events([p for p in pairs if p["version"] == v]) for v in ("V0", "V1")
            },
            "simulation": {"label": "固定动作下的引擎推演", "counts": events(pairs)},
        }
    )
