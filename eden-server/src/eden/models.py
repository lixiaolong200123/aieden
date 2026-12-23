from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    PositiveInt,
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


class WorldState(Model):
    snapshot_version: Literal[1]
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
    permissions: dict[str, list[str]] = {}
    waiting_since: dict[str, dict[str, int]] = {}
    pending_events: list[Event] = []
    seed: int
    event_sequence: int = 0
    task_sequence: int = 0
    random_states: dict[str, list[JsonValue]]
    next_save: int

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

    def can_enter(self, actor: str, room: str) -> bool:
        dest = self.rooms[room]
        source = self.position(actor).location_id
        return bool(
            source
            and room in self.rooms[source].connected_rooms
            and self.remaining(room) > 0
            and (
                not dest.owner_id
                or actor == dest.owner_id
                or (
                    dest.owner_id in dest.occupants
                    and actor in self.permissions.get(room, [])
                )
            )
        )
