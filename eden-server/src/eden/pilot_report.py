"""Derive both report formats from sanitized stage evidence."""

import json

from .pilot import KEYS, TARGET

LABELS = {
    "agreed": "已约定",
    "accepted": "已接受",
    "declined": "已拒绝",
    "proposal": "邀请",
    "meeting": "共同活动安排",
    "accept": "接受",
    "decline": "拒绝",
    "silent": "不答复",
    "counter": "另提时间",
    "wait": "等待",
    "continue": "继续",
    "postpone": "推迟原计划",
    "replace": "更换计划",
    "abandon": "放弃",
    "read": "阅读",
    "walk": "散步",
    "alone": "独处",
    "eat": "进餐",
    "rest": "休息",
    "LIVING_ROOM": "客厅",
    "GARDEN": "花园",
    "STUDY": "书房",
    "home": "自己的房间",
    "KITCHEN_DINING": "餐厨区",
    "BALCONY": "阳台",
}


def summary(stage):
    rows = {}
    for r in stage.db.execute("SELECT * FROM charges WHERE attempt IN ('T1','T2')"):
        sent = r["status"] not in ("reserved", "unsent")
        rows[r["attempt"]] = dict(
            **json.loads(r["metadata"]),
            attempted=sent,
            state=r["status"],
            reason=r["reason"],
            faults=(r["faults"] or "").split(),
            valid=bool(r["valid"]),
            usage=json.loads(r["usage"] or "null"),
            reserved=r["reserved"],
            usage_cost=r["cost"] if sent else None,
            invoice_confirmed=r["confirmed"] if sent else None,
            unknown=sent and r["confirmed"] is None and r["cost"] is None,
        )
    stats = stage.report(0, slots=0)
    if any(r["unknown"] for r in rows.values()):
        stats["estimated"] = None
    if not stats["confirmed"] and stats["unconfirmed"] == stats["dispatched"]:
        stats["confirmed"] = None
    used = sum(
        next(
            x
            for x in (r["invoice_confirmed"], r["usage_cost"], r["reserved"])
            if x is not None
        )
        for r in rows.values()
        if r["state"] != "unsent"
    )
    return {
        "stage": stats,
        "requests": rows,
        "remaining_target": TARGET - used,
        "remaining_phase": 1000000 - stats["used"],
        "remaining_phase_attempts": 6 - stats["attempts"],
        "attempts": sum(r["attempted"] for r in rows.values()),
    }


def report(p):
    dry = p.stage.policy.synthetic
    result = summary(p.stage)
    for key, row in result["requests"].items():
        row.update(p.details[key])
        if not row["attempted"]:
            row["latency_ms"] = None
    return dict(
        mode="模拟 · MockTransport" if dry else "真实 · HTTPS",
        experiment=p.stage.policy.experiment,
        real_attempts=len(p.outbound) if dry else result["attempts"],
        transport_entries=p.transports,
        stopped=True,
        stop=p.stop,
        adoptions=p.adopted,
        observation=p.observation,
        replay=p.replay,
        estimation="完整 UTF-8 JSON 字节数 × 2 + 1024 模板余量，输入全未命中，输出取上限，按高峰价向上取整。仅估算。",
        currency="CNY 微元",
        **result,
    )


def markdown(r):
    lines = [
        f"# {r['mode']} · Eden 居民行为观察报告",
        "",
        f"真实尝试 {r['real_attempts']} 次。本次流程尝试 {r['attempts']} 次，居民采纳 {r['adoptions']} 次。{r['stop']}。",
        f"目标余额 {r['remaining_target']} 微元，阶段余额 {r['remaining_phase']} 微元，阶段余 {r['remaining_phase_attempts']} 次。冻结原因 {r['stage']['block_reasons'] or '无'}。",
        r["estimation"],
        "无供应商硬上限证明。以下金额单位为微元。",
        "",
    ]
    for key in KEYS:
        if key not in r["requests"]:
            lines.append(f"## {key} 未执行")
            continue
        x = r["requests"][key]
        state = (
            "已采纳"
            if key == "T2" and r["adoptions"]
            else "协议通过"
            if x["valid"]
            else "已尝试未通过"
            if x["attempted"]
            else "未发送"
        )
        usage = x["usage"] or {}

        def value(k, x=x):
            return str(x[k]) if x.get(k) is not None else "—"

        lines.extend(
            [
                f"## {key} {state}",
                f"请求 {x['model']}，响应 {value('response_model')}，HTTP {value('http')}，耗时 {value('latency_ms')} ms，{x['state']} / {x['reason'] or '无回执'}。",
                "输入 / 命中 / 未命中 / 输出 / 总 token 为 "
                + " / ".join(
                    str(usage.get(k, "—"))
                    for k in (
                        "prompt_tokens",
                        "prompt_cache_hit_tokens",
                        "prompt_cache_miss_tokens",
                        "completion_tokens",
                        "total_tokens",
                    )
                )
                + "。",
                f"计价 {x['rate_version']}，预计 {x['estimated_cost']}，初始预留 {x['reserved']}，用量估算 {value('usage_cost')}，"
                + ("费用待核对，" if x["unknown"] else "")
                + (
                    "未核账。"
                    if x["invoice_confirmed"] is None
                    else f"已核账 {x['invoice_confirmed']}。"
                ),
                "",
            ]
        )
    o = r["observation"]
    if o:

        def describe(choice):
            return " ".join(LABELS.get(v, v) for v in choice.values() if v)

        lines.extend(
            [
                "## A01 的选择",
                f"第 422 分钟，A01 在客厅阅读，原活动还剩 {o['remaining']} 分钟。两位同名居民在第 421 分钟分别发出邀请。",
            ]
        )
        for ep in o["episodes"]:
            lines.append(
                f"- {ep['peer']} 邀请去{LABELS[ep['place']]}{LABELS[ep['activity']]}。"
            )
        lines.extend(["", "本轮合法选项如下。", ""])
        for i, v in sorted(o["options"].items(), key=lambda x: int(x[0])):
            lines.append(f"- {i} · {describe(v)}")
        for event in o["social_events"]:
            status = event["status"]
            due = event["due"]
            lines.append(
                f"本人记录中，{LABELS[event['kind']]}状态为{LABELS.get(status, status)}，记录的目标分钟为 {due}。"
            )
        lines.extend(
            [
                "",
                f"本轮 pick 为 {o['pick']}，对应{describe(o['selected'])}。",
                f"世界从第 {o['before']['minute']} 分钟推进到第 {o['after']['minute']} 分钟，提交后活动为 {LABELS.get(o['after']['activity'], o['after']['activity'] or '无')}。持有资源从 {o['before']['resources'] or '无'} 变为 {o['after']['resources'] or '无'}。",
                f"本步公开事件为 {', '.join(o['events']) or '无'}。仅记录本步行为，未推断动机或关系。",
            ]
        )
    else:
        lines.append("没有可报告的居民采纳行为。")
    replay = r["replay"]
    lines.append(
        f"本地回放 {replay['hits']} 条，轨迹一致，外连或读密钥尝试 {replay['network_or_key_attempts']} 次。"
        if replay
        else "未取得一致回放证据。"
    )
    return "\n\n".join(line for line in lines if line) + "\n"
