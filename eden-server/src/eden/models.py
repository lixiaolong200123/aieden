from contextvars import ContextVar
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    PositiveInt,
    PrivateAttr,
)

Unit = Annotated[float, Field(ge=0, le=1)]


class Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, str_min_length=1
    )


class Identity(Model):
    resident_id: str
    name: str
    age: Annotated[int, Field(ge=18)]
    gender: str
    occupation: str


class Personality(Model):
    openness: Unit
    conscientiousness: Unit
    extraversion: Unit
    agreeableness: Unit
    neuroticism: Unit


class Attachment(Model):
    anxiety: Unit
    avoidance: Unit


class Profile(Model):
    habit: Literal["work", "chore"] | None = None
    identity: Identity
    personality: Personality
    attachment: Attachment


class PhysicalState(Model):
    location_id: str | None
    destination_id: str | None = None
    movement_state: Literal["idle", "moving"] = "idle"
    current_activity: str = "idle"
    energy: Unit = 1.0
    hunger: Unit = 0.0


class RuntimeState(Model):
    current_action: str = "idle"
    available_at: NonNegativeInt
    is_busy: bool = False
    last_updated_minute: NonNegativeInt


class Resident(Profile):
    physical: PhysicalState
    runtime: RuntimeState


class Space(Model):
    room_id: str
    room_type: Literal["bedroom", "public"]
    display_name: str
    capacity: PositiveInt
    owner_id: str | None = None
    privacy_level: Literal["private", "public"]


class Room(Space):
    occupants: list[str] = []
    connected_rooms: list[str] = []
    resources: list[str] = []


class Facility(Model):
    resource_id: str
    resource_type: str
    room_id: str
    capacity: PositiveInt


class Resource(Facility):
    holders: list[str] = []
    acquired_at: dict[str, int] = {}
    release_at: dict[str, int] = {}


class Event(Model):
    event_id: str
    event_type: str
    scheduled_minute: NonNegativeInt
    priority: int
    sequence_number: PositiveInt
    actor_id: str | None = None
    target_id: str | None = None
    location_id: str | None = None
    payload: dict[str, JsonValue] = {}

    def __lt__(self, other: "Event") -> bool:
        return (self.scheduled_minute, self.priority, self.sequence_number) < (
            other.scheduled_minute,
            other.priority,
            other.sequence_number,
        )


class Record(Event):
    category: Literal["business", "control"]
    world_version: int


Goal = Literal[
    "sleep", "eat", "work", "chore", "read", "alone", "wait", "rest", "talk", "walk"
]


class Item(Model):
    goal: Goal
    room: str
    earliest: NonNegativeInt
    latest: PositiveInt
    duration: PositiveInt
    adjustable: bool = True
    main: bool = False
    remaining: PositiveInt | None = None
    resource: str | None = None


# Captured only during local provider dispatch and never serialized to world state.
dispatch = ContextVar("dispatch", default=None)


class DayPlan(Model):
    _binding: tuple | None = PrivateAttr(default_factory=dispatch.get)
    version: PositiveInt
    items: list[Item] = Field(min_length=1)


class Activity(Model):
    start: NonNegativeInt
    end: PositiveInt
    item: Item
    version: PositiveInt
    interruptible: bool
    planned: bool = True


class Fact(Model):
    minute: NonNegativeInt
    kind: str
    detail: str


class Routine(Model):
    habit: Literal["work", "chore"] | None = None
    plan: DayPlan | None = None
    activity: Activity | None = None
    version: NonNegativeInt = 0
    armed: dict[str, bool] = {"hunger": True, "energy": True}
    reasons: list[str] = []
    cooldown: dict[str, int] = {}
    recent: list[Fact] = []
    streak: dict[str, int] = {"energy": 0, "hunger": 0}
    maximum: dict[str, int] = {"energy": 0, "hunger": 0}
    last_decision: int = -1


class Permit(Model):
    owner: str
    guest: str
    room: str
    source: Literal["engine_test", "knock"]
    request: str | None = None
    issued: NonNegativeInt
    expires: PositiveInt


