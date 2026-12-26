import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from random import Random
from threading import RLock
from uuid import uuid4

from . import life, memory
from .config import Config
from .core import Conflict
from .decisions import MockDecider, MockPlanner
from .gateway import Gateway
from .models import Permit, Record, Routine, Social, WorldState
from .persistence import Store
from .projection import digest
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
        self.gateway = Gateway(self.store.path, c.llm)
        self.gateway.ledger.world = self.store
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

    def recall(
        self, owner, peer=None, minute=None, *, query="recent", kind=None, outcome=None
    ):
        """Trusted local query. References are always matched inside the owner's view."""
        with self.lock:
            s = self.state
            if not s.social or owner not in s.routines or peer == "":
                return []
            t = s.current_time if minute is None else min(minute, s.current_time)
            views = memory.MemoryRetriever(memory.MemoryStore(self.store, s)).query(
                owner, t, query, peer, kind, outcome
            )
            if query == "commitments":
                return views
            return memory.fit(views, self._config.simulation.social.memory_chars)[0]

    def execute(self, command: str, **args) -> list[Record]:
        with self.lock:
            token = object()
            signature = (command, args)
            switching = command in ("create", "restore")
            if (
                self.pending
                and not switching
                and command not in ("pause", "resume", "speed")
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

            adoptions = []
            flash_keys = []
            batch = None

            def ask(kind, contexts):
                nonlocal batch
                if not contexts:
                    return {}
                g = self.gateway
                if batch is None:
                    # A whole command commits atomically, including all its decision times.
                    origin = self._state.model_dump(
                        mode="json",
                        exclude={
                            "world_version",
                            "event_sequence",
                            "simulation_status",
                            "speed",
                        },
                    )
                    batch = digest([origin, signature])

                def prepare(a):
                    return g.prepare(
                        s,
                        a,
                        contexts[a],
                        kind,
                        batch,
                        signature,
                        c.simulation.start,
                        c.simulation.social.memory_chars,
                    )

                requests = {a: prepare(a) for a in contexts}
                for a in sorted(contexts):
                    if s.social:
                        memory.measure(d, a, contexts[a], requests[a].view)
                    failures = self.failures.get(requests[a].execution, 0)
                    if failures:
                        d.note(a, "provider_failure", provider=kind, count=failures)
                self.pending = signature
                self.active = token

                def current():
                    return (
                        self.active is token
                        and self._state.run_id == s.run_id
                        and previous[1] == self._state.world_version
                    )

                provider = (
                    self.planner.plan_day if kind == "plan" else self.decider.decide
                )

                def invoke(a):
                    return g.invoke(
                        s, contexts[a], kind, requests[a], provider, current, self.lock
                    )

                responses = {}
                errors = {}
                self.lock.release()
                try:
                    if hasattr(g, "invoke_batch"):
                        responses = g.invoke_batch(
                            s, contexts, kind, requests, provider, current
                        )
                    elif len(contexts) == 1:
                        a = next(iter(contexts))
                        try:
                            responses[a] = invoke(a)
                        except Conflict as exc:
                            errors[a] = exc
                    else:
                        with ThreadPoolExecutor(
                            max_workers=g.policy.concurrency
                        ) as pool:
                            jobs = {pool.submit(invoke, a): a for a in contexts}
                            for job in as_completed(jobs):
                                a = jobs[job]
                                try:
                                    responses[a] = job.result()
                                except Conflict as exc:
                                    errors[a] = exc
                finally:
                    self.lock.acquire()
                    valid = current()
                    if self.active is token:
                        self.active = None
                if not valid or any(prepare(a) != requests[a] for a in contexts):
                    raise Conflict("批次响应已失效")
                if errors:
                    for a in errors:
                        key = requests[a].execution
                        self.failures[key] = self.failures.get(key, 0) + 1
                    raise Conflict(str(errors[min(errors)])) from None
                for a, (reply, attempt) in responses.items():
                    r = requests[a]
                    if attempt:
                        if r.body and g.adapter:
                            flash_keys.append(attempt)
                        adoptions.append((batch, r.logical, r.context, attempt))
                return {a: x[0] for a, x in responses.items()}

            d.ask = ask
            d.windows = getattr(self.gateway, "windows", None)
            d.listener_choices = getattr(self.gateway, "listener_choices", False)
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
            guard = (
                self.gateway.adapter.stage.adoption(flash_keys)
                if flash_keys
                else nullcontext()
            )
            with guard:
                self.store.commit(
                    s, c, d.events, d.saves, previous, parent, d.audit, adoptions
                )
            if (
                switching
                or signature == self.pending
                or command in ("pause", "resume", "speed")
            ):
                self.failures.clear()
                self.answers.clear()
                self.pending = self.active = None
            self._state, self._config = s, c
            return d.events
