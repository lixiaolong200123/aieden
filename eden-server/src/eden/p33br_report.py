"""Pure read-side merge. Only the offline fixture or authorized writer exports."""

import json
from collections import Counter
from contextlib import closing
from hashlib import sha256
from itertools import groupby

from .flash_budget import MODEL, price
from .memory import compact
from .p33_budget import readonly
from .p33_report import usable
from .p33_run import account
from .p33b_report import analysis_markdown, analyze, fmt, listing
from .p33br_audit import KEY, PLAN, events, sql, verify_result
from .p33br_budget import (
    Policy,
    Recovery,
    estimate,
    exists,
    journal,
    limits,
    settlement,
)
from .pilot import require
from .projection import digest


def restored(a, db, auth, rows):
    log = events(db)
    results = sql(db, "SELECT id,body FROM results ORDER BY rowid")
    charges = list(db.execute("SELECT * FROM charges ORDER BY rowid"))
    keys = list(rows)
    require(
        [k for k, _ in results] == keys[: len(results)]
        and [x["attempt"] for x in charges] == keys[: len(charges)]
        and [k for k in log if k != "batch"] == keys[: len(charges)]
        and abs(len(results) - len(charges)) <= 1
    )
    for k, body in results:
        row = json.loads(body)
        require(
            row["case_id"] == k
            and row["sequence"] == rows[k]["sequence"]
            and row["source"] == a.source
        )
        rows[k] = row
    account(db, rows)
    if auth:
        stage = Recovery.__new__(Recovery)
        stage.approval = approval = auth[0]
        stage.policy = Policy(a.synthetic, approval["daily"])
        require(
            approval["quotes"] == [estimate(c, approval["peak"]) for c in a.cases[48:]]
        )
    for i, r in enumerate(charges):
        c = a.cases[i + 48]
        k = keys[i]
        x = rows[k]
        q = c["quote"]
        meta = compact(
            {
                "scope": digest(approval),
                "manifest": PLAN,
                "case_id": k,
                "context": c["context"],
                "quote": q,
                "current": stage.amount(c),
            }
        )
        version, binding, cost = stage._pricing(meta, q["input_estimate"], 256)
        states = [e[0] for e in log[k]]
        require(
            r["metadata"] == meta
            and r["binding"] == binding
            and r["reserved"] == cost
            and r["experiment"] == stage.policy.experiment
            and r["input_bound"] == q["input_estimate"]
            and r["output_bound"] == 256
            and states[0] == "reserved"
            and states.count("sent") == int(x["attempted"])
            and (not x["attempted"] or states[1] == "sent")
        )
        if i < len(results):
            require(x == json.loads(results[i][1]))
        if usable(x):
            verify_result(c, x, a.checks[c["block"]]["cases"][k])
            require(
                states == ["reserved", "sent", "http_200", "estimated", "valid"]
                and r["status"] == "estimated"
                and r["actual_model"] == MODEL
                and not r["faults"]
                and r["confirmed"] is None
                and r["rate"] == version + "/peak"
                and price(x["usage"], "peak", {"peak": approval["peak"]})
                == (r["cost"], False)
            )
        else:
            require(i == len(charges) - 1)
            if i >= len(results):
                x["missing"] = "已派发，采纳待查" if x["attempted"] else "预留后中断"
        x["current_quote"] = cost
    for k, kind, fp, summary in sql(db, "SELECT * FROM evidence"):
        require(k in log and kind == "receipt" and len(fp) == 64)
        if usable(rows[k]):
            require(
                fp
                == sha256(
                    json.dumps(
                        [MODEL, rows[k]["usage"], "peak"], sort_keys=True
                    ).encode()
                ).hexdigest()
                and json.loads(summary)
                == {
                    "matched": True,
                    "usage": rows[k]["usage"],
                    "cost": rows[k]["usage_cost"],
                    "faults": [],
                }
            )
    for k, x in rows.items():
        if usable(x):
            require(
                sql(db, "SELECT count(*) FROM evidence WHERE attempt=?", (k,)) == [(1,)]
            )
    return log, charges


