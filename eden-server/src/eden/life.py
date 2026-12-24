"""Minute boundaries for autonomous residents. All changes live on a Draft."""

from random import Random

from . import memory
from .core import Conflict
from .decisions import DecisionContext, Morning, bind, build_options, observe
from .models import Activity, DayPlan, Item, Profile, RuntimeState

END = "ACTIVITY_ENDED"
NEED = "THRESHOLD"
REMINDER = "REMINDER"
SCALE = 60000


def integrate(d, n):
    cfg = d.cfg.physiology
    for a, r in d.s.routines.items():
        f = d.s.residents[a].physical
        for key, rate, sign in zip(
            ("energy", "hunger"), cfg.rates[f.current_activity], (-1, 1)
        ):
            old = round(getattr(f, key) * SCALE)
            new = min(SCALE, max(0, old + n * rate))
            setattr(f, key, new / SCALE)
            # Count consecutive out-of-range minute endpoints, including partial intervals.
            gap = (old - round(getattr(cfg, key) * SCALE)) * sign
            slope = rate * sign
            if slope > 0:
                count = max(0, n - max(0, (-gap - 1) // slope))
            elif slope < 0:
                count = min(n, max(0, gap // (-slope)))
            else:
                count = n if gap >= 0 else 0
            r.maximum[key] = max(r.maximum[key], r.streak[key] + count)
            r.streak[key] = (
                r.streak[key] + count
                if (new - round(getattr(cfg, key) * SCALE)) * sign >= 0
                else 0
            )
            if (new - round(getattr(cfg, key + "_reset") * SCALE)) * sign < 0:
                r.armed[key] = True
                if key in r.reasons:
                    r.reasons.remove(key)


def schedule(d, a):
    for key, at in crossings(d.s, a, d.cfg.physiology):
        d.tasks.add(NEED, at, 2, actor_id=a, target_id=key)


def crossings(s, a, cfg):
    r = s.routines[a]
    p = s.residents[a]
    if not p.runtime.is_busy:
        return
    for key, rate, sign in zip(
        ("energy", "hunger"), cfg.rates[p.physical.current_activity], (-1, 1)
    ):
        if not r.armed[key]:
            continue
        gap = (
            round(getattr(cfg, key) * SCALE) - round(getattr(p.physical, key) * SCALE)
        ) * sign
        slope = rate * sign
        if slope <= 0 and gap > 0:
            continue
        at = s.current_time + (1 if gap <= 0 else (gap + slope - 1) // slope)
        if at <= p.runtime.available_at:
            yield key, at


def stop(d, a, interrupted):
    s = d.s
    t = s.current_time
    r = s.routines[a]
    act = r.activity
    item = act.item
    if interrupted:
        for e in list(d.tasks.queue):
            if e.actor_id == a and e.event_type in (END, NEED):
                d.tasks.cancel(e.event_id)
        if item.resource:
            d.release(a, item.resource)
        if act.planned:
            r.plan.items[0].remaining = act.end - t
    elif act.planned:
        r.plan.items.pop(0)
        if item.main:
            r.plan = None
    r.activity = None
    p = s.residents[a]
    p.physical.current_activity = "idle"
    p.runtime = RuntimeState(available_at=t, last_updated_minute=t)
    d.emit(
        "ACTIVITY_INTERRUPTED" if interrupted else END,
        a,
        location=item.room,
        activity=item.goal,
        elapsed=t - act.start,
    )
    d.note(a, "progress", goal=item.goal, remaining=act.end - t, version=act.version)


def handle(d, e):
    a = e.actor_id
    r = d.s.routines[a]
    if e.event_type == END:
        stop(d, a, False)
    elif e.event_type == NEED:
        key = e.target_id
        r.armed[key] = False
        r.reasons.append(key)
        d.note(a, "threshold", key=key)
    else:
        r.reasons.append("reminder")


def start(d, a, item, planned):
    s = d.s
    t = s.current_time
    r = s.routines[a]
    end = t + (item.remaining or item.duration)
    r.activity = Activity(
        start=t,
        end=end,
        item=item,
        version=r.version,
        interruptible=item.goal not in ("sleep", "eat", "rest"),
        planned=planned,
    )
    p = s.residents[a]
    p.physical.current_activity = item.goal
    p.runtime = RuntimeState(
        current_action=item.goal, is_busy=True, available_at=end, last_updated_minute=t
    )
    d.tasks.add(END, end, 1, actor_id=a)
    d.emit("ACTIVITY_STARTED", a, location=item.room, activity=item.goal)
    schedule(d, a)


def morning(d, a, ask):
    s = d.s
    r = s.routines[a]
    profile = Profile.model_validate(
        s.residents[a].model_dump(include={"identity", "personality", "attachment"})
    )
    home = next(k for k, v in s.rooms.items() if v.owner_id == a)
    m = Morning(
        profile=profile,
        habit=r.habit,
        observation=observe(s, a),
        home=home,
        minute=s.current_time,
        version=r.version + 1,
        draw=Random(
            f"{s.seed if d.cfg.schedule_seed is None else d.cfg.schedule_seed}/schedule/{a}/{r.version + 1}"
        ).getrandbits(63),
    )
    memory.build(d, a, m)
    plan = ask("plan", {a: m})[a]
    r.version = m.version
    r.plan = plan
    d.note(
        a,
        "plan",
        habit=r.habit,
        reason="wake" if r.version > 1 else "initial",
        plan=plan.model_dump(),
    )


def validate_plan(s, m, response):
    a = m.profile.identity.resident_id
    home = m.home
    plan = DayPlan.model_validate(
        response.model_dump() if isinstance(response, DayPlan) else response
    )
    if plan.version != m.version or not plan.items[-1].main:
        raise Conflict("无效日计划")
    for i, x in enumerate(plan.items):
        if (
            x.remaining is not None
            or x.goal in ("talk", "walk")
            or x.room not in s.rooms
            or s.rooms[x.room].owner_id not in (None, a)
            or x.earliest + x.duration > x.latest
            or x.main != (i == len(plan.items) - 1)
            or (x.main and (x.goal != "sleep" or x.room != home))
            or (x.goal == "eat" and x.room != "KITCHEN_DINING")
            or (
                x.resource
                and (
                    x.resource not in s.resources
                    or s.resources[x.resource].room_id != x.room
                )
            )
            or (x.goal == "work" and x.resource != "DESK")
        ):
            raise Conflict("计划条件非法")
    return plan


def wait(room, t, n):
    return Item(goal="wait", room=room, earliest=t, latest=t + n, duration=n)


def boundary(d, ask):
    s = d.s
    t = s.current_time
    batch = f"{s.run_id}/{d.origin_version}/{t}"
    from .social import Batch

    social = Batch(d) if s.social else None
    contexts = {}
    ready = []
    for a, r in sorted(s.routines.items()):
        p = s.residents[a]
        if p.physical.destination_id or (r.activity and not r.activity.interruptible):
            continue
        if not r.plan:
            morning(d, a, ask)
        x = r.plan.items[0]
        if (
            t + (x.remaining or x.duration) > x.latest
            and not r.activity
            and not (social and a in social.busy)
        ):
            r.reasons.append("expired")
        if social:
            social.prepare(a)
        if r.reasons and r.last_decision != t:
            obs = observe(s, a)
            if social:
                batch = memory.reference(a, ("batch", t, r.version))
            decision = memory.reference(a, batch) if social else f"{batch}/{a}"
            contexts[a] = DecisionContext(
                decision_id=decision,
                batch_id=batch,
                actor_id=a,
                minute=t,
                version=r.version,
                reasons=sorted(set(r.reasons)),
                physical=s.position(a),
                observation=obs,
                plan=r.plan,
                options=build_options(r.plan, obs, t, decision, r.cooldown, r.activity),
                recent=r.recent[-5:],
            ).model_copy(deep=True)
            if social:
                social.extend(contexts[a])
                memory.build(d, a, contexts[a])
        if not r.activity or a in contexts:
            ready.append(a)
    # Collect every reply before applying any choice.
    replies = ask("decide", contexts)
    choices = {a: bind(c, replies[a]) for a, c in contexts.items()}
    moves = {}
    claims = {}
    starts = {}
    if social:
        social.resolve(contexts, choices, moves, starts, claims)
        ready.extend(sorted(social.resumed - set(ready)))
    for a in ready:
        r = s.routines[a]
        room = s.position(a).location_id
        pause = 0
        if a in contexts:
            c = contexts[a]
            r.last_decision = t
            r.reasons.clear()
            o = choices[a]
            choice = o.choice if o else "invalid"
            d.note(a, "decide", reasons=c.reasons, choice=choice)
            if social and a in social.handled:
                continue
            if social and choice not in (
                "continue",
                "replace",
                "abandon",
                "postpone",
                "wait",
                "invalid",
            ):
                choice = "continue"
            if r.activity:
                if choice in ("continue", "invalid"):
                    continue
                stop(d, a, True)
            if "expired" in c.reasons and choice in ("replace", "abandon"):
                d.note(a, "expired", goal=r.plan.items[0].goal, reason="window_closed")
            if choice in ("replace", "abandon"):
                r.plan.items.pop(0)
            if choice in ("postpone", "replace"):
                r.plan.items.insert(0, o.item)
            if choice in ("wait", "invalid"):
                pause = d.cfg.physiology.cooldown
        if social and a in social.handled:
            continue
        while r.plan.items:
            x = r.plan.items[0]
            if t + (x.remaining or x.duration) <= x.latest:
                break
            d.note(a, "expired", goal=x.goal, reason="window_closed")
            if x.main:
                x.latest = t + x.duration + 60
                break
            r.plan.items.pop(0)
        x = r.plan.items[0]
        for key, waiting in s.waiting_since.items():
            if key != x.resource:
                waiting.pop(a, None)
        delay = max(
            pause,
            x.earliest - t,
            r.cooldown.get(x.room, 0) - t,
            r.cooldown.get(x.resource, 0) - t,
        )
        if delay > 0:
            starts[a] = (wait(room, t, min(60, delay)), False)
        elif room != x.room:
            moves[a] = (
                x.room if x.room in s.rooms[room].connected_rooms else "LIVING_ROOM"
            )
        else:
            starts[a] = (x, True)
            if x.resource:
                claims[a] = (x.resource, x.remaining or x.duration)
        d.note(a, "local", goal="move" if a in moves else starts[a][0].goal)
    outcomes = d.resolve_batch(moves, claims, social.groups if social else None)
    if social:
        social.after(outcomes, starts)
    for a in sorted(set(ready) | set(starts) | set(moves)):
        r = s.routines[a]
        result = outcomes.get(a, "OK")
        if result != "OK":
            key = moves[a] if a in moves else claims[a][0]
            if r.cooldown.get(key, 0) <= t:
                r.reasons.append("unavailable" if a in moves else "conflict")
            r.cooldown[key] = t + d.cfg.physiology.cooldown
            starts[a] = (wait(s.position(a).location_id, t, 1), False)
            d.note(a, "failure", code=result, key=key)
        elif a in moves:
            schedule(d, a)
        if a in starts:
            if social and a in social.handled:
                d.note(a, "local", goal=starts[a][0].goal)
            start(d, a, *starts[a])
    s.task_sequence = d.tasks.sequence
