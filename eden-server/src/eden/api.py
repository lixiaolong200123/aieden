import asyncio
import logging
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from typing import Annotated

from fastapi import APIRouter, FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field, PositiveInt
from starlette.exceptions import HTTPException

from .config import Config
from .core import Conflict
from .engine import Engine
from .models import Model, Record, Resource, Room
from .protocol import (
    ActivityRecord,
    Error,
    Failure,
    Person,
    Snapshot,
    Time,
    clock,
    header,
    public_record,
    snapshot,
    sync,
    update,
)


class Advance(Model):
    minutes: PositiveInt


class Speed(Model):
    speed: Annotated[float, Field(gt=0, le=1440)]


class Move(Model):
    actors: Annotated[list[str], Field(min_length=1)]
    room: str


class Acquire(Model):
    actors: Annotated[list[str], Field(min_length=1)]
    resource: str
    duration: Annotated[int, Field(gt=0, lt=2**52)]


class Release(Model):
    actor: str
    resource: str


class Save(Model):
    snapshot_id: str
    run_id: str
    minute: int
    sequence: int
    created_at: str


class Controller:
    def __init__(self, c: Config):
        self.engine = Engine(c, reopen=True)
        self.clients: set[asyncio.Queue] = set()
        self.changed = asyncio.Event()
        self.reset()
        self.cursor = None

    def reset(self) -> None:
        self.last = time.monotonic()
        self.credit = 0.0
        self.changed.set()

    def command(self, cmd: str, **args) -> Snapshot:
        events = self.engine.execute(cmd, **args)
        return self.publish(cmd, events)

    async def advance(self, cmd, **args):
        if not self.engine.state.routines:
            return self.command(cmd, **args)
        # Leave the event loop available to pause or switch runs during a provider call.
        run = self.engine.state.run_id
        events = await asyncio.to_thread(self.engine.execute, cmd, **args)
        s = self.engine.state
        self.last = time.monotonic()
        if run != s.run_id or events[-1].world_version != s.world_version:
            return snapshot(s)
        result = self.publish(cmd, events)
        self.changed.set()
        return result

    def publish(self, cmd, events):
        s = self.engine.state
        view = snapshot(s)
        if cmd in ("create", "restore", "start", "pause", "resume", "speed"):
            self.reset()
        if self.clients:
            messages = [update(s, e) for e in events]
            messages.append(
                sync(
                    s,
                    "TIME_SYNC" if cmd in ("advance", "step") else "SIMULATION_STATUS",
                )
            )
            for q in self.clients:
                if (
                    cmd in ("create", "restore")
                    or self.cursor != (s.run_id, events[0].sequence_number - 1)
                    or q.qsize() + len(messages) > q.maxsize
                ):
                    while not q.empty():
                        q.get_nowait()
                    q.put_nowait(view)
                else:
                    for m in messages:
                        q.put_nowait(m)
        self.cursor = (s.run_id, s.event_sequence)
        return view

    async def run(self) -> None:
        while True:
            self.changed.clear()
            try:
                s = self.engine.state
                if s.simulation_status != "running":
                    await self.changed.wait()
                    continue
                pending = self.engine.pending
                if (
                    pending
                    and not self.engine.active
                    and pending[0] in ("step", "advance")
                ):
                    await self.advance(pending[0], **pending[1])
                    self.reset()
                    continue
                now = time.monotonic()
                self.credit += (now - self.last) * s.speed
                self.last = now
                if self.credit >= 1:
                    n = min(int(self.credit), self.engine.limit - s.current_time)
                    await self.advance("advance", minutes=n)
                    self.credit -= n
                    await asyncio.sleep(0)
                else:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(
                            self.changed.wait(), (1 - self.credit) / s.speed
                        )
            except Conflict:
                await self.changed.wait()
            except sqlite3.Error:
                logging.getLogger(__name__).exception("自动推进未提交")
                await asyncio.sleep(1)


