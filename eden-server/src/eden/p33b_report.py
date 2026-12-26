"""Descriptive, paired estimates. None always means unavailable."""

import json
from collections import Counter
from itertools import groupby, product
from statistics import mean

from .memory import compact
from .p33_report import ratio, score, usable
from .p33b_scene import LEVELS, PEERS, SCENES
from .projection import digest

NA = "不可估计"


def fmt(x):
    return NA if x is None else f"{x:+.3f}" if x else "0"


def describe(values):
    n = len(values)
    counts = Counter(values)
    top = max(counts.values(), default=0)
    return {
        "counts": dict(counts),
        "modes": sorted(k for k, v in counts.items() if v == top),
        "share": ratio(top, n),
        "D": sum(v * (n - v) for v in counts.values()) / (n * (n - 1))
        if n > 1
        else None,
    }


def category(r):
    return r["target"] if r["accepted"] else "其他"


def action(r):
    if not usable(r):
        return r["missing"] or "缺失"
    if r["accepted"]:
        return r["target"] + {"read": "共读", "walk": "散步"}[r["activity"]]
    return (
        {"continue": "继续阅读", "decline": "主动拒绝"}.get(r["action"], r["action"])
        + (r["target"] or "")
        + f" #{r['pick']}"
    )


def dist(rows):
    good = [r for r in rows if usable(r)]
    stats = describe([category(r) for r in good])
    stats["counts"] = {k: stats["counts"].get(k, 0) for k in (*PEERS, "其他")}
    stats["actions"] = dict(Counter(map(action, good)))
    stats["n"] = len(good)
    return stats


def average(xs):
    return mean(xs) if xs and None not in xs else None


def compare(rows, e5, a, b):
    layers = {}
    for p, pos in product(PEERS, (1, 2)):
        subset = [r for r in rows if r["focus"] == p and r["focus_position"] == pos]
        pairs = []
        for rep in (1, 2, 3):
            values = {r["history"]: score(r) for r in subset if r["repeat"] == rep}
            if values.get(a) is not None and values.get(b) is not None:
                pairs.append((values[a], values[b], rep))
        diffs = [x - y for x, y, _ in pairs]
        n = len(pairs)
        controls = [
            int(category(r) == p)
            for r in e5
            if usable(r) and (r["first"] == p) == (pos == 1)
        ]
        exposed = [score(r) for r in subset if usable(r) and r["history"] == a]
        layers[p + "第" + str(pos)] = {
            "left": ratio(sum(x for x, _, _ in pairs), n),
            "right": ratio(sum(y for _, y, _ in pairs), n),
            "delta": average(diffs),
            "increase": diffs.count(1),
            "decrease": diffs.count(-1),
            "same": diffs.count(0),
            "pairs": pairs,
            "alternative": mean(exposed) - mean(controls)
            if b == "H0" and controls and exposed
            else None,
            "baseline": ratio(sum(controls), len(controls)),
        }
    ds = [v["delta"] for v in layers.values()]
    observed = [v for v in ds if v is not None]
    # Delete a matched pair when either of its two responses is removed.
    leave = []
    for i, v in enumerate(layers.values()):
        for j in range(len(v["pairs"])):
            rem = [x - y for k, (x, y, _) in enumerate(v["pairs"]) if j != k]
            leave.append(average(ds[:i] + [average(rem)] + ds[i + 1 :]))
    return {
        "layers": layers,
        "delta": average(ds),
        "observed": average(observed),
        "alternative": average([v["alternative"] for v in layers.values()]),
        "by_focus": [average(ds[:2]), average(ds[2:])],
        "by_first": [average(ds[::3]), average(ds[1:3])],
        "leave_range": [min(leave), max(leave)]
        if leave and None not in leave
        else None,
    }


def proportions(rows, mixed):
    counts = {"首行": 0, "小编号": 0, "A02": 0, "A03": 0}
    if mixed:
        counts.update(共读=0, 散步=0)
    for r in rows:
        if r["accepted"]:
            counts["首行"] += r["position"] == 1
            counts["小编号"] += r["display_pick"] == min(r["accept_ids"])
            counts[r["target"]] += 1
            if mixed:
                counts["共读" if r["activity"] == "read" else "散步"] += 1
    return {k: ratio(v, len(rows)) for k, v in counts.items()}


