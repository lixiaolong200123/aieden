"""Review opportunities. No score or destination occupancy enters the menu."""

from contextlib import contextmanager
from copy import deepcopy
from random import Random
from unittest.mock import patch

from .. import life, memory, p34a2_route, p34a_route, social
from ..core import Scheduler
from ..decisions import (
    ActionOption,
    DecisionContext,
    bind,
    build_options,
    observe,
    reference,
)
from ..models import Item
from ..p34a_route import ACTORS, targets
from ..p34b1 import parallel
from ..pilot import require


def schedule():
    order = sorted(ACTORS)
    Random(34022).shuffle(order)
    return {
        base + 7 * i: a
        for base, actors in [(1155, order), (1290, order[1:] + order[:1])]
        for i, a in enumerate(actors)
    }


SLOTS = schedule()
REVIEW = "schedule_review"
ARRIVAL = "arrival_review"


def route(c):
    return "social" if c.reasons in ([REVIEW], [ARRIVAL]) else p34route(c)


p34route = p34a_route.route


def busy(s, a):
    z = s.social
    return (
        a in s.admissions
        or a in z.seeking
        or any(a in h.members for h in z.chats.values())
        or any(a in m.participants for m in z.meetings.values())
        or any(a in (p.sender, p.receiver) for p in z.pending.values())
        or any(v["until"] > s.current_time for v in z.agenda.get(a, {}).values())
        or any(
            a in grants or s.rooms[room].owner_id == a and grants
            for room, grants in s.permissions.items()
        )
    )


def eligible(s, a, contexts, cfg):
    t = s.current_time
    r = s.routines[a]
    f = s.position(a)
    act = r.activity
    if a in contexts or r.last_decision == t:
        return "原决定优先"
    if (
        not f.location_id
        or f.destination_id
        or f.current_activity not in ("read", "alone", "wait", "idle")
    ):
        return "活动受限"
    if (
        busy(s, a)
        or r.reasons
        or any(a in v for v in s.waiting_since.values())
        or any(v > t for v in r.cooldown.values())
    ):
        return "忙碌或冷却"
    if f.energy <= cfg.energy or f.hunger >= cfg.hunger:
        return "生理优先"
    if not r.plan or not r.plan.items:
        return "无计划"
    x = r.plan.items[0]
    if act and (not act.interruptible or not act.item.adjustable or act.item.main):
        return "不可调整"
    if f.current_activity == "wait" and not (
        act
        and not act.planned
        and x.earliest > t
        and act.end == min(act.start + 60, x.earliest)
        and r.last_decision != act.start
    ):
        return "非日程空档"
    if (
        not act
        and x.earliest <= t
        and (
            x.goal not in ("read", "alone")
            or not x.adjustable
            or x.room != f.location_id
        )
    ):
        return "已有任务"
    return None


def context(s, a, reason):
    r = s.routines[a]
    t = s.current_time
    batch = reference(a, ("batch", t, r.version))
    decision = reference(a, batch)
    obs = observe(s, a)
    options = build_options(r.plan, obs, t, decision, r.cooldown, r.activity)
    return DecisionContext(
        actor_id=a,
        minute=t,
        version=r.version,
        batch_id=batch,
        decision_id=decision,
        reasons=[reason],
        physical=s.position(a),
        observation=obs,
        plan=r.plan,
        options=[o for o in options if o.choice == "continue"],
        recent=r.recent[-5:],
    ).model_copy(deep=True)


def add(c, k, b=None, **kw):
    c.options.append(
        ActionOption(
            option_id=f"{c.decision_id}/{len(c.options)}",
            choice=k,
            valid_at=c.minute,
            peer=reference(c.actor_id, b) if b else None,
            **kw,
        )
    )


def distance(s, u, v):
    return 0 if u == v else 1 if v in s.rooms[u].connected_rooms else 2