def app_for(c: Config) -> FastAPI:
    ctrl = Controller(c)
    engine = ctrl.engine

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(ctrl.run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Project Eden", version="1.0", lifespan=lifespan)
    router = APIRouter(
        prefix="/api/v1", responses={i: {"model": Error} for i in (404, 409, 422, 503)}
    )

    def error(status: int, detail: str) -> JSONResponse:
        return JSONResponse(
            Error(code=f"EDEN_{status}", detail=detail).model_dump(), status_code=status
        )

    @app.exception_handler(HTTPException)
    async def http_error(_, exc):
        return error(exc.status_code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def invalid(_, exc):
        return error(422, " | ".join(f"{e['loc']} {e['msg']}" for e in exc.errors()))

    @app.exception_handler(KeyError)
    async def missing(_, exc):
        return error(404, f"未找到 {exc}")

    @app.exception_handler(Conflict)
    async def conflict(_, exc):
        return error(409, str(exc))

    @app.exception_handler(sqlite3.Error)
    async def storage(_, exc):
        return error(503, "数据库不可用")

    @router.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.post("/world/create", status_code=201)
    async def create() -> Snapshot:
        return ctrl.command("create")

    @router.get("/world/state")
    async def state() -> Snapshot:
        return snapshot(engine.state)

    @router.get("/world/time")
    async def current() -> Time:
        return clock(engine.state)

    def register(name: str) -> None:
        async def action() -> Snapshot:
            if name == "step":
                return await ctrl.advance(name)
            return ctrl.command(name)

        router.add_api_route("/simulation/" + name, action, methods=["POST"], name=name)

    for name in ("start", "pause", "resume", "step"):
        register(name)

    @router.post("/simulation/advance")
    async def advance(body: Advance) -> Snapshot:
        return await ctrl.advance("advance", **body.model_dump())

    @router.post("/simulation/speed")
    async def speed(body: Speed) -> Snapshot:
        return ctrl.command("speed", **body.model_dump())

    @router.get("/residents")
    async def people() -> list[Person]:
        return list(snapshot(engine.state).payload.residents.values())

    @router.get("/residents/{resident_id}")
    async def person(resident_id: str) -> Person:
        return snapshot(engine.state).payload.residents[resident_id]

    @router.get("/rooms")
    async def rooms() -> list[Room]:
        return list(engine.state.rooms.values())

    @router.get("/rooms/{room_id}")
    async def room(room_id: str) -> Room:
        return engine.state.rooms[room_id]

    @router.get("/resources")
    async def resources() -> list[Resource]:
        return list(engine.state.resources.values())

    @router.get("/events")
    async def events(
        run_id: str | None = None,
        start: int = Query(0, ge=0, lt=2**63),
        end: int = Query(2**63 - 1, ge=0, lt=2**63),
        limit: int = Query(100, ge=1, le=1000),
        offset: int = Query(0, ge=0, lt=2**63),
    ) -> list[ActivityRecord | Record]:
        if end < start:
            raise HTTPException(422, "时间范围无效")
        rid = run_id or engine.state.run_id
        if not engine.store.query("SELECT 1 FROM runs WHERE run_id=?", (rid,)):
            raise KeyError(rid)
        return [
            public_record(e)
            for e in engine.store.history(rid, start, end, limit, offset)
        ]

    @router.post("/snapshots", status_code=201)
    async def save() -> Save:
        view = ctrl.command("snapshot")
        return Save(**engine.store.snapshots(view.run_id)[0])

    @router.get("/snapshots")
    async def saves(run_id: str | None = None) -> list[Save]:
        return [Save(**r) for r in engine.store.snapshots(run_id)]

    @router.post("/snapshots/{snapshot_id}/restore")
    async def restore(snapshot_id: str) -> Snapshot:
        return ctrl.command("restore", snapshot_id=snapshot_id)

    if c.server.debug:

        @router.post("/debug/move")
        async def move(body: Move) -> Snapshot:
            return ctrl.command("move", **body.model_dump())

        @router.post("/debug/resource/acquire")
        async def acquire(body: Acquire) -> Snapshot:
            return ctrl.command("acquire", **body.model_dump())

        @router.post("/debug/resource/release")
        async def release(body: Release) -> Snapshot:
            return ctrl.command("release", **body.model_dump())

    app.include_router(router)

    @app.websocket("/ws/v1/world")
    async def observe(ws: WebSocket) -> None:
        await ws.accept()
        q = asyncio.Queue(maxsize=c.server.queue_limit)
        try:
            initial = snapshot(engine.state)
            if not ctrl.clients:
                ctrl.cursor = (initial.run_id, initial.sequence)
            q.put_nowait(initial)
        except Conflict:
            await ws.close(code=1013, reason="Create world first")
            return
        ctrl.clients.add(q)

        async def send() -> None:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), c.server.heartbeat_seconds)
                except TimeoutError:
                    msg = sync(engine.state, "HEARTBEAT")
                await ws.send_text(msg.model_dump_json())

        task = asyncio.create_task(send())
        try:
            while True:
                request = await ws.receive()
                if request["type"] == "websocket.disconnect":
                    break
                if not q.full():
                    q.put_nowait(
                        Failure(
                            **header(engine.state),
                            payload=Error(code="READ_ONLY", detail="请重连获取快照"),
                        )
                    )
        except WebSocketDisconnect:
            pass
        finally:
            ctrl.clients.discard(q)
            task.cancel()
            with suppress(asyncio.CancelledError, WebSocketDisconnect, OSError):
                await task

    return app
