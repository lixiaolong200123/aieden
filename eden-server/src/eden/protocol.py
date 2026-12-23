from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from .core import SimulationClock
from .models import Goal, Model, PhysicalState, Record, Resource, Room, WorldState


class Time(Model):
    absolute_minute: int
    day: int
    hour: int
    minute: int
    speed: float
    status: Literal["ready", "running", "paused", "finished"]


class Person(Model):
    resident_id: str
    name: str
    physical: PhysicalState


class View(Model):
    world_id: str
    time: Time
    residents: dict[str, Person]
    rooms: dict[str, Room]
    resources: dict[str, Resource]


class Header(Model):
    protocol_version: Literal["1.0"] = "1.0"
    sequence: int
    world_version: int
    run_id: str
    branch_id: str
    simulation_minute: int


class Snapshot(Header):
    message_type: Literal["WORLD_SNAPSHOT"] = "WORLD_SNAPSHOT"
    payload: View


class ActivityStart(Model):
    activity: Goal


class ActivityStop(ActivityStart):
    elapsed: int


class ActivityRecord(Record):
    event_type: Literal["ACTIVITY_STARTED", "ACTIVITY_INTERRUPTED", "ACTIVITY_ENDED"]
    payload: ActivityStop | ActivityStart


class Update(Header):
    message_type: Literal["WORLD_EVENT"] = "WORLD_EVENT"
    event_type: (
        Literal["ACTIVITY_STARTED", "ACTIVITY_INTERRUPTED", "ACTIVITY_ENDED"] | str
    )
    payload: ActivityRecord | Record


class Sync(Header):
    message_type: Literal["SIMULATION_STATUS", "TIME_SYNC", "HEARTBEAT"]
    payload: Time


class Error(Model):
    code: str
    detail: str


class Failure(Header):
    message_type: Literal["ERROR"] = "ERROR"
    payload: Error


Message = Annotated[
    Snapshot | Update | Sync | Failure, Field(discriminator="message_type")
]
wire = TypeAdapter(Message)


def header(s: WorldState) -> dict:
    return {
        "sequence": s.event_sequence,
        "world_version": s.world_version,
        "run_id": s.run_id,
        "branch_id": s.branch_id,
        "simulation_minute": s.current_time,
    }


def clock(s: WorldState) -> Time:
    c = SimulationClock(s.current_time, s.speed)
    return Time(
        absolute_minute=s.current_time,
        day=c.day,
        hour=c.hour,
        minute=c.minute,
        speed=s.speed,
        status=s.simulation_status,
    )


def snapshot(s: WorldState) -> Snapshot:
    people = {
        k: Person(
            resident_id=k,
            name=p.identity.name,
            physical=p.physical.model_copy(update={"energy": 1.0, "hunger": 0.0}),
        )
        for k, p in s.residents.items()
    }
    return Snapshot(
        **header(s),
        payload=View(
            world_id=s.world_id,
            time=clock(s),
            residents=people,
            rooms=s.rooms,
            resources=s.resources,
        ),
    )


def public_record(e: Record) -> Record:
    # Private decisions never enter the public sequence. Redact legacy grants too.
    fields = {
        "ACTIVITY_STARTED": ("activity",),
        "ACTIVITY_INTERRUPTED": ("activity", "elapsed"),
        "ACTIVITY_ENDED": ("activity", "elapsed"),
        "RESIDENT_MOVE_STARTED": ("from_room", "to_room", "duration_minutes"),
        "RESOURCE_ACQUIRED": ("release_at",),
        "RESOURCE_REQUESTED": ("duration",),
        "SPEED_CHANGED": ("speed",),
        "DAY_CHANGED": ("day",),
    }
    payload = {k: e.payload[k] for k in fields.get(e.event_type, ())}
    result = e.model_copy(update={"payload": payload})
    if e.event_type.startswith("ACCESS_"):
        result.actor_id = result.target_id = result.location_id = None
    if e.event_type.startswith("ACTIVITY_"):
        return ActivityRecord.model_validate(result.model_dump())
    return result


def update(s: WorldState, e: Record) -> Update:
    h = header(s)
    h.update(
        sequence=e.sequence_number,
        simulation_minute=e.scheduled_minute,
        world_version=e.world_version,
    )
    return Update(**h, event_type=e.event_type, payload=public_record(e))


def sync(s: WorldState, kind: str) -> Sync:
    return Sync(**header(s), message_type=kind, payload=clock(s))
