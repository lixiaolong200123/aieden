from collections import Counter, defaultdict
from itertools import combinations

from eden.p34a_route import ACTORS
from eden.p34a_run import events
from eden.p34b2a.report import metrics
from eden.p34b2b.people import aliases
from eden.pilot import require
from eden.world import MOVE


def rate(n, d):
    return f"{n}/{d}" if d else "N/A"


def timeline(rows, moves, start, end):
    times = defaultdict(dict)
    for t, a, goal, room, refs, _ in rows:
        require(a not in times[t])
        times[t][a] = (
            goal,
            room,
            None if refs is None else sorted(aliases(a)[r] for r in refs),
        )
    counts = Counter(dict.fromkeys(["独处", "移动", "同室", "未知"], 0))

    def together(t, a, b):
        if not times.get(t):
            return None
        u, v = times[t][a], times[t][b]
        if u[1] and u[1] == v[1] and all(x[0] not in ("sleep", "move") for x in (u, v)):
            return u[1]

    segments = []
    last = {}
    for t in range(start, end):
        require(set(times[t]) == set(ACTORS))
        shared = set()
        for a, b in combinations(ACTORS, 2):
            room = together(t, a, b)
            if not room:
                continue
            shared.update([a, b])
            seen = [y in (times[t][x][2] or ()) for x, y in ((a, b), (b, a))]
            seg = last.get((a, b))
            if not seg or seg["end"] != t or seg["room"] != room:
                entering = [k for k in (a, b) if (t, k, room) in moves]
                seg = {
                    "pair": [a, b],
                    "start": t,
                    "end": t,
                    "room": room,
                    "entering": entering,
                    "source": [moves[t, k, room] for k in entering] or ["unknown"],
                    "left": t == start and together(t - 1, a, b) == room,
                    "right": False,
                    "visibility": [],
                }
                segments.append(seg)
                last[a, b] = seg
            seg["end"] = t + 1
            seg["right"] = t + 1 == end and (
                t + 1 not in times or together(t + 1, a, b) == room
            )
            spans = seg["visibility"]
            if spans and spans[-1][2] == seen:
                spans[-1][1] += 1
            else:
                spans.append([t, t + 1, seen])
        for a, (goal, room, refs) in times[t].items():
            if goal != "sleep":
                counts[
                    "移动"
                    if goal == "move"
                    else "未知"
                    if refs is None
                    else "同室"
                    if a in shared
                    else "独处"
                ] += 1
    return segments, dict(counts), times


def outcomes(ev):
    count = Counter(
        dict.fromkeys(
            [
                "submitted",
                "delivered",
                "accept",
                "decline",
                "silent",
                "withdrawn",
                "expired",
                "blocked",
                "opened",
                "speech",
                "both",
            ],
            0,
        )
    )
    for p in ev:
        if (
            p["kind"] != "proposal"
            or p.get("status") != "pending"
            or p.get("activity") != "talk"
        ):
            continue
        key = p["key"]
        group = [e for e in ev if e.get("key") == key]
        count["submitted"] += 1
        count["delivered"] += any(
            e["actor"] == p["receiver"]
            and e.get("memory", {}).get("knowledge") == "direct"
            for e in group
        )
        for k in ("accept", "decline", "silent"):
            count[k] += any(
                e.get("request") == key
                and e.get("choice") == k
                and e["kind"] == "opportunity"
                for e in ev
            )
        for k in ("withdrawn", "expired", "blocked"):
            count[k] += any(e.get("status") == k for e in group)
        count["opened"] += any(e.get("reason") == "opened" for e in group)
        speech = [e["actor"] for e in group if e["kind"] == "utterance"]
        count["speech"] += len(speech)
        count["both"] += {p["sender"], p["receiver"]} <= set(speech)
    count["response_rate"] = rate(
        count["accept"] + count["decline"], count["delivered"]
    )
    count["refusal_rate"] = rate(count["decline"], count["delivered"])
    return dict(count)


