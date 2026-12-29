"""Single-process disposable V0 branches. Candidate bytes never enter a gateway."""

import json
import random
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from eden.decisions import reference
from eden.memory import compact, local
from eden.p34a_route import targets
from eden.p34b2b.budget import estimate
from eden.projection import ITEM

from tools.eden_chat_boundary_audit import audit, replay
from tools.eden_target_branch import world
from tools.eden_target_branch.ledger import capacity

from .projection import Own, check, project, rows, validate

ACTORS = (replay.L, replay.S)


def public():
    data = json.loads((audit.PUBLIC / "matrix.json").read_bytes())
    check(
        audit.summary(data) == json.loads((audit.PUBLIC / "summary.json").read_bytes())
    )
    check(
        len(data["cells"]) == 88
        and len({tuple(x["picks"]) for x in data["cells"]}) == 88
    )
    return data


def bind_menu(s, a, c, r):
    data = json.loads(r.body["messages"][1]["content"])
    menu = rows(data["options"])
    routine = s.routines[a]
    (chat,) = [h for h in s.social.chats.values() if a in h.members]
    check(len(menu) == len(c.options) and c.plan == routine.plan and not chat.finish)
    check(c.physical == s.position(a))
    check(
        not routine.activity
        or (routine.activity.interruptible and routine.activity.end > c.minute)
    )
    check(len(set(r.shuffle["picks"])) == len(menu))
    check(
        len(set(r.view.ids)) == len(menu)
        and c.minute == data["minute"]
        and c.observation.room == data["room"]
    )
    check(chat.speaker in chat.members and chat.room == c.observation.room)
    check(len(chat.members) >= 2 and len(set(chat.members)) == len(chat.members))
    mapped = {}
    for n, (kind, f) in menu.items():
        index = r.original(r.execution, n)["pick"]
        o = c.options[index - 1]
        check(
            r.shuffle["picks"][index - 1] == n
            and o.choice == kind
            and o.option_id == r.view.ids[index - 1]
        )
        check(r.view.decode(c, {"pick": index}).option_id == o.option_id)
        check(
            f.get("content") == o.content
            and f.get("peer") == o.peer
            and f.get("request") == o.request
        )
        if o.item:
            check(f["item"] == [getattr(o.item, key) for key in ITEM.split(",")])
        if kind in {"say", "bye", "pass", "share"}:
            check(a == chat.speaker)
        if kind == "stay":
            check(a != chat.speaker)
        if o.peer:
            other = targets(c)[o.peer]
            expected = (
                chat.speaker
                if kind == "stay"
                else chat.members[(chat.members.index(a) + 1) % len(chat.members)]
            )
            check(
                other == expected
                and other in chat.members
                and other != a
                and f["peer"] == o.peer
                and f["request"] == o.request == local(a, chat.key)
            )
        if kind == "share":
            (fact,) = [
                x
                for x in routine.recent
                if reference(a, (x.kind, x.minute, x.detail)) == o.origin
            ]
            check(
                fact.detail == o.content
                and f["origin"] == o.origin
                and [fact.minute, fact.kind, fact.detail] in data["recent"]
            )
        mapped[n] = [
            kind,
            o.content if kind == "say" else None,
            o.item.goal if o.item else None,
            o.item.room if o.item else None,
        ]
    return mapped


def freeze(day, s, a, c, r):
    routine = s.routines[a]
    act = routine.activity
    chats = [h for h in s.social.chats.values() if a in h.members]
    if not chats:
        check(project(r.body, None) is r.body)
        return None
    check(len(chats) == 1)
    chat = chats[0]
    me = Own(
        c.minute,
        c.observation.room,
        c.physical.current_activity or "idle",
        act.end - c.minute if act else 0,
        tuple(x.model_copy(deep=True) for x in c.plan.items),
        {
            k: routine.cooldown[k]
            for x in c.plan.items
            for k in (x.room, x.resource)
            if k and k in routine.cooldown
        },
        day.e._default.simulation.physiology.cooldown,
        not chat.private,
        bool(act and act.planned),
    )
    menu = bind_menu(s, a, c, r)
    body = r.body
    prior = compact(body)
    check(project(body, None) is body and project(body, me, enabled=False) is body)
    single = project(body, me, grouped=False)
    v1 = project(body, me)
    effects = {
        int(k): v
        for k, v in json.loads(single["messages"][1]["content"])["effects"].items()
    }
    validate(body, single, effects)
    validate(body, v1, effects)
    check(prior == compact(body) and compact(project(body, me)) == compact(v1))
    quotes = []
    for b in (body, single, v1):
        q = estimate(b)
        size = len(compact(b).encode())
        check(
            (q["wire_bytes"], q["input_estimate"], q["estimated_cost"])
            == (size, 2 * size + 1024, 4 * size + 4096)
        )
        content = b["messages"][1]["content"]
        quotes.append(
            [
                size,
                2 * size + 1024,
                4 * size + 4096,
                len(r.view.payload)
                + len(content)
                - len(body["messages"][1]["content"]),
                r.limits[0],
            ]
        )
    check(len({estimate(b)["sha256"] for b in (body, single, v1)}) == 3)
    check(estimate(body) == estimate(r.body))
    return menu, effects, quotes, compact(v1)


def matrix(day, log, answers, repeat=False):
    baseline = {
        "prefix": world.point(day),
        "rows": json.loads(log.rows[log.cursor][0])[1][-1],
    }
    original = world.rows_for
    frozen = {}

    def inspect(s, c, r, k):
        result = original(s, c, r, k)
        if result and s.current_time == 1300:
            check(result == baseline["rows"] and not answers)
            before = world.point(day), random.getstate()
            pair = {a: freeze(day, s, a, c[a], r[a]) for a in ACTORS}
            check(
                before == (world.point(day), random.getstate())
                and result == original(s, c, r, k)
            )
            check(all(pair.values()))
            if not frozen:
                frozen.update(pair)
            check(pair == frozen)
        return result

    with replay.snapshot(day) as reset, patch.object(world, "rows_for", inspect):
        baseline["log"] = deepcopy(log)
        baseline["log"].rows = log.rows[: log.cursor + 6]
        check(json.loads(baseline["log"].rows[-1][0])[0] == "commit")
        actual, _ = replay.execute(day, reset, answers, baseline)
        # The capacity predicate is pure. Never create a hold.
        for i in range(3):
            check(capacity(log.sent, log.spent, [frozen[a][2][i][2] for a in ACTORS]))
        cells = []
        for picks in product(*(sorted(frozen[a][0]) for a in ACTORS)):
            row, _ = replay.execute(day, reset, answers, baseline, picks)
            row.update(
                picks=list(picks), source="observed" if picks == (11, 5) else "fixed"
            )
            if picks == (11, 5):
                check(row == actual | {"picks": [11, 5], "source": "observed"})
            cells.append(row)
        reset()
        check(world.point(day) == baseline["prefix"] and not answers)
    return frozen, cells


def history():
    old = public()
    if (
        audit.recovery.control.fresh()
        or not audit.PROOF.exists()
        or not audit.recovery.control.directory().exists()
    ):
        raise audit.j.Incomplete("missing")
    with patch.object(audit, "grid", matrix):
        frozen, cells = audit.history()
    check(cells == old["cells"])
    for a in ACTORS:
        check([[n, *v] for n, v in sorted(frozen[a][0].items())] == old["menus"][a])
    return frozen, cells
