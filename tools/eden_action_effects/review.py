"""Independent assertions for this fixture only. No inputs to the projection."""

from collections import Counter
from itertools import product

from .history import ACTORS
from .projection import check

L, S = ACTORS
WORDS = {
    "wait": ["暂停阅读", "主动等待", "原地等待15分钟至1315"],
    "stay": ["会话", "阅读可继续", "可能"],
    "exit": ["若会话仍在", "无声退出", "旁听"],
    "abandon": ["放弃原项", "系统安排", "等待60分钟至1360"],
    "postpone": ["推后原项", "插入"],
    "replace": ["替换原项", "原地尝试独处"],
    "share": ["轮到", "目标仍有效", "本人事实", "可能未发出"],
    "say": ["轮到", "目标仍有效", "可能未发出"],
    "bye": ["轮到", "目标仍有效", "可能未发出", "发出后标记自然结束"],
    "pass": ["让过", "不主动退出", "会话继续才轮换"],
}


def verify(menu, effects):
    check(set(menu) == set(effects))
    for n, (kind, form, goal, room) in menu.items():
        text = effects[n]
        check(all(part in text for part in WORDS[kind]))
        if kind in {"wait", "abandon", "postpone", "replace"}:
            check("本批发言前结束会话" in text)
        if kind == "postpone":
            check(
                ("原地尝试休息" if goal == "rest" else "尝试向所列地点移动，移动失败")
                in text
            )
        if kind == "say":
            check(
                {"greeting": "问候", "question": "提问", "reply": "回应"}[form] in text
            )
        check(
            not any(
                x in text
                for x in (
                    "必然听见",
                    "所有人退出",
                    "永远",
                    "对方将",
                    "对方选择",
                    "建议",
                    "最好",
                    "提升好感",
                )
            )
        )


def cell(row, menus):
    i, j = row["picks"]
    left, _, goal, room = menus[L][i]
    right = menus[S][j][0]
    check(
        row["adopted"] == [[L, i, left], [S, j, right]]
        and row["actions"] == [left, right]
    )
    early = left in {"postpone", "replace", "abandon", "wait"}
    leave = not early and "exit" in (left, right)
    turn = not (early or leave)
    speak = turn and right != "pass"
    bye = speak and right == "bye"
    end = (
        [1300, "pre", "schedule"]
        if early
        else [1300, "parent", "exit"]
        if leave
        else [1301, "boundary", "natural"]
        if bye
        else None
    )
    check(row["end"] == end and row["due"] == 1301)
    events = [v[1] for v in row["order"] if v[0] == 1300]
    if early:
        check(
            events.index("end") < events.index("pre_done") < events.index("parent_done")
        )
        check([1300, "stop", L, True] in row["order"])
    check(
        row["execution"]
        == {
            L: "stay"
            if turn
            else "exit"
            if leave and left == "exit"
            else "not_reached",
            S: ("speak" if speak else "pass")
            if turn
            else "exit"
            if leave and right == "exit"
            else "not_reached",
        }
    )
    check(row["utterance"] == ([S, L, right, [L]] if speak else None))
    check(
        row["heard"] == ([L] if speak else [])
        and row["speech"] == ([S] if speak else [])
    )
    check(
        row["flag"] == ("natural" if bye else None)
        and row["rotation"] == (L if turn else None)
    )
    check(row["next_request"] == ([1301, [L, S]] if turn and not bye else None))
    if right == "share":
        check(
            row["own_source"]
            == {1: ["ACTIVITY_ENDED", 1300], 3: ["RESIDENT_MOVE_COMPLETED", 1298]}[j]
        )
    resident, other = row["life"]
    check(
        row["plan_changed"] == [early, False]
        and resident[-1] == 1365
        and other[-1] == 1360
    )
    if left == "wait":
        check(resident[:6] == ["GARDEN", None, "wait", 1315, "read", 20])
    elif left == "abandon":
        check(resident[2:5] == ["wait", 1360, "sleep"])
    elif not early:
        check(resident[2:5] == ["read", 1320, "read"])
    elif room == "GARDEN":
        check(resident[2:5] == [goal, 1330 if left == "replace" else 1360, goal])
    else:
        check(
            resident[1] == room
            and resident[4] == goal
            and row["next_life"][0][0] == room
        )
    check(other[2:4] == ["talk", 1301] if turn else other[1] == "LIVING_ROOM")
    check(row["alive"] == turn and row["effective"] == int(speak))
    check(not row["claims"] and not row["holds"][L])
    if not turn:
        check(row["next_life"][1][2:4] == ["alone", 1317])
    if turn and not speak:
        check(row["passes"] == 1)
    return {
        "picks": [i, j],
        "source": row["source"],
        "end": end,
        "actions": [left, right],
        "plan_changed": early,
        "head": resident[4],
        "remaining": resident[5],
        "speech": right if speak else None,
        "own_source": row.get("own_source"),
        "execution": [row["execution"][a] for a in ACTORS],
        "activity": resident[2],
        "until": resident[3],
        "destination": resident[1],
        "heard": int(speak),
        "rotation": turn,
        "next_batch": bool(row["next_request"]),
        "checked": True,
    }


def review(cells, menus):
    check(
        {tuple(x["picks"]) for x in cells} == set(product(range(1, 12), range(1, 9)))
        and len(cells) == 88
    )
    checked = [cell(row, menus) for row in cells]
    check([r["picks"] for r in checked if r["source"] == "observed"] == [[11, 5]])
    counts = Counter(
        r["end"][2]
        if r["end"] and not r["heard"]
        else "heard"
        if r["heard"]
        else "pass"
        for r in checked
    )
    check(counts == dict(schedule=72, exit=9, heard=6, **{"pass": 1}))
    return checked, dict(counts)
