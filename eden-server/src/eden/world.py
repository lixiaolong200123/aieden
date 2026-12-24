import json
from collections import Counter
from uuid import uuid4

from . import life
from .config import Config
from .core import Conflict, RandomManager, Scheduler, SimulationClock
from .models import (
    Event,
    Fact,
    PhysicalState,
    Record,
    Resident,
    Resource,
    Room,
    RuntimeState,
    WorldState,
)

MOVE = "RESIDENT_MOVE_COMPLETED"
FREE = "RESOURCE_RELEASED"


def create(c: Config) -> WorldState:
    cfg = c.simulation
    rooms = {r.room_id: Room(**r.model_dump()) for r in c.rooms}
    people = {}
    for room in rooms.values():
        room.connected_rooms = [
            k
            for k, r in rooms.items()
            if k != room.room_id
            and (
                "LIVING_ROOM" in (k, room.room_id) or not (r.owner_id or room.owner_id)
            )
        ]
        if owner := room.owner_id:
            room.occupants.append(owner)
            p = next(p for p in c.residents if p.identity.resident_id == owner)
            people[owner] = Resident(
                **p.model_dump(),
                physical=PhysicalState(
                    location_id=room.room_id,
                    hunger=cfg.physiology.initial_hunger,
                    energy=cfg.physiology.initial_energy,
                ),
                runtime=RuntimeState(
                    available_at=cfg.start, last_updated_minute=cfg.start
                ),
            )
    resources = {}
    for item in c.resources:
        rooms[item.room_id].resources.append(item.resource_id)
        resources[item.resource_id] = Resource(**item.model_dump())
    return WorldState(
        snapshot_version=4,
        config_version=c.config_version,
        config_digest=c.digest(),
        world_id=uuid4().hex,
        run_id=uuid4().hex,
        current_time=cfg.start,
        speed=cfg.speed,
        residents=people,
        rooms=rooms,
        resources=resources,
        seed=cfg.seed,
        random_states=RandomManager.initial(cfg.seed),
        next_save=cfg.start + cfg.auto_save_interval_minutes,
    )


