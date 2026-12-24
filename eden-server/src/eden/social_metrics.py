"""Post-run analysis. No imports from the scheduler or decision providers."""

import json
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import permutations
from math import ceil


def directed(opportunities):
    counts = Counter()
    expected = defaultdict(Fraction)
    eligible = Counter()
    for targets, selected in opportunities:
        group = set(targets)
        if len(group) < 2 or selected not in group:
            continue
        counts[selected] += 1
        for b in group:
            eligible[b] += 1
            expected[b] += Fraction(1, len(group))
    return {
        b: {
            "A": counts[b],
            "E": float(expected[b]),
            "difference": float(counts[b] - expected[b]),
            "eligible": eligible[b],
        }
        for b in sorted(eligible)
    }


def describe(values):
    data = sorted(values)
    return {
        "total": sum(data),
        "mean": round(sum(data) / len(data), 5),
        "p95": data[ceil(0.95 * len(data)) - 1],
        "max": data[-1],
    }


def analyze(state, report, events, logs):
    people = state.routines
    start, days = report["start"], report["days"]
    daily = report["daily"]
    for k in (
        "life_change",
        "contact",
        "reply",
        "speech",
        "potential",
        "provider",
        "retry",
        "maintenance",
        "passive",
    ):
        daily[k] = {a: [0] * days for a in people}
    opportunities = defaultdict(list)
    totals = Counter()
    buckets = Counter()
    proposal = Counter()
    meetings = defaultdict(set)
    by_activity = defaultdict(Counter)
    chats = Counter()
    triggers = defaultdict(Counter)
    for row in logs:
        t, a, k = row["minute"], row["owner_id"], row["kind"]
        day = (t - start) // 1440
        body = json.loads(row["body"])
        if k == "opportunity":
            if "targets" in body:
                targets = body["targets"]
                buckets[str(min(2, len(set(targets))))] += 1
                opportunities[a].append((targets, body["selected"]))
                if body["selected"]:
                    daily["contact"][a][day] += 1
                    totals[body["choice"]] += 1
                else:
                    totals["inactive"] += 1
            if body["choice"] in ("accept", "decline", "counter", "silent", "allow"):
                daily["reply"][a][day] += 1
                totals["responses"] += 1
                if body["choice"] == "silent":
                    totals["silence"] += 1
            if body["choice"] == "pass":
                totals["pass"] += 1
        elif k == "decide":
            triggers[a, day].update(body["reasons"])
            daily["maintenance"][a][day] += body["reasons"] == ["participation"]
            daily["passive"][a][day] += body["reasons"] == ["listening"]
            if set(body["reasons"]) & {
                "energy",
                "hunger",
                "expired",
                "conflict",
                "unavailable",
                "reminder",
            }:
                daily["life_change"][a][day] += 1
            if body["choice"] == "invalid":
                totals["invalid"] += 1
        elif k == "search":
            totals["search_found" if body["found"] else "search_missed"] += 1
        elif k == "admitted":
            totals["admitted"] += 1
        elif k == "proposal":
            proposal[body["status"]] += 1
            by_activity[body["activity"]][body["status"]] += 1
        elif k == "meeting" and body["status"] in (
            "started",
            "completed",
            "exit",
            "cancelled",
            "blocked",
            "no_show",
        ):
            meetings[body["status"]].add(body["key"])
        elif k == "conversation":
            chats[body["reason"]] += 1
        elif k == "utterance":
            daily["speech"][a][day] += 1
            totals["private" if body["private"] else "public"] += 1
        elif k == "failure":
            totals[body["code"]] += 1
        elif k == "provider_failure":
            totals["faults"] += body["count"]
            daily["retry"][a][day] += body["count"]
    high = []
    for a in people:
        for i in range(days):
            n = daily["potential"][a][i] = daily["plan"][a][i] + daily["decide"][a][i]
            daily["provider"][a][i] = n + daily["retry"][a][i]
            if n > 17:
                high.append(
                    {
                        "actor": a,
                        "day": i + 1,
                        "requests": n,
                        "triggers": dict(triggers[a, i]),
                    }
                )
    for k, values in daily.items():
        report["calls"][k] = describe([n for arr in values.values() for n in arr])
        report["calls"][k]["over17"] = sum(
            n > 17 for arr in values.values() for n in arr
        )
        for a, arr in values.items():
            report["people"][a][k] = sum(arr)
    # Sweep movement edges. A room is occupied on [arrival, departure).
    rooms = {r.owner_id: k for k, r in state.rooms.items() if r.owner_id in people}
    together = Counter()
    since = {}
    waits = {}
    longest = Counter()
    for e in events:
        a, t = e.actor_id, e.scheduled_minute
        if a not in people:
            continue
        if e.event_type == "RESIDENT_MOVE_STARTED":
            rooms.pop(a, None)
            for b in people:
                pair = tuple(sorted((a, b)))
                if pair in since:
                    together[pair] += t - since.pop(pair)
        elif e.event_type == "RESIDENT_MOVE_COMPLETED":
            for b, room in rooms.items():
                if room == e.target_id:
                    since[tuple(sorted((a, b)))] = t
            rooms[a] = e.target_id
        if e.event_type in ("ACTIVITY_STARTED", "RESIDENT_MOVE_STARTED"):
            if e.payload.get("activity") == "wait":
                waits.setdefault(a, t)
            elif a in waits:
                longest[a] = max(longest[a], t - waits.pop(a))
    for a, t in waits.items():
        longest[a] = max(longest[a], state.current_time - t)
    for pair, t in since.items():
        together[pair] += state.current_time - t
    data = {a: directed(opportunities[a]) for a in people}
    pairs = [
        {
            "actor": a,
            "target": b,
            "forward": data[a].get(b),
            "reverse": data[b].get(a),
            "minutes": together[tuple(sorted((a, b)))],
        }
        for a, b in permutations(people, 2)
    ]
    n = sum(buckets.values())
    report["layers"] = layers(logs, people, start, state.current_time)
    report["social"] = {
        "opportunities": n,
        "zero": buckets["0"],
        "one": buckets["1"],
        "multiple": buckets["2"],
        "contacts": n - totals["inactive"],
        "inactive": totals["inactive"],
        "inactive_fraction": totals["inactive"] / n if n else None,
        "main_denominator": sum(
            len(set(group)) >= 2 and choice is not None
            for arr in opportunities.values()
            for group, choice in arr
        ),
        "actions": dict(totals),
        "proposals": dict(proposal),
        "by_activity": {k: dict(v) for k, v in by_activity.items()},
        "meeting_events": {k: len(v) for k, v in meetings.items()},
        "conversations": dict(chats),
        "truncations": chats["limit"],
        "over17": high,
        "pairs": pairs,
        "co_presence_minutes": sum(together.values()),
        "max_wait": {a: longest[a] for a in people},
        "model_failures": totals["faults"],
        "space_failures": totals["ROOM_FULL"],
        "resource_failures": totals["RESOURCE_CONFLICT"],
    }


