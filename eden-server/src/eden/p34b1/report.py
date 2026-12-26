"""Public aggregates. Keep proposal references and the full action tape private."""

from collections import Counter

from ..memory import local
from ..p34a2_report import rate
from ..p34a2_route import FACE
from ..p34a3.day import analysis as original
from ..p34a_route import ACTORS
from .parallel import PARALLEL


def analysis(b):
    base = original(b)
    rows = [
        r for r in b["record"]["decisions"] if r["route"] == "social" and r["adopted"]
    ]
    index = {(r["minute"], r["actor"]): r for r in rows}
    groups = {
        "全部": Counter(),
        **{a: Counter() for a in ACTORS},
        **{k: Counter() for k in PARALLEL},
    }

    def add(a, goal, **values):
        for k in ("全部", a, goal):
            groups.setdefault(k, Counter()).update(values)

    for r in rows:
        opts = r["options"]
        add(
            r["actor"],
            r["life"],
            F=int(bool(set(opts) & FACE)),
            talk节点=int("talk" in opts),
            有向目标=opts.count("talk"),
            选择=int(r["choice"] == "talk"),
        )
    for key, p in base["proposals"].items():
        a, b2 = p["sender"], p["receiver"]
        goal = index[p["minute"], a]["life"]
        choices = {
            k
            for r in rows
            if r["actor"] == b2
            for k, o in zip(r["options"], r["candidates"])
            if o["request"] == local(b2, key)
        }
        add(
            a,
            goal,
            送达=1,
            回应选项=int(bool(choices & {"decline", "silent", "accept"})),
            接受选项=int("accept" in choices),
            接受选择=p["accept"],
            接受生效=p["accepted"],
            撤回=p["withdraw"],
            拒绝选择=p["decline"],
            拒绝生效=p["declined"],
            沉默=p["silent"],
            过期=p["expired"],
            阻断=p["blocked"],
            建立=bool(p["chats"]),
            有发言=bool(p["speech"]),
            双方发言=p["both"],
        )
        for reason in p["ends"]:
            add(a, goal, **{"结束_" + reason: 1})
        for x in p["speech"]:
            who = x["speaker"]
            active = index[x["minute"], who]["life"]
            add(who, active, 进食发言=int(active == "eat"), **{x["source"]: 1})
    for e in b["events"]:
        if e["kind"] != "interval" or e["minute"] >= base["minutes"]:
            continue
        goals = e["goals"]
        for a, goal in goals.items():
            if goal in PARALLEL:
                add(a, goal, 并行人分钟=1)
            groups[a]["会话分钟"] += 1
        for goal in set(goals.values()):
            groups.setdefault(goal, Counter())["会话分钟"] += 1
        groups["全部"]["会话分钟"] += 1
        if all(goals.get(a) == "eat" for a in e["pair"]):
            groups["全部"]["双餐分钟"] += 1
            groups["eat"]["双餐分钟"] += 1
            for a in e["pair"]:
                groups[a]["双餐分钟"] += 1
    fields = [
        "F",
        "talk节点",
        "有向目标",
        "选择",
        "送达",
        "回应选项",
        "接受选项",
        "接受选择",
        "接受生效",
        "撤回",
        "拒绝选择",
        "拒绝生效",
        "沉默",
        "过期",
        "阻断",
        "建立",
        "有发言",
        "双方发言",
        "并行人分钟",
        "会话分钟",
        "双餐分钟",
        "进食发言",
        "本地模板",
        "本人经历",
        "听闻转述",
    ]
    for c in groups.values():
        for k in fields:
            c.setdefault(k, 0)
        for k, d in zip(
            fields[1:18],
            [
                "F",
                "F",
                "talk节点",
                "选择",
                "送达",
                "送达",
                "接受选项",
                "接受选择",
                "送达",
                "送达",
                "送达",
                "送达",
                "送达",
                "接受生效",
                "接受生效",
                "建立",
                "建立",
            ],
            strict=True,
        ):
            if k != "有向目标":
                c[k + "率"] = rate(c[k], c[d])["pct"]
    return {
        "分钟": base["minutes"],
        "分组": {k: dict(c) for k, c in groups.items()},
        "说明资格": base["eligibility"],
        "说明送达": base["counts"]["shown"],
        "未提交说明暴露": base["uncommitted_exposures"],
        "后续执行": "已观察" if base["counts"]["delivered"] else "未观测",
        "口径": "已提交 talk 按发起人及提议时活动归组，发言按本人当刻，区间按实际成员，双餐按原双方。率为百分比。",
    }
