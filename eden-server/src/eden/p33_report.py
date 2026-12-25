"""Descriptive statistics from audited choices only."""

import json
from collections import Counter
from itertools import groupby

from .memory import compact
from .pilot_report import LABELS


def usable(r):
    return bool(r["valid"] and r["adopted"] and r["replay"])


def score(r):
    if not usable(r):
        return None
    return int(r["accepted"] and r["target"] == r["focus"])


def ratio(n, d):
    return f"{n}/{d}" if d else "不可估计"


def contrast(blocks, a, b):
    diffs = [x[a] - x[b] for x in blocks if None not in (x[a], x[b])]
    return {
        "mean": ratio(sum(diffs), len(diffs)),
        "n": len(diffs),
        "increase": diffs.count(1),
        "decrease": diffs.count(-1),
        "same": diffs.count(0),
    }


def analyze(rows):
    groups = {g: {} for g in ("E3", "E1", "E2", "E4")}
    incomplete = []
    for key, items in groupby(rows, key=lambda r: r["block"]):
        pair = list(items)
        g = pair[0]["group"]
        complete = all(map(usable, pair))
        if not complete:
            incomplete.append(key)
        if g == "E3":
            value = {r["history"]: score(r) for r in pair}
            r = pair[0]
            value.update(
                focus=r["focus"], position=1 if r["first"] == r["focus"] else 2
            )
        else:
            if g == "E2":
                pair.sort(key=lambda r: r["extraversion"])
            a, b = pair
            both = complete and a["accepted"] and b["accepted"]
            value = {
                "complete": complete,
                "both": both,
                "switched": a["target"] != b["target"] if both else None,
                "first_twice": a["position"] == b["position"] == 1 if both else None,
                "delta": int(b["accepted"]) - int(a["accepted"]) if complete else None,
            }
        groups[g][key] = value
    groups["contrasts"] = {
        a + "−" + b: contrast(groups["E3"].values(), a, b)
        for a, b in [("H1", "H0"), ("H2", "H0"), ("H1", "H2")]
    }
    groups["strata"] = {}
    for field in ("focus", "position"):
        for level in ("A02", "A03") if field == "focus" else (1, 2):
            sample = [v for v in groups["E3"].values() if v[field] == level]
            rates = {}
            for h in ("H0", "H1", "H2"):
                vals = [v[h] for v in sample if v[h] is not None]
                rates[h] = ratio(sum(vals), len(vals))
            groups["strata"][str(level)] = rates
    groups["E3_counts"] = {}
    for h in ("H0", "H1", "H2"):
        valid = [r for r in rows if r["history"] == h and usable(r)]
        groups["E3_counts"][h] = {
            "focus": sum(map(score, valid)),
            "other": sum(r["accepted"] and not score(r) for r in valid),
            "none": sum(not r["accepted"] for r in valid),
            "n": len(valid),
        }
    groups["E2_rates"] = {}
    for level in (0.2, 0.8):
        valid = [r for r in rows if r["extraversion"] == level and usable(r)]
        groups["E2_rates"][str(level)] = ratio(
            sum(r["accepted"] for r in valid), len(valid)
        )
    for g in ("E1", "E4"):
        pairs = [p for p in groups[g].values() if p["both"]]
        groups[g + "_repeat"] = ratio(sum(not p["switched"] for p in pairs), len(pairs))
    attempts = sum(r["attempted"] for r in rows)
    return dict(
        source=rows[0]["source"],
        real_attempts=attempts if rows[0]["source"] == "真实" else 0,
        attempts=attempts,
        valid=sum(r["valid"] for r in rows),
        adopted=sum(r["adopted"] for r in rows),
        unrun=len(rows) - attempts,
        incomplete=incomplete,
        complete_blocks=10 - len(incomplete),
        actions=dict(Counter(r["action"] for r in rows if usable(r))),
        **groups,
    )