def check(s: WorldState, physiology=None) -> None:
    def require(ok: bool, message: str) -> None:
        if not ok:
            raise Conflict("状态不一致 " + message)

    require(
        s.next_save > s.current_time and s.world_version == s.event_sequence,
        "时间或序号",
    )
    for key, waiting in s.waiting_since.items():
        require(key in s.resources, key)
        facility = s.resources[key]
        for who, since in waiting.items():
            require(
                who in s.rooms[facility.room_id].occupants
                and who not in facility.holders
                and 0 <= since <= s.current_time,
                key,
            )
    for room, grants in s.permissions.items():
        for guest, t in grants.items():
            require(
                t.room == room
                and t.owner == s.rooms[room].owner_id
                and t.owner in s.rooms[room].occupants
                and guest == t.guest
                and guest in s.residents
                and guest != t.owner
                and t.issued <= s.current_time < t.expires,
                room,
            )
    for guest, t in s.admissions.items():
        f = s.position(guest)
        require(
            guest == t.guest
            and guest != t.owner
            and t.owner == s.rooms[t.room].owner_id
            and t.owner in s.rooms[t.room].occupants
            and (f.location_id or f.destination_id) == t.room
            and t.issued < t.expires,
            guest,
        )
    if s.social:
        z = s.social
        participants = []
        for key, p in z.pending.items():
            require(
                key == p.key
                and p.status == "pending"
                and p.sender != p.receiver
                and {p.sender, p.receiver} <= s.routines.keys()
                and p.room in s.rooms
                and p.made <= s.current_time < p.deadline
                and p.due <= p.until,
                "提议",
            )
        for key, m in z.meetings.items():
            p = m.proposal
            require(
                p.key == key
                and p.status == "accepted"
                and m.participants == [p.sender, p.receiver]
                and set(m.arrivals) <= set(m.going) <= set(m.participants),
                "约定",
            )
            participants.extend(a for a in m.participants if a not in m.absent)
            if m.start is not None:
                for a in m.participants:
                    act = s.routines[a].activity
                    require(
                        a in m.arrivals
                        and act
                        and not act.planned
                        and act.item.goal == p.activity
                        and act.item.room == p.room
                        and act.start == m.start
                        and act.end == m.end
                        and act.item.resource == m.resource,
                        "共同活动",
                    )
        for key, h in z.chats.items():
            participants.extend(h.members)
            require(
                key == h.key
                and h.speaker in h.members
                and len(h.members) >= 2
                and (not h.private or len(h.members) == 2)
                and all(
                    s.position(a).location_id == h.room
                    and (
                        s.position(a).current_activity == "talk"
                        or s.simulation_status == "finished"
                    )
                    for a in h.members
                ),
                "会话",
            )
        require(
            len(participants) == len(set(participants))
            and set(participants) <= s.routines.keys(),
            "排他活动",
        )
        require(
            all(
                p.source == "knock" and p.request
                for p in [
                    *s.admissions.values(),
                    *(p for g in s.permissions.values() for p in g.values()),
                ]
            ),
            "许可来源",
        )
        require(
            all(
                a in s.routines
                and len(mem) <= 8
                and all(
                    0 < x.ordinal <= s.audit_sequence
                    and x.fact.minute <= s.current_time
                    for x in mem
                )
                for a, mem in z.memory.items()
            ),
            "个人经历",
        )
    positions = Counter()
    expected = Counter()
    require(s.routines.keys() <= s.residents.keys(), "日程主人")
    for a, routine in s.routines.items():
        require(
            set(routine.armed) == {"hunger", "energy"}
            and len(routine.recent) <= 5
            and all(f.minute <= s.current_time for f in routine.recent),
            a,
        )
        require(
            s.simulation_status == "finished"
            or (
                s.residents[a].runtime.is_busy
                and routine.plan
                and routine.plan.version == routine.version
            ),
            a,
        )
        if routine.activity and routine.activity.planned:
            require(routine.plan and routine.plan.items[0] == routine.activity.item, a)
        if physiology:
            for key, at in life.crossings(s, a, physiology):
                expected[life.NEED, a, key, at] += 1
    for k, r in s.rooms.items():
        require(
            k == r.room_id
            and s.remaining(k) >= 0
            and set(r.occupants) <= s.residents.keys(),
            k,
        )
        for a in r.occupants:
            require(s.position(a).location_id == k, a)
            positions[a] += 1
        if r.owner_id and (r.occupants or s.remaining(k) < r.capacity):
            require(
                r.owner_id in r.occupants or s.position(r.owner_id).destination_id == k,
                k,
            )
            require(
                set(r.occupants) - {r.owner_id}
                <= {a for a, t in s.admissions.items() if t.room == k},
                k,
            )
    for a, p in s.residents.items():
        f = p.physical
        moving = f.movement_state == "moving"
        act = s.routines[a].activity if a in s.routines else None
        require(
            a == p.identity.resident_id and (moving or bool(act)) == p.runtime.is_busy,
            a,
        )
        require(
            f.current_activity
            == p.runtime.current_action
            == ("move" if moving else act.item.goal if act else "idle"),
            a,
        )
        if act:
            require(
                not moving
                and act.start <= s.current_time < act.end == p.runtime.available_at
                and act.item.room == f.location_id
                and act.version == s.routines[a].version,
                a,
            )
            if act.item.resource:
                require(s.resources[act.item.resource].release_at.get(a) == act.end, a)
            expected[life.END, a, None, act.end] += 1
        if moving:
            require(
                not positions[a]
                and f.location_id is None
                and f.destination_id in s.rooms,
                a,
            )
            r = s.rooms[f.destination_id]
            require(
                not r.owner_id
                or r.owner_id == a
                or (
                    r.owner_id in r.occupants
                    and a in s.admissions
                    and s.admissions[a].room == r.room_id
                ),
                a,
            )
            expected[MOVE, a, f.destination_id, p.runtime.available_at] += 1
        else:
            require(positions[a] == 1 and f.destination_id is None, a)
    for k, r in s.resources.items():
        require(
            k == r.resource_id
            and len(r.holders) == len(set(r.holders)) <= r.capacity
            and set(r.holders) == r.acquired_at.keys() == r.release_at.keys(),
            k,
        )
        for a in r.holders:
            require(
                a in s.rooms[r.room_id].occupants
                and r.acquired_at[a] <= s.current_time < r.release_at[a],
                k,
            )
            expected[FREE, a, k, r.release_at[a]] += 1
    seen = set()
    actual = Counter()
    for e in s.pending_events:
        require(
            e.scheduled_minute > s.current_time
            and e.sequence_number <= s.task_sequence
            and e.event_id == f"q{e.sequence_number}"
            and e.event_id not in seen,
            e.event_id,
        )
        seen.add(e.event_id)
        if e.event_type == "SOCIAL":
            require(s.social is not None and e.priority == 3, "社交边界")
            continue
        if e.event_type in (life.NEED, life.REMINDER, life.END):
            require(
                e.actor_id in s.routines
                and e.priority == (1 if e.event_type == life.END else 2),
                e.event_id,
            )
            if e.event_type == life.NEED:
                if physiology:
                    actual[
                        e.event_type, e.actor_id, e.target_id, e.scheduled_minute
                    ] += 1
                require(
                    e.target_id in ("energy", "hunger")
                    and s.routines[e.actor_id].armed[e.target_id]
                    and e.scheduled_minute
                    <= s.residents[e.actor_id].runtime.available_at,
                    e.event_id,
                )
                continue
            if e.event_type == life.REMINDER:
                continue
            actual[e.event_type, e.actor_id, e.target_id, e.scheduled_minute] += 1
            continue
        require(
            e.event_type in (MOVE, FREE)
            and (e.event_type == MOVE or e.target_id in s.resources)
            and e.priority == int(e.event_type == MOVE)
            and e.location_id
            == (
                e.target_id
                if e.event_type == MOVE
                else s.resources[e.target_id].room_id
            ),
            e.event_id,
        )
        actual[e.event_type, e.actor_id, e.target_id, e.scheduled_minute] += 1
    require(expected == actual, "待执行队列")
    require(s.random_states.keys() == set(RandomManager.streams), "随机流")


