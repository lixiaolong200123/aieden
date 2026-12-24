import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from random import Random
from threading import RLock
from uuid import uuid4

from . import life, memory
from .config import Config
from .core import Conflict
from .decisions import MockDecider, MockPlanner
from .models import Permit, Record, Routine, Social, WorldState
from .persistence import Store
from .world import Draft, check, create


class Engine:
    def __init__(self, c: Config, *, reopen: bool = False):
        self.lock = RLock()
        self.planner = MockPlanner()
        self.decider = MockDecider()
        self.pending = None
        self.active = None
        self.answers = {}
        self.failures = {}
        self.store = Store(c.database.path)
        self._default = c.model_copy(deep=True)
        self._config = self._default
        self._state: WorldState | None = None
        if reopen and self.store.query("SELECT 1 FROM runs LIMIT 1"):
            self._state, self._config = self.store.load()
            check(self._state, self._config.simulation.physiology)

    @property
    def state(self) -> WorldState:
        with self.lock:
            if not self._state:
                raise Conflict("请先创建世界")
            return self._state.model_copy(deep=True)

    @property
    def limit(self) -> int:
        return self._config.simulation.end

    def recall(self, owner, peer, minute=None):
        """Trusted local adapter. The caller supplies an owner-scoped reference."""
        with self.lock:
            s = self.state
            if not s.social or owner not in s.routines:
                raise Conflict("无个人记忆")
            t = s.current_time if minute is None else min(minute, s.current_time)
            records = memory.MemoryStore(self.store, s).recent(
                owner, t, "peer", [peer], 8
            )
            result = []
            for _, view in records:
                if (
                    len(memory.compact([*result, view]))
                    > self._config.simulation.social.memory_chars
                ):
                    break
                result.append(view)
            return result

    def execute(self, command: str, **args) -> list[Record]:
        with self.lock:
            token = object()
            signature = (command, args)
            switching = command in ("create", "restore")
            if (
                self.pending
                and not switching
                and command not in ("pause", "resume")
                and (
                    self.active
                    or signature != self.pending
                    or self._state.simulation_status == "paused"
                )
            ):
                logging.getLogger(__name__).warning("批次未提交，拒绝命令 %s", command)
                raise Conflict("批次未提交，请恢复后重试原命令")
            previous = parent = None
            c = self._config
            if command == "create":
                c = self._default
                s = create(c)
            elif command == "restore":
                parent = args.get("snapshot_id")
                if parent == "latest":
                    source = args.get("source_run") or (
                        self._state.run_id if self._state else None
                    )
                    if not source:
                        raise Conflict("请指定 --source-run 或快照 ID")
                    saves = self.store.snapshots(source)
                    if not saves:
                        raise KeyError("没有存档")
                    parent = saves[0]["snapshot_id"]
                if not parent:
                    raise ValueError("缺少存档编号")
                s, c = self.store.load(parent)
                if args.get("source_run") and s.run_id != args["source_run"]:
                    raise Conflict("来源运行不匹配")
                check(s, c.simulation.physiology)
                s.run_id = uuid4().hex
            else:
                s = self.state
                previous = s.run_id, s.world_version
            d = Draft(s, c)
            d.memory = memory.MemoryStore(self.store, s)
            status = s.simulation_status
            if s.routines and command in (
                "move",
                "acquire",
                "release",
                "grant",
                "revoke",
            ):
                raise Conflict("即时调试命令仅用于独立场景")

            def ask(kind, contexts):
                responses = {}
                missing = {}
                for a, ctx in contexts.items():
                    key = (kind, a, s.current_time)
                    if key in self.answers:
                        responses[a] = deepcopy(self.answers[key])
                    else:
                        missing[a] = ctx.model_copy(deep=True)
                for a in sorted(contexts):
                    if s.social:
                        memory.measure(d, a, contexts[a])
                    failures = self.failures.get((kind, a, s.current_time), 0)
                    if failures:
                        d.note(a, "provider_failure", provider=kind, count=failures)
                if not missing:
                    return responses
                self.pending = signature
                self.active = token
                provider = (
                    self.planner.plan_day if kind == "plan" else self.decider.decide
                )
                failure = None
                self.lock.release()
                try:
                    if len(missing) == 1:
                        a, ctx = next(iter(missing.items()))
                        responses[a] = provider(ctx)
                    else:
                        with ThreadPoolExecutor(max_workers=4) as pool:
                            futures = {
                                pool.submit(provider, ctx): a
                                for a, ctx in missing.items()
                            }
                            for future in as_completed(futures):
                                try:
                                    responses[futures[future]] = future.result()
                                except (Exception, asyncio.CancelledError) as exc:  # noqa: BLE001 - isolate provider failures
                                    failure = exc
                except (Exception, asyncio.CancelledError) as exc:  # noqa: BLE001 - isolate provider failures
                    failure = exc
                finally:
                    self.lock.acquire()
                    if self.active == token:
                        self.active = None
                if (
                    self._state.run_id != s.run_id
                    or previous[1] != self._state.world_version
                ):
                    raise Conflict("批次响应已失效")
                if kind == "plan":
                    for a, response in responses.items():
                        try:
                            responses[a] = life.validate_plan(s, contexts[a], response)
                        except ValueError:
                            raise Conflict("无效日计划，请重试原命令") from None
                for a, response in responses.items():
                    self.answers[kind, a, s.current_time] = deepcopy(response)
                if failure:
                    for a in missing.keys() - responses.keys():
                        key = (kind, a, s.current_time)
                        self.failures[key] = self.failures.get(key, 0) + 1
                    raise Conflict("离线提供者失败，请重试原命令") from None
                return responses

            d.ask = ask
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
            elif command in ("life", "social"):
                if (
                    s.routines
                    or any(p.runtime.is_busy for p in s.residents.values())
                    or any(x.holders for x in s.resources.values())
                ):
                    raise Conflict("需要空闲世界")
                actors = args.get("actors", list(s.residents))
                if not actors or not set(actors) <= s.residents.keys():
                    raise Conflict("无效居民")
                seed = d.cfg.habit_seed
                rng = Random(f"{s.seed if seed is None else seed}/habit")
                habits = {}
                for profile in c.residents:
                    draw = rng.choice(["work", "chore"])
                    habits[profile.identity.resident_id] = profile.habit or draw
                s.routines = {a: Routine(habit=habits[a]) for a in sorted(actors)}
                if command == "social":
                    if s.permissions or s.admissions:
                        raise Conflict("社交模式禁止调试授权")
                    s.social = Social()
                d.emit("LIFE_STARTED", control=True)
                life.boundary(d, ask)
            elif command == "remind":
                if args["actor"] not in s.routines or args["minute"] <= s.current_time:
                    raise Conflict("无效测试提醒")
                d.tasks.add(life.REMINDER, args["minute"], 2, actor_id=args["actor"])
                s.task_sequence = d.tasks.sequence
                d.emit("CONTROL_UPDATED", control=True)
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
            elif command in ("grant", "revoke"):
                owner, guest = args["owner"], args["guest"]
                room = s.position(owner).location_id
                if (
                    not room
                    or s.rooms[room].owner_id != owner
                    or guest not in s.residents
                    or guest == owner
                ):
                    raise Conflict("无效授权")
                guests = s.permissions.setdefault(room, {})
                if command == "revoke":
                    if not guests.pop(guest, None):
                        raise Conflict("无待用许可")
                    d.emit("ACCESS_REVOKED", control=True)
                elif guest in guests or guest in s.admissions:
                    raise Conflict("重复授权")
                else:
                    ttl = args.get("ttl", 15)
                    if type(ttl) != int or ttl <= 0:
                        raise Conflict("无效期限")
                    guests[guest] = Permit(
                        owner=owner,
                        guest=guest,
                        room=room,
                        source="engine_test",
                        issued=s.current_time,
                        expires=s.current_time + ttl,
                    )
                    d.emit("ACCESS_GRANTED", control=True)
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
            check(s, c.simulation.physiology)
            self.store.commit(s, c, d.events, d.saves, previous, parent, d.audit)
            if switching or signature == self.pending or command in ("pause", "resume"):
                self.failures.clear()
                self.answers.clear()
                self.pending = self.active = None
            self._state, self._config = s, c
            return d.events
