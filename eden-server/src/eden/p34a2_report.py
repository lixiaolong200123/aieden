"""Committed denominators and paired, descriptive contrasts."""

from collections import Counter, defaultdict
from itertools import combinations, permutations

from .p34a2_budget import unique
from .p34a2_route import FACE, GROUPS, REMOTE
from .p34a_report import executed
from .p34a_route import ACTORS, CONTACT


def window(t):
    return max([0] + [t // 1440 * 1440 + w for w in (660, 840, 1080) if t % 1440 >= w])


def rate(n, d):
    return {"n": n, "d": d, "pct": 100 * n / d if d else "NA"}


def detail(d, events, bills):
    results = {
        (x["minute"], x["actor"]): x for x in events if x["kind"] == "opportunity"
    }
    rows = []
    for r in d["decisions"]:
        if r["route"] == "plan":
            continue
        key = r["minute"], r["actor"]
        e = results.get(key, {})
        bill = bills.get(r["execution"], {})
        face, remote = [
            sorted(
                {
                    c["peer"]
                    for k, c in zip(r["options"], r["candidates"], strict=True)
                    if k in kinds
                }
            )
            for kinds in (FACE - {"join"}, REMOTE)
        ]
        join = "join" in r["options"]
        choice = r.get("choice")
        rows.append(
            {
                "actor": key[1],
                "minute": key[0],
                "window": window(key[0]),
                "logical": r["logical"],
                "execution": r["execution"],
                "event": e.get("id"),
                "route": r["route"],
                "sent": bill.get("status", "unsent") not in ("reserved", "unsent"),
                "valid": bool(bill.get("valid")),
                "adopted": r["adopted"],
                "face": face,
                "remote": remote,
                "join": join,
                "direct": bool(face or join),
                "active": choice in CONTACT,
                "choice": choice,
                "peer": r.get("peer") if choice != "join" else None,
                "result": e.get("result"),
                "executed": executed(r, e.get("result"), events),
                "order": r.get("order", []),
                "changed": r.get("order") != r.get("original"),
                "mirror": r.get("mirror_ok"),
                "rank": r.get("continue_rank"),
                "action": r.get("action"),
                "option_id": r.get("option_id"),
                "activity": r.get("activity"),
            }
        )
    unique([r["logical"] for r in rows])
    lookup = {(r["minute"], r["actor"]): r for r in rows}
    trace = []
    for x in d["windows"] + d.get("failed_windows", []):
        r = lookup.get((x["minute"], x["actor"]), {})
        trace.append(
            x
            | {
                k: r.get(k)
                for k in (
                    "logical",
                    "valid",
                    "choice",
                    "action",
                    "result",
                    "event",
                    "adopted",
                )
            }
            | {
                "sent": bool(r.get("sent")),
                "request_reason": (
                    "initiative" if x["reason"] == "offer" else "response"
                )
                if r.get("route") == "social"
                else r.get("route", "none"),
                "outcome": d["stop"]
                if r.get("adopted") is False
                else r.get("result", x["reason"]),
            }
        )
    return rows, trace


def count(rows, trace, events):
    submitted = [r for r in rows if r["adopted"] and r["route"] == "social"]
    active = [r for r in submitted if r["direct"] or r["remote"]]
    face = [r for r in active if r["direct"]]
    mixed = [r for r in face if r["remote"]]
    remote = [r for r in active if not r["direct"]]
    selected = [r for r in active if r["active"]]
    choices = Counter(x["choice"] for x in submitted)
    outcomes = Counter(x["status"] for x in events if x["kind"] == "proposal")
    blocked = {
        (x["actor"], x["window"], x["before"])
        for x in trace
        if x["reason"] in ("spent_empty", "spent_remote")
        and (x["raw"]["face"] or x["raw"]["join"])
    }
    result = {
        "nodes": len(submitted),
        "triggers": len(trace),
        "generated": sum(any(x["raw"].values()) for x in trace),
        "displayed": sum(r["sent"] for r in rows),
        "valid": sum(r["valid"] for r in rows),
        "forced": sum(r["route"] == "rule" for r in rows),
        "failed": sum(r["sent"] and not r["valid"] for r in rows),
        "not_sent": sum(r["route"] == "social" and not r["sent"] for r in rows),
        "uncommitted": sum(not r["adopted"] for r in rows),
        "empty": sum(not any(x["raw"].values()) for x in trace),
        "skipped": dict(Counter(x["reason"] for x in trace if x["reason"] != "offer")),
        "blocked_empty": sum(k == "empty" for _, _, k in blocked),
        "blocked_remote": sum(k == "remote" for _, _, k in blocked),
        "F": len(face),
        "any": len(active),
        "mixed": len(mixed),
        "remote_only": len(remote),
        "response_only": len(submitted) - len(active),
        "directed": sum(len(r["face"]) for r in face),
        "remote_directed": sum(len(r["remote"]) for r in active),
        "join": sum(r["join"] for r in face),
        "face_rate": rate(sum(x["choice"] in FACE for x in face), len(face)),
        "active_rate": rate(len(selected), len(active)),
        "remote_rate": rate(sum(r["active"] for r in remote), len(remote)),
        "inactive": len(active) - len(selected),
        "choices": dict(choices),
        "mixed_choices": dict(Counter(r["choice"] for r in mixed)),
        "executed": sum(r["executed"] for r in selected),
        "conflict": sum(not r["executed"] for r in selected),
        "accepted": outcomes["accepted"],
        "declined": outcomes["declined"],
        "expired": outcomes["expired"],
        "blocked_execution": sum(
            x["kind"] == "execution" and x["status"] == "blocked" for x in events
        ),
        "completed": sum(
            x["kind"] == "conversation" and x["reason"] in ("natural", "limit")
            for x in events
        ),
        "speech": sum(x["kind"] == "utterance" for x in events),
        "exits": sum(x["kind"] == "left" for x in events),
        "first": dict(Counter(r["order"][0] for r in submitted)),
        "changed": rate(sum(r["changed"] for r in submitted), len(submitted)),
        "mirrors": sum(r["mirror"] for r in submitted),
    }
    for first, label in [(True, "first"), (False, "later")]:
        subset = [
            r
            for r in active
            if r["rank"] and len(r["order"]) >= 2 and (r["rank"] == 1) == first
        ]
        for name, kind in [("continue", {"continue"}), ("active", CONTACT)]:
            result[label + "_" + name] = rate(
                sum(r["choice"] in kind for r in subset), len(subset)
            )
    result["support"] = (
        "仅描述"
        if all(result[k + "_active"]["d"] for k in ("first", "later"))
        else "位置证据不足"
    )
    return result


def aggregate(bundle, end):
    rows, trace, events = (
        [r for r in bundle[k] if r["minute"] <= end]
        for k in ("nodes", "windows", "events")
    )

    def subset(a, w):
        return count(
            *[
                [
                    r
                    for r in seq
                    if (not a or r["actor"] == a)
                    and (w is None or window(r["minute"]) == w)
                ]
                for seq in (rows, trace, events)
            ]
        )

    active = [r for r in rows if r["adopted"] and r["route"] == "social"]
    return {
        "total": count(rows, trace, events),
        "strata": {
            f"{a or 'all'}/{w or 'all'}": subset(a, w)
            for a in (*ACTORS, None)
            for w in (660, 840, 1080, None)
            if a or w
        },
        "edges": {
            a + b: {
                k: sum(r["actor"] == a and b in r[k] for r in active)
                for k in ("face", "remote")
            }
            for a, b in permutations(ACTORS, 2)
        },
        "chen": next(
            (
                [r["minute"], r["face"], r["join"]]
                for r in active
                if r["actor"] == "A02" and r["direct"]
            ),
            None,
        ),
    }


def contrasts(totals):
    if set(totals) != set(GROUPS):
        return "NA"
    out = {}

    def flatten(d, prefix=""):
        for k, v in d.items():
            if isinstance(v, dict):
                if "pct" in v:
                    yield prefix + k + "_pp", v["pct"]
                else:
                    yield from flatten(v, prefix + k + "/")
            elif type(v) is int:
                yield prefix + k, v

    values = [dict(flatten(totals[g])) for g in GROUPS]
    for k in sorted(set().union(*values)):
        y = [
            v.get(k, "NA" if k.endswith("_pp") or k.startswith("together/") else 0)
            for v in values
        ]
        if "NA" in y:
            out[k] = "NA"
            continue
        a, b, c, d = y
        out[k] = {
            "window": ((b - a) + (d - c)) / 2,
            "order": ((c - a) + (d - b)) / 2,
            "interaction": (d - c) - (b - a),
        }
    return out


def series(b, end):
    result = defaultdict(dict)
    for r in b["nodes"]:
        if not r["adopted"] or r["minute"] > end:
            continue
        key = r["minute"], r["actor"]
        if r["direct"] or r["remote"]:
            result["opportunity"][key] = [r["face"], r["remote"], r["join"]]
        result["choice"][key] = [r["choice"], r["peer"], r["activity"], r["option_id"]]
    for t, h in b["record"]["trajectory"]:
        if t <= end:
            result["world"][t] = h
    return result


def comparison(bundles):
    if not bundles:
        return {}
    end = min(b["record"]["end"] for b in bundles.values())
    stats = {}
    for g, b in bundles.items():
        measures = aggregate(b, end)
        stats[g] = measures["total"] | {
            "edges": measures["edges"],
            "strata": measures["strata"],
        }
        if end == b["record"]["end"] == 1860:
            stats[g]["together"] = b["record"]["together"]
    trajectories = {g: series(b, end) for g, b in bundles.items()}
    differences = {}
    for a, b in combinations(sorted(bundles), 2):
        diff = {}
        for name in ("opportunity", "choice", "world"):
            x, y = trajectories[a][name], trajectories[b][name]
            diff[name] = next(
                (
                    [list(k) if isinstance(k, tuple) else k, x.get(k), y.get(k)]
                    for k in sorted(x.keys() | y.keys())
                    if x.get(k) != y.get(k)
                ),
                None,
            )
        x, y = trajectories[a]["choice"], trajectories[b]["choice"]
        diff["shared_choice"] = next(
            (
                [list(k), x[k], y[k]]
                for k in sorted(x.keys() & y.keys())
                if x[k][:3] != y[k][:3]
            ),
            None,
        )
        differences[a + b] = diff
    complete = (
        end == 1860
        and len(stats) == 4
        and all(b["record"]["stop"] == "完整一天" for b in bundles.values())
    )
    return {
        "end": end,
        "common": {
            g: {k: v for k, v in r.items() if k != "strata"} for g, r in stats.items()
        },
        "full": contrasts(stats) if complete else "NA",
        "prefix": contrasts(stats) if not complete else "NA",
        "divergence": differences,
        "note": "单种子探索。分叉后不配对。发言内容来自本地模板或已有经历。位置缺乏共同支持时证据不足。",
    }
