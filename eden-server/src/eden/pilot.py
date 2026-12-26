"""One fixed probe and one decision. No provider registration or service route."""

import asyncio
import json
import time
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import httpx

from . import deepseek as ds
from .core import Conflict
from .engine import Engine
from .flash_budget import BJ, MODEL, RATES, VERSION, Policy, Stage, estimate
from .memory import compact
from .projection import digest, project
from .smoke import PRIVATE, A, prepare, trace

CHECKED = "2026-12-25"
TARGET = 100_000
PHASE = "eden-flash-p32"
KEYS = ("T1", "T2")
PROBE = {
    "model": MODEL,
    "thinking": {"type": "disabled"},
    "response_format": {"type": "json_object"},
    "stream": False,
    "max_tokens": 32,
    "messages": [
        {
            "role": "user",
            "content": '只输出一个 JSON 对象，格式为 {"ok":true}，不要附加其他字段。',
        }
    ],
}
AUDITED = "00354226c79a43d8421aed4b52b6492f1f1b528c1d41f06d357b3632bcf95acc"


def require(condition):
    if not condition:
        raise Conflict("试验条件不符")


def fresh():
    return (
        str(datetime.now(BJ).date()) == CHECKED
        and MODEL == "deepseek-flash"
        and RATES["peak"] == (4, 200, 800)
        and VERSION == "flash-2026-12-24/V4.1-Flash-1214/exact-v1"
        and ds.URL == "https://api.deepseek.com/chat/completions"
    )


def quote(body):
    wire = compact(body).encode()
    # Estimate only. Include the whole envelope and escaping, double, then
    # allow another 1024 units for role separators and server-side templates.
    units = 2 * len(wire) + 1024
    output = body["max_tokens"]
    return {
        "model": MODEL,
        "sha256": sha256(wire).hexdigest(),
        "wire_bytes": len(wire),
        "input_estimate": units,
        "output_limit": output,
        "estimated_cost": estimate(units, output),
        "verified_upper_bound": ds.trusted_bound(),
        "rate_version": VERSION,
    }


def preview(engine):
    # Stop at the gateway, before allocating an attempt or committing the step.
    class Captured(Exception):
        pass

    requests = []

    def capture(world, context, kind, request, *args):
        if request.body:
            requests.append(request)
        raise Captured

    gateway = engine.gateway
    gateway.smoke_replay = True
    try:
        with patch.object(gateway, "invoke", capture):
            engine.execute("step")
    except Captured:
        pass
    finally:
        gateway.smoke_replay = False
    (request,) = requests
    data = json.loads(request.view.payload)["data"]
    require(
        engine.state.current_time == 421
        and data["minute"] == 422
        and len(data["options"]["accept"]) == 2
        and len({v["peer"] for _, v in data["options"]["accept"]}) == 2
        and not any(
            s in request.view.payload
            for s in ("A01", "A02", "A03", "BEDROOM_", PRIVATE)
        )
        and quote(request.body)["sha256"] == AUDITED
    )
    return request


