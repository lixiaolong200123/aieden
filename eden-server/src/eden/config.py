import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import Field, PositiveInt, model_validator

from .models import Facility, Model, Profile, Space, Unit

Rate = Annotated[int, Field(ge=-60000, le=60000)]


class Physiology(Model):
    # hourly changes in thousandths, one tick = 1/60000
    rates: dict[str, list[Rate]] = Field(
        default={
            "sleep": [120, 15],
            "eat": [24, -1200],
            "work": [-60, 60],
            "chore": [-72, 72],
            "move": [-60, 60],
            "read": [-36, 48],
            "alone": [-36, 48],
            "wait": [-36, 48],
            "rest": [90, 36],
            "talk": [-36, 48],
            "walk": [-60, 60],
        }
    )
    initial_hunger: Unit = 0.0
    initial_energy: Unit = 1.0
    hunger: Unit = 0.70
    energy: Unit = 0.25
    hunger_reset: Unit = 0.45
    energy_reset: Unit = 0.45
    cooldown: PositiveInt = 15

    @model_validator(mode="after")
    def valid(self):
        if self.rates.keys() != self.__class__.model_fields[
            "rates"
        ].default.keys() or any(len(v) != 2 for v in self.rates.values()):
            raise ValueError("每种活动需要精力和饥饿两项变化率")
        if not self.energy < self.energy_reset or not self.hunger > self.hunger_reset:
            raise ValueError("阈值与复位值顺序无效")
        return self


class SocialConfig(Model):
    quotas: list[PositiveInt] = Field(
        default=[1, 1, 1, 2, 1], min_length=5, max_length=5
    )
    memory_chars: Annotated[int, Field(ge=2)] = 1200
    windows: list[Annotated[int, Field(ge=0, lt=1440)]] = Field(
        default_factory=lambda: [660, 840, 1080]
    )
    reply_minutes: PositiveInt = 15
    counter_limit: Annotated[int, Field(ge=0)] = 2
    cooldown: PositiveInt = 60
    turns: PositiveInt = 6

    @model_validator(mode="after")
    def ordered(self):
        if self.windows != sorted(set(self.windows)):
            raise ValueError("社交时段必须递增")
        return self


class Simulation(Model):
    social: SocialConfig = SocialConfig()
    habit_seed: int | None = None
    schedule_seed: int | None = None
    physiology: Physiology = Physiology()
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
    provider: Literal["mock", "fixture", "replay"]
    source: str | None = None
    model: str = "offline-1"
    prompt: str = "eden-32"
    temperature: Unit = 0.0
    request_chars: PositiveInt = 32000
    retries: Annotated[int, Field(ge=0, le=10)] = 1
    concurrency: PositiveInt = 4
    timeout_ms: PositiveInt = 1000
    total: PositiveInt = 30_000_000
    phase: PositiveInt = 15_000_000
    daily: PositiveInt = 1_000_000
    attempts: PositiveInt = 300
    warning: Unit = 0.8
    max_output: PositiveInt | None = 4096

    @model_validator(mode="after")
    def local_source(self):
        if self.model.lower().startswith(("live", "deepseek")):
            raise ValueError("仅限离线模型")
        if (self.provider == "replay") != bool(self.source):
            raise ValueError("回放须指定唯一的本地来源运行")
        return self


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
        value = self.model_dump()
        value["llm"] = self.llm.model_dump(exclude_defaults=True)
        social = value["simulation"]["social"]
        if social["quotas"] == SocialConfig.model_fields["quotas"].default:
            del social["quotas"]
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load(path: Path = Path("configs")) -> Config:
    values = {}
    for name in ("simulation", "world", "residents"):
        doc = yaml.safe_load((path / f"{name}.yaml").read_text(encoding="utf8"))
        if not isinstance(doc, dict) or values.keys() & doc.keys():
            raise ValueError(f"{name}.yaml 顶层格式错误或键重复")
        values.update(doc)
    return Config.model_validate(values)