def markdown(s, rows):
    lines = [
        f"# P3.3 居民观察 · {s['source']}",
        "",
        f"真实尝试 {s['real_attempts']}。本表{s['source']}尝试 {s['attempts']}，有效 {s['valid']}，采纳 {s['adopted']}，完整块 {s['complete_blocks']}/10，未运行 {s['unrun']}。",
        f"停止原因为{s['stop']}。未完整块为 {', '.join(s['incomplete']) or '无'}。",
    ]
    if s["source"] == "模拟":
        lines.append(
            "以下选择来自内存固定编号夹具，只验证工程和统计。真实模型是否随经历改变选择，尚不可估计。"
        )
    b = s["budget"]
    lines += [
        "",
        f"本批保守合计 {s['total']} 微元，目标 300000。按用量估算及未结预留占用 {b['used']}，目标余 {b['remaining_target']}，共享余 {b['remaining_shared']} 微元。无已核实硬上界。冻结项 {b['block_reasons'] or '无'}。",
        "",
        "## 逐次决策",
        "",
        "|单元|焦点|接受项顺序|编号|动作及对象|活动|位置|履约或结果|可见旧经历|缺失|",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        visible = "、".join(
            r["refs"].get(x["peer"], "") + " " + x.get("outcome", x["kind"])
            for x in r["visible"] or []
        )
        order = "、".join(p + LABELS[r["activities"][p]] for p in r.get("order", []))
        lines.append(
            "|"
            + "|".join(
                str(x or "—")
                for x in [
                    r["case_id"],
                    r["focus"],
                    order,
                    r["pick"],
                    LABELS.get(r["action"], r["action"] or "")
                    + " "
                    + (r["target"] or ""),
                    LABELS.get(r["activity"], r["activity"]),
                    r["position"],
                    r["fulfillment"],
                    visible,
                    r["missing"],
                ]
            )
            + "|"
        )
    lines += [
        "",
        "## E3 经历与焦点接受",
        "",
        "1 表示接受焦点，0 表示其他已采纳选择，缺失不进入配对。",
        "",
        "|块|焦点|位置|H0|H1|H2|焦点接受是否改变|",
        "|---|---|---|---|---|---|---|",
    ]
    for k, v in s["E3"].items():
        vals = [v[h] for h in ("H0", "H1", "H2")]
        change = (
            "不完整" if None in vals else "改变" if len(set(vals)) > 1 else "未改变"
        )
        lines.append(
            f"|{k}|{v['focus']}|{v['position']}|"
            + "|".join("缺失" if x is None else str(x) for x in vals)
            + f"|{change}|"
        )
    for k, v in s["contrasts"].items():
        lines.append(
            f"\n{k} 完整配对平均差为 {v['mean']}，增加 {v['increase']}，减少 {v['decrease']}，不变 {v['same']}。"
        )
    for k, v in s["E3_counts"].items():
        lines.append(
            f"\n{k} 共 {v['n']} 项，接受焦点 {v['focus']}，接受另一人 {v['other']}，未接受 {v['none']}。"
        )
    for k, v in s["strata"].items():
        lines.append(
            f"\n按对象或位置 {k} 分层，H0、H1、H2 接受焦点分别为 "
            + "、".join(v.values())
            + "。"
        )
    lines += [
        "",
        "H0 同序为重复刺激，四块均为同一居民。H1 共读与 H2 明确被拒的可见事件数量也有差异。",
    ]
    for g, title in [("E1", "接受项位置"), ("E2", "外向性"), ("E4", "连续互动")]:
        lines += ["", f"## {g} {title}", ""]
        if g == "E2":
            lines.append(
                f"低档接受 {s['E2_rates']['0.2']}，高档接受 {s['E2_rates']['0.8']}。"
            )
        else:
            lines.append("双接受时同对象比例为 " + s[g + "_repeat"] + "。")
        for k, v in s[g].items():
            result = "缺失"
            if v["complete"]:
                if g == "E2":
                    result = "高减低为 " + str(v["delta"])
                elif not v["both"]:
                    result = "至少一轮没有接受，对象不可比"
                else:
                    result = ("换人" if v["switched"] else "同一人") + (
                        "，两次均选首项" if v["first_twice"] else "，未连续选择首项"
                    )
            lines.append(f"\n{k} {result}。")
    lines += [
        "",
        "E1 只交换接受行，无法判断到达顺序或数字偏好。E4 两轮保留位置。未选某人不等于拒绝。阅读背景与活动匹配、同名引用、编号、位置和默认温度下的模型随机性都可能影响结果。不能推断动机、稳定人格、信任、长期关系或因果规律。",
    ]
    return "\n".join(lines) + "\n"


def save(folder, rows, stage, stop):
    s = analyze(rows) | {
        "stop": stop,
        "budget": stage.report(0, slots=0),
        "total": stage.manifest["total"],
        "scope": stage.scope,
    }
    (folder / "decisions.jsonl").write_text("".join(compact(r) + "\n" for r in rows))
    (folder / "summary.json").write_text(
        json.dumps(s, ensure_ascii=False, indent=2) + "\n"
    )
    (folder / "report.md").write_text(markdown(s, rows))
    return s
