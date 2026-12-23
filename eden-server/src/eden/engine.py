from threading import RLock
from uuid import uuid4

from .config import Config
from .core import Conflict
from .models import Record, WorldState
from .persistence import Store
from .world import Draft, check, create


class Engine:
    def __init__(self, c: Config, *, reopen: bool = False):
        self.lock = RLock()
        self.store = Store(c.database.path)
        self._default = c.model_copy(deep=True)
        self._config = self._default
        self._state: WorldState | None = None
        if reopen and self.store.query("SELECT 1 FROM runs LIMIT 1"):
            self._state, self._config = self.store.load()
            check(self._state)

    @property
    def state(self) -> WorldState:
        with self.lock:
            if not self._state:
                raise Conflict("请先创建世界")
            return self._state.model_copy(deep=True)

    @property
    def limit(self) -> int:
        return self._config.simulation.end

    def execute(self, command: str, **args) -> list[Record]:
        with self.lock:
            previous = parent = None
            c = self._config
            if command == "create":
                c = self._default
                s = create(c)
            elif command == "restore":
                parent = args.get("snapshot_id")
                if parent == "latest":
                    saves = self.store.snapshots()
                    if not saves:
                        raise KeyError("没有存档")
                    parent = saves[0]["snapshot_id"]
                if not parent:
                    raise ValueError("缺少存档编号")
                s, c = self.store.load(parent)
                check(s)
                s.run_id = uuid4().hex
            else:
                s = self.state
                previous = s.run_id, s.world_version
            d = Draft(s, c)
            status = s.simulation_status
            if command in ("create", "restore"):
                d.emit(
                    "WORLD_CREATED" if command == "create" else "WORLD_RESTORED",
                    control=True,
                )
            elif command == "snapshot":
                d.save()
            elif status == "finished":
                raise Conflict("运行已结束")
            elif command in ("start", "pause", "resume"):
                source, dest, event = {
                    "start": ("ready", "running", "WORLD_STARTED"),
                    "pause": ("running", "paused", "WORLD_PAUSED"),
                    "resume": ("paused", "running", "WORLD_RESUMED"),
                }[command]
                if status != source:
                    raise Conflict("当前状态不允许该操作")
                s.simulation_status = dest
                d.emit(event, control=True)
            elif command == "speed":
                d.clock.set_speed(args["speed"])
                s.speed = d.clock.speed
                d.emit("SPEED_CHANGED", control=True, speed=s.speed)
            elif command == "step":
                d.advance(min(self.limit, s.current_time + c.simulation.tick_minutes))
            elif command == "advance":
                if "target" in args:
                    d.advance(args["target"])
                else:
                    n = args["minutes"]
                    if type(n) != int:
                        raise ValueError("分钟数必须是整数")
                    d.advance(s.current_time + n)
            elif command == "grant":
                owner, guest = args["owner"], args["guest"]
                room = s.position(owner).location_id
                if (
                    not room
                    or s.rooms[room].owner_id != owner
                    or guest not in s.residents
                    or guest == owner
                ):
                    raise Conflict("无效授权")
                guests = s.permissions.setdefault(room, [])
                if guest in guests:
                    raise Conflict("重复授权")
                guests.append(guest)
                d.emit("ACCESS_GRANTED", owner, guest, room)
            elif command == "move":
                d.compete(args["actors"], args["room"])
            elif command == "acquire":
                if args["duration"] is None:
                    raise ValueError("缺少时长")
                d.compete(args["actors"], args["resource"], args["duration"])
            elif command == "release":
                d.release(args["actor"], args["resource"])
            else:
                raise ValueError("未知命令")
            check(s)
            self.store.commit(s, c, d.events, d.saves, previous, parent)
            self._state, self._config = s, c
            return d.events