class Draft:
    def __init__(self, s: WorldState, c: Config):
        self.s = s
        self.origin_version = s.world_version
        self.cfg = c.simulation
        self.clock = SimulationClock(
            s.current_time,
            s.speed,
            s.simulation_status != "running",
            self.cfg.tick_minutes,
        )
        self.tasks = Scheduler(
            s.current_time,
            s.pending_events,
            s.task_sequence,
            self.cfg.max_events_per_minute,
        )
        self.events: list[Record] = []
        self.saves: list[tuple] = []
        self.audit = []
        self.ask = None

    def note(self, a, kind, **body):
        s = self.s
        s.audit_sequence += 1
        self.audit.append(
            (
                s.run_id,
                s.audit_sequence,
                a,
                s.current_time,
                kind,
                s.event_sequence,
                json.dumps(body, ensure_ascii=False),
            )
        )

    def emit(
        self,
        kind: str,
        actor: str | None = None,
        target: str | None = None,
        location: str | None = None,
        *,
        control: bool = False,
        **payload,
    ) -> None:
        s = self.s
        s.event_sequence += 1
        s.world_version += 1
        self.events.append(
            Record(
                event_type=kind,
                event_id=f"e{s.event_sequence}",
                sequence_number=s.event_sequence,
                scheduled_minute=s.current_time,
                priority=0,
                actor_id=actor,
                target_id=target,
                location_id=location,
                payload=payload,
                world_version=s.world_version,
                category="control" if control else "business",
            )
        )

        if actor in s.routines and kind in (
            MOVE,
            FREE,
            "RESIDENT_MOVE_STARTED",
            "RESOURCE_ACQUIRED",
            "RESOURCE_CONFLICT",
            "ROOM_FULL",
            "ACTIVITY_STARTED",
            "ACTIVITY_INTERRUPTED",
            life.END,
        ):
            detail = payload.get("activity") or target or location
            fact = Fact(
                minute=s.current_time,
                kind="unavailable"
                if kind in ("ROOM_FULL", "RESOURCE_CONFLICT")
                else kind,
                detail=detail,
            )
            routine = s.routines[actor]
            routine.recent = (routine.recent + [fact])[-5:]
            self.note(actor, "experience", fact=fact.model_dump())

    def save(self) -> None:
        s = self.s
        check(s, self.cfg.physiology)
        self.emit("SNAPSHOT_CREATED", control=True)
        self.saves.append(
            (
                uuid4().hex,
                s.run_id,
                s.current_time,
                s.event_sequence,
                s.model_dump_json(),
            )
        )

    def release(self, actor: str, key: str, expired: bool = False) -> None:
        r = self.s.resources[key]
        if actor not in r.holders:
            raise Conflict("未持有资源")
        if not expired:
            task = next(
                e
                for e in self.tasks.queue
                if e.event_type == FREE and e.actor_id == actor and e.target_id == key
            )
            self.tasks.cancel(task.event_id)
        r.holders.remove(actor)
        del r.release_at[actor], r.acquired_at[actor]
        self.emit(FREE, actor, key, r.room_id)

    def compete(
        self,
        actors: list[str],
        key: str,
        duration: int | dict[str, int] | None = None,
        *,
        slots: int | None = None,
        groups=None,
    ) -> None:
        s = self.s
        if not actors or len(set(actors)) != len(actors):
            raise Conflict("申请人为空或重复")
        moving = duration is None
        room = s.rooms[key] if moving else s.rooms[s.resources[key].room_id]
        durations = (
            duration if isinstance(duration, dict) else dict.fromkeys(actors, duration)
        )
        if not moving and any(
            type(durations[a]) != int or durations[a] <= 0 for a in actors
        ):
            raise Conflict("无效占用时长")
        for a in actors:
            src = s.position(a).location_id
            if moving:
                reason = s.entry_reason(a, key, personal=True)
                if reason != "TRY":
                    raise Conflict(reason)
            elif src != room.room_id or a in s.resources[key].holders:
                raise Conflict("不在房间或重复申请")
        order = RandomManager.draw(
            s.random_states, "space" if moving else "resource", actors
        )
        if not moving:
            waiting = s.waiting_since.setdefault(key, {})
            # 稳定排序保留同等待时间的抽签顺序。
            order.sort(key=lambda a: waiting.get(a, s.current_time))
        denied = set()
        if groups and not moving:
            available = s.resources[key].capacity - len(s.resources[key].holders)
            seen = set()
            for a in order:
                if a in seen:
                    continue
                unit = [b for b in order if groups.get(b, b) == groups.get(a, a)]
                seen.update(unit)
                if len(unit) > available:
                    denied.update(unit)
                else:
                    available -= len(unit)
        for index, a in enumerate(order):
            if moving:
                if (slots is not None and index >= slots) or not s.can_enter(a, key):
                    self.emit("ROOM_FULL", a, key)
                    continue
                p = s.residents[a]
                src = p.physical.location_id
                for rid in s.rooms[src].resources:
                    s.waiting_since.get(rid, {}).pop(a, None)
                    if a in s.resources[rid].holders:
                        self.release(a, rid)
                s.admissions.pop(a, None)
                if room.owner_id and room.owner_id != a:
                    s.admissions[a] = s.permissions[key].pop(a)
                s.rooms[src].occupants.remove(a)
                if s.rooms[src].owner_id == a:
                    s.permissions.pop(src, None)
                p.physical.location_id = None
                p.physical.destination_id = key
                p.physical.movement_state = "moving"
                p.physical.current_activity = "move"
                p.runtime = RuntimeState(
                    current_action="move",
                    is_busy=True,
                    available_at=s.current_time + 1,
                    last_updated_minute=s.current_time,
                )
                self.tasks.add(
                    MOVE,
                    s.current_time + 1,
                    1,
                    actor_id=a,
                    target_id=key,
                    location_id=key,
                )
                self.emit(
                    "RESIDENT_MOVE_STARTED",
                    a,
                    key,
                    src,
                    from_room=src,
                    to_room=key,
                    duration_minutes=1,
                )
            else:
                duration = durations[a]
                r = s.resources[key]
                self.emit("RESOURCE_REQUESTED", a, key, r.room_id, duration=duration)
                if a in denied or len(r.holders) >= r.capacity:
                    waiting.setdefault(a, s.current_time)
                    self.emit("RESOURCE_CONFLICT", a, key, r.room_id)
                    continue
                waiting.pop(a, None)
                r.holders.append(a)
                r.acquired_at[a] = s.current_time
                r.release_at[a] = s.current_time + duration
                self.tasks.add(
                    FREE,
                    r.release_at[a],
                    actor_id=a,
                    target_id=key,
                    location_id=r.room_id,
                )
                self.emit(
                    "RESOURCE_ACQUIRED", a, key, r.room_id, release_at=r.release_at[a]
                )
        s.task_sequence = self.tasks.sequence

    def resolve_batch(
        self, moves: dict[str, str], claims: dict[str, tuple[str, int]], groups=None
    ) -> dict[str, str]:
        """Only engine-bound choices. Freeze eligibility before any departure."""
        s = self.s
        outcomes = {}
        if moves.keys() & claims.keys():
            raise Conflict("重复行动")
        slots = {k: s.remaining(k) for k in moves.values()}
        for room in sorted(slots):
            actors = []
            for a in sorted(moves):
                if moves[a] != room:
                    continue
                reason = s.entry_reason(a, room)
                if s.rooms[room].owner_id != a and s.rooms[room].owner_id in moves:
                    reason = "ACCESS_DENIED"
                if reason in ("OK", "ROOM_FULL"):
                    actors.append(a)
                else:
                    outcomes[a] = reason
            if actors:
                # Reserve only frozen free slots, including earlier in-flight moves.
                self.compete(actors, room, slots=slots[room])
                for a in actors:
                    outcomes[a] = (
                        "OK" if s.position(a).destination_id == room else "ROOM_FULL"
                    )
        for key in sorted({key for key, _ in claims.values()}):
            durations = {a: n for a, (k, n) in claims.items() if k == key}
            self.compete(sorted(durations), key, durations, groups=groups)
            for a in durations:
                outcomes[a] = (
                    "OK" if a in s.resources[key].holders else "RESOURCE_CONFLICT"
                )
        return outcomes

    def finish(self, e: Event) -> None:
        s = self.s
        a, key = e.actor_id, e.target_id
        if e.event_type == "SOCIAL":
            return
        if e.event_type == FREE:
            self.release(a, key, True)
        elif e.event_type == MOVE:
            p = s.residents[a]
            p.physical = PhysicalState(
                location_id=key, energy=p.physical.energy, hunger=p.physical.hunger
            )
            p.runtime = RuntimeState(
                available_at=s.current_time, last_updated_minute=s.current_time
            )
            s.rooms[key].occupants.append(a)
            self.emit(MOVE, a, key, key)
        else:
            life.handle(self, e)

    def advance(self, target: int) -> None:
        s = self.s
        if type(target) != int or not s.current_time < target <= self.cfg.end:
            raise Conflict("超出运行时间范围")
        while s.current_time < target:
            midnight = (s.current_time // 1440 + 1) * 1440
            self.clock.advance_to(
                min(
                    target,
                    midnight,
                    s.next_save,
                    self.tasks.queue[0].scheduled_minute
                    if self.tasks.queue
                    else target,
                )
            )
            if s.routines:
                life.integrate(self, self.clock.absolute_minute - s.current_time)
            s.current_time = self.clock.absolute_minute
            for grants in s.permissions.values():
                for guest in list(grants):
                    if grants[guest].expires <= s.current_time:
                        del grants[guest]
            due = (
                self.tasks.queue
                and self.tasks.queue[0].scheduled_minute == s.current_time
            )
            self.tasks.run(s.current_time, self.finish)
            if s.current_time == midnight:
                self.emit("DAY_CHANGED", day=self.clock.day)
            if s.routines and s.current_time < self.cfg.end and (not s.social or due):
                life.boundary(self, self.ask)
            if s.current_time == self.cfg.end:
                if s.social:
                    from .social import Batch

                    Batch(self)
                s.simulation_status = "finished"
                self.emit("WORLD_FINISHED", control=True)
            if s.current_time == s.next_save:
                s.next_save += self.cfg.auto_save_interval_minutes
                self.save()
            check(s, self.cfg.physiology)
        self.emit("TIME_ADVANCED", control=True)
