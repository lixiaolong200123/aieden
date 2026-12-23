import heapq
import random
from collections.abc import Callable
from dataclasses import dataclass

from .models import Event


class Conflict(ValueError):
    pass


@dataclass
class SimulationClock:
    absolute_minute: int = 0
    speed: float = 1
    paused: bool = True
    tick_minutes: int = 1

    def __post_init__(self) -> None:
        self.advance_to(self.absolute_minute)
        self.set_speed(self.speed)
        if type(self.tick_minutes) != int or self.tick_minutes <= 0:
            raise ValueError("无效步长")

    @property
    def day(self) -> int:
        return 1 + self.absolute_minute // 1440

    @property
    def hour(self) -> int:
        return self.absolute_minute // 60 % 24

    @property
    def minute(self) -> int:
        return self.absolute_minute % 60

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def set_speed(self, value: float) -> None:
        if type(value) not in (float, int) or not 0 < value <= 1440:
            raise ValueError("无效速度")
        self.speed = value

    def advance_to(self, target: int) -> None:
        if type(target) != int or target < max(0, self.absolute_minute):
            raise ValueError("无效时间")
        self.absolute_minute = target

    def advance(self, minutes: int) -> None:
        if type(minutes) != int or minutes < 0:
            raise ValueError("无效分钟数")
        self.advance_to(self.absolute_minute + minutes)

    def step(self) -> None:
        self.advance(self.tick_minutes)


class Scheduler:
    def __init__(
        self,
        now: int = 0,
        pending: list[Event] | None = None,
        sequence: int = 0,
        limit: int = 1000,
    ):
        self.now = now
        self.queue = [] if pending is None else pending
        numbers = {e.sequence_number for e in self.queue}
        if len(numbers) != len(self.queue) or any(
            e.scheduled_minute < now or e.event_id != f"q{e.sequence_number}"
            for e in self.queue
        ):
            raise Conflict("待恢复队列含重复、无效或过期事件")
        self.sequence = max(sequence, max(numbers, default=0))
        self.limit = limit
        heapq.heapify(self.queue)
        self.count = 0

    def add(self, kind: str, minute: int, priority: int = 0, **fields) -> Event:
        if minute < self.now:
            raise Conflict("拒绝过去事件")
        n = self.sequence + 1
        event = Event(
            event_id=f"q{n}",
            event_type=kind,
            scheduled_minute=minute,
            priority=priority,
            sequence_number=n,
            **fields,
        )
        self.sequence = n
        heapq.heappush(self.queue, event)
        return event.model_copy(deep=True)

    def cancel(self, event_id: str) -> bool:
        for i, e in enumerate(self.queue):
            if e.event_id == event_id:
                self.queue.pop(i)
                heapq.heapify(self.queue)
                return True
        return False

    def pending(self) -> list[Event]:
        return [e.model_copy(deep=True) for e in sorted(self.queue)]

    def next(self, handle: Callable[[Event], None]) -> None:
        if self.queue:
            self.run(self.queue[0].scheduled_minute, handle)

    def run(self, target: int, handle: Callable[[Event], None]) -> None:
        if target < self.now:
            raise Conflict("时间倒退")
        while self.queue and self.queue[0].scheduled_minute <= target:
            minute = self.queue[0].scheduled_minute
            if minute < self.now:
                raise Conflict("过期事件")
            if minute != self.now:
                self.count = 0
            self.now = minute
            self.count += 1
            if self.count > self.limit:
                raise Conflict("同分钟事件超限，可能存在递归")
            handle(heapq.heappop(self.queue))
        if self.now != target:
            self.count = 0
        self.now = target


class RandomManager:
    streams = ("init", "schedule", "space", "resource", "test")

    @classmethod
    def initial(cls, seed: int) -> dict:
        return {k: cls.dump(random.Random(f"{seed}/{k}")) for k in cls.streams}

    @staticmethod
    def dump(r: random.Random) -> list:
        v, state, g = r.getstate()
        return [v, list(state), g]

    @classmethod
    def draw(cls, states: dict, key: str, actors: list[str]) -> list[str]:
        v, state, g = states[key]
        rng = random.Random(0)
        rng.setstate((v, tuple(state), g))
        result = sorted(actors)
        rng.shuffle(result)
        states[key] = cls.dump(rng)
        return result