def fits(s, a, dest, n):
    r = s.routines[a]
    pos = dest
    t = s.current_time + distance(s, s.position(a).location_id, pos) + n
    for i, x in enumerate(r.plan.items):
        walk = distance(s, pos, x.room)
        if x.main or not x.adjustable or x.goal == "sleep":
            # Returning from a gap requires one minute at the origin before
            # the mandatory item. Otherwise life waits away until its start.
            settle = int(i == 0 and walk > 0 and s.position(a).location_id == x.room)
            return t + walk + settle <= x.earliest
        duration = (
            r.activity.end - s.current_time
            if not i and r.activity and r.activity.planned
            else x.remaining or x.duration
        )
        t = max(t, x.earliest) + walk + duration
        if t > x.latest:
            return False
        pos = x.room
    return t <= 1860


def latest(s, a, dest, n):
    # Keep the original duration. Only slack after reserving all return
    # legs and unfinished items can absorb an interruption.
    low, high = n, 1860 - s.current_time
    while low < high:
        mid = (low + high + 1) // 2
        if fits(s, a, dest, mid):
            low = mid
        else:
            high = mid - 1
    return s.current_time + distance(s, s.position(a).location_id, dest) + low


def menu(s, a):
    c = context(s, a, REVIEW)
    head = s.routines[a].plan.items[0]
    if not c.options and not s.routines[a].activity and head.earliest > c.minute:
        add(
            c,
            "continue",
            item=life.wait(
                c.observation.room, c.minute, min(60, head.earliest - c.minute)
            ),
        )
    if not c.options:
        return None
    obs = c.observation
    room = obs.room
    t = c.minute
    for goal, n in [("alone", 20), ("read", 20), ("rest", 60)]:
        if goal != c.physical.current_activity and fits(s, a, room, n):
            add(
                c,
                "postpone",
                item=Item(
                    goal=goal,
                    room=room,
                    duration=n,
                    earliest=t,
                    latest=latest(s, a, room, n),
                ),
            )
    public = [k for k in obs.attempts if not s.rooms[k].owner_id]
    for dest in public:
        if fits(s, a, dest, 20):
            add(
                c,
                "postpone",
                item=Item(
                    goal="alone",
                    room=dest,
                    earliest=t,
                    latest=latest(s, a, dest, 20),
                    duration=20,
                ),
                attempt=True,
            )
    for b, last in sorted(s.social.known.get(a, {}).items()):
        if b not in ACTORS or b == a or reference(a, b) in {x.ref for x in obs.peers}:
            continue

        def allowed(k, b=b):
            return s.social.cooldown.get(social.Batch.cool(a, b, k), 0) <= t

        if last in public and allowed("seek") and fits(s, a, last, 0):
            add(c, "seek", b, room=last)
        if room == "LIVING_ROOM" and allowed("knock") and fits(s, a, room, 15):
            door = next(k for k, r in s.rooms.items() if r.owner_id == b)
            add(c, "knock", b, room=door, activity="knock", window=[t + 1, t + 15])
    return c if len(c.options) > 1 else None


def check(day, s, a, contexts, values):
    r = s.routines[a]
    t = s.current_time
    reason = eligible(s, a, contexts, day.e._config.simulation.physiology)
    c = None if reason else menu(s, a)
    required = (
        next((x.earliest - t for x in r.plan.items if x.main or not x.adjustable), None)
        if r.plan
        else None
    )
    day.checks.append(
        {
            "actor": a,
            "minute": t,
            "goal": s.position(a).current_activity,
            "room": s.position(a).location_id,
            "until": required,
            "visible": [p.ref for p in observe(s, a).peers]
            if s.position(a).location_id
            else None,
            "values": list(map(str, values)),
            "options": [
                [
                    o.choice,
                    o.item.goal if o.item else None,
                    o.item.room if o.item else o.room,
                    o.peer,
                ]
                for o in c.options
            ]
            if c
            else [],
            "reason": reason or ("符合" if c else "无合法替代"),
            "shown": False,
        }
    )
    return c