class PilotStage(Stage):
    def authorize(self, quotes):
        require(
            set(quotes) == set(KEYS)
            and quotes["T1"] == quote(PROBE)
            and quotes["T2"]["sha256"] == AUDITED
            and quotes["T2"]["output_limit"] == 256
            and quotes["T1"]["output_limit"] == 32
        )
        self.quotes = quotes
        self.scope = digest(
            [
                PHASE,
                self.policy.experiment,
                KEYS,
                quotes,
                TARGET,
                VERSION,
                RATES,
                CHECKED,
            ]
        )
        with self.write() as db:
            total = sum(q["estimated_cost"] for q in quotes.values())
            require(total <= TARGET and not self.report(total, slots=2)["blocked"])
            db.execute(
                "CREATE TABLE pilot(scope TEXT, initialized TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute("INSERT INTO pilot(scope) VALUES(?)", (self.scope,))
            for key, q in quotes.items():
                self._hold(
                    key, q["input_estimate"], q["output_limit"], q, datetime.now(BJ)
                )

    def _dispatch_blocks(self, row):
        key = row["attempt"]
        reasons = self.report(0, slots=0, exclude=KEYS if key == "T1" else ("T2",))[
            "block_reasons"
        ]
        pair = {
            r["attempt"]: r
            for r in self.db.execute(
                "SELECT * FROM charges WHERE experiment=?", (self.policy.experiment,)
            )
        }
        if not self.policy.synthetic and not fresh():
            reasons.append("expired")
        if (
            set(pair) != set(KEYS)
            or key not in KEYS
            or self.db.execute("SELECT scope FROM pilot").fetchone()[0]
            != digest(
                [
                    PHASE,
                    self.policy.experiment,
                    KEYS,
                    self.quotes,
                    TARGET,
                    VERSION,
                    RATES,
                    CHECKED,
                ]
            )
            or any(
                r["metadata"] != compact(self.quotes[k])
                or r["reserved"] != self.quotes[k]["estimated_cost"]
                or r["output_bound"] != self.quotes[k]["output_limit"]
                or r["input_bound"] != self.quotes[k]["input_estimate"]
                for k, r in pair.items()
            )
            or pair["T2"]["status"] != "reserved"
            or key == "T2"
            and (
                not pair["T1"]["valid"]
                or pair["T1"]["status"] != "estimated"
                or pair["T1"]["cost"] + pair["T2"]["reserved"] > TARGET
            )
        ):
            reasons.append("scope")
        return reasons

    def check_clear(self):
        # The second hold is non-dispatchable until T1 is valid.
        require(not self.report(0, slots=0, exclude=("T2",))["blocked"])


class Pilot:
    decision_key = "T2"

    def __init__(self, folder):
        self.cfg, self.engine = prepare(folder, "dual", 1)
        self.request = preview(self.engine)
        self.origin = self.engine.state
        self.quotes = {"T1": quote(PROBE), "T2": quote(self.request.body)}
        require(
            self.quotes["T1"]["sha256"]
            == "ff99c965e39a942161e019d224623956b341d0fda7047d5a112a72f54646499b"
        )
        self.details = {k: {} for k in KEYS}
        self.transports = []
        self.outbound = []
        self.observation = None
        self.replay = None
        self.stop = "预检"
        self.adopted = 0

    async def exchange(self, key, body):
        require(quote(body) == self.quotes[key])
        if self.stage.policy.synthetic:
            require(type(self.transport) is httpx.MockTransport)
            transport = self.transport
        else:
            require(getattr(self.stage, "current_terms", fresh)())
            transport = self.transport()
            require(type(transport) is httpx.AsyncHTTPTransport)
        total = getattr(self.stage, "total_timeout", ds.TOTAL)
        async with (
            asyncio.timeout(total),
            httpx.AsyncClient(
                transport=transport,
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(total, connect=ds.CONNECT),
            ) as client,
        ):
            req = client.build_request(
                "POST",
                ds.URL,
                content=compact(body).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + self.secret,
                },
            )
            require(sha256(req.content).hexdigest() == self.quotes[key]["sha256"])
            self.stage.sent(key)
            self.transports.append(key)
            if type(transport) is httpx.AsyncHTTPTransport:
                self.outbound.append(key)
            response = await transport.handle_async_request(req)
            if hasattr(self.stage, "total_timeout"):
                self.details[key]["http"] = response.status_code
            try:
                try:
                    require(response.request is req)
                except RuntimeError:
                    response.request = req
                raw = await response.aread()
                require(response.request is req)
                return response.status_code, raw
            finally:
                await response.aclose()

    def send(self, key, body):
        require(key not in self.transports)
        detail = self.details[key]
        start = time.monotonic()
        packet = {}
        reason = "failure"
        leaked = False
        try:
            status, raw = asyncio.run(self.exchange(key, body))
            detail["http"] = status
            reason = "malformed"
            packet = ds.strict(raw.decode("utf-8"))
            leaked = (
                self.secret.encode() in raw
                or self.secret in compact(packet)
                or self.secret in str(packet.get("model"))
            )
            reason = f"http_{status}"
        except (TimeoutError, httpx.TimeoutException) as exc:
            if hasattr(self.stage, "total_timeout"):
                detail["error_class"] = next(
                    (
                        name
                        for kind, name in (
                            (httpx.ConnectTimeout, "connect"),
                            (httpx.PoolTimeout, "pool"),
                            (httpx.WriteTimeout, "write"),
                            (httpx.ReadTimeout, "read"),
                            (TimeoutError, "total"),
                        )
                        if isinstance(exc, kind)
                    ),
                    "timeout_unknown",
                )
            reason = "timeout"
        except (KeyboardInterrupt, asyncio.CancelledError):
            reason = "cancelled"
        except httpx.TransportError:
            reason = "transport"
        except Exception:  # noqa: BLE001 - discard untrusted provider text
            packet = {}
        finally:
            detail["latency_ms"] = round((time.monotonic() - start) * 1000, 3)
        if hasattr(self.stage, "total_timeout"):
            detail.setdefault("error_class", None if reason == "http_200" else reason)
        if key not in self.transports:
            self.stage.unsent(key)
            self.stop = key + " 派发前阻断"
            raise Conflict(self.stop)
        model = packet.get("model")
        detail["response_model"] = (
            MODEL
            if model == MODEL
            else (
                "sha256:" + sha256(str(model).encode(errors="replace")).hexdigest()[:16]
                if model is not None
                else None
            )
        )
        self.stop = key + " " + reason + "，回执待核对"
        require(self.stage.receipt(key, packet.get("usage"), model, reason))
        self.stage.check_clear()
        self.stop = key + " " + reason + "，协议未通过"
        require(
            reason == "http_200"
            and packet.get("object") == "chat.completion"
            and isinstance(packet.get("id"), str)
            and packet["id"].strip()
            and type(packet.get("created")) is int
            and packet["created"] > 0
            and isinstance(packet.get("system_fingerprint"), str)
            and isinstance(packet["usage"].get("prompt_tokens_details"), dict)
            and "error" not in packet
            and not leaked
            and packet["usage"]["completion_tokens"] > 0
            and "prompt_cache_hit_tokens" in packet["usage"]
            and "prompt_cache_miss_tokens" in packet["usage"]
        )
        require(
            isinstance(packet.get("choices"), list)
            and len(packet["choices"]) == 1
            and type(packet["choices"][0].get("index")) is int
            and packet["choices"][0]["index"] == 0
        )
        if key == "T1":
            result = ds.content_object(packet)
            require(set(result) == {"ok"} and result["ok"] is True)
        else:
            result = ds.parse(packet, len(self.request.view.ids))
        self.stage.valid_response(key)
        return result

    def dispatch(self, key, request, world, context, kind, limits):
        require(
            key == "T2"
            and kind == "decide"
            and context.actor_id == A
            and world.current_time == context.minute == 422
            and world.seed == 1
            and set(world.residents) == {"A01", "A02", "A03"}
            and world.run_id == request.run == self.request.run
            and request.logical == self.request.logical
            and self.engine.state == self.origin
            and request.context == self.request.context
            and request.limits == self.request.limits
        )
        view = project(world, A, context, *limits, personal=True)
        require(
            view == request.view == self.request.view
            and request.body == ds.build(view, context)
        )
        result = self.send(key, request.body)
        view.decode(context, result)
        self.pick = result["pick"]
        self.stop = "T2 已通过协议，未确认采纳"
        return result

    def execute(self, path, secret, transport):
        require(type(transport) is httpx.MockTransport)
        stage = PilotStage(path, Policy(uuid4().hex, TARGET, 2))
        stage.authorize(self.quotes)
        self.run_authorized(stage, secret, transport)

    def run_authorized(self, stage, secret, transport):
        self.transport = transport
        self.secret = secret
        self.stage = stage
        e = self.engine
        try:
            self.send("T1", PROBE)
            self.stop = "T1 通过，T2 阻断"
            require(
                e.state == self.origin and quote(self.request.body) == self.quotes["T2"]
            )
            e.gateway.adapter = self
            before = e.state
            events = e.execute("step")
            self.adopted = e.store.query(
                "select count(*) n from adoptions where adopted_attempt_id='T2'"
            )[0]["n"]
            require(self.adopted == 1 and e.state.current_time == 422)
            self.stop = "已采纳，回放未通过"
            self.observation = observe(self.request, self.pick, before, e, events)
            self.replay = replay(self.cfg, e)
            self.stop = "T2 已采纳并回放，停止"
        except (Exception, KeyboardInterrupt, asyncio.CancelledError):  # noqa: BLE001 - emit only the last safe checkpoint
            self.stop += "，停止"
        finally:
            self.secret = None
            e.gateway.adapter = None
            for key in KEYS:
                self.stage.unsent(key)


