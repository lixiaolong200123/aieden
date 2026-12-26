"""Only the sender's personal user message may gain one fixed field."""

from copy import deepcopy
from dataclasses import replace

from ..decisions import reference
from ..deepseek import checked_body
from ..memory import compact, local
from ..p34a2_route import Trial, reorder
from ..p34a_route import mapping
from ..pilot import quote, require
from ..projection import digest
from .history import payload

VERSION = "p34a3-v1"
TEXT = {
    "continue": "继续原安排，不主动撤回。若对方接受且条件仍满足，可开始交谈。",
    "wait": "暂停日程。同刻接受会与暂停冲突，无法立即开始交谈。",
    "withdraw": "撤回这次提议。同刻接受也不会建立会话。",
    "abandon": "放弃当前计划项。同刻接受会与此动作冲突，无法立即开始交谈。",
    "replace": "替换当前计划项。同刻接受会与此动作冲突，无法立即开始交谈。",
    "postpone": "先做所选事项，推迟当前计划项。同刻接受会与此动作冲突，无法立即开始交谈。",
}


def eligibility(s, c, r):
    a = c.actor_id
    outgoing = [
        p
        for p in s.social.pending.values()
        if p.sender == a and p.activity == "talk" and p.made < c.minute < p.deadline
    ]
    opts = [o for o in c.options if o.choice == "withdraw" and o.activity == "talk"]
    if not outgoing and not opts:
        return "非发起方待回复交谈", None
    by_ref = {local(a, p.key): p for p in outgoing}
    require(len(by_ref) == len(outgoing))
    for o in opts:
        p = by_ref.get(o.request)
        require(
            p
            and p.version == o.proposal_version
            and o.peer == reference(a, p.receiver)
            and p.deadline == o.deadline
            and p.room == o.room
            and o.window == [p.due, p.until]
        )
    if not opts:
        return "不可撤回", None
    if (
        len(outgoing) != 1
        or len(opts) != 1
        or len([x for x in c.commitments if x["status"] == "pending"]) != 1
    ):
        return "多项待回复", None
    o = opts[0]
    p = by_ref[o.request]
    d = payload(r)
    expected = {
        "episode": o.request,
        "role": "sender",
        "peer": o.peer,
        "status": "pending",
        "activity": "talk",
        "due": p.due,
        "until": p.deadline,
        "place": p.room,
    }
    require(
        expected in c.commitments
        and expected in d["commitments"]
        and s.social.agenda[a].get(p.key) == expected
        and d["options"]["withdraw"][0][1]["request"] == o.request
        and o.peer in {x.ref for x in c.observation.peers}
        and all(
            x["role"] == "sender" and x["peer"] == o.peer
            for x in d["episodes"]
            if x.get("episode") == o.request and x["kind"] == "invitation"
        )
    )
    kinds = set(d["options"])
    if not {"continue", "wait", "withdraw"} <= kinds <= TEXT.keys():
        return "动作范围外", None
    return "符合", {
        "episode": o.request,
        "role": "sender",
        "actions": {k: v for k, v in TEXT.items() if k in kinds},
    }


def transform(s, c, r, scope, enabled=False, rotate=False):
    original_body = checked_body(r.view, c)
    require(
        mapping(c, original_body)
        == {k: v for k, v in r.shuffle.items() if k != "presentation"}
    )
    reorder(original_body, r.shuffle["presentation"]["order"])
    require(compact(original_body) == compact(r.body))
    reason, field = eligibility(s, c, r)
    body = deepcopy(r.body)
    base = payload(r)
    order = list(base["options"])
    if rotate:
        require(len(order) == 6)
        order = order[1:] + order[:1]
        reorder(body, order)
    original = quote(body)
    if enabled and field:
        data = payload(replace(r, body=body))
        require("pending_talk" not in data)
        data["pending_talk"] = field
        content = compact(data)
        require(
            len(content) <= r.limits[0]
            and len(r.view.payload) + len(content) - len(compact(base)) <= r.limits[0]
        )
        body["messages"][1]["content"] = content
        check = deepcopy(body)
        del data["pending_talk"]
        check["messages"][1]["content"] = compact(data)
        require(quote(check) == original)
    check = deepcopy(body)
    reorder(check, list(base["options"]))
    semantic = quote(check)["sha256"]
    meta = r.shuffle["presentation"] | {
        "order": order,
        "continue_rank": order.index("continue") + 1 if "continue" in order else None,
        "semantic": semantic,
        "base_sha": original["sha256"],
        "eligibility": reason,
        "explained": bool(enabled and field),
    }
    context = digest([r.context, semantic, quote(body), order])
    return replace(
        r,
        body=body,
        context=context,
        execution=digest([VERSION, scope, r.execution, context]),
        shuffle=r.shuffle | {"presentation": meta},
    )


class Day(Trial):
    enabled = False

    def prepare(self, s, a, c, kind, *args):
        r = super().prepare(s, a, c, kind, *args)
        return transform(s, c, r, ["B", s.run_id], self.enabled) if r.body else r

    def describe(self, a, c, kind, r):
        row = super().describe(a, c, kind, r)
        if kind == "decide":
            row["pending_refs"] = [
                m["episode"]
                for m in c.commitments
                if m["status"] == "pending"
                and m["activity"] == "talk"
                and m["role"] == "sender"
            ]
        return row


class ExplainedDay(Day):
    enabled = True