def sidecar(day, before, end):
    from ..world import Draft

    for t, a in SLOTS.items():
        if before.current_time < t <= end and not any(
            q.scheduled_minute == t for q in before.pending_events
        ):
            d = Draft(before.model_copy(deep=True), day.e._config)
            p = deepcopy(day.g.people[a])
            p.advance(before, a, t, d.cfg.physiology)
            life.integrate(d, t - before.current_time)
            d.s.current_time = t
            check(day, d.s, a, {}, p.values)


def enrich(d, c):
    z = d.s.social
    recall = z.recall.copy()
    memory.build(d, c.actor_id, c)
    z.recall = recall


def standalone(d, a, o, b):
    """Only the review actor changes. No ordinary social preparation or pulse."""
    s = d.s
    r = s.routines[a]
    if o.choice == "knock":
        b.propose(a, b.bindings[o.option_id], o)
    else:
        if r.activity:
            life.stop(d, a, True)
        if o.choice == "postpone":
            r.plan.items.insert(0, o.item)
        dest = o.room if o.choice == "seek" else o.item.room
        if dest == s.position(a).location_id:
            life.start(d, a, o.item, True)
        else:
            result = d.resolve_batch({a: dest}, {})[a]
            if result == "OK":
                life.schedule(d, a)
                s.social.seen.pop(a, None)
                for peers in s.social.seen.values():
                    if a in peers:
                        peers.remove(a)
                if o.choice == "seek":
                    s.social.seeking[a] = b.bindings[o.option_id]
            else:
                r.cooldown[dest] = s.current_time + d.cfg.physiology.cooldown
                r.reasons.append("unavailable")
                d.note(a, "failure", code=result, key=dest)
                life.start(
                    d, a, life.wait(s.position(a).location_id, s.current_time, 1), False
                )
    s.task_sequence = d.tasks.sequence


@contextmanager
def installed(day):
    run = Scheduler.run
    prepare = parallel.boundary
    measure = memory.measure

    def size(d, a, c, view):
        if getattr(c, "reasons", []) not in ([REVIEW], [ARRIVAL]):
            measure(d, a, c, view)

    def process(d, ask, contexts, b):
        s = d.s
        t = s.current_time
        new = {}
        if t in SLOTS:
            a = SLOTS[t]
            c = check(day, s, a, contexts, day.g.people[a].values)
            if c and day.level:
                new[a] = c
                day.checks[-1]["shown"] = True
        if b:
            arrivals(day, b, contexts, new)
        for c in new.values():
            enrich(d, c)
        replies = ask("decide", dict(sorted((contexts | new).items())))
        for a, c in new.items():
            o = bind(c, replies[a])
            require(o is not None)
            if c.reasons == [REVIEW]:
                day.checks[-1].update(choice=o.choice, selected=c.options.index(o))
            if o.choice == "continue":
                replies.pop(a)
                continue
            batch = b or Remote(d)
            if o.peer:
                batch.bindings[o.option_id] = targets(c)[o.peer]
            r = s.routines[a]
            head = r.plan.items[0]
            if (
                c.reasons == [REVIEW]
                and (o.attempt or o.choice == "seek")
                and head.room == s.position(a).location_id
                and (head.main or not head.adjustable)
            ):
                # Return via the normal move allocator. A one-minute final
                # portion of the original wait anchors the trip before sleep.
                dest = o.room if o.choice == "seek" else o.item.room
                at = head.earliest - distance(s, dest, head.room) - 1
                r.plan.items.insert(
                    0,
                    Item(
                        goal="wait",
                        room=head.room,
                        earliest=at,
                        latest=head.earliest,
                        duration=1,
                        adjustable=False,
                    ),
                )
            if b:
                contexts[a] = c
                b.resumed.add(a)
            else:
                standalone(d, a, o, batch)
        return replies

    def clock(q, t, handle):
        due = bool(q.queue and q.queue[0].scheduled_minute == t)
        run(q, t, handle)
        if day.level and t in SLOTS and not due:
            d = handle.__self__
            process(d, d.ask, {}, None)

    def boundary(d, ask):
        if d.s.current_time not in SLOTS and not day.travel:
            return prepare(d, ask)
        batches = []
        cls = social.Batch

        class Capture(cls):
            def __init__(self, d):
                super().__init__(d)
                batches.append(self)

        def combined(kind, contexts):
            return (
                process(d, ask, contexts, batches[0])
                if kind == "decide"
                else ask(kind, contexts)
            )

        with patch.object(social, "Batch", Capture):
            prepare(d, combined)

    with (
        patch.object(memory, "measure", size),
        patch.object(Scheduler, "run", clock),
        patch.object(parallel, "boundary", boundary),
        patch.object(p34a_route, "route", route),
        patch.object(p34a2_route, "route", route),
    ):
        yield