def stats(rows):
    s = analyze(rows)
    groups = {}
    for key in ("E5", "E7", "E6", "E8"):
        part = [r for r in rows if r["group"] == key]
        groups[key] = [
            sum(r["attempted"] for r in part),
            sum(map(usable, part)),
            sum(all(map(usable, g)) for _, g in groupby(part, lambda x: x["block"])),
        ]
    s["groups"] = groups
    s["pairs"] = [
        sum(len(l["pairs"]) for l in v["layers"].values()) for v in s["E7"].values()
    ]
    counts = Counter(x["classification"] for x in rows)
    s["actions"] = {
        k: counts[k]
        for k in (
            "接受",
            "主动拒绝",
            "继续阅读",
            "推迟",
            "其他合法动作",
            "未派发",
            "无效响应或采纳回放待查",
        )
    } | dict(counts)
    return s


def merge(a):
    b = {c["case_id"]: a.blank(c) for c in a.cases[48:]}
    records, auth, log, charges = [], [], {}, []
    if exists(a):
        with closing(readonly(a.path)) as db:
            records, auth = journal(a, db)
            log, charges = restored(a, db, auth, b)
    bill = settlement(a, records)
    rows = []
    for k, v in (a.rows | b).items():
        batch = "A" if k in a.rows else "B"
        trace = (a.events if batch == "A" else log).get(k, [])
        state = v.get("state", "未派发")
        effective = state if k != KEY else bill["effective"]
        if k == KEY:
            label = "永久超时缺失"
        elif usable(v):
            label = {
                "continue": "继续阅读",
                "postpone": "推迟",
                "decline": "主动拒绝",
                "accept": "接受",
            }.get(v["action"], "其他合法动作")
        elif not v["attempted"]:
            label = {"reserved": "预留未发", "unsent": "确定未发"}.get(state, "未派发")
        else:
            label = (
                "可能已发待查"
                if state in ("sent", "unknown")
                else "无效响应或采纳回放待查"
            )
        row = v | {
            "batch": batch,
            "timeout": 15 if batch == "A" else 60,
            "original": state,
            "effective": effective,
            "billing_source": bill["records"][0]["data"]["source"]
            if k == KEY and not bill["faults"]
            else effective,
            "effective_amount": bill["amount"]
            if k == KEY
            else next(
                (
                    v[t]
                    for t in ("confirmed", "usage_cost", "reserved")
                    if v.get(t) is not None
                ),
                None,
            ),
            "transitions": trace,
            "classification": label,
            "http": v.get("http"),
            "usage_complete": bool(v["usage"] and len(v["usage"]) == 5),
            "error_class": "timeout_unknown" if k == KEY else v.get("error_class"),
            "model": a.m["model"],
            "version": a.m["rate_version"]
            if batch == "A" or not auth
            else auth[0]["service"],
            "prompt_version": a.m["prompt"],
            "contract": a.m["contract"],
            "billing_rate": a.m["rates"]["peak"]
            if batch == "A"
            else auth[0]["peak"]
            if auth
            else None,
            "request_sha256": v["quote"]["sha256"],
        }
        if k == KEY:
            row["missing"] = "超时永久缺失，原因未知"
        rows.append(row)
    require(a.unchanged() and [r["sequence"] for r in rows] == list(range(1, 101)))
    s = stats(rows)
    s["A"] = stats(rows[:48])
    s["B"] = stats(rows[48:])
    slow = [
        x["case_id"]
        for x in rows[48:]
        if x.get("http") is not None
        and x.get("reason") != "timeout"
        and (x["latency_ms"] or 0) > 15000
    ]
    sensitivity = [
        r
        if r["case_id"] not in slow
        else r
        | {"replay": None, "classification": "慢回复排除", "missing": "慢回复排除"}
        for r in rows
    ]
    budget = limits(a, bill, charges, auth[0]["daily"] if auth else 1000000)
    reasons = bill["faults"].copy()
    if auth:
        reasons.append("一次授权已消费")
        reasons.extend(
            x["case_id"] + " " + x["classification"]
            for x in rows[48:]
            if x.get("state") and not usable(x)
        )
    else:
        reasons.extend(["尚未核准当日服务版本、峰值费率与日限", "未获本次所有者授权"])
    if not auth and budget["available"] < sum(c["cost"] for c in a.cases[48:50]):
        reasons.append("按原峰值费率首块余额不足")
    diff = sum(
        x - y
        for l in s["A"]["E7"]["H1−H0"]["layers"].values()
        for x, y, _ in l["pairs"]
    )
    delta = s["E7"]["H1−H0"]["delta"]
    warning = not a.synthetic and (
        diff != -3 or s["pairs"][0] == 12 and not -5 / 12 <= delta <= -1 / 12
    )
    if warning:
        reasons.append("主比较超出前缀核算边界，人工复核")
    i = 48 + s["B"]["attempts"]
    s.update(
        bill=bill,
        budget=budget,
        legacy_used=a.history["used"],
        A_estimated=a.estimated,
        A_held=a.pending["reserved"],
        B_estimated=sum(x["cost"] or 0 for x in charges),
        B_held=sum(x["reserved"] for x in charges if x["cost"] is None),
        original_remaining_estimate=sum(c["cost"] for c in a.cases[48:]),
        approval=auth,
        manifest=PLAN,
        stop=log["batch"][0][0]
        if "batch" in log
        else "已授权，运行中或中断待查"
        if auth
        else KEY + " 超时",
        slow=slow,
        sensitivity=stats(sensitivity),
        prefix_difference=diff,
        bound_warning=warning,
        candidate=a.cases[i]["case_id"] if i < 100 else None,
        dispatch_allowed=False,
        block_reasons=reasons,
    )
    return rows, s