def link(e, segments, moves):
    a, p, t, r = (e[k] for k in ("actor", "target", "t", "room"))
    for i, s in enumerate(segments):
        if s["room"] != r or set(s["pair"]) != {a, p}:
            continue
        if s["start"] <= t < s["end"] or (
            s["end"] == t
            and not any((t, x, r) in moves for x in [a, p])
            and "move" in (e["post"][0], e["peer_post"])
        ):
            return i
    return None


def coverage(segments, observations):
    roles = defaultdict(list)
    hits = []
    for i, s in enumerate(segments):
        s["directions"] = []
        n = 0
        for a in s["pair"]:
            rows = [e for e in observations if e["segment"] == i and e["actor"] == a]
            delays = [e["t"] - s["start"] for e in rows if e["picks"]]
            role = (
                "both"
                if len(s["entering"]) == 2
                else "entrant"
                if a in s["entering"]
                else "present"
                if s["entering"]
                else "unknown"
            )
            roles[a, role].append(bool(delays))
            n += bool(delays)
            s["directions"].append(
                {
                    "actor": a,
                    "role": role,
                    "delay": min(delays, default=None),
                    "events": [e["id"] for e in rows],
                }
            )
        hits.append(n)
    return {
        "segment": rate(sum(bool(x) for x in hits), len(hits)),
        "direction": rate(sum(hits), 2 * len(hits)),
        "both": rate(hits.count(2), len(hits)),
        "roles": {
            a: {
                r: rate(sum(roles[a, r]), len(roles[a, r]))
                for r in ("entrant", "present", "both", "unknown")
            }
            for a in ACTORS
        },
    }


def classify(arrival, peers, door=False):
    if door:
        return "entry"
    if not arrival:
        return "ordinary"
    return "hit" if arrival in peers else "bystander" if peers else "empty"