def layers(logs, people, start, end):
    """One window, directed exposures and unique event keys. No inference."""
    available = defaultdict(set)
    attempts = defaultdict(set)
    exposure = Counter()
    chosen = Counter()
    direct = defaultdict(list)
    realized = defaultdict(set)
    starts = {}
    finishes = {}
    speech = defaultdict(set)
    investment = Counter()
    solo = solo_n = 0
    sizes = []
    for row in logs:
        t, a, k = row["minute"], row["owner_id"], row["kind"]
        if not start <= t < end:
            continue
        x = json.loads(row["body"])
        key = x.get("key")
        day = 1 + (t - start) // 1440
        if k == "opportunity" and "targets" in x:
            channels = x["channels"]
            b = x["selected"]
            if "solitude" in x["options"]:
                solo_n += 1
                solo += x["choice"] == "solitude"
            for mode, targets in channels.items():
                for target in set(targets):
                    exposure[a, target, mode] += 1
                    available[a, target].add(day)
            if b:
                mode = x["choice"] if x["choice"] in ("seek", "knock") else "direct"
                chosen[a, b, mode] += 1
                attempts[a, b].add(day)
                if mode == "direct":
                    direct[a].append((channels[mode], b))
        elif k == "search" and x["found"]:
            realized["found"].add((t, a))
        elif k == "admitted":
            realized["entered"].add(key)
        elif k == "proposal" and x["status"] == "accepted":
            realized["allowed" if x["activity"] == "knock" else "accepted"].add(key)
        elif k == "conversation":
            if x["reason"] == "opened":
                realized["chat"].add(key)
            else:
                investment["chat_" + x["reason"]] += 1
        elif k == "meeting":
            if x["status"] == "arrived":
                realized["arrival", key].add(a)
                if len(realized["arrival", key]) == 2:
                    realized["both_arrived"].add(key)
            if x["status"] == "started":
                starts[key] = t
            if x["status"] in ("completed", "exit"):
                finishes[key] = (t, x["status"])
        elif k == "utterance" and x["target"] in x["receivers"]:
            speech[key].add((a, x["target"]))
        elif k == "input_size":
            sizes.append(x)
    for key, t in starts.items():
        until, status = finishes.get(key, (end, "censored"))
        investment["overlap_minutes"] += until - t
        investment[status] += 1
    investment["two_way_chats"] = sum(
        any((b, a) in pairs for a, b in pairs) for pairs in speech.values()
    )
    investment["two_way_pairs"] = sum(
        sum(a < b and (b, a) in pairs for a, b in pairs) for pairs in speech.values()
    )

    def ratio(n, d):
        return {"n": n, "d": d, "value": n / d if d else None}

    def contact(a, b):
        days = attempts[a, b]
        return {
            "actor": a,
            "target": b,
            "channels": {
                mode: ratio(chosen[a, b, mode], exposure[a, b, mode])
                for mode in ("direct", "seek", "knock")
            },
            "direct_only": control[a].get(b),
            "eligible_days": len(available[a, b]),
            "first": min(days, default=None),
            "last": max(days, default=None),
            "contact_days": len(days),
            "repeated": len(days) > 1 if len(available[a, b]) > 1 else None,
            "mutual": bool(days and attempts[b, a])
            if available[a, b] and available[b, a]
            else None,
        }

    control = {a: directed(direct[a]) for a in people}
    return {
        "window": [start, end],
        "missing": "null when denominator is zero; days start at window origin",
        "solitude": ratio(solo, solo_n),
        "pairs": [contact(a, b) for a, b in permutations(people, 2)],
        "realized": {
            k: len(realized[k])
            for k in ("found", "allowed", "entered", "accepted", "both_arrived", "chat")
        },
        "investment": {
            k: investment[k]
            for k in (
                "overlap_minutes",
                "two_way_chats",
                "two_way_pairs",
                "completed",
                "exit",
                "censored",
                "chat_natural",
                "chat_exit",
                "chat_limit",
                "chat_technical",
            )
        },
        "inputs": {
            k: describe([x[k] for x in sizes]) if sizes else None
            for k in ("chars", "bytes", "memory_chars", "memory_bytes")
        },
        "truncated": ratio(sum(x["truncated"] for x in sizes), len(sizes)),
    }
