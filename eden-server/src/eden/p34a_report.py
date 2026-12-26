"""Derive the six directions from engine evidence, never from inferred motives."""

import csv
import json
from collections import Counter
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory

from .decisions import reference
from .memory import compact, local
from .p34a_route import ACTORS
from .p34a_run import run, save
from .pilot import offline, require
from .projection import digest
from .social import CONTACT


def ratio(n, d):
    return f"{n}/{d} ({n / d:.2%})" if d else "0/0 不可估计"


def analyze(data, ev, bills, live):
    choices = [r for r in data["decisions"] if r["route"] == "social"]
    active = [r for r in choices if r["adopted"]]
    proposals = {x["key"]: x for x in ev if x["kind"] == "proposal"}
    chains = []
    for k, p in proposals.items():
        linked = [
            x
            for x in ev
            if x.get("key") == k or x.get("request") == k or x.get("result") == k
        ]
        delivered = any(
            x["kind"] == "episode"
            and x["actor"] == p["receiver"]
            and (
                x["memory"]["kind"] in ("invitation", "counter")
                or x["memory"].get("outcome") == "knock"
            )
            for x in linked
        )
        meetings = [x for x in linked if x["kind"] == "meeting"]
        final = next(
            (
                x
                for x in reversed(meetings)
                if x["status"]
                in ("completed", "cancelled", "exit", "blocked", "no_show")
            ),
            None,
        )
        chains.append(
            {"proposal": p, "events": linked, "delivered": delivered, "final": final}
        )
    edges = []
    for a, b in permutations(ACTORS, 2):

        def opportunities(rows, a=a, b=b):
            return {
                r["logical"]: r for r in rows if r["actor"] == a and b in r["targets"]
            }

        opp = opportunities(active)
        selected = [
            r for r in opp.values() if r["choice"] in CONTACT and r["peer"] == b
        ]
        related = [
            c
            for c in chains
            if c["proposal"]["sender"] == a and c["proposal"]["receiver"] == b
        ]
        delivered = [x for x in related if x["delivered"]]
        outcomes = Counter(x["proposal"]["status"] for x in delivered)
        finals = [x["final"] for x in related if x["final"]]
        done = sum(x["status"] == "completed" for x in finals)
        responses = Counter(
            r["choice"] for r in active if r["actor"] == a and r["peer"] == b
        )
        repeated = selected[1:]
        edges.append(
            {
                "sender": a,
                "target": b,
                "minutes": data["together"][a + b],
                "offered": len(opportunities(choices)),
                "opportunities": len(opp),
                "two": sum(len(r["targets"]) == 2 for r in opp.values()),
                "initiated": len(selected),
                "proposals": sum(not c["proposal"]["previous"] for c in related),
                "counters": len(related)
                - sum(not c["proposal"]["previous"] for c in related),
                "delivered": len(delivered),
                "accepted": outcomes["accepted"],
                "declined": outcomes["declined"],
                "countered": outcomes["countered"],
                "silent": len(
                    {
                        x["request"]
                        for c in related
                        for x in c["events"]
                        if x["kind"] == "opportunity" and x["choice"] == "silent"
                    }
                ),
                "expired": outcomes["expired"],
                "pending": outcomes["pending"],
                "withdrawn": outcomes["withdrawn"],
                "cancelled": sum(x["status"] == "cancelled" for x in finals),
                "completed": done,
                "duration": sum(
                    x["end"] - x["start"] for x in finals if x.get("start")
                ),
                "initiation": ratio(len(selected), len(opp)),
                "acceptance": ratio(
                    outcomes["accepted"], len(delivered) - outcomes["pending"]
                ),
                "fulfillment": ratio(done, len(finals)),
                "respond_accept": responses["accept"] + responses["allow"],
                "respond_decline": responses["decline"],
                "mutual": bool(
                    selected
                    and any(
                        r["actor"] == b and r["peer"] == a and r["choice"] in CONTACT
                        for r in active
                    )
                ),
                "repeat_two": sum(len(r["targets"]) == 2 for r in repeated),
                "repeat_only": sum(len(r["targets"]) == 1 for r in repeated),
                "reencounter": sum(
                    b in r["visible"] and r["minute"] > selected[0]["minute"]
                    for r in opp.values()
                )
                if selected
                else 0,
                "repeat_memory": sum(
                    any(
                        x.get("peer") == reference(a, b)
                        and x.get("kind") in ("shared_activity", "heard", "speech")
                        for x in r["memory"]
                    )
                    for r in repeated
                ),
            }
        )
    people = {}
    for a in ACTORS:
        rows = [x for x in choices if x["actor"] == a]
        charges = [bills[x["execution"]] for x in rows if x["execution"] in bills]
        people[a] = {
            "nodes": len(rows),
            "attempts": sum(x["sent"] for x in charges),
            "valid": sum(x["valid"] for x in charges),
            "adopted": sum(x["adopted"] for x in rows),
            "actions": dict(Counter(x["choice"] for x in rows if x["adopted"])),
            "cost": sum(x["cost"] or 0 for x in charges),
            "real": sum(x["sent"] for x in charges) if live else 0,
        }
    chats = []
    for x in ev:
        if x["kind"] != "conversation" or x["reason"] != "opened":
            continue
        k = x["key"]
        linked = [y for y in ev if y.get("key") == k]
        turns = [
            r
            for r in choices
            if (r.get("chat") or r.get("request")) == local(r["actor"], k)
            and r["minute"] > x["minute"]
        ]
        chats.append(
            {
                "key": k,
                "members": x["members"]
                + [y["actor"] for y in linked if y["kind"] == "joined"],
                "speech": [
                    [y["actor"], y["form"]] for y in linked if y["kind"] == "utterance"
                ],
                "exit": [y["actor"] for y in linked if y["kind"] == "left"],
                "end": next(
                    (
                        y["reason"]
                        for y in linked
                        if y["kind"] == "conversation" and y != x
                    ),
                    "未结束",
                ),
                "choices": dict(Counter(r["choice"] for r in turns if r["adopted"])),
                "paid": sum(
                    bills.get(r["execution"], {}).get("sent", False) for r in turns
                )
                if live
                else 0,
            }
        )
    total = sum(x["cost"] for x in people.values())
    summary = {
        "source": "真实" if live else "离线模拟",
        "unadopted": sum(not r["adopted"] for r in choices),
        "zero_opportunity": not choices,
        "paid_actions": dict(
            Counter(
                r.get("choice", "无有效动作")
                for r in choices
                if live and bills.get(r["execution"], {}).get("sent")
            )
        ),
        "start": 420,
        "end": data["end"],
        "coverage": (data["end"] - 420) / 1440,
        "stop": data["stop"],
        "people": people,
        "edges": edges,
        "chats": chats,
        "real_attempts": sum(x["real"] for x in people.values()),
        "usage_estimate": total,
        "confirmed": sum(x["confirmed"] or 0 for x in bills.values()),
        "unknown": sum(
            x["reserved"] for x in bills.values() if x["sent"] and x["cost"] is None
        ),
        "reserve_sum": sum(x["reserved"] for x in bills.values()),
        "project_before": 0,
        "unconfirmed": sum(
            x["sent"] and x["confirmed"] is None for x in bills.values()
        ),
    }
    return summary, chains


