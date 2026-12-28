"""Only the network boundary. Persist a typed receipt, never the HTTP payload."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
from eden import deepseek
from eden.memory import compact
from eden.p34a_budget import Adapter
from eden.p34b2b.budget import estimate, normalize
from eden.pilot import Pilot, require
from eden.projection import digest

from tools.eden_target_branch import fixtures


def facts(status, raw, secret, count):
    if status != 200:
        return {"error": "http", "status": status}
    try:
        p = deepseek.strict(raw.decode("utf-8"))
        require(secret.encode() not in raw and secret not in compact(p))
        if p.get("model") != deepseek.MODEL:
            return {"error": "model"}
        usage, missing = normalize(p["usage"])
    except (KeyError, ValueError, TypeError, AttributeError, RuntimeError):
        return {"error": "unknown_usage"}
    # Store only integer usage fields and irreversible references. Even invalid picks cost money.
    data = {
        "usage": {
            k: usage[k]
            for k in (
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "prompt_cache_hit_tokens",
                "prompt_cache_miss_tokens",
            )
        },
        "fallback": missing,
        "receipt": digest(p),
    }
    try:
        require(
            p["object"] == "chat.completion"
            and "error" not in p
            and isinstance(p["id"], str)
            and p["id"].strip()
            and type(p["created"]) is int
            and p["created"] > 0
            and isinstance(p["system_fingerprint"], str)
            and type(p["choices"][0]["index"]) is int
            and p["choices"][0]["index"] == 0
            and usage["completion_tokens"] > 0
        )
        data["id_hash"] = digest(p["id"])
        data["pick"] = deepseek.parse(p, count)["pick"]
    except (KeyError, ValueError, TypeError, IndexError, AttributeError):
        data["error"] = "invalid_receipt"
    return data


def exchange(log, key, row, body):
    synthetic = log.case != "live"
    from eden.p33br_budget import today

    from .runner import authority

    require(
        log.plan and digest(log.plan) == log.binding and (key, row, body) in log.plan
    )
    require(
        key in log.pending
        and key not in log.consumed
        and estimate(body) == row["quote"]
    )
    date = today()
    secret = None if synthetic else authority(log)
    require(synthetic == (secret is None))

    def mock(req):
        require(
            synthetic
            and req.content == compact(body).encode()
            and str(req.url) == deepseek.URL
        )
        status, raw = fixtures.exchange(log.case, row, log.sent)
        return httpx.Response(status, content=raw.encode(), request=req)

    def sent(k):
        require(k == key and estimate(body) == row["quote"] and today() == date)
        log.consume(key, row)

    stage = SimpleNamespace(
        policy=SimpleNamespace(synthetic=synthetic),
        total_timeout=60,
        current_terms=lambda: (
            today() == date
            and deepseek.CONNECT == 4
            and deepseek.OUTPUT == 256
            and deepseek.MODEL == row["quote"]["model"]
        ),
        sent=sent,
    )
    adapter = Adapter(stage, secret, handler=mock)
    adapter.quotes[key] = row["quote"]
    adapter.details[key] = {}
    log.integrity()
    try:
        status, raw = asyncio.run(Pilot.exchange(adapter, key, body))
        data = facts(status, raw, adapter.secret, len(row["menu"]))
    except (httpx.TimeoutException, TimeoutError):
        data = {"error": "timeout"}
    except Exception:
        if key not in log.consumed:
            raise
        data = {"error": "transport"}
    finally:
        adapter.secret = None
    require(key in log.consumed)
    return [key, datetime.now(UTC).isoformat(), data]
