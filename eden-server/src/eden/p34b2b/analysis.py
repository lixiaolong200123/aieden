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


def markdown(result):
    import json

    require(not result["mock"])
    cost = result["cost"]
    lines = [
        f"# P3.4B-2B-R 实验 {result['part']} · {result['stop']}",
        "",
        f"出站 {cost['attempts']} 笔，按用量峰价估算 {cost['estimated']} 微元，按时段估算 {cost['time_rate_estimate']} 微元。未知 {cost['unknown']} 微元，未释放 {cost['held']} 微元。供应商实扣未确认。",
        "工程预留并非计费保证。缓存拆分缺失按全未命中，时段按北京时间，未核实法定节假日时保守计价。",
        "",
        "|序号|输入估算|实际输入|实际减估算|输出|命中 / 未命中|预留|峰价 / 时段微元|异常|",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for d in result["details"]:
        if "unknown" in d:
            lines.append(f"|{d['index']}|—|—|—|—|—|{d['unknown']}|未知|{d['reason']}|")
            continue
        u = d["usage"]
        split = (
            "缺失，按全未命中"
            if d["assume_all_miss"]
            else f"{u['prompt_cache_hit_tokens']} / {u['prompt_cache_miss_tokens']}"
        )
        lines.append(
            f"|{d['index']}|{d['estimate']}|{u['prompt_tokens']}|{d['actual_minus_estimate']}|{u['completion_tokens']}|{split}|{d['reserve']}|{d['peak_cost']} / {d['rate_cost']}|{', '.join(d['faults']) or '—'}|"
        )
    a = result["analysis"]
    if result["part"] == "A":
        lines.extend(
            ["", "|分钟|H|I|M|旧 H 参考|隔离寻找结果|", "|---|---|---|---|---|---|"]
        )

        def cell(x):
            text = x["choice"]
            if "pick" in x:
                text += f" #{x['pick']}"
            if x.get("peer"):
                text += f" {x['peer']}（线索 {x['age']} 分钟）"
            return text

        for n in a["nodes"]:
            choices = "|".join(cell(n["choices"][k]) for k in "HIM")
            reach = "、".join(k + " " + v[0] for k, v in n["reach"].items())
            lines.append(f"|{n['minute']}|{choices}|{n['old']}|{reach}|")
        lines.extend(["", "按已完成菜单统计寻找次数，年龄为离线对照信息。"])
        for k, v in a["counts"].items():
            lines.append(
                f"- {k} 选择寻找 {v['seek']} 次，有效 {6 - v['缺失'] - v['无效']} 次。"
            )
        for pair, v in a["changes"].items():
            diff = sum(n for change, n in v.items() if change.endswith("→seek")) - sum(
                n for change, n in v.items() if change.startswith("seek→")
            )
            total = sum(n for change, n in v.items() if "→" in change)
            lines.append(
                f"- {pair[0]}→{pair[1]} 有效配对 {total}，寻找净变化 {diff:+d}。"
                if total
                else f"- {pair} 暂无有效配对。"
            )
        lines.extend(
            [
                "",
                "只观察 6 个菜单，每格一次生成。H→I 描述身份增量，I→M 描述整组记忆增量。无法排除采样波动，不能归因至单个字段。没有执行选择，未据此推断自然轨迹。",
            ]
        )
    lines.extend(
        [
            "",
            "## 脱敏核验汇总",
            "",
            "```json",
            json.dumps(
                {"usage": cost["usage"], "analysis": a}, ensure_ascii=False, indent=2
            ),
            "```",
            "",
        ]
    )
    return "\n".join(lines)
