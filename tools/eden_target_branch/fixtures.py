"""Offline only. No configurable transport, endpoint or interactive overrides."""

from eden import deepseek
from eden.memory import compact
from eden.pilot import require

CASES = (
    "neither",
    "zhou",
    "chen",
    "mutual",
    "depart",
    "decline",
    "silent",
    "withdraw",
    "exit",
    "pass",
    "bye",
    "heavy",
    "fallback",
)
FAULTS = (
    "timeout",
    "before_commit",
    "seal",
    "usage",
    "invalid",
    "overrun",
    "model",
    "http",
    "tamper",
    "ledger",
    "mid_chat",
)


def choose(case, row):
    menu = row["menu"]
    a = row["actor"]
    if row["minute"] == 1219:
        if a == "A02" and case == "depart":
            return next(
                n for n, k, _, goal, _ in menu if k == "postpone" and goal == "eat"
            )
        if (
            case == "mutual"
            or case == "chen"
            and a == "A02"
            or case not in ("chen", "neither")
            and a == "A03"
        ):
            return next(
                n for n, k, p, *_ in menu if k == "talk" and {p, a} == {"A02", "A03"}
            )
    priority = {
        "decline": ["decline"],
        "silent": ["silent"],
        "withdraw": ["withdraw", "silent"],
        "exit": ["exit"],
        "pass": ["pass"],
        "bye": ["bye"],
    }.get(case, [])
    for action in priority + [
        "accept",
        "say",
        "stay",
        "continue",
        "quiet",
        "solitude",
        "wait",
        "pass",
        "exit",
    ]:
        for n, k, *_ in menu:
            if k == action:
                return n
    return menu[0][0]


def exchange(case, row, index):
    require(case in CASES + FAULTS)
    if case == "timeout" and index == 2 or case == "mid_chat" and index == 6:
        raise TimeoutError
    q = row["quote"]
    n, o = (
        (q["input_estimate"], 256)
        if case == "heavy"
        else ((q["wire_bytes"] + 2) // 3, 8)
    )
    if case == "overrun":
        n = 70000
    usage = {"prompt_tokens": n, "completion_tokens": o, "total_tokens": n + o}
    if case != "fallback":
        usage.update(prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=n)
    pick = 0 if case == "invalid" else choose(case, row)
    packet = {
        "model": "wrong" if case == "model" else deepseek.MODEL,
        "object": "chat.completion",
        "id": f"offline-{index}",
        "created": 1,
        "system_fingerprint": "fixture",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": compact({"pick": pick})},
            }
        ],
    }
    if case != "usage":
        packet["usage"] = usage
    return (503 if case == "http" else 200), compact(packet)
