from collections import Counter
from uuid import uuid4

from .config import Config
from .core import Conflict, RandomManager, Scheduler, SimulationClock
from .models import (
    Event,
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
                physical=PhysicalState(location_id=room.room_id),
                runtime=RuntimeState(
                    available_at=cfg.start, last_updated_minute=cfg.start
                ),
            )
    resources = {}
    for item in c.resources:
        rooms[item.room_id].resources.append(item.resource_id)
        resources[item.resource_id] = Resource(**item.model_dump())
    return WorldState(
        snapshot_version=1,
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


def check(s: WorldState) -> None:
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
    positions = Counter()
    expected = Counter()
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
            require(set(r.occupants) - {r.owner_id} <= set(s.permissions.get(k, [])), k)
    for a, p in s.residents.items():
        f = p.physical
        moving = f.movement_state == "moving"
        require(a == p.identity.resident_id and moving == p.runtime.is_busy, a)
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
                    r.owner_id in r.occupants and a in s.permissions.get(r.room_id, [])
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
            and e.event_type in (MOVE, FREE)
            and (e.event_type == MOVE or e.target_id in s.resources)
            and e.priority == int(e.event_type == MOVE)
            and e.location_id
            == (
                e.target_id
                if e.event_type == MOVE
                else s.resources[e.target_id].room_id
            )
            and e.event_id == f"q{e.sequence_number}"
            and e.event_id not in seen,
            e.event_id,
        )
        seen.add(e.event_id)
        actual[e.event_type, e.actor_id, e.target_id, e.scheduled_minute] += 1
    require(expected == actual, "待执行队列")
    require(s.random_states.keys() == set(RandomManager.streams), "随机流")


class Draft:
    def __init__(self, s: WorldState, c: Config):
        self.s = s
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

    def save(self) -> None:
        s = self.s
        check(s)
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

    def compete(self, actors: list[str], key: str, duration: int | None = None) -> None:
        s = self.s
        if not actors or len(set(actors)) != len(actors):
            raise Conflict("申请人为空或重复")
        moving = duration is None
        room = s.rooms[key] if moving else s.rooms[s.resources[key].room_id]
        if not moving and (type(duration) != int or duration <= 0):
            raise Conflict("无效占用时长")
        for a in actors:
            src = s.position(a).location_id
            if moving:
                if not src or key not in s.rooms[src].connected_rooms:
                    raise Conflict("必须沿相邻房间移动")
                if (
                    room.owner_id
                    and a != room.owner_id
                    and (
                        room.owner_id not in room.occupants
                        or a not in s.permissions.get(key, [])
                    )
                ):
                    raise Conflict("无卧室访问权限")
                if (
                    s.rooms[src].owner_id == a
                    and s.remaining(src) < s.rooms[src].capacity - 1
                ):
                    raise Conflict("访客离开后房主才能离开")
            elif src != room.room_id or a in s.resources[key].holders:
                raise Conflict("不在房间或重复申请")
        order = RandomManager.draw(
            s.random_states, "space" if moving else "resource", actors
        )
        if not moving:
            waiting = s.waiting_since.setdefault(key, {})
            # 稳定排序保留同等待时间的抽签顺序。
            order.sort(key=lambda a: waiting.get(a, s.current_time))
        for a in order:
            if moving:
                if not s.can_enter(a, key):
                    self.emit("ROOM_FULL", a, key)
                    continue
                p = s.residents[a]
                src = p.physical.location_id
                for rid in s.rooms[src].resources:
                    s.waiting_since.get(rid, {}).pop(a, None)
                    if a in s.resources[rid].holders:
                        self.release(a, rid)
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
                r = s.resources[key]
                self.emit("RESOURCE_REQUESTED", a, key, r.room_id, duration=duration)
                if len(r.holders) >= r.capacity:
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

    def finish(self, e: Event) -> None:
        s = self.s
        a, key = e.actor_id, e.target_id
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
            raise Conflict("未知事件")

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
            s.current_time = self.clock.absolute_minute
            self.tasks.run(s.current_time, self.finish)
            if s.current_time == midnight:
                self.emit("DAY_CHANGED", day=self.clock.day)
            if s.current_time == self.cfg.end:
                s.simulation_status = "finished"
                self.emit("WORLD_FINISHED", control=True)
            if s.current_time == s.next_save:
                s.next_save += self.cfg.auto_save_interval_minutes
                self.save()
            check(s)
        self.emit("TIME_ADVANCED", control=True)
