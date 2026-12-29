"""Small public fixtures with no accounts, original files or world dependency."""

from eden.decisions import reference
from eden.memory import compact
from eden.pilot import quote, require
from eden.projection import digest

from .journal import Failure, scan
from .visibility import classify


def sample():
    a, t = "observer", 42
    v = {
        "episode": "local",
        "minute": t,
        "kind": "search",
        "knowledge": "observation",
        "peer": reference(a, "target"),
        "place": "room",
        "outcome": "not_seen",
    }
    p = {
        "actor": a,
        "minute": t,
        "target": "target",
        "peers": ["other"],
        "room": "room",
        "enter": 1,
        "observe": 2,
    }
    w = {
        "owner": a,
        "view": v.copy(),
        "ordinal": 99,
        "authorized": True,
        "perception": p,
        "append": 3,
        "commit": 8,
    }
    return [a, t, v, [w], [(4, a, t, 99, v.copy())], 5, 6, 7]


def encode(m, events):
    h = digest(m)
    rows = []
    for i, event in enumerate(events, 1):
        body = compact(event)
        h = digest([h, body])
        rows.append((i, body, h))
    return rows


def fixture():
    m = {"date": "2000-01-01"}
    point = digest("prefix")
    events = [["commit", [1218, point, [], None]]]
    h = encode(m, events)[0][2]
    rows = [
        {
            "actor": a,
            "minute": 1219,
            "phase": "decide",
            "menu": [[1]],
            "quote": quote({"max_tokens": 256}),
        }
        for a in ("x", "y")
    ]
    keys = [digest([h, point, r]) for r in rows]
    events.append(["hold", [point, keys, rows]])
    stamp = "2000-01-01T01:00:00+00:00"
    for key in keys:
        u = {
            "prompt_tokens": 3,
            "completion_tokens": 1,
            "total_tokens": 4,
            "prompt_cache_hit_tokens": 2,
            "prompt_cache_miss_tokens": 1,
        }
        events.extend(
            [
                ["sent", [key, stamp]],
                [
                    "receipt",
                    [
                        key,
                        stamp,
                        {
                            "pick": 1,
                            "usage": u,
                            "fallback": False,
                            "id_hash": digest([key, 1]),
                            "receipt": digest([key, 2]),
                        },
                    ],
                ],
            ]
        )
    events.extend(
        [
            ["commit", [1219, digest("next"), [["x", 1], ["y", 1]], []]],
            ["commit", [1860, digest("end"), [], []]],
            ["stop", ["complete", []]],
        ]
    )
    return m, events


def check():
    m, events = fixture()
    require(scan(m, encode(m, events))[-1]["adopted"] == 2)
    args = sample()
    require(classify(*args)[0] == "same_pass")
    args[5], args[6] = args[6], args[5]
    try:
        classify(*args)
    except Failure:
        return {"synthetic": "passed", "new_outbound": 0, "new_cost_microyuan": 0}
    raise AssertionError