def render(s, chains, data, bills, ev):
    lines = [
        f"# P3.4A · {s['source']}观察",
        f"分钟 [{s['start']}, {s['end']})，覆盖 {s['coverage']:.2%}，{s['stop']}。右端结算事件，1860 不再发起决策。真实出站 {s['real_attempts']} 次。",
        f"金额均为微元。逐笔预留之和 {s['reserve_sum']}，usage 估算 {s['usage_estimate']}，未知占用 {s['unknown']}，确认账单 {s['confirmed']}，未确认 {s['unconfirmed']} 笔。",
    ]
    if s["source"] == "真实":
        lines.append(
            f"历史占用 {s['project_before']}，项目含未知预留共 {s['project_before'] + s['usage_estimate'] + s['unknown']} 微元。"
        )
    if s["source"] == "离线模拟":
        lines.append(
            "真实费用 0，无真实待核项。按最终请求摘要取模选显示编号，未调用模型。模拟回执固定输入未命中 1500、输出 5，仅测试结算。"
        )
    lines += [
        "",
        "|居民|社交节点|派发|真实|有效|采纳|估算|采纳分布|",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for a, x in s["people"].items():
        lines.append(
            f"|{a}|{x['nodes']}|{x['attempts']}|{x['real']}|{x['valid']}|{x['adopted']}|{x['cost']}|{compact(x['actions'])}|"
        )
    lines += [
        "",
        f"未采纳节点 {s['unadopted']}。付费动作分布 {compact(s['paid_actions'])}。",
        "机会随本人作息、在场对象、窗口和事务变化，无每人配额。",
        "",
        "## 互动经过",
        "",
    ]
    for a in ACTORS:
        windows = [
            x
            for x in ev
            if x["kind"] == "opportunity" and x["actor"] == a and "targets" in x
        ]
        if windows:
            lines.append(
                "- "
                + a
                + " 的窗口评估（分钟与合法对象数）"
                + "、".join(
                    f"{x['minute']} 分有 {len(x['targets'])} 人" for x in windows
                )
                + "。"
            )
    lines.append("")
    if s["zero_opportunity"]:
        lines.append(
            "没有可交给模型的社交选择。"
            + (
                "存在清醒共处，但未产生合法候选。"
                if any(data["together"].values())
                else "未观察到清醒共处。"
            )
        )
    if chains:
        c = next(
            (c for c in chains if c["final"] and c["final"]["status"] == "completed"),
            next(
                (c for c in chains if c["proposal"]["status"] != "pending"), chains[0]
            ),
        )
        p = c["proposal"]
        lines.append(
            f"提议 {p['key']}，{p['sender']} → {p['receiver']}，{p['activity']}，终点 {p['status']}。履约结果 "
            + (c["final"]["status"] if c["final"] else "无已判定履约结果")
        )
        family = [c]
        while family[0]["proposal"]["previous"]:
            parent = family[0]["proposal"]["previous"]
            family.insert(0, next(v for v in chains if v["proposal"]["key"] == parent))
        ids = {y["id"]: y for item in family for y in item["events"]}
        for y in sorted(ids.values(), key=lambda item: item["id"]):
            lines.append(
                f"- 分钟 {y['minute']}，审计 #{y['id']}，{y['actor']}，{y['kind']} "
                + str(
                    y.get("status")
                    or y.get("memory")
                    or y.get("result")
                    or y.get("reason")
                    or y.get("form")
                    or ""
                )
            )
    else:
        lines.append(
            "没有提议。"
            + (
                "有合法对象，已采纳动作均未发起接触。"
                if not any(x["initiated"] for x in s["edges"])
                and any(x["opportunities"] for x in s["edges"])
                else "见下表的接触动作、共处与合法机会。"
            )
        )
    lines += [
        "",
        "|分钟|居民|同室可见|合法发起对象|显示号 / 原动作 ID|选择与对象|预留 / 估算|",
        "|---|---|---|---|---|---|---|",
    ]
    for r in data["decisions"]:
        if r["route"] != "social":
            continue
        bill = bills.get(r["execution"], {})
        pick = r["mapping"]["picks"][r["action"]["pick"] - 1] if "action" in r else "-"
        lines.append(
            f"|{r['minute']}|{r['actor']}|{','.join(r['visible']) or '无'}|{','.join(r['targets']) or '无'}|{pick} / {r.get('option_id', '-')}|{r.get('choice', '-')} {r.get('peer') or ''}{'' if r['adopted'] else ' 未采纳'}|{bill.get('reserved', '-')} / {bill.get('cost', '-')}|"
        )
    lines += [
        "",
        "## 六个方向",
        "",
        "|方向|共处分钟|可选两人|发起率|送达|接受率|履约率|活动分钟含中断|",
        "|---|---:|---:|---|---:|---|---|---:|",
    ]
    for x in s["edges"]:
        lines.append(
            f"|{x['sender']} → {x['target']}|{x['minutes']}|{x['two']}|{x['initiation']}|{x['delivered']}|{x['acceptance']}|{x['fulfillment']}|{x['duration']}|"
        )
    lines += [
        "",
        "共处按同室且清醒计。发起分母为已采纳的可选该对象节点，接受按已送达且终结的提议版本，履约按可判定的约定。反提议单列，未选不算拒绝。",
    ]
    for name, label in [("delivered", "送达"), ("completed", "完成活动")]:
        n = sum(x[name] for x in s["edges"])
        lines.append(
            f"全部 usage 估算 / {label}次数为 "
            + (
                f"{s['usage_estimate']}/{n} ≈ {s['usage_estimate'] / n:.1f} 微元。"
                if n
                else "不可估计。"
            )
        )
    lines += (
        ["", "## 会话", *(compact(x) for x in s["chats"])]
        if s["chats"]
        else ["", "没有开启会话。"]
    )
    lines += [
        "只选择言语动作，内容由本地提供。编号和组内行序独立置换，组序、画像、经历、对象列表未打乱。一次模拟日无法证明友谊、动机或消除偏差。"
    ]
    return "\n".join(lines) + "\n"


def executed(r, result, ev):
    if not r["adopted"]:
        return False
    if r["route"] != "social":
        return None
    choice = r["choice"]
    if choice in ("say", "share", "relay", "bye", "join", "exit"):
        kind = (
            "joined"
            if choice == "join"
            else "left"
            if choice == "exit"
            else "utterance"
        )
        if choice != "exit" or r["chat"]:
            return any(
                x["actor"] == r["actor"]
                and x["minute"] == r["minute"]
                and x["kind"] == kind
                for x in ev
            )
    if choice in ("invite", "knock", "talk", "whisper", "counter"):
        return any(
            x["kind"] == "proposal"
            and x["status"] == "pending"
            and x["sender"] == r["actor"]
            and x["minute"] == r["minute"]
            for x in ev
        )
    return result in (choice, "joined", "accepted")


def export(out, data, ev, adapter, terms):
    live = not adapter.stage.policy.synthetic
    bills = {}
    for x in adapter.stage.db.execute("SELECT * FROM charges ORDER BY rowid"):
        k = x["attempt"]
        bills[k] = {
            f: x[f]
            for f in (
                "status",
                "cost",
                "valid",
                "reserved",
                "confirmed",
                "reason",
                "faults",
            )
        } | {
            "sent": x["status"] not in ("reserved", "unsent"),
            "error": adapter.details.get(k, {}).get("error_class"),
        }
    s, chains = analyze(data, ev, bills, live)
    if live:
        s["project_before"] = terms["history"]["project"]
    out.mkdir(exist_ok=True)
    save(
        out / "run_manifest.json",
        {
            "terms": terms,
            "digest": digest(terms),
            "record": {k: v for k, v in data.items() if k != "decisions"},
            "bills": bills,
        },
    )
    opp = [x for x in ev if x["kind"] == "opportunity"]
    results = {(x["minute"], x["actor"]): x for x in opp}
    decisions = []
    for r in data["decisions"]:
        result = results.get((r["minute"], r["actor"]), {}).get("result")
        decisions.append(
            {
                "entry": r,
                "bill": bills.get(r["execution"]),
                "result": result,
                "executed": executed(r, result, ev),
            }
        )
    for name, rows in [
        ("decisions", decisions),
        ("interactions", ev),
        ("opportunities", opp),
    ]:
        (out / (name + ".jsonl")).write_text("".join(compact(x) + "\n" for x in rows))
    with (out / "edges.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(s["edges"][0]))
        w.writeheader()
        w.writerows(s["edges"])
    save(out / "summary.json", s)
    (out / "report.md").write_text(render(s, chains, data, bills, ev))
    return s


def replay(out):
    with offline(), TemporaryDirectory() as tmp:
        m = json.loads((out / "run_manifest.json").read_text())
        require(m["digest"] == digest(m["terms"]))
        data = m["record"] | {
            "decisions": [
                json.loads(x)["entry"]
                for x in (out / "decisions.jsonl").read_text().splitlines()
            ]
        }
        _, ev = run(Path(tmp), record=data)
        require(
            ev
            == [
                json.loads(x)
                for x in (out / "interactions.jsonl").read_text().splitlines()
            ]
        )
        s = json.loads((out / "summary.json").read_text())
        live = s["source"] == "真实"
        expected, chains = analyze(data, ev, m["bills"], live)
        if live:
            expected["project_before"] = m["terms"]["history"]["project"]
        require(
            s == expected
            and (out / "report.md").read_text()
            == render(s, chains, data, m["bills"], ev)
        )
        require(
            [
                json.loads(x)
                for x in (out / "opportunities.jsonl").read_text().splitlines()
            ]
            == [x for x in ev if x["kind"] == "opportunity"]
        )
        with (out / "edges.csv").open() as f:
            require(
                list(csv.DictReader(f))
                == [{k: str(v) for k, v in x.items()} for x in s["edges"]]
            )
        return s
