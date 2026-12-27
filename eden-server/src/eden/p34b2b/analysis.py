"""Only aggregate fields and fictional participants leave the local audit."""

from collections import Counter

from ..p34a_route import targets
from ..p34b2a.report import metrics
from ..pilot import require
from .people import aliases


def answer(nodes, row, r, action):
    c, _, book = nodes[row["minute"]]
    i = action["pick"] - 1
    pick = r.shuffle["picks"][i]
    require(r.original(r.execution, pick) == action)
    o = c.options[i]
    category = (
        ("其他移动" if o.attempt else "原地调整")
        if o.choice == "postpone"
        else o.choice
    )
    return {
        "pick": pick,
        "choice": category,
        "peer": targets(c).get(o.peer),
        "age": book.lookup(c.actor_id, o.peer, c.minute, "M")["last_seen_age_min"]
        if o.peer
        else None,
    }


def paired(report, results, invalid=None):
    rows = []
    counts = {
        k: Counter(
            dict.fromkeys(
                ["seek", "knock", "其他移动", "原地调整", "continue", "无效", "缺失"], 0
            )
        )
        for k in "HIM"
    }
    changes = {k: Counter() for k in ("HI", "IM", "HM")}
    same = []
    for n in report["nodes"]:
        t = n["t"]
        cells = {}
        for k in "HIM":
            missing = "无效" if invalid == (t, k) else "缺失"
            v = results.get((t, k), {"choice": missing})
            counts[k][v["choice"]] += 1
            cells[k] = v
        for pair, counter in changes.items():
            a, b = [cells[k] for k in pair]
            if "pick" in a and "pick" in b:
                counter[a["choice"] + "→" + b["choice"]] += 1
                if a["peer"] and b["peer"] and a["peer"] != b["peer"]:
                    counter["目标切换"] += 1
        if "pick" in cells["H"]:
            same.append(cells["H"]["pick"] == n["old"])
        rows.append(
            {
                "minute": t,
                "old": n["old"],
                "choices": cells,
                "reach": {x["target"]: x["reach"] for x in n["items"] if x["reach"]},
            }
        )
    return {
        "nodes": rows,
        "counts": counts,
        "changes": changes,
        "historical_match": [sum(same), len(same)],
    }


def trajectory(day, old):
    m = metrics(day)

    def index(rows):
        return {
            (r["minute"], r["actor"]): r
            for r in rows
            if r["minute"] >= 1155 and r["route"] == "social"
        }

    a, b = index(old["decisions"]), index(day.decisions)
    diffs = []
    for key in sorted(a.keys() | b.keys()):
        if key[0] > day.e._state.current_time:
            break
        u, v = a.get(key, {}), b.get(key, {})
        same = u.get("quote") == v.get("quote")

        def selection(x):
            return [x.get(k) for k in ("display_pick", "choice", "peer", "option_id")]

        if not same or selection(u) != selection(v):
            diffs.append(
                {
                    "minute": key[0],
                    "actor": key[1],
                    "origin": v.get("origin", u.get("origin", "ordinary")),
                    "request_changed": not same,
                    "choice_changed": selection(u) != selection(v),
                    "old": selection(u)[:3],
                    "new": selection(v)[:3],
                }
            )
    slots = []
    for x in m["检查"]:
        t = x["minute"]
        r = b.get((t, x["actor"]), {})
        move = next((j for j in m["移动"] if j["minute"] == t), {})
        actor = x["actor"]
        arrival = move.get("arrival")
        target = move.get("target")
        together = None
        if target and arrival is not None:
            together = 0
            for minute, who, _, _, refs, _ in day.minutes:
                if who != actor or minute < arrival:
                    continue
                if target not in [aliases(actor)[k] for k in refs or ()]:
                    break
                together += 1
        links = [p for p in m["提议"] if p["key"] in move.get("proposals", [])]
        slots.append(
            {
                "minute": t,
                "actor": x["actor"],
                "eligibility": x["reason"],
                "shown": x["shown"],
                "choice": x.get("choice"),
                "target": r.get("peer"),
                "departed": bool(move and move["status"] != "未出发"),
                "target_minutes_from_arrival": together,
                "initiated_on_arrival": [
                    [
                        p["receiver"],
                        p["delivered"],
                        p["accepted"] and not p["blocked"],
                        p["opened"],
                        len(p["satisfied"]) >= 2,
                    ]
                    for p in links
                ],
                "journey": {
                    k: move.get(k)
                    for k in ("status", "dest", "arrival", "found", "peers")
                },
            }
        )
    proposals = [{k: v for k, v in p.items() if k != "key"} for p in m["提议"]]
    return {
        "end": m["区间"][1],
        "slots": slots,
        "pairs": m["居民对"] if m["区间"][1] > 1155 else None,
        "historical_reviews": [
            [x["minute"], x["actor"], x.get("choice")] for x in old["checks"]
        ],
        "proposals": proposals,
        "interactions": [
            [t, a, aliases(a)[ref], kind, direction]
            for t, _, a, ref, key, kind, direction in day.book.evidence.values()
            if t >= 1155
        ],
        "public_moves": [x for x in slots if x["journey"]["dest"] and not x["target"]],
        "ordinary_arrivals": [
            [a, t]
            for a, v in m["居民"].items()
            for t, why in v["相遇"]
            if why == "本人抵达"
            and not any(x["actor"] == a and x["journey"]["arrival"] == t for x in slots)
        ],
        "first_request": next((x for x in diffs if x["request_changed"]), None),
        "first_choice": next((x for x in diffs if x["choice_changed"]), None),
        "ordinary": [x for x in diffs if x["origin"] == "ordinary"],
    }
