"""Sealed B prefix and isolated, offline semantic substitutions."""

from contextlib import nullcontext
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import p34a2_route, pilot_local
from ..engine import Engine
from ..memory import local
from ..p33br_audit import Prefix
from ..p34a2_budget import audit as earlier
from ..p34a2_budget import read, unique
from ..p34a2_budget import root as previous_root
from ..p34a2_route import GROUPS
from ..p34a3.__main__ import inspect, stamp
from ..p34a3.budget import root
from ..p34a3.history import Snapshot, archive, evidence
from ..p34a3.route import ExplainedDay
from ..p34a_route import config, targets
from ..p34a_run import events, save, start
from ..pilot import require
from ..projection import digest


def seals():
    return [stamp("A"), stamp("B"), *archive(root("B"), None, False)]


def audit(path, prefix=None):
    prefix = prefix or Prefix(pilot_local.directory())
    h, g3 = evidence(prefix)
    frozen = seals()
    x = Snapshot(path / "g3", g3)
    _, paid = earlier(prefix)
    keys = (
        list(prefix.history["charges"])
        + [x["case_id"] for x in prefix.cases]
        + [x["execution"] for x in paid]
    )
    (previous,) = previous_root().iterdir()
    for name in p34a2_route.GROUPS:
        keys.extend(read(previous / name / "bundle.json")["bills"])
    prior = [0, 0]
    for part in "AB":
        f = root(part)
        m = read(f / "manifest.json")
        require(
            m["prior"] == prior and m["peer"] == (None if part == "A" else frozen[0])
        )
        result = inspect(part, h, x)
        cost = result["cost"]
        require(result["safe"] and not cost["held"] and not cost["unknown"])
        b = read(f / "bundle.json")
        keys.extend(b["bills"])
        if part == "A":
            first = m["checked_at"]
            prior = [cost["attempts"], cost["estimated"]]
            require(prior == [8, 4691])
        else:
            require(
                first < m["checked_at"]
                and [cost["attempts"], cost["estimated"]] == [12, 11582]
            )
            archive(f, b["record"], True)
    unique(keys)
    require(frozen == seals())
    extra = prior[1] + cost["estimated"]
    return {
        "project": h["project"] + extra,
        "available": h["available"] - extra,
        "seal": digest([h, frozen]),
    }, b


def state(s, actors):
    return [
        [
            s.position(a).current_activity,
            max(0, s.residents[a].runtime.available_at - s.current_time),
        ]
        for a in actors
    ]


def executable(s, pair, parallel):
    z = s.social
    occupied = {a for h in z.chats.values() for a in h.members}
    occupied.update(
        a for m in z.meetings.values() for a in m.participants if a not in m.absent
    )
    room = s.position(pair[0]).location_id
    return [
        bool(
            room
            and s.position(a).location_id == room
            and a not in occupied
            and not s.position(a).destination_id
            and (
                not (act := s.routines[a].activity)
                or act.interruptible
                or parallel
                and act.item.goal in ("eat", "rest")
            )
        )
        for a in pair
    ]


def semantic(o):
    return o.model_dump(exclude={"option_id"})


class Missing(Exception):
    pass