def summarize(d, probe):
    ref = metrics(d)
    audit = [
        e
        for e in events(d.e.store.private_history(d.e._state.run_id))
        if 1155 <= e["minute"] < 1860
    ]
    moves = {}
    for e in d.events:
        if e["event_type"] == MOVE:
            t, a, r = e["scheduled_minute"], e["actor_id"], e["location_id"]
            search = next(
                (
                    x
                    for x in audit
                    if x["kind"] == "search" and x["actor"] == a and x["minute"] == t
                ),
                {},
            )
            peers = probe.at_arrival.get((t, a, r), [])
            moves[t, a, r] = classify(
                search.get("target"),
                peers,
                any(
                    x["kind"] == "admitted" and x["actor"] == a and x["minute"] == t
                    for x in audit
                ),
            )
    seg, people, times = timeline(d.minutes, moves, 1155, 1860)
    requests = []
    hashes = {}
    keys = {}
    for j, x in enumerate(d.decisions):
        if x["route"] != "social":
            continue
        req = probe.requests[x["execution"]]
        require(req["sha"] == x["quote"]["sha256"])
        t = x["minute"]
        (chosen,) = [o for o in req["menu"] if o[0] == x["display_pick"]]
        require(chosen[1:3] == [x["choice"], x["peer"]])
        row = {
            "id": f"D{j + 1}",
            "actor": x["actor"],
            "t": t,
            "origin": x.get("origin", "ordinary"),
            "chosen": chosen,
            "menu": req["menu"],
        }
        keys[x["execution"]] = row
        if t >= 1155:
            hashes[t] = req["sha"]
            requests.append(row)
    sources = []
    consumed = {}
    for w in d.windows:
        if w["before"] != w["after"]:
            (r,) = [
                v
                for v in keys.values()
                if v["t"] == w["minute"] and v["actor"] == w["actor"]
            ]
            consumed[w["actor"], w["window"], w["after"]] = r
            action, state = probe.commits[w["minute"], w["actor"], w["window"]]
            require(action == r["chosen"][1] and state == w["after"])
            sources.append(
                {"request": r.copy(), "window": w, "commit": ["resolve", action, state]}
            )
    for e in probe.events:
        e["segment"] = link(e, seg, moves)
        w = e.get("filter", {})
        req = keys.get(e.pop("_key", None))
        e.pop("_original", None)
        e["request"] = req["id"] if req else None
        e["picks"] = (
            [x[0] for x in req["menu"] if x[1:3] == ["talk", e["target"]]]
            if req
            else []
        )
        e["block"] = (
            "delivered"
            if e["picks"]
            else w.get("reason", "no_trigger" if "seen" in e else "not_prepared")
        )
        if w.get("before") in ("face", "remote"):
            src = consumed[e["actor"], w["window"], w["before"]]
            require(src["t"] < e["t"])
            e["prior"] = src["id"]
    sources = [
        v
        for v in sources
        if any(
            v["request"]["id"] in (e.get("prior"), e["request"]) for e in probe.events
        )
    ]
    for i, s in enumerate(seg):
        boundaries = {e["t"] for e in probe.events if e["segment"] == i}
        s["no_new_event"] = []
        for t in range(s["start"], s["end"]):
            if t in boundaries:
                continue
            spans = s["no_new_event"]
            if spans and spans[-1][1] == t:
                spans[-1][1] += 1
            else:
                spans.append([t, t + 1])
    cov = coverage(seg, probe.events)
    counts = Counter(o[1] for r in requests for o in r["menu"])
    selected = Counter(r["chosen"][1] for r in requests)
    offered = sum(any(x[1] == "talk" for x in r["menu"]) for r in requests)
    funnel = outcomes(audit)
    funnel["failed_before_submit"] = selected["talk"] - funnel["submitted"]
    require(
        funnel["both"] == sum(x["both"] for x in ref["提议"])
        and funnel["speech"] == ref["实际发言"]
    )
    for r in requests:
        r.pop("menu")
    journeys = []
    for j in d.journeys:
        t = j["arrival"]
        a = j["actor"]
        journeys.append(
            {
                k: j[k]
                for k in (
                    "minute",
                    "actor",
                    "target",
                    "dest",
                    "status",
                    "arrival",
                    "found",
                    "peers",
                )
            }
            | {
                "target_state": times[t][j["target"]][:2],
                "next": times[t + 1][a][:2],
                "arrival_kind": moves[t, a, j["dest"]],
            }
        )
    return {
        "segments": seg,
        "people": people,
        "awake": sum(people.values()),
        "pairs": {
            a + b: [len(xs), sum(x["end"] - x["start"] for x in xs)]
            for a, b in combinations(ACTORS, 2)
            for xs in [[s for s in seg if s["pair"] == [a, b]]]
        },
        "coverage": cov,
        "events": probe.events,
        "sources": sources,
        "arrivals": probe.arrivals,
        "journeys": journeys,
        "requests": len(requests),
        "checks": ref["检查生成展示提交"],
        "decisions": requests,
        "offered": offered,
        "legacy": ref["同室时有交谈候选"],
        "options": {
            k: [counts[k], selected[k]]
            for k in [
                "talk",
                "invite",
                "join",
                "whisper",
                "accept",
                "decline",
                "silent",
                "withdraw",
                "say",
                "pass",
                "stay",
                "seek",
                "knock",
            ]
        },
        "selection": rate(selected["talk"], offered),
        "invalid": sum(not r["chosen"] for r in requests),
        "unassigned": [e["id"] for e in probe.events if e["segment"] is None],
        "supplement": ref["补充"],
        "trials": [
            {
                "t": t,
                "actor": a,
                "targets": [
                    e["target"]
                    for e in probe.events
                    if e["t"] == t and e["actor"] == a and e["trial"]["stop"] == "menu"
                ],
            }
            for t, a in sorted(
                {
                    (e["t"], e["actor"])
                    for e in probe.events
                    if e.get("trial", {}).get("additional")
                }
            )
        ],
        "outcomes": funnel,
        "_hashes": hashes,
    }
