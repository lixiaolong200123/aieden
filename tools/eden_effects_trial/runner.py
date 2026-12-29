"""No resume path. All modes share dispatch, storage, validation and accounting."""

import asyncio
from types import SimpleNamespace

import httpx
from eden import deepseek
from eden.memory import compact
from eden.p34a_budget import Adapter
from eden.p34b2b.budget import estimate
from eden.pilot import Pilot, require
from eden.projection import digest

from tools.eden_target_live.transport import facts

from .ledger import Journal, stamp
from .plan import PRICES, SERVICE, L, S, design, h


def synthetic():
    bodies = {}
    for actor in (L, S):
        for index, (size, _, _) in enumerate(PRICES[actor]):
            body = {
                "model": deepseek.MODEL,
                "thinking": {"type": "disabled"},
                "stream": False,
                "max_tokens": 256,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": "fixture"},
                    {"role": "user", "content": ""},
                ],
            }
            body["messages"][1]["content"] = "x" * (size - len(compact(body).encode()))
            bodies[actor + "V" + str(index)] = body
    return design(bodies, h.public()["menus"]), bodies


def fixture(slot, case):
    i = slot["slot"]
    if case == f"timeout{i}":
        raise TimeoutError
    if case == "connect":
        raise httpx.ConnectTimeout("fixture")
    if case == "http":
        return 503, b""
    if case == "broken":
        return 200, b"{"
    n = 90000 if case == "overrun" else 100
    u = {"prompt_tokens": n, "completion_tokens": 8, "total_tokens": n + 8}
    if case != "fallback":
        u.update(prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=n)
    if case == "cache":
        u["prompt_cache_hit_tokens"] = 1
    if case == "split":
        u.pop("prompt_cache_hit_tokens")
        u["prompt_tokens_details"] = {"cached_tokens": 3}
    if case == "bool_usage":
        u["completion_tokens"] = True
    pick = 1
    if case == "invalid":
        pick = 0
    if case == "bool":
        pick = True
    if case == "reverse" and slot["version"] == "V1":
        pick = 6 if slot["actor"] == L else 5
    content = '{"pick":1,"pick":1}' if case == "keys" else compact({"pick": pick})
    packet = {
        "id": f"fake-{1 if case == 'duplicate' else i}",
        "model": "other" if case == "model" else deepseek.MODEL,
        "object": "chat.completion",
        "system_fingerprint": "fixture",
        "created": 1,
        "usage": u,
        "choices": [
            {
                "index": 0,
                "finish_reason": "length" if case == "cut" else "stop",
                "message": {"role": "assistant", "content": content},
            }
        ],
    }
    return 200, compact(packet).encode()


def validate(status, raw, secret, count):
    try:
        data = facts(status, raw, secret, count)
        if data.get("fallback"):
            u = deepseek.strict(raw.decode())["usage"]
            hits = u.get("prompt_cache_hit_tokens")
            misses = u.get("prompt_cache_miss_tokens")
            cached = u.get("prompt_tokens_details", {}).get("cached_tokens")
            if hits is not None and cached is not None and cached != hits:
                return {"error": "unknown_usage"}
            if (
                cached is not None
                and misses is not None
                and cached + misses != u["prompt_tokens"]
            ):
                return {"error": "unknown_usage"}
        return data
    except Exception:  # noqa: BLE001 - untrusted response or adapter failure
        return {"error": "malformed"}


def send(journal, body, slot, guard, case, secret):
    m = journal.m
    mock = m["mode"] == "synthetic"
    require(mock == (case is not None) == (secret is None))
    if not mock:
        from .control import active, directory

        require(journal.folder == directory() and active(m, secret))
    key = digest([digest(m), slot])
    q = m["plan"]["quotes"][slot["body"]]
    require(estimate(body) == q and slot == m["plan"]["slots"][journal.state["valid"]])

    def handler(req):
        require(
            mock
            and req.content == compact(body).encode()
            and str(req.url) == deepseek.URL
        )
        status, raw = fixture(slot, case)
        return httpx.Response(status, content=raw, request=req)

    def sent(k):
        guard()
        require(
            k == key
            and journal.state["attempted"] == slot["slot"] - 1
            and estimate(body) == q
        )
        journal.append("attempt", slot=slot["slot"], key=k, time=stamp())
        try:
            guard()
        except Exception:
            # Pilot has not yet been allowed to call the transport.
            journal.append("cancel", slot=slot["slot"])
            raise
        journal.check()

    stage = SimpleNamespace(
        policy=SimpleNamespace(synthetic=mock),
        total_timeout=60,
        current_terms=lambda: (
            deepseek.URL == SERVICE["endpoint"]
            and deepseek.MODEL == SERVICE["model"]
            and deepseek.CONNECT == 4
            and deepseek.OUTPUT == 256
        ),
        sent=sent,
    )
    adapter = Adapter(stage, secret, handler=handler)
    adapter.quotes[key] = q
    adapter.details[key] = {}
    try:
        status, raw = asyncio.run(Pilot.exchange(adapter, key, body))
        data = validate(status, raw, adapter.secret, 11 if slot["actor"] == L else 8)
    except (httpx.TimeoutException, TimeoutError):
        data = {"error": "timeout"}
    except Exception:
        if key not in adapter.transports:
            raise
        data = {"error": "transport"}
    finally:
        adapter.secret = None
    require(adapter.transports == [key])
    journal.append("result", slot=slot["slot"], time=stamp(), facts=data)


def run(folder, m, bodies, guard, case=None, secret=None):
    mock = case is not None
    require(mock == (secret is None) and m["mode"] == ("synthetic" if mock else "live"))
    if not mock:
        from .control import active, directory

        require(folder == directory() and active(m, secret))
    binding = digest(m)

    def check():
        guard()
        require(binding == digest(m) and m["plan"]["terms"] == SERVICE)
        require({k: estimate(v) for k, v in bodies.items()} == m["plan"]["quotes"])

    check()
    require(bodies.keys() == {s["body"] for s in m["plan"]["slots"]})
    journal = Journal(folder, m)
    for slot in m["plan"]["slots"]:
        try:
            check()
            send(journal, bodies[slot["body"]], slot, check, case, secret)
        except Exception:
            journal.check()
            if journal.state["attempted"] == slot["slot"]:
                raise
            journal.finish("blocked")
            return
        if "error" in journal.state["rows"][-1]:
            journal.finish("fault")
            return
    journal.finish("complete")
