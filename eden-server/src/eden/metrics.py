"""Offline diagnostics computed from committed rows only."""

import json
from collections import Counter
from hashlib import sha256
from math import ceil


def summarize(engine, start, days, trace=None):
    s = engine.state
    people = {}
    calls = {
        k: {a: [0] * days for a in s.routines} for k in ("plan", "decide", "local")
    }
    reasons = Counter()
    digest = sha256()
    events = engine.store.history(s.run_id, limit=-1)
    last_move = dict.fromkeys(s.routines, start)
    last_meal = dict.fromkeys(s.routines, start)
    previous = {}
    sample = []
    for a, r in s.routines.items():
        people[a] = {
            "meals": 0,
            "sleep": 0,
            "work": 0,
            "free": 0,
            "chore": 0,
            "wait": 0,
            "talk": 0,
            "walk": 0,
            "moves": 0,
            "conflicts": 0,
            "interruptions": 0,
            "max_hunger": r.maximum["hunger"],
            "max_low_energy": r.maximum["energy"],
            "longest_stay": 0,
            "meal_gap": 0,
            "repeated_failures": 0,
        }
    for e in events:
        if e.category != "business":
            continue
        a = e.actor_id
        t = e.scheduled_minute
        k = e.event_type
        row = [t, a, k, e.location_id, e.target_id, e.payload]
        digest.update(json.dumps(row, sort_keys=True).encode())
        if a == "A01":
            sample.append(row)
        if a not in people:
            continue
        p = people[a]
        if k == "RESIDENT_MOVE_COMPLETED":
            p["moves"] += 1
            p["longest_stay"] = max(p["longest_stay"], t - last_move[a])
            last_move[a] = t
        if k == "ACTIVITY_INTERRUPTED":
            p["interruptions"] += 1
        if k in ("ACTIVITY_INTERRUPTED", "ACTIVITY_ENDED"):
            goal = e.payload["activity"]
            if goal == "eat":
                p["meals"] += int(k == "ACTIVITY_ENDED")
                p["meal_gap"] = max(p["meal_gap"], t - last_meal[a])
                last_meal[a] = t
            elif goal != "rest":
                p["free" if goal in ("alone", "read") else goal] += e.payload["elapsed"]
    if trace:
        trace.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in sample),
            encoding="utf8",
        )
    for a, r in s.routines.items():
        p = people[a]
        p["longest_stay"] = max(p["longest_stay"], s.current_time - last_move[a])
        p["meal_gap"] = max(p["meal_gap"], s.current_time - last_meal[a])
        if r.activity:
            goal = r.activity.item.goal
            if goal not in ("eat", "rest"):
                p["free" if goal in ("read", "alone") else goal] += (
                    s.current_time - r.activity.start
                )
    logs = engine.store.query(
        "SELECT * FROM private_log WHERE run_id=? ORDER BY ordinal", (s.run_id,)
    )
    for row in logs:
        a, k, t = row["owner_id"], row["kind"], row["minute"]
        body = json.loads(row["body"])
        digest.update(json.dumps([a, k, t, body], sort_keys=True).encode())
        if k in calls:
            calls[k][a][(t - start) // 1440] += 1
        if k == "decide":
            reasons.update(body["reasons"])
        if k == "plan":
            reasons[body["reason"]] += 1
        if k == "failure":
            people[a]["conflicts"] += 1
            key = (a, body["key"])
            if t - previous.get(key, -1000) <= 30:
                people[a]["repeated_failures"] += 1
            previous[key] = t

    def stats(values):
        return {
            "total": sum(values),
            "mean": round(sum(values) / len(values), 4),
            "max": max(values),
            "p95": sorted(values)[ceil(0.95 * len(values)) - 1],
        }

    totals = {}
    for k, by_actor in calls.items():
        totals[k] = stats([v for arr in by_actor.values() for v in arr])
        for a, arr in by_actor.items():
            people[a][k] = sum(arr)
    totals["potential"] = stats(
        [x + y for a in people for x, y in zip(calls["plan"][a], calls["decide"][a])]
    )
    report = {
        "seed": s.seed,
        "days": days,
        "start": start,
        "end": s.current_time,
        "run_id": s.run_id,
        "digest": digest.hexdigest(),
        "events": len(events),
        "private_rows": s.audit_sequence,
        "snapshots": len(engine.store.snapshots(s.run_id)),
        "people": people,
        "calls": totals,
        "reasons": dict(reasons),
        "daily": calls,
        "api_calls": 0,
        "cost_yuan": 0,
        "integrity": engine.store.query("PRAGMA integrity_check"),
        "foreign_keys": engine.store.query("PRAGMA foreign_key_check"),
    }

    if s.social:
        from .social_metrics import analyze

        analyze(s, report, events, logs)
    return report
