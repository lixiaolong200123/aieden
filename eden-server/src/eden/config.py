import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import Field, PositiveInt, model_validator

from .models import Facility, Model, Profile, Space


class Simulation(Model):
    name: str
    population: PositiveInt
    seed: int
    start_day: PositiveInt
    start_hour: Annotated[int, Field(ge=0, lt=24)]
    start_minute: Annotated[int, Field(ge=0, lt=60)]
    duration_days: PositiveInt
    tick_minutes: PositiveInt
    speed: Annotated[float, Field(gt=0, le=1440)]
    auto_save_interval_minutes: PositiveInt
    max_events_per_minute: PositiveInt

    @property
    def start(self) -> int:
        return (self.start_day - 1) * 1440 + self.start_hour * 60 + self.start_minute

    @property
    def end(self) -> int:
        return self.start + self.duration_days * 1440


class Server(Model):
    host: str
    port: Annotated[int, Field(gt=0, le=65535)]
    debug: bool
    queue_limit: PositiveInt
    heartbeat_seconds: PositiveInt


class Database(Model):
    path: str


class LLM(Model):
    enabled: Literal[False]
    provider: Literal["mock"]


class Config(Model):
    config_version: Literal["1.0"]
    simulation: Simulation
    server: Server
    database: Database
    llm: LLM
    residents: list[Profile]
    rooms: list[Space]
    resources: list[Facility]

    @model_validator(mode="after")
    def check(self) -> "Config":
        if self.simulation.end >= 2**53:
            raise ValueError("时间超出协议整数范围")
        people = [p.identity.resident_id for p in self.residents]
        rooms = [r.room_id for r in self.rooms]
        for name, ids in [
            ("resident_id", people),
            ("room_id", rooms),
            ("resource_id", [r.resource_id for r in self.resources]),
        ]:
            if len(set(ids)) != len(ids):
                raise ValueError(name + " 重复")
        if len(people) != self.simulation.population:
            raise ValueError("population 与居民数量不一致")
        if sorted(people) != sorted(r.owner_id for r in self.rooms if r.owner_id):
            raise ValueError("每人需要一间卧室")
        for r in self.rooms:
            if (r.room_type == "bedroom") != bool(r.owner_id) or (
                r.privacy_level == "private"
            ) != bool(r.owner_id):
                raise ValueError("卧室必须私有且有房主")
        if not any(r.room_id == "LIVING_ROOM" and not r.owner_id for r in self.rooms):
            raise ValueError("缺少公共客厅")
        if any(r.room_id not in rooms for r in self.resources):
            raise ValueError("资源房间不存在")
        return self

    def digest(self) -> str:
        return hashlib.sha256(
            json.dumps(self.model_dump(), sort_keys=True).encode()
        ).hexdigest()


def load(path: Path = Path("configs")) -> Config:
    values = {}
    for name in ("simulation", "world", "residents"):
        doc = yaml.safe_load((path / f"{name}.yaml").read_text(encoding="utf8"))
        if not isinstance(doc, dict) or values.keys() & doc.keys():
            raise ValueError(f"{name}.yaml 顶层格式错误或键重复")
        values.update(doc)
    return Config.model_validate(values)
