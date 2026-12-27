from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations

from ..p34a_route import ACTORS
from ..p34a_run import events
from ..p34b2.report import overlaps
from ..pilot import require
from .review import ARRIVAL, REVIEW


def band(value):
    return sum(Decimal(value) >= k for k in (60, 70, 80))


def metrics(day, start=1155, end=None):
    end = day.e._state.current_time if end is None else end
    times = defaultdict(dict)
    for t, a, goal, room, peers, value in day.minutes:
        times[t][a] = (goal, room, peers, value)
    people = {}
    pairs = {}
    for a, b in combinations(ACTORS, 2):
        minutes = []
        for t in range(start, end):
            u, v = times[t][a], times[t][b]
            if (
                u[1]
                and u[1] == v[1]
                and all(x[0] not in ("sleep", "move") for x in (u, v))
            ):
                minutes.append(t)
        prev = times.get(start - 1)
        carried = bool(
            prev
            and prev[a][1]
            and prev[a][1] == prev[b][1]
            and all(prev[k][0] not in ("sleep", "move") for k in (a, b))
        )
        starts = sum(t - 1 not in minutes for t in minutes)
        pairs[a + b] = [starts - int(carried and start in minutes), len(minutes)]
    for a in ACTORS:
        counts = Counter()
        bins = [[0, 0] for _ in range(4)]
        changes = []
        nodes = []
        sleep = []
        for t in range(start, end):
            goal, room, peers, value = times[t][a]
            old = times.get(t - 1, {}).get(a)
            if goal == "sleep":
                if not old or old[0] != "sleep":
                    sleep.append(t)
                continue
            state = (
                "移动"
                if goal == "move"
                else "未知"
                if peers is None
                else "同室"
                if peers
                else "独处"
            )
            counts[state] += 1
            bins[band(value)][0] += 1
            if band(value) == 3:
                counts["高档" + state] += 1
            if peers and old and not old[2]:
                why = "本人抵达" if old[0] == "move" else "其他"
                if why == "其他":
                    for b in ACTORS:
                        if (
                            b != a
                            and times[t][b][1] == room
                            and times[t][b][0] not in ("sleep", "move")
                        ):
                            prev = times[t - 1][b]
                            if prev[0] == "move":
                                why = "对方进入"
                                break
                            if prev[0] == "sleep":
                                why = "他人醒来"
                changes.append([t, why])
        for x in day.g.trace:
            if start <= x["minute"] < end:
                for r in x["outbound"]:
                    if r["actor"] == a:
                        v = x["people"][a]["pre"]["values"][0]
                        bins[band(v)][1] += 1
                        nodes.append([x["minute"], v, list(r["fields"].values())[1]])
        people[a] = {
            "清醒": sum(counts[k] for k in ("移动", "未知", "同室", "独处")),
            "分钟": dict(counts),
            "分档": bins,
            "相遇": changes,
            "睡眠开始": sleep,
            "主睡眠计划": day.sleep_due[a],
            "主睡眠延迟分钟": max(0, sleep[0] - day.sleep_due[a]) if sleep else "NA",
            "决定": nodes,
        }
    rows = [
        x
        for x in day.decisions
        if x["route"] == "social" and start <= x["minute"] < end
    ]
    strata = {}
    for origin in ("original", REVIEW, ARRIVAL):
        strata[origin] = {}
        for a in ACTORS:
            group = [
                x
                for x in rows
                if x["actor"] == a and x.get("origin", "original") == origin
            ]
            choices = Counter()
            for x in group:
                k = x["choice"]
                if k == "postpone" and origin == REVIEW:
                    k = (
                        "公共区独处"
                        if x["menu"][x["action"]["pick"] - 1].get("attempt")
                        else "原地调整"
                    )
                choices[k] += 1
            strata[origin][a] = {
                "节点": len(group),
                "可交谈": sum("talk" in x["options"] for x in group),
                "选择": dict(choices),
            }
    audit = events(day.e.store.private_history(day.e._state.run_id))
    ev = [e for e in audit if start <= e["minute"] < end]
    proposals = []
    for p in ev:
        if (
            p["kind"] != "proposal"
            or p["status"] != "pending"
            or p["activity"] != "talk"
        ):
            continue
        key = p["key"]
        group = [e for e in ev if e.get("key") == key]
        speakers = [e["actor"] for e in group if e["kind"] == "utterance"]
        proposals.append(
            {
                "key": key,
                "minute": p["minute"],
                "sender": p["sender"],
                "receiver": p["receiver"],
                "delivered": any(
                    e["actor"] == p["receiver"]
                    and e.get("memory", {}).get("knowledge") == "direct"
                    for e in group
                ),
                "selected": any(
                    e["kind"] == "opportunity"
                    and e.get("request") == key
                    and e.get("choice") == "accept"
                    for e in ev
                ),
                "accepted": any(e.get("status") == "accepted" for e in group),
                "blocked": any(e.get("status") == "blocked" for e in group),
                "opened": any(e.get("reason") == "opened" for e in group),
                "speakers": speakers,
                "both": {p["sender"], p["receiver"]} <= set(speakers),
                "satisfied": [
                    [x["minute"], a]
                    for x in day.g.trace
                    if x["minute"] < end
                    for a, r in x["people"].items()
                    if key in r["exchange"]
                ],
            }
        )
    journeys = [
        {
            **x,
            "proposals": [
                p["key"]
                for p in proposals
                if p["sender"] == x["actor"] and p["minute"] == x.get("arrival")
            ],
        }
        for x in day.journeys
        if x["minute"] < end
    ]
    for x in journeys:
        if x.get("arrival", 0) >= end:
            for key in (
                "arrival",
                "found",
                "peers",
                "original",
                "missing",
                "supplement",
            ):
                x.pop(key, None)
            x["status"] = "抵达删失"
    seeks = [x for x in journeys if x.get("found") is not None]
    checks = [x for x in day.checks if x["minute"] < end]
    return {
        "区间": [start, end],
        "居民": people,
        "相遇": sum(len(x["相遇"]) for x in people.values()),
        "居民对": pairs,
        "分档边界": ["[0,60)", "[60,70)", "[70,80)", "[80,100]"],
        "分档列": ["清醒人分钟", "实际决定"],
        "清醒人分钟": sum(x["清醒"] for x in people.values()),
        "分档合计": [
            [sum(x["分档"][i][j] for x in people.values()) for j in range(2)]
            for i in range(4)
        ],
        "居留合计": {
            k: sum(x["分钟"].get(k, 0) for x in people.values())
            for k in ("独处", "同室", "移动", "未知")
        },
        "分层": strata,
        "检查": checks,
        "检查生成展示提交": [
            len(checks),
            sum(bool(x["options"]) for x in checks),
            sum(x["shown"] for x in checks),
            sum("selected" in x for x in checks),
        ],
        "移动": journeys,
        "目标命中": [sum(x["found"] for x in seeks), len(seeks)] if seeks else "NA",
        "提议": proposals,
        "重叠": overlaps(ev, day.g.trace),
        "请求": len(rows),
        "删失分钟": 1860 - end,
        "原有请求": sum(not x.get("origin") for x in rows),
        "同室时有交谈候选": sum(
            "talk" in x["options"] and bool(x["visible"]) for x in rows
        ),
        "计划变化": [
            x for x in audit if start <= x["minute"] < end and x["kind"] == "failure"
        ],
        "补充": sum(x.get("origin") == ARRIVAL for x in rows),
        "实际发言": sum(len(p["speakers"]) for p in proposals),
        "生活变化": [
            e
            for e in day.events
            if start <= e["scheduled_minute"] < end
            and e["event_type"] == "ACTIVITY_INTERRUPTED"
        ],
    }


