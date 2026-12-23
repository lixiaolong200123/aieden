"""Offline providers. Only personal DTOs cross this boundary."""

from random import Random
from typing import Literal

from pydantic import PositiveInt

from .models import DayPlan, Fact, Item, Model, PhysicalState, Profile, WorldState


class Peer(Model):
    name: str
    activity: str


class PersonalObservation(Model):
    room: str
    peers: list[Peer]
    attempts: list[str]


def observe(s: WorldState, a: str) -> PersonalObservation:
    k = s.position(a).location_id
    room = s.rooms[k]
    return PersonalObservation(
        room=k,
        peers=[
            Peer(
                name=s.residents[b].identity.name,
                activity=s.residents[b].physical.current_activity,
            )
            for b in sorted(room.occupants)
            if b != a
        ],
        attempts=[
            r
            for r in sorted(room.connected_rooms)
            if s.entry_reason(a, r, personal=True) == "TRY"
        ],
    )


class Morning(Model):
    profile: Profile
    home: str
    habit: Literal["work", "chore"]
    observation: PersonalObservation
    minute: int
    version: PositiveInt
    draw: int


class ActionOption(Model):
    option_id: str
    choice: Literal["continue", "postpone", "replace", "abandon", "wait"]
    item: Item | None = None
    valid_at: int
    attempt: bool = False


class DecisionContext(Model):
    decision_id: str
    batch_id: str
    actor_id: str
    minute: int
    version: int
    reasons: list[str]
    physical: PhysicalState
    observation: PersonalObservation
    plan: DayPlan
    options: list[ActionOption]
    recent: list[Fact]


class ActionIntent(Model):
    decision_id: str
    option_id: str


def build_options(
    plan: DayPlan,
    obs: PersonalObservation,
    minute: int,
    decision: str,
    cooldown: dict[str, int],
) -> list[ActionOption]:
    result = []

    def add(choice, item=None):
        remote = item and item.room != obs.room
        if remote and not obs.attempts:
            return
        if item and cooldown.get(item.room, 0) > minute:
            return
        result.append(
            ActionOption(
                option_id=f"{decision}/{len(result)}",
                choice=choice,
                valid_at=minute,
                item=item,
                attempt=bool(remote),
            )
        )

    current = plan.items[0]
    if (
        current.earliest <= minute
        and minute + (current.remaining or current.duration) <= current.latest
        and cooldown.get(current.resource, 0) <= minute
    ):
        add("continue", current)
    for goal, room, n in [("eat", "KITCHEN_DINING", 30), ("rest", obs.room, 60)]:
        add(
            "postpone",
            Item(
                goal=goal,
                room=room,
                duration=n,
                earliest=minute,
                latest=minute + n + 10,
            ),
        )
    if current.adjustable and not current.main:
        add(
            "replace",
            Item(
                goal="alone",
                room=obs.room,
                duration=30,
                earliest=minute,
                latest=minute + 30,
            ),
        )
        add("abandon")
    for destination in obs.attempts:
        add(
            "postpone",
            Item(
                goal="alone",
                room=destination,
                duration=20,
                earliest=minute,
                latest=minute + 21,
            ),
        )
    add("wait")
    return result


class MockPlanner:
    def plan_day(self, m: Morning) -> DayPlan:
        rng = Random(m.draw)
        items = []
        start = m.minute
        # Anchor the next wake to the local morning, with personal jitter.
        wake = (start // 1440 + 1) * 1440 + 420 + rng.randint(-35, 45)
        if wake - start < 1080:
            wake = start + 1440
        sleep = rng.randint(450, 510)
        bed = wake - sleep

        def add(goal, room, n, at=0, resource=None):
            items.append(
                Item(
                    goal=goal,
                    room=room,
                    earliest=start + at,
                    latest=bed + 120,
                    duration=n,
                    resource=resource,
                )
            )

        add("alone", m.home, rng.randint(15, 50))
        for i in range(3):
            add("eat", "KITCHEN_DINING", 30, i * 300 + rng.randint(0, 15))
            # Let some residents read before work to avoid synchronized arrivals after meals.
            if i < 2 and rng.randrange(2):
                add("read", rng.choice(["GARDEN", m.home]), rng.randint(30, 60))
            if i < 2:
                if m.habit == "work" or rng.randrange(2):
                    add("work", "STUDY", rng.randint(60, 110), resource="DESK")
                else:
                    add("chore", "KITCHEN_DINING", rng.randint(15, 30), resource="COOK")
            for _ in range(3 if i < 2 else 5):
                add(
                    rng.choice(["read", "alone"]),
                    rng.choice(["GARDEN", "LIVING_ROOM", "BALCONY", m.home]),
                    rng.randint(30, 60),
                )
            if i == 1:
                add("rest", "LIVING_ROOM", 40)
        items.append(
            Item(
                goal="sleep",
                room=m.home,
                duration=sleep,
                earliest=max(start, bed),
                latest=max(wake + 720, start + 1440),
                adjustable=False,
                main=True,
            )
        )
        return DayPlan(version=m.version, items=items)


class MockDecider:
    def decide(self, c: DecisionContext) -> ActionIntent:
        choices = c.options
        for reason, goal in [("hunger", "eat"), ("energy", "rest")]:
            if reason in c.reasons:
                for o in choices:
                    if o.choice == "postpone" and o.item.goal == goal:
                        return ActionIntent(
                            decision_id=c.decision_id, option_id=o.option_id
                        )
        preferred = (
            "replace"
            if any(x in c.reasons for x in ("unavailable", "expired", "conflict"))
            else "continue"
        )
        o = next((x for x in choices if x.choice == preferred), choices[-1])
        return ActionIntent(decision_id=c.decision_id, option_id=o.option_id)


def bind(c: DecisionContext, reply: object) -> ActionOption | None:
    try:
        intent = ActionIntent.model_validate(reply)
    except ValueError:
        return None
    return next(
        (
            o
            for o in c.options
            if intent.decision_id == c.decision_id
            and o.option_id == intent.option_id
            and o.valid_at == c.minute
        ),
        None,
    )
