"""Offline pick-v1 projection. No resident identifiers or world access in rendering."""

from copy import deepcopy
from dataclasses import dataclass

from eden.deepseek import strict
from eden.memory import compact
from eden.models import Item
from eden.projection import ITEM

CHAT = {"stay", "exit", "bye", "say", "share", "pass"}
PLAN = {"wait", "postpone", "replace", "abandon"}
ACTIVITY = {
    "read": "阅读",
    "chore": "家务",
    "idle": "空闲",
    "rest": "休息",
    "eat": "进食",
    "alone": "独处",
    "work": "工作",
    "sleep": "睡眠",
    "wait": "等待",
}
FORM = {"greeting": "问候", "question": "提问", "reply": "回应"}


class Unsupported(ValueError):
    pass


def check(ok):
    if not ok:
        raise Unsupported


@dataclass(frozen=True)
class Own:
    minute: int
    room: str
    activity: str
    remaining: int
    plan: tuple[Item, ...]
    cooldown: dict
    pause: int
    public: bool = True
    planned: bool = True


def schedule(me, kind, item):
    """Mirror life.boundary after life.stop, before movement/claim arbitration."""
    t = me.minute
    plan = list(me.plan)
    check(plan and me.pause >= 0 and me.remaining >= 0)
    if me.remaining and me.planned:
        plan[0] = plan[0].model_copy(update={"remaining": me.remaining})
    if kind in ("replace", "abandon"):
        plan.pop(0)
    if kind in ("postpone", "replace"):
        check(isinstance(item, Item))
        plan.insert(0, item)
    for head in plan:
        if t + (head.remaining or head.duration) <= head.latest or head.main:
            break
    else:
        raise Unsupported
    delay = max(
        me.pause if kind == "wait" else 0,
        head.earliest - t,
        me.cooldown.get(head.room, 0) - t,
        me.cooldown.get(head.resource, 0) - t,
    )
    return head, min(60, delay)


def explain(me, kind, item=None, form=None):
    check(kind in CHAT | PLAN and me.activity in ACTIVITY)
    parallel = me.public and me.activity in ("read", "chore")
    activity = ACTIVITY[me.activity]
    if kind in PLAN:
        head, delay = schedule(me, kind, item)
        check(kind != "wait" or me.pause > 0)
        prefix = "本批发言前结束会话。"
        if kind in ("postpone", "replace") and head != item:
            raise Unsupported
        if me.remaining:
            prefix += (
                ("暂停" if kind in ("wait", "postpone") and me.planned else "中断")
                + activity
                + "。"
            )
        prefix += {
            "wait": "主动等待",
            "postpone": "推后原项，插入所列计划",
            "replace": "用所列计划替换原项",
            "abandon": "放弃原项，转下一有效计划",
        }[kind]
        if delay:
            return (
                prefix
                + ("，" if kind == "wait" else "，系统安排")
                + f"原地等待{delay}分钟至{me.minute + delay}。"
            )
        attempt = (
            "尝试向所列地点移动"
            if head.room != me.room
            else "原地尝试" + ACTIVITY[head.goal]
        )
        conflict = (
            "移动" if head.room != me.room else "资源申请" if head.resource else ""
        )
        return (
            prefix
            + "，"
            + attempt
            + ("，" + conflict + "失败则自动等1分钟。" if conflict else "。")
        )
    if kind == "stay":
        return (
            "若会话仍在则保留资格，不等于主动收听。"
            + (activity + "可继续。" if parallel else "")
            + "会话可能结束，也可能听不到发言。"
        )
    if kind == "exit":
        return (
            "若会话仍在则无声退出，不自动离房。"
            + (activity + "可继续。" if parallel else "")
            + (
                "多人时其余成员可续谈，同室仍可能旁听。"
                if me.public
                else "不再参与该私聊。"
            )
        )
    if kind == "pass":
        return "会话仍在且轮到时让过本轮，不主动退出。会话继续才轮换。"
    if kind == "say":
        check(form in FORM)
        action = FORM[form]
    elif kind == "share":
        action = "分享该项本人事实"
    else:
        action = "告别"
    tail = (
        "发出后标记自然结束，其他条件可先结束会话，未必被听见。"
        if kind == "bye"
        else "未必被听见或收到回复，会话也可能到达轮数上限。"
    )
    return "轮到且会话和目标仍有效才尝试" + action + "，可能未发出。" + tail


def rows(options):
    check(isinstance(options, dict) and options)
    result = {}
    for kind, group in options.items():
        check(kind in CHAT | PLAN and isinstance(group, list) and group)
        for row in group:
            check(isinstance(row, list) and len(row) == 2)
            n, f = row
            check(type(n) is int and n not in result and isinstance(f, dict))
            result[n] = (kind, f)
    check(sorted(result) == list(range(1, len(result) + 1)))
    return result


def project(body, me=None, *, enabled=True, kind="decide", grouped=True):
    if not enabled or me is None or kind != "decide":
        return body
    copy = deepcopy(body)
    system, user = copy["messages"]
    check(
        system["role"] == "system"
        and user["role"] == "user"
        and copy["max_tokens"] == 256
    )
    try:
        data = strict(user["content"])
    except (TypeError, ValueError) as error:
        raise Unsupported from error
    check("effects" not in data)
    check("options" in data and isinstance(data["options"], dict))
    if not set(data["options"]) & CHAT:
        check(
            set(data["options"])
            <= PLAN
            | {"continue", "accept", "decline", "ignore", "withdraw", "propose", "talk"}
        )
        return body
    try:
        data["effects"] = render(rows(data["options"]), me, grouped)
    except (TypeError, KeyError, ValueError) as exc:
        raise Unsupported from exc
    user["content"] = compact(data)
    return copy


def render(menu, me, grouped):
    check(len({fields.get("request") for k, fields in menu.values() if k in CHAT}) == 1)
    groups = {}
    for n, (action, fields) in sorted(menu.items()):
        item = (
            Item(**dict(zip(ITEM.split(","), fields["item"], strict=True)))
            if "item" in fields
            else None
        )
        check(bool(item) == (action in {"postpone", "replace"}))
        if item:
            check(
                type(fields["item"]) is list
                and type(fields.get("attempt", False)) is bool
            )
        if action in CHAT:
            check(
                all(
                    type(fields.get(k)) is str and fields[k]
                    for k in ("peer", "request")
                )
            )
            check(set(fields) <= {"peer", "request", "content", "origin"})
        else:
            check(set(fields) <= {"item", "attempt"} and (item or not fields))
        if action not in ("share", "say", "bye"):
            check("content" not in fields)
        if action != "share":
            check("origin" not in fields)
        if action == "bye":
            check(fields.get("content") == "goodbye")
        if action == "share":
            check(
                isinstance(fields.get("origin"), str)
                and fields["origin"]
                and fields.get("content")
            )
        text = explain(me, action, item, fields.get("content"))
        groups.setdefault((action, text, None if grouped else n), []).append(n)
    return {",".join(map(str, ids)): text for (_, text, _), ids in groups.items()}


def validate(original, candidate, expected):
    copy = deepcopy(candidate)
    user = copy["messages"][1]
    data = strict(user["content"])
    effects = data.pop("effects")
    user["content"] = compact(data)
    check(compact(copy) == compact(original))
    seen = {}
    for group, text in effects.items():
        for label in group.split(","):
            n = int(label)
            check(
                str(n) == label
                and n not in seen
                and n in expected
                and text == expected[n]
            )
            seen[n] = text
    check(seen == expected and set(seen) == set(rows(data["options"])))
    return seen