def historical(day):
    result = metrics(day, 420)
    rows = result["居民"].values()
    high = [sum(x["分档"][3][0] for x in rows)] + [
        sum(x["分钟"].get("高档" + k, 0) for x in rows)
        for k in ("独处", "移动", "同室")
    ]
    require(high == [209, 199, 4, 6])
    return result | {"高档": high}


def compare(left, right):
    end = min(x.e._state.current_time for x in (left, right))

    def answers(day):
        return {
            x["quote"]["sha256"]: x["display_pick"]
            for x in day.decisions
            if x["route"] == "social" and 1155 <= x["minute"] < end
        }

    a, b = answers(left), answers(right)
    keys = a.keys() & b.keys()
    diff = next(
        (
            u[0]
            for u, v in zip(sorted(left.minutes), sorted(right.minutes))
            if u != v and u[0] < end
        ),
        None,
    )
    return {
        "共同终点": end,
        "同输入异答": [sum(a[k] != b[k] for k in keys), len(keys)] if keys else "NA",
        "首个分钟分叉": diff,
        "首个业务事件分叉": first_event(left, right, end),
        "配对组": ["G0", "G1"],
        "组间样本": 1 if end > 1155 else 0,
        "共同区间": [metrics(d, 1155, end) for d in (left, right)]
        if end > 1155
        else "NA",
    }


def first_event(left, right, end):
    from itertools import zip_longest

    def sequence(d):
        return [e for e in d.events if 1155 <= e["scheduled_minute"] < end]

    for a, b in zip_longest(sequence(left), sequence(right)):
        if a != b:
            return [a, b]
    return None