class Proposal(Model):
    key: str
    sender: str
    receiver: str
    activity: str
    room: str
    made: int
    due: int
    until: int
    deadline: int
    previous: str | None = None
    notified: list[str] = []
    version: int = 1
    status: Literal[
        "pending", "accepted", "declined", "countered", "withdrawn", "expired"
    ] = "pending"


class Meeting(Model):
    leave_after: dict[str, int] = {}
    review: dict[str, int] = {}
    proposal: Proposal
    participants: list[str]
    going: list[str] = []
    absent: list[str] = []
    arrivals: dict[str, int] = {}
    start: int | None = None
    end: int | None = None
    resource: str | None = None


class Conversation(Model):
    alerts: list[str] = []
    key: str
    room: str
    private: bool
    members: list[str]
    turns: int = 0
    last: str | None = None
    speaker: str
    passes: int = 0
    finish: str | None = None


class Memory(Model):
    content: str | None = None
    fact: Fact
    ordinal: int


class Social(Model):
    recall: dict[str, str] = {}
    agenda: dict[str, dict[str, dict]] = {}
    pending: dict[str, Proposal] = {}
    meetings: dict[str, Meeting] = {}
    chats: dict[str, Conversation] = {}
    used: dict[str, int] = {}
    window_state: dict[str, dict[str, str]] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    seen: dict[str, list[str]] = {}
    known: dict[str, dict[str, str]] = {}
    cooldown: dict[str, int] = {}
    memory: dict[str, list[Memory]] = {}
    serial: dict[str, int] = {}
    seeking: dict[str, str] = {}


class WorldState(Model):
    social: Social | None = None
    snapshot_version: Literal[4]
    config_version: str
    config_digest: str
    world_id: str
    run_id: str
    branch_id: str = "main"
    world_version: int = 0
    current_time: NonNegativeInt
    simulation_status: Literal["ready", "running", "paused", "finished"] = "ready"
    speed: Annotated[float, Field(gt=0)]
    residents: dict[str, Resident]
    rooms: dict[str, Room]
    resources: dict[str, Resource]
    permissions: dict[str, dict[str, Permit]] = {}
    admissions: dict[str, Permit] = {}
    waiting_since: dict[str, dict[str, int]] = {}
    pending_events: list[Event] = []
    seed: int
    event_sequence: int = 0
    task_sequence: int = 0
    random_states: dict[str, list[JsonValue]]
    next_save: int
    routines: dict[str, Routine] = {}
    audit_sequence: NonNegativeInt = 0

    def remaining(self, room: str) -> int:
        r = self.rooms[room]
        return (
            r.capacity
            - len(r.occupants)
            - sum(x.physical.destination_id == room for x in self.residents.values())
        )

    def position(self, actor: str) -> PhysicalState:
        return self.residents[actor].physical.model_copy()

    def visible_room(self, actor: str, room: str) -> Room:
        if self.position(actor).location_id != room:
            raise PermissionError("仅可观察所在房间")
        return self.rooms[room].model_copy(deep=True)

    def entry_reason(self, actor: str, room: str, *, personal: bool = False) -> str:
        source = self.position(actor).location_id
        if not source or room not in self.rooms[source].connected_rooms:
            return "NOT_ADJACENT"
        if (
            self.rooms[source].owner_id == actor
            and self.remaining(source) < self.rooms[source].capacity - 1
        ):
            return "HOST_REQUIRED"
        dest = self.rooms[room]
        if dest.owner_id and actor != dest.owner_id:
            grant = self.permissions.get(room, {}).get(actor)
            if (
                not grant
                or grant.expires <= self.current_time
                or dest.owner_id not in dest.occupants
            ):
                return "ACCESS_DENIED"
        if personal:
            return "TRY"
        return "OK" if self.remaining(room) > 0 else "ROOM_FULL"

    def can_enter(self, actor: str, room: str) -> bool:
        return self.entry_reason(actor, room) == "OK"