def arrivals(day, b, contexts, new):
    s = b.s
    for a, mark in list(day.travel.items()):
        t = b.t
        f = s.position(a)
        if f.destination_id and t - mark["minute"] < 10:
            continue
        del day.travel[a]
        if (
            t - mark["minute"] >= 10
            or f.location_id != mark["dest"]
            or f.destination_id
            or mark["version"] != s.routines[a].version
        ):
            mark["status"] = "失效"
            continue
        current = s.routines[a].plan
        if (
            not current
            or not current.items
            or current.items[0].model_dump() != mark["head"]
        ):
            mark["status"] = "替代"
            continue
        peers = sorted(x for x in b.z.seen.get(a, []) if b.together(a, x))
        mark.update(
            status="抵达",
            arrival=t,
            peers=peers,
            found=mark["target"] in peers if mark["target"] else None,
        )
        if a in contexts or a in new:
            mark["original"] = a in contexts and any(
                o.choice == "talk" for o in contexts[a].options
            )
            continue
        evidence = [
            x
            for x in day.g.windows.pending
            if x["actor"] == a
            and x["minute"] == t
            and x["reason"] == "spent_face"
            and "new_peer" in x["triggers"]
            and not x["legal"]["face"]
        ]
        if (
            len(evidence) != 1
            or not peers
            or busy(s, a)
            or not b.available(a)
            or (b.must_leave(a) and not mark["item"])
        ):
            continue
        c = context(s, a, ARRIVAL)
        x = s.routines[a].plan.items[0]
        if not c.options and x.earliest > t:
            add(
                c, "continue", item=life.wait(f.location_id, t, min(60, x.earliest - t))
            )
        if not c.options:
            continue
        for peer in peers:
            if (
                peer in evidence[0]["raw"]["face"]
                and not busy(s, peer)
                and b.talkable(peer)
                and not b.must_leave(peer)
                and b.cool(a, peer, "talk") not in b.z.cooldown
            ):
                add(
                    c,
                    "talk",
                    peer,
                    room=f.location_id,
                    activity="talk",
                    window=[t + 1, t + b.cfg.reply_minutes],
                )
        if len(c.options) > 1:
            mark["missing"] = True
            if day.level == 2:
                new[a] = c
                mark["supplement"] = True


class Remote(social.Batch):
    """Only use propose, without running the social clock at a review."""

    def __init__(self, d):
        self.d = d
        self.s = d.s
        self.z = d.s.social
        self.t = d.s.current_time
        self.cfg = d.cfg.social
        self.bindings = {}
        self.results = {}


def track(day, s):
    for row in day.g.pending:
        if row.get("origin") != REVIEW:
            continue
        a = row["actor"]
        o = row["menu"][row["action"]["pick"] - 1]
        if o["choice"] != "seek" and not o.get("attempt"):
            continue
        dest = o.get("room") or o["item"]["room"]
        mark = {
            "actor": a,
            "minute": s.current_time,
            "source": row["logical"],
            "dest": dest,
            "target": row["peer"],
            "item": o.get("item"),
            "version": s.routines[a].version,
            "head": s.routines[a].plan.items[0].model_dump(),
            "status": "未出发",
        }
        day.journeys.append(mark)
        if s.position(a).destination_id == dest:
            mark["status"] = "出发"
            day.travel[a] = mark
