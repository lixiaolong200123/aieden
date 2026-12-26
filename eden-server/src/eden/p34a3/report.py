"""Owner-local descriptive report; never writes the pre-authorization report."""

LABELS = {
    "face": "当面主动选择",
    "talk": "选择 talk",
    "delivered": "提议送达",
    "decisions": "发起方再次决策",
    "eligible": "符合说明条件",
    "shown": "说明实际送达",
    "withdraw": "主动撤回",
    "accept": "选择接受",
    "simultaneous": "撤回与接受同刻",
    "accepted": "接受生效",
    "blocked": "接受后执行阻断",
    "decline": "选择拒绝",
    "declined": "拒绝生效",
    "silent": "沉默",
    "expired": "超时",
    "chats": "建立会话",
    "speech": "至少一次发言",
    "both": "原双方均发言",
    "exits": "有成员退出",
    "ends": "会话结束",
}


def ratio(v):
    return f"{v['n']}/{v['d']}" + ("（NA）" if not v["d"] else "")


def render(v):
    a = v["analysis"]
    c = v["cost"]
    out = [
        f"# P3.4A-3 {v['part']} 本机真实分析",
        v["generated"],
        v["stop"],
        f"请求 {c['attempts']}，usage 估算 {c['estimated']} 微元，未知占用 {c['unknown']} 微元，预留未释放 {c['held']} 微元，供应商确认 {c['供应商确认微元']}。",
        "仅限已提交前缀。旧 G3 为历史参照。两部分分开描述，不推断偏好、动机、显著性或长期关系。",
    ]
    if v["gap"]:
        out.append(
            f"未完成，整批缺口为 {v['gap']['shortage'][0]} 次、{v['gap']['shortage'][1]} 微元。"
        )
    if v["part"] == "A":
        out.extend(
            [
                a["说明"],
                "仅抽样已存在的提议，不能估计自然发起率。组序整体轮换，不能分离单个动作的位置效应。",
            ]
        )
        for k, r in a["cells"].items():
            out.append(f"## {k} 撤回/有效 {ratio(r['withdraw_rate'])}")
            out.append(
                f"继续 {r['continue']}，暂停 {r['wait']}，其他 {r['other']}。两次编号一致性 {r['same_pick']}。"
            )
            for x in r["samples"]:
                y = x["adjudication"]
                out.append(
                    f"- 第 {x['sample']} 轮选 {x['choice']}，编号 {x['pick']}，组排名 {x['rank']}/6。离线裁定 {y['status']}，阻断 {int(y['blocked'])}，建立 {y['chats']} 场，发言 {y['speech']} 次。"
                )
    else:
        out.extend(
            [
                a["note"],
                a["scope"],
                f"截止分钟 {a['minutes']}，当面机会 F 为 {a['counts']['F']}。",
            ]
        )
        for k, label in LABELS.items():
            out.append(f"- {label} {ratio(a['rates'][k])}")
        out.append(f"发言共 {a['utterances']} 次。模板、经历及转述均非模型自由生成。")
        for i, r in enumerate(a["proposals"].values(), 1):
            out.append(
                f"## 提议 {i} · {r['minute']} 分钟 · {r['sender']} → {r['receiver']}"
            )
            out.append(
                " → ".join(r["status"])
                + f"。说明送达分钟 {r['shown']}。加入 {r['joined']}，退出 {r['exits']}，结束原因 {r['ends']}。"
            )
            for x in r["speech"]:
                out.append(
                    f"- {x['minute']} 分钟 {x['speaker']} 选择 {x['form']}（{x['source']}）"
                )
    return "\n\n".join(out) + "\n"
