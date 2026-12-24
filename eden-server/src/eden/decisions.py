"""Offline providers. Only personal DTOs cross this boundary."""

from hashlib import sha256
from random import Random
from typing import Literal

from pydantic import Field, PositiveInt, field_serializer, model_serializer

from .models import DayPlan, Fact, Item, Model, PhysicalState, Profile, WorldState


def reference(a, b):
    return sha256(f"{a!r}/{b!r}".encode()).hexdigest()[:20]


class Peer(Model):
    ref: str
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
                ref=reference(a, b),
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


class CognitiveInput(Model):
    episodes: list[dict] = Field(default_factory=list)
    commitments: list[dict] = Field(default_factory=list)
    truncated: bool = False


class Morning(CognitiveInput):
    profile: Profile
    home: str
    habit: Literal["work", "chore"]
    observation: PersonalObservation
    minute: int
    version: PositiveInt
    draw: int


RecallQuery = Literal[
    "latest_shared_activity", "recent_dialogue", "commitments", "recent"
]


class ActionOption(Model):
    origin: str | None = None

    @model_serializer(mode="wrap")
    def compact(self, handler):
        return {
            k: v
            for k, v in handler(self).items()
            if v is not None and v != [] and v is not False
        }

    option_id: str
    recall: str | None = None
    recall_query: RecallQuery | None = None
    listen: bool = False
    leave_after: PositiveInt | None = None
    choice: str
    peer: str | None = None
    activity: str | None = None
    room: str | None = None
    window: list[int] = Field(default_factory=list)
    request: str | None = None
    proposal_version: int | None = None
    deadline: int | None = None
    content: str | None = None
    item: Item | None = None
    valid_at: int
    attempt: bool = False


class DecisionContext(CognitiveInput):
    @field_serializer("decision_id")
    def logical_only(self, value):
        # Execution receipt stays in the trusted Mock adapter.
        return value.split("|", 1)[0]

    decision_id: str
    batch_id: str
    actor_id: str = Field(exclude=True)
    minute: int
    version: int
    reasons: list[str]
    physical: PhysicalState
    observation: PersonalObservation
    plan: DayPlan
    options: list[ActionOption]
    recent: list[Fact]
    memories: list[Fact] = Field(default_factory=list)
    draw: int | None = None


class ActionIntent(Model):
    text: str | None = Field(default=None, max_length=80)
    decision_id: str
    option_id: str
    recall: str | None = None
    recall_query: RecallQuery | None = None
    listen: bool = False
    leave_after: PositiveInt | None = None


def build_options(
    plan: DayPlan,
    obs: PersonalObservation,
    minute: int,
    decision: str,
    cooldown: dict[str, int],
    activity=None,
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
        activity
        and activity.planned
        and activity.version == plan.version
        and activity.item == current
        and activity.start <= minute < activity.end
    ):
        current = current.model_copy(update={"remaining": activity.end - minute})
    elif activity and not activity.planned and activity.end > minute:
        add(
            "continue",
            activity.item.model_copy(update={"remaining": activity.end - minute}),
        )
    if (
        (not activity or activity.planned)
        and current.earliest <= minute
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
        if c.draw is not None and not set(c.reasons) & {
            "expired",
            "conflict",
            "unavailable",
        }:
            rng = Random(c.draw)
            for group in (
                ("exit", "stay", "say", "pass", "share", "relay", "bye"),
                ("go", "cancel", "skip"),
                ("accept", "decline", "counter", "silent", "allow", "enter"),
                ("withdraw", "revoke"),
                ("visit_stay", "leave"),
                (
                    "invite",
                    "talk",
                    "whisper",
                    "join",
                    "knock",
                    "seek",
                    "solitude",
                    "quiet",
                ),
            ):
                pool = [x for x in choices if x.choice in group]
                if pool:
                    if group[0] == "exit":
                        speaking = [
                            x for x in pool if x.choice in ("say", "share", "relay")
                        ]
                        if speaking and rng.random() < 0.8:
                            pool = speaking
                        elif not speaking and rng.random() < 0.97:
                            pool = [x for x in pool if x.choice == "stay"] or pool
                    elif group[0] == "go" and rng.random() < 0.85:
                        pool = [x for x in pool if x.choice == "go"] or pool
                    elif group[0] == "withdraw" and rng.random() < 0.95:
                        continue
                    elif group[0] == "invite":
                        targets = sorted({x.peer for x in pool if x.peer})
                        if targets and rng.random() < 0.6:
                            peer = rng.choice(targets)
                            pool = [x for x in pool if x.peer == peer]
                        else:
                            pool = [
                                x for x in pool if x.choice in ("quiet", "solitude")
                            ] or pool
                    return ActionIntent(
                        decision_id=c.decision_id, option_id=rng.choice(pool).option_id
                    )
        preferred = (
            "replace"
            if any(x in c.reasons for x in ("unavailable", "expired", "conflict"))
            else "continue"
        )
        o = next(
            (x for x in choices if x.choice == preferred),
            next((x for x in choices if x.choice == "wait"), choices[-1]),
        )
        return ActionIntent(decision_id=c.decision_id, option_id=o.option_id)


def bind(c: DecisionContext, reply: object) -> ActionOption | None:
    try:
        intent = ActionIntent.model_validate(
            reply.model_dump() if isinstance(reply, ActionIntent) else reply
        )
    except ValueError:
        return None
    option = next(
        (
            o
            for o in c.options
            if intent.decision_id == c.decision_id
            and o.option_id == intent.option_id
            and o.valid_at == c.minute
        ),
        None,
    )

    if intent.recall_query and not intent.recall:
        return None
    if intent.recall and option:
        option = option.model_copy(
            update={"recall": intent.recall, "recall_query": intent.recall_query}
        )
    if intent.listen and option:
        option = option.model_copy(update={"listen": True})
    if intent.leave_after is not None:
        if (
            not option
            or option.choice != "go"
            or option.activity == "eat"
            or intent.text is not None
        ):
            return None
        return option.model_copy(update={"leave_after": intent.leave_after})
    if intent.text is not None:
        if not option or option.choice not in ("say", "relay"):
            return None
        return option.model_copy(update={"content": intent.text})
    return option
