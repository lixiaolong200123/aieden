"""Offline by default. The smoke CLI installs the restricted adapter."""

import asyncio
import json
from dataclasses import dataclass, field
from time import sleep

from . import life
from .config import LLM
from .core import Conflict
from .ledger import Ledger, charge
from .memory import compact
from .models import DayPlan
from .models import dispatch as _dispatch
from .projection import Projection, digest, project


@dataclass(frozen=True)
class Request:
    logical: str
    context: str
    execution: str
    run: str
    day: int
    view: Projection
    body: dict | None = None
    limits: tuple = ()


@dataclass(frozen=True)
class Fixture:
    """Synthetic receipt. Delay is simulated in milliseconds."""

    data: dict | None = None
    usage: tuple[int, int] | None = None
    delay: int = 0
    status: str = "ok"
    _binding: tuple | None = field(
        init=False, default_factory=_dispatch.get, repr=False
    )


class Gateway:
    def __init__(self, path, settings):
        self.policy = LLM.model_validate(settings.model_dump())
        self.ledger = Ledger(path, self.policy)
        self.fixture = None
        self.adapter = None
        self.smoke_replay = False

    def prepare(self, s, a, c, kind, version, command, start, memory_limit):
        p = self.policy
        flash = (
            (self.adapter is not None or self.smoke_replay)
            and not getattr(self, "local_only", False)
            and a == "A01"
            and kind == "decide"
        )
        view = project(s, a, c, p.request_chars, memory_limit, personal=flash)
        body = None
        extra = []
        if flash:
            from .deepseek import build, metadata

            body = build(view, c)
            extra = [metadata(body)]
        logical = digest([kind, a, c.minute, c.version])
        context = digest(
            [view.semantic, p.model, p.prompt, p.temperature, p.max_output, *extra]
        )
        execution = digest(
            [
                logical,
                context,
                s.run_id,
                s.branch_id,
                version,
                command,
                p.provider,
                p.source,
                self.adapter.stage.policy.synthetic if body and self.adapter else None,
            ]
        )
        return Request(
            logical,
            context,
            execution,
            s.run_id,
            (c.minute - start) // 1440,
            view,
            body,
            (p.request_chars, memory_limit),
        )

    def validate(self, s, c, kind, r, data):
        if not isinstance(data, dict):
            raise Conflict("无效输出")
        result = r.view.decode(c, data)
        return life.validate_plan(s, c, result) if kind == "plan" else result

    def invoke(self, s, c, kind, r, mock, current, lock):
        p = self.policy
        ledger = self.ledger
        cached = ledger.lookup(r)
        if cached:
            try:
                data = json.loads(cached["response"])
                answer = self.validate(s, c, kind, r, data)
            except (ValueError, TypeError, KeyError):
                raise Conflict("历史响应不合法") from None
            if p.provider == "replay" and cached["mode"] != "replay":
                attempt = ledger.reserve(
                    r,
                    source_attempt=cached["attempt"],
                    live=cached["mode"] == "live_flash",
                )
                ledger.finish(attempt, "completed", response=compact(data))
            else:
                attempt = cached["attempt"]
            return answer, attempt
        if p.provider == "replay":
            raise Conflict("回放缺失")
        for retry in range(p.retries + 1):
            if not current():
                raise Conflict("批次响应已失效")
            attempt = ledger.reserve(
                r,
                live=r.body is not None and not self.adapter.stage.policy.synthetic,
                attempt_id=getattr(self.adapter, "decision_key", None)
                if r.body
                else None,
            )
            stamp = (r.execution, r.context, attempt)
            usage = None
            if r.body is not None:
                try:
                    data = self.adapter.dispatch(attempt, r, s, c, kind, r.limits)
                except Conflict:
                    ledger.finish(attempt, "error")
                    raise
            elif p.provider == "fixture":
                if self.fixture is None:
                    ledger.finish(attempt, "unsent")
                    raise Conflict("缺少离线夹具")
                try:
                    token = _dispatch.set(stamp)
                    try:
                        receipt = self.fixture(r.view.payload)
                    finally:
                        _dispatch.reset(token)
                    if not isinstance(receipt, Fixture):
                        raise TypeError
                    if receipt._binding != stamp:
                        ledger.finish(attempt, "mismatch")
                        raise Conflict("响应错配")
                    if receipt.status == "unsent":
                        ledger.finish(attempt, "unsent")
                        if retry < p.retries:
                            continue
                        raise Conflict("未发送")
                    if receipt.usage is not None:
                        charge(*receipt.usage)
                        usage = receipt.usage
                    sleep(min(receipt.delay, p.timeout_ms) / 1000)
                    if receipt.delay > p.timeout_ms or receipt.status == "timeout":
                        ledger.finish(attempt, "timeout", usage)
                        if usage is not None and retry < p.retries:
                            continue
                        raise Conflict("超时")
                    if usage is None or receipt.status != "ok":
                        raise ValueError
                    data = receipt.data
                except (Exception, asyncio.CancelledError):  # noqa: BLE001 - never expose provider details
                    ledger.finish(attempt, "error", usage)
                    raise Conflict("离线夹具异常或用量待核对") from None
            else:
                personal = c.model_copy(deep=True)
                if kind == "decide":
                    personal.decision_id += "|" + attempt
                try:
                    token = _dispatch.set(stamp)
                    try:
                        raw = mock(personal)
                    finally:
                        _dispatch.reset(token)
                except (Exception, asyncio.CancelledError):  # noqa: BLE001 - never expose provider details
                    ledger.finish(attempt, "error")
                    raise Conflict("离线提供者失败") from None
                try:
                    if kind == "plan" and (
                        not isinstance(raw, DayPlan) or raw._binding != stamp
                    ):
                        raise Conflict("日计划错配")
                    data = r.view.encode(personal, raw)
                except (ValueError, TypeError, AttributeError):
                    returned = (
                        raw.get("decision_id")
                        if isinstance(raw, dict)
                        else getattr(raw, "decision_id", None)
                    )
                    mismatch = (
                        kind == "decide"
                        and isinstance(returned, str)
                        and returned != personal.decision_id
                    )
                    ledger.finish(attempt, "mismatch" if mismatch else "invalid")
                    if (
                        kind == "plan"
                        or mismatch
                        and returned.split("|")[0] == c.decision_id
                    ):
                        raise Conflict("响应错配或计划无效") from None
                    # Preserve legacy Mock's explicit invalid/technical outcome.
                    return None, None
            try:
                answer = self.validate(s, c, kind, r, data)
            except (ValueError, TypeError, AttributeError):
                ledger.finish(attempt, "invalid", usage)
                if r.body is None and p.provider == "mock" and kind == "decide":
                    return None, None
                raise Conflict("无效模型输出") from None
            # A control commit cannot interleave validity and completion.
            with lock:
                if not current():
                    ledger.finish(attempt, "expired", usage)
                    raise Conflict("批次响应已失效")
                if not ledger.finish(attempt, "completed", usage, compact(data)):
                    raise Conflict("重复响应")
            return answer, attempt
        raise Conflict("重试耗尽")