def analyze(rows):
    blocks = {k: list(g) for k, g in groupby(rows, lambda r: r["block"])}
    full = {
        k: v
        for k, v in blocks.items()
        if len(v) == {"E5": 2, "E7": 3, "E6": 4, "E8": 4}[k[:2]] and all(map(usable, v))
    }
    good = list(filter(usable, rows))
    e5, e7, e8 = ([r for r in rows if r["group"] == k] for k in ("E5", "E7", "E8"))
    stimuli = {r["quote"]["sha256"] for r in e5 + e7}
    history = {}
    for h in ("H0", "H1", "H2"):
        u = [r for r in e7 if usable(r) and r["history"] == h]
        history[h] = {
            "n": len(u),
            "焦点": sum(map(score, u)),
            "其他人": sum(r["accepted"] - score(r) for r in u),
            "任意接受": sum(r["accepted"] for r in u),
            "继续阅读": sum(r["action"] == "continue" for r in u),
            "主动拒绝": sum(r["action"] == "decline" for r in u),
        }
    personality = {}
    values = []
    bias = {}
    for k, group in full.items():
        if k.startswith("E6"):
            cells = {r["condition"]: int(r["accepted"]) for r in group}
            v = [cells[level] for level in LEVELS]
            x, y = v[1] - v[0], v[3] - v[2]
            values.append(v)
            personality[k] = [x, y, y - x]
        if k.startswith("E8"):
            v = {(r["first"], r["small"]): int(category(r) == "A02") for r in group}
            bias[k] = [v["A02", s] - v["A03", s] for s in PEERS] + [
                v[p, "A02"] - v[p, "A03"] for p in PEERS
            ]
    position = {}
    for mixed in (True, False):
        valid = [r for r in e8 if usable(r) and (r["scene"] != SCENES[-1]) == mixed]
        diffs = [
            d for k, d in bias.items() if (blocks[k][0]["scene"] != SCENES[-1]) == mixed
        ]
        position["混合" if mixed else "双方共读"] = {
            "全部": proportions(valid, mixed),
            "仅接受": proportions([r for r in valid if r["accepted"]], mixed),
            "位置差": average([mean(v[:2]) for v in diffs]),
            "编号差": average([mean(v[2:]) for v in diffs]),
        }
    return {
        "source": rows[0]["source"],
        "attempts": sum(r["attempted"] for r in rows),
        "real_attempts": sum(r["attempted"] and r["source"] == "真实" for r in rows),
        "valid": sum(r["valid"] for r in rows),
        "adopted": sum(r["adopted"] for r in rows),
        "replayed": len(good),
        "complete_blocks": len(full),
        "distinct": len({r["quote"]["sha256"] for r in rows if r["attempted"]}),
        "E5": {p: dist([r for r in e5 if r["first"] == p]) for p in PEERS},
        "stimuli": {
            sha: dist([r for r in e5 + e7 if r["quote"]["sha256"] == sha])
            for sha in sorted(stimuli)
        },
        "E7": {
            a + "−" + b: compare(e7, e5, a, b)
            for a, b in [("H1", "H0"), ("H2", "H0"), ("H1", "H2")]
        },
        "history": history,
        "E6": personality,
        "rates": {
            level: ratio(sum(v[i] for v in values), len(values))
            for i, level in enumerate(LEVELS)
        },
        "effects": [average([v[i] for v in personality.values()]) for i in range(3)],
        "E8": position,
        "bias": bias,
        "missing": {r["case_id"]: r["missing"] for r in rows if not usable(r)},
        "usage": {
            k: sum((r["usage"] or {}).get(k, 0) for r in rows)
            for k in (
                "prompt_tokens",
                "prompt_cache_hit_tokens",
                "prompt_cache_miss_tokens",
                "completion_tokens",
            )
        },
    }


def listing(v):
    return "，".join(f"{k} {n}" for k, n in v.items()) or "无"


def direction(v):
    if v["delta"] is None:
        return "四层中存在缺组，无法判断整体方向。"
    ds = [x["delta"] for x in v["layers"].values()]
    if not any(ds):
        result = "四层的平均差均为零。"
    elif min(ds) > 0 or max(ds) < 0:
        result = "四层均增加。" if min(ds) > 0 else "四层均减少。"
    elif min(ds) < 0 < max(ds):
        result = "不同层出现相反方向。"
    else:
        result = "部分层未出现净变化。"
    for name, group in (("焦点", v["by_focus"]), ("首行", v["by_first"])):
        if group.count(0) == 1:
            result += f"按{name}分组，仅 {PEERS[1 - group.index(0)]} 组有净变化。"
    span = v["leave_range"]
    if span and v["delta"] and span[0] <= 0 <= span[1]:
        result += "删去一对就可能消除或反转整体方向。"
    return result