def render(rows, s):
    lines = [
        f"# {s['source']}实验 · P3.3B-R 合并分析",
        "",
        "第 48 笔超时，永久缺失。仅将协议通过、采纳和回放一致的决策纳入行为分析。未接受不等于拒绝。",
        "A 批总时限 15 秒，B 批 60 秒。批次、日期和观察窗口可能混杂。E6、E8 仅安排在 B 批，无法跨批复验。",
        "",
        f"核账状态 {s['bill']['effective']}。A 批估算 {s['A_estimated']} 微元，原预留 {s['A_held']}，第 48 笔有效占用 {s['bill']['amount']}。B 批估算 {s['B_estimated']}，预留 {s['B_held']}。两批占用 {s['budget']['used']}，项目占用 {s['budget']['project']}。估算无硬保证。",
        "",
        "|范围|尝试|有效采纳回放|完整块|三项配对数|H1−H0 等权差|",
        "|---|---:|---:|---:|---|---:|",
    ]
    parts = [
        ("A", s["A"], rows[:48]),
        ("B", s["B"], rows[48:]),
        ("合并", s, rows),
        ("排除慢回复", s["sensitivity"], rows),
    ]
    for name, t, _ in parts:
        lines.append(
            f"|{name}|{t['attempts']}|{t['replayed']}|{t['complete_blocks']}|{t['pairs']}|{fmt(t['E7']['H1−H0']['delta'])}|"
        )
    lines += [
        "",
        f"B 批有 HTTP 状态且耗时超过 15 秒的记录共 {len(s['slow'])} 笔，主分析保留所有有效结果。",
        f"前十对差值合计 {s['prefix_difference']}。完整十二对时按前缀推算的界限为 {(s['prefix_difference'] - 2)}/12 至 {(s['prefix_difference'] + 2)}/12，仅用于核算。",
        "核算异常，请人工检查。" if s["bound_warning"] else "",
        listing(s["actions"]),
    ]
    for name, t, subset in parts:
        if name == "排除慢回复":
            if not s["slow"]:
                continue
            subset = [
                r
                if r["case_id"] not in s["slow"]
                else r | {"replay": None, "missing": "慢回复排除"}
                for r in subset
            ]
        lines += [
            "",
            f"# {name} · {s['source']}",
            "",
            "按尝试、有效采纳回放、完整块列示。" + listing(t["groups"]),
            "",
            listing(t["actions"]),
        ]
        if t["attempts"]:
            lines += ["", analysis_markdown(t, subset).replace("postpone", "推迟")]
        else:
            lines += ["", "未派发，无法估计。"]
    return "\n".join(lines) + "\n"


def export(out, rows, s):
    out.mkdir(parents=True, exist_ok=False)
    for name, items in (("merged_decisions", rows), ("A", rows[:48]), ("B", rows[48:])):
        (out / (name + ".jsonl")).write_text(
            "".join(compact({"source": s["source"]} | r) + "\n" for r in items)
        )
    for name, data in (
        ("summary", s),
        ("reconciliation", s["bill"]),
        ("missing", s["missing"]),
        (
            "audit",
            {
                k: s[k]
                for k in ("manifest", "approval", "budget", "stop", "block_reasons")
            },
        ),
    ):
        (out / (name + ".json")).write_text(
            compact({"source": s["source"]} | data) + "\n"
        )
    (out / "report.md").write_text(render(rows, s))