def fork(path, before, old, actor, option, trial):
    t = option.valid_at
    receiver = targets(old[actor][0])[option.peer]
    pair = (actor, receiver)
    result = {
        "source": before.world_id,
        "minute": t,
        "pair": list(pair),
        "option": option.option_id,
        "delay": None,
        "trace": [],
    }
    with TemporaryDirectory() as tmp:
        cfg = config()
        cfg.database.path = str(copytree(path, Path(tmp) / "branch") / "world.sqlite3")
        e = Engine(cfg, reopen=True)
        require(e.state == before)
        g = e.gateway = trial(e.store.path, cfg.llm, GROUPS["G3"])
        g.ledger.world = e.store
        g.origin, g.pending, g.adapter, g.tape = {}, [], None, {}
        invoke = g.invoke_batch
        key = None

        def decide(s, contexts, kind, requests, *args):
            require(kind == "decide")
            now = s.current_time
            if now == t:
                require(old.keys() <= contexts.keys())
                result["initial"] = state(s, pair)
            menus = {}
            for a, c in contexts.items():
                r = requests[a]
                menus[a] = [semantic(o) for o in c.options]
                desired = None
                if now == t and a in old:
                    original, choice = old[a]
                    require(c.plan == original.plan and c.version == original.version)
                    desired = semantic(option if a == actor else choice)
                accept = [
                    o
                    for o in c.options
                    if a == receiver
                    and key
                    and o.choice == "accept"
                    and o.request == local(a, key)
                ]
                if accept:
                    result.update(
                        delay=now - t,
                        at_response=state(s, pair),
                        can_execute=executable(s, pair, trial != ExplainedDay),
                    )
                    desired = semantic(accept[0])
                rows = [
                    i
                    for i, o in enumerate(c.options)
                    if (semantic(o) == desired if desired else o.choice == "continue")
                ]
                if len(rows) != 1:
                    raise Missing(f"{now}/{a} 缺少唯一等价动作或继续")
                i = rows[0]
                data = (
                    r.original(r.execution, r.shuffle["picks"][i])
                    if r.body
                    else {"pick": i + 1}
                )
                g.tape[r.execution] = g.describe(a, c, kind, r) | {"action": data}
            result["trace"].append(
                [
                    now,
                    digest(menus),
                    {a: [o.choice for o in c.options] for a, c in contexts.items()},
                ]
            )
            return invoke(s, contexts, kind, requests, *args)

        g.invoke_batch = decide
        now = t
        while True:
            g.windows.pending = []
            try:
                e.execute("advance", target=now)
            except Missing as exc:
                return result | {"outcome": "不可比较", "reason": str(exc)}
            s = e.state
            if now == t:
                (p,) = [
                    p
                    for p in s.social.pending.values()
                    if p.sender == actor
                    and p.receiver == receiver
                    and p.activity == "talk"
                    and p.made == t
                ]
                key = p.key
                require(p.deadline == t + 15)
                result.update(
                    sent=state(s, pair),
                    proposal=digest(p.model_dump()),
                    initial_execution=executable(s, pair, trial != ExplainedDay),
                )
            current = s.social.pending.get(key)
            result["trace"].append(
                [
                    now,
                    state(s, pair),
                    current.notified if current else [],
                    key in s.social.chats,
                ]
            )
            if not current:
                ev = [
                    x
                    for x in events(e.store.private_history(s.run_id))
                    if x.get("key") == key
                ]
                require(
                    any(
                        x.get("memory", {}).get("knowledge") == "direct"
                        and x["actor"] == receiver
                        for x in ev
                    )
                )
                status = [x["status"] for x in ev if x["kind"] == "proposal"][-1]
                blocked = any(x.get("status") == "blocked" for x in ev)
                outcome = (
                    "opened"
                    if key in s.social.chats
                    else "blocked"
                    if blocked
                    else status
                )
                reason = None
                if blocked:
                    reason = "接受时不可执行 " + str(
                        [a for a, ok in zip(pair, result["can_execute"]) if not ok]
                    )
                if outcome == "expired":
                    goal, left = result["sent"][1]
                    reason = (
                        f"接收方 {goal} 剩余 {left}，期限内无接受选项"
                        if result["delay"] is None
                        else "到期"
                    )
                return result | {
                    "outcome": outcome,
                    "terminal": now,
                    "status": status,
                    "direct": True,
                    "reason": reason,
                }
            now = min(x.scheduled_minute for x in s.pending_events)
            require(now <= p.deadline)


def diagnose(out, b, compare=True):
    path = out / "prefix"
    record = b["record"]
    with patch.object(p34a2_route, "Trial", ExplainedDay):
        e = start(path, record=record)
    g = e.gateway
    original = g.invoke_batch
    old = {}

    def capture(s, contexts, kind, requests, *args):
        replies = original(s, contexts, kind, requests, *args)
        if kind == "decide":
            for a, c in contexts.items():
                old[a] = (
                    c,
                    c.options[g.tape[requests[a].execution]["action"]["pick"] - 1],
                )
        return replies

    g.invoke_batch = capture
    e.execute("start")
    e.execute("social")
    minutes = {
        r["minute"] for r in record["decisions"] if "talk" in r.get("options", [])
    }
    results = []
    while e.state.current_time < max(minutes):
        before = e.state
        t = min(x.scheduled_minute for x in before.pending_events)
        old.clear()
        g.windows.pending = []
        if t in minutes:
            snapshot = copytree(path, out / str(t))
        e.execute("advance", target=t)
        if t not in minutes:
            continue
        require(
            events(e.store.private_history(before.run_id))
            == [x for x in b["events"] if x["minute"] <= t]
        )
        save(
            snapshot / "snapshot.json",
            {
                "before": digest(before.model_dump()),
                "contexts": {a: c.model_dump(mode="json") for a, (c, _) in old.items()},
            },
        )
        for a, (c, _) in old.items():
            for o in c.options:
                if o.choice != "talk":
                    continue
                row = {}
                for mode in ["old", "new"] if compare else ["old"]:
                    scope = nullcontext()
                    trial = ExplainedDay
                    if mode == "new":
                        from .parallel import Trial, installed

                        scope = installed()
                        trial = Trial
                    with scope:
                        row[mode] = fork(snapshot, before, old, a, o, trial)
                if compare:
                    left, right = row.values()
                    row["first"] = next(
                        (x[0] for x, y in zip(left["trace"], right["trace"]) if x != y),
                        None,
                    )
                results.append(row)
    save(out / "branches.json", results)
    return results


def verify(rows):
    from collections import Counter

    require(
        len(rows) == 11
        and Counter(r["old"]["outcome"] for r in rows)
        == {"opened": 6, "expired": 4, "blocked": 1}
    )
    for row in rows:
        a, b = row["old"], row["new"]
        require(
            all(
                a[k] == b[k]
                for k in (
                    "source",
                    "minute",
                    "pair",
                    "initial",
                    "proposal",
                    "option",
                    "sent",
                )
            )
        )
        require(b["outcome"] == "opened" and b["delay"] == 1)