def markdown(s, rows):
    b = s["budget"]
    lines = [
        "# P3.3B · 同一段经历能否稳定改变 A01 的选择？",
        "",
        f"**{s['source']}** · 真实尝试 {s['real_attempts']}，本表尝试 {s['attempts']}，协议有效 {s['valid']}，采纳 {s['adopted']}，回放一致 {s['replayed']}，完整块 {s['complete_blocks']}/33，实际尝试涉及 {s['distinct']} 种请求内容。",
        "",
        f"整批保守预估 {s['total']} 微元，当前预留 {b['held']}，用量估算 {b['estimated']}，未核账 {b['unconfirmed']} 笔，未知 {b['unknown']}，在途 {b['in_flight']}。确认账单 {s['invoice'] if s['invoice'] is not None else '暂无'}。停止记录为 {s['stop']}。",
        "",
        listing(s["usage"]),
        "",
        "以下是只按可见共读完成经历选择、其余继续阅读的模拟。仅用于验算，不能推断真实行为或支出。"
        if b["synthetic"]
        else "仅统计有效、采纳且回放一致的本轮回答。缺失不计零，旧答案不参与。",
        "",
    ]
    return "\n".join(lines) + "\n" + analysis_markdown(s, rows)


def analysis_markdown(s, rows):
    lines = [
        "## E5 · 相同输入的波动",
        "",
    ]
    for p, v in s["E5"].items():
        lines.extend(
            [
                f"- {p} 在前，{listing(v['counts'])}。众数 {'、'.join(v['modes']) or NA}，占比 {v['share']}，D 为 {fmt(v['D'])}。细项为 {listing(v['actions'])}。"
            ]
        )
    lines += [
        "",
        "D 为三类选择中两次不同的经验比例。十次产生的 45 对共享回答，不能当作独立样本。D 不能作为接受率差的显著性阈值。",
        "",
        "## E7 · 接受焦点的方向和重复性",
        "",
        "H0 无旧经历。H1 有一条 424–444 分钟共读完成。H2 有 421 分钟发邀和 422 分钟对方明确拒绝两条。内容、条数、时间同时不同，不能归结为情绪。",
        "",
    ]
    for h, v in s["history"].items():
        lines.append(f"- {h} {listing(v)}")
    for k, v in s["E7"].items():
        lines += [
            "",
            f"### {k}（{'主要' if k == 'H1−H0' else '次要'}）",
            "",
            f"四层等权差 {fmt(v['delta'])}，已观察层均值 {fmt(v['observed'])}。按焦点 A02、A03 分别为 {' / '.join(map(fmt, v['by_focus']))}，按首行 A02、A03 分别为 {' / '.join(map(fmt, v['by_first']))}。逐一删去一对后的范围为 {' 至 '.join(map(fmt, v['leave_range'])) if v['leave_range'] else NA}。",
            "",
            "|焦点位置|左侧|右侧|差|增/减/平|逐轮左/右|",
            "|---|---|---|---|---|---|",
        ]
        for name, a in v["layers"].items():
            pairs = "，".join(f"轮{rep} {x}/{y}" for x, y, rep in a["pairs"])
            lines.append(
                f"|{name}|{a['left']}|{a['right']}|{fmt(a['delta'])}|{a['increase']}/{a['decrease']}/{a['same']}|{pairs or NA}|"
            )
        examples = {1: [], -1: [], 0: []}
        for name, a in v["layers"].items():
            for x, y, rep in a["pairs"]:
                examples[x - y].append(f"{name}第{rep}轮")
        lines += [
            "",
            direction(v)
            + " ".join(
                label + "（" + ("、".join(examples[t]) or "无") + "）"
                for t, label in [(1, "增加"), (-1, "减少"), (0, "不变")]
            )
            + "。",
        ]
        if k.endswith("H0"):
            lines += [
                "",
                f"以同序 E5 指定对象接受率替换 H0，等权差 {fmt(v['alternative'])}。"
                + "，".join(
                    f"{n} 基准 {x['baseline']}，差 {fmt(x['alternative'])}"
                    for n, x in v["layers"].items()
                )
                + "。",
            ]
    lines += [
        "",
        "同轮仅表示调度配对。每项仅纳入两侧齐全的轮次。E5 仅作敏感性分析，同一回答可在不同焦点下作基准，不能重复计作新增样本。",
        "",
        "### E5 与 E7 按完整摘要去重归组",
        "",
        "|SHA-256|有效|动作|",
        "|---|---|---|",
    ]
    for sha, x in s["stimuli"].items():
        lines.append(f"|{sha}|{x['n']}|{listing(x['actions'])}|")
    lines += [
        "",
        "## E6 · 外向性表达",
        "",
        "完整块接受率为 "
        + listing(s["rates"])
        + "。数值高减低、文字高减低、文字差减数值差依次为 "
        + " / ".join(map(fmt, s["effects"]))
        + "。",
        "",
        "|块·场景 A02/A03·轮|数低|数高|文低|文高|三项差|",
        "|---|---|---|---|---|---|",
    ]
    blocks = {k: list(g) for k, g in groupby(rows, lambda r: r["block"])}
    for k, g in blocks.items():
        if k.startswith("E6"):
            a = {r["condition"]: action(r) for r in g}
            lines.append(
                f"|{k} {g[0]['scene']} 第{g[0]['repeat']}轮|"
                + "|".join(a.get(l, NA) for l in LEVELS)
                + "|"
                + " / ".join(map(fmt, s["E6"].get(k, [None])))
                + "|"
            )
    if s["E6"]:
        for i, label in enumerate(("数值高低差", "文字高低差", "两种表达的差值")):
            effects = [v[i] for v in s["E6"].values()]
            lines += [
                "",
                label
                + f"在 {effects.count(0)} 个完整块为零，{sum(x > 0 for x in effects)} 个为正，{sum(x < 0 for x in effects)} 个为负。",
            ]
    lines += [
        "",
        "文字条件同时改变语义表达和 JSON 类型。接近全接受或全不接受时，场景对人格的区分度有限。",
        "",
        "## E8 · 位置、编号、人物与活动",
        "",
    ]
    for k, x in s["E8"].items():
        if x["仅接受"]["首行"] == NA:
            lines += ["", f"{k}没有可分析的接受动作，无法判断接受后的选择偏差。", ""]
        lines += [
            f"- {k}全部有效回答中，{listing(x['全部'])}。仅接受时，{listing(x['仅接受'])}。完整块 A02 接受率的位置差 {fmt(x['位置差'])}，编号差 {fmt(x['编号差'])}。"
        ]
    lines += [
        "",
        "位置差为 A02 第一减第二，分别固定 A02、A03 拿小编号。编号差为 A02 小减大，分别固定 A02、A03 在前。",
        "",
    ]
    for k, g in blocks.items():
        if k.startswith("E8"):
            lines.append(
                f"- {k} {g[0]['scene']}，两项位置差和两项编号差依次为 "
                + " / ".join(map(fmt, s["bias"].get(k, [None])))
                + "。"
            )
    lines += [
        "",
        "当前任务为阅读，散步与共读地点也不同。局部引用、原始邀请及其他字段顺序未全部交换，不能将活动选择解释为人物偏好。仅描述当前模型、提示和三人场景，不推断动机、显著性或长期关系。",
        "",
        "## 逐笔记录（含反向、不变和缺失）",
        "",
        "|单元|焦点/首行|显示→原号|动作或缺失原因|本地履约|",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"|{r['case_id']}|{r['focus'] or '—'}/{r['first']}|{r.get('display_pick') or '—'}→{r['pick'] or '—'}|{action(r)}|{r['fulfillment'] or '—'}|"
        )
    return "\n".join(lines) + "\n"


def summarize(rows, stage, stop):
    b = stage.report(0, slots=0)
    return analyze(rows) | {
        "manifest": digest(stage.manifest),
        "hard_bound": stage.manifest["hard_bound"],
        "target": stage.policy.limit,
        "legacy_used": stage.history["used"],
        "budget": b,
        "total": stage.manifest["total"],
        "scope": stage.scope,
        "stop": stop,
        "invoice": b["confirmed"] if b["dispatched"] and not b["unconfirmed"] else None,
    }


def save(folder, rows, stage, stop, **extra):
    s = summarize(rows, stage, stop) | extra
    (folder / "decisions.jsonl").write_text("".join(compact(r) + "\n" for r in rows))
    (folder / "summary.json").write_text(
        json.dumps(s, ensure_ascii=False, indent=2) + "\n"
    )
    (folder / "report.md").write_text(markdown(s, rows))
    return s