def observe(request, pick, before, engine, events):
    after = engine.state
    social = []
    for row in engine.store.query(
        """SELECT kind,body FROM private_log WHERE run_id=? AND minute=? AND owner_id=?
           AND kind IN ('meeting','proposal') ORDER BY ordinal""",
        (after.run_id, after.current_time, A),
    ):
        body = json.loads(row["body"])
        social.append(
            {"kind": row["kind"], "status": body.get("status"), "due": body.get("due")}
        )
    data = json.loads(request.view.payload)["data"]
    options = {}
    for action, group in data["options"].items():
        for i, row in group:
            item = row.get("item") or [None, None]
            options[str(i)] = {
                "action": action,
                "peer": row.get("peer"),
                "activity": row.get("activity", item[0]),
                "place": row.get("room", item[1]),
            }

    def snapshot(s):
        return {
            "minute": s.current_time,
            "activity": s.position(A).current_activity,
            "resources": sorted(k for k, v in s.resources.items() if A in v.holders),
        }

    return {
        "minute": data["minute"],
        "remaining": data["remaining"],
        "episodes": data["episodes"],
        "options": options,
        "pick": pick,
        "selected": options[str(pick)],
        "before": snapshot(before),
        "after": snapshot(after),
        "events": [x.event_type for x in events if x.actor_id in (None, A)],
        "social_events": social,
    }


