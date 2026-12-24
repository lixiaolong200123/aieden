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
    for k in ("life_change", "contact", "reply", "speech", "potential"):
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
    high = []
    for a in people:
        for i in range(days):
            n = daily["potential"][a][i] = daily["plan"][a][i] + daily["decide"][a][i]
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