@contextmanager
def offline():
    import os
    import socket

    attempts = []

    def deny(*args, **kwargs):
        attempts.append("blocked")
        raise Conflict("回放禁止调用")

    original = type(os.environ).__getitem__

    def guard(env, key):
        if key == "DEEPSEEK_API_KEY":
            deny()
        return original(env, key)

    with (
        patch.object(socket.socket, "connect", deny),
        patch.object(socket.socket, "connect_ex", deny),
        patch.object(socket.socket, "sendto", deny),
        patch.object(socket, "create_connection", deny),
        patch.object(type(os.environ), "__getitem__", guard),
        patch.object(httpx.AsyncHTTPTransport, "handle_async_request", deny),
        patch.object(ds, "credential", deny),
    ):
        yield attempts
        require(not attempts)


def replay(cfg, e):
    expected = trace(e)
    cfg.llm.provider = "replay"
    cfg.llm.source = e.state.run_id

    def deny(*args, **kwargs):
        raise Conflict("回放禁止调用提供者")

    with offline() as attempts, patch.object(Pilot, "send", deny):
        r = Engine(cfg)
        r.planner.plan_day = r.decider.decide = deny
        r.execute("create")
        r.execute("social")
        r.execute("advance", target=421)
        r.gateway.smoke_replay = True
        r.execute("step")
        actual = trace(r)
        require(expected == actual and not attempts)
        return {
            "trace": expected,
            "replayed": actual,
            "network_or_key_attempts": len(attempts),
            "hits": r.gateway.ledger.rows("select count(*) n from replay_sources")[0][
                "n"
            ],
        }


def synthetic(req):
    probe = json.loads(req.content)["max_tokens"] == 32
    n = 24 if probe else 1500
    return httpx.Response(
        200,
        json={
            "id": "offline-probe" if probe else "offline-decision",
            "object": "chat.completion",
            "created": 1,
            "system_fingerprint": "offline",
            "model": MODEL,
            "usage": {
                "prompt_tokens_details": {"cached_tokens": 0},
                "prompt_tokens": n,
                "prompt_cache_hit_tokens": 0,
                "prompt_cache_miss_tokens": n,
                "completion_tokens": 5,
                "total_tokens": n + 5,
            },
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": '{"ok":true}' if probe else '{"pick":18}',
                    },
                }
            ],
        },
    )


def dry_run():
    from .pilot_report import report

    with TemporaryDirectory() as tmp, offline() as attempts:
        p = Pilot(Path(tmp))
        p.execute(":memory:", uuid4().hex, httpx.MockTransport(synthetic))
        return report(p) | {"network_or_key_attempts": len(attempts)}
