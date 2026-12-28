"""Observe the actual batch and stop isolated copies at the request boundary."""

import json
import random
from copy import copy, deepcopy
from itertools import permutations
from unittest.mock import patch

from eden import social
from eden.p34a2_route import Windows
from eden.p34a_route import ACTORS
from eden.p34b1 import parallel
from eden.p34b2.state import visible
from eden.p34b2a import review
from eden.p34b2a.engine import Gateway
from eden.p34b2b.people import aliases
from eden.pilot import quote, require
from eden.projection import digest


def wire(c, r, bindings):
    groups = json.loads(r.body["messages"][1]["content"])["options"]
    out = []
    for kind, rows in groups.items():
        for pick, fields in rows:
            i = r.original(r.execution, pick)["pick"] - 1
            o = c.options[i]
            require(kind == o.choice and fields.get("peer") == o.peer)
            target = aliases(c.actor_id)[o.peer] if o.peer else None
            if kind == "talk":
                bound = (
                    review.targets(c)[o.peer]
                    if c.reasons == [review.ARRIVAL]
                    else bindings.get(o.option_id)
                )
                require(target and bound == target)
            out.append(
                [
                    pick,
                    kind,
                    target,
                    o.item.goal if o.item else None,
                    o.item.room if o.item else o.room,
                ]
            )
    require(sorted(x[0] for x in out) == list(range(1, len(c.options) + 1)))
    return out


def status(b, a, p):
    r = b.s.routines[a]
    return {
        "activity": b.goal(a),
        "available": b.available(a),
        "talkable": bool(b.talkable(a)),
        "must_leave": b.must_leave(a),
        "busy": a in b.busy,
        "review_busy": bool(review.busy(b.s, a)),
        "interruptible": r.activity.interruptible if r.activity else None,
        "protected": b.goal(a) in parallel.PROTECTED,
        "cool": b.cool(a, p, "talk") in b.z.cooldown,
        "pending": any(a in (v.sender, v.receiver) for v in b.z.pending.values()),
        "chat": any(a in h.members for h in b.z.chats.values()),
    }


def track(mark, s, a):
    if not mark:
        return None
    f = s.position(a)
    r = s.routines[a]
    return {
        "source": mark["minute"],
        "valid": s.current_time - mark["minute"] < 10,
        "destination": f.location_id == mark["dest"],
        "stationary": not f.destination_id,
        "version": r.version == mark["version"],
        "head": bool(
            r.plan and r.plan.items and r.plan.items[0].model_dump() == mark["head"]
        ),
    }


class Stop(Exception):
    pass


def trial(day, initial, event, original):
    a, p = event["actor"], event["target"]
    for x in (event["self"], event["other"]):
        if x["review_busy"] or x["must_leave"] or x["cool"] or not x["talkable"]:
            return {"stop": "constraint"}
    if not event["perceived"] or event["travel"] or event["slot"]:
        return {"stop": "unresolved"}

    def build(relax):
        d = deepcopy(initial, {id(initial.memory.store): initial.memory.store})
        # fixed/remote admits face only. No remote contacts are unlocked.
        if relax and "filter" not in event:
            # Counterfactual new-peer edge only. Leave window and all other checks intact.
            d.s.social.seen[a].remove(p)
        elif relax:
            states = d.s.social.window_state[a]
            k = str(event["filter"]["window"])
            require(d.windows.mode == "fixed" and states[k] == "face")
            states[k] = "remote"
        batches = []

        class Capture(parallel.Batch):
            def __init__(self, d):
                super().__init__(d)
                batches.append(self)

        result = {}

        def halt(kind, contexts):
            require(kind == "decide")
            if a in contexts:
                c = contexts[a]
                g = copy(day.g)
                g.origin = {}
                g.people = deepcopy(day.g.people)
                g.windows = d.windows
                r = Gateway.prepare(
                    g,
                    d.s,
                    a,
                    c,
                    kind,
                    "audit",
                    "audit",
                    d.cfg.start,
                    d.cfg.social.memory_chars,
                )
                result["options"] = [o.choice for o in c.options]
                if r.body:
                    result.update(
                        menu=wire(c, r, batches[0].bindings),
                        sha=quote(r.body)["sha256"],
                    )
            raise Stop

        with patch.object(social, "Batch", Capture):
            try:
                original(d, halt)
            except Stop:
                if relax and "filter" not in event:
                    result["next"] = [
                        x["reason"] for x in d.windows.pending if x["actor"] == a
                    ]
                return result
        raise AssertionError

    base = build(False)
    require(base == event.get("_original", {}))
    if "filter" not in event:
        result = build(True)
        return {
            "stop": result["next"] or ["no_trigger"],
            "additional": 0 if not result.get("menu") else None,
        }
    if event["filter"]["reason"] != "spent_face":
        return {"stop": "already_offered"}
    changed = build(True)
    picks = [x[0] for x in changed.get("menu", []) if x[1:3] == ["talk", p]]
    return {
        "stop": "menu" if picks else "no_talk",
        "picks": picks,
        "reuse": bool(base.get("menu")),
        "additional": int(bool(picks) and not base.get("menu")),
        "options": changed.get("options", []),
    }


class Probe:
    def __init__(self, day):
        self.day = day
        self.events = []
        self.requests = {}
        self.arrivals = []
        self.at_arrival = {}
        self.commits = {}
        self.sequence = 0
        self.n = 0

    def run(self, cp):
        day = self.day
        schedule = parallel.schedule
        prepare = parallel.Batch.prepare
        filter_ = Windows.filter
        invoke = Gateway.invoke_batch
        arrivals = review.arrivals
        current = {}
        batches = []

        resolve = Windows.resolve
        commit = Windows.commit

        def observe_resolve(w, b, contexts, choices):
            def record(z, row, legal):
                actor = row["actor"]
                key = (row["minute"], actor, row["window"])
                require(key not in self.commits and choices.get(actor))
                commit(z, row, legal)
                self.commits[key] = [
                    choices[actor].choice,
                    z.window_state[actor][str(row["window"])],
                ]

            with patch.object(Windows, "commit", staticmethod(record)):
                return resolve(w, b, contexts, choices)

        def observe_filter(w, b, a, *args):
            raw = [list(x[:2]) for x in b.extra[a]]
            ok = filter_(w, b, a, *args)
            for (actor, p), e in current.items():
                if actor == a:
                    e.update(
                        filter_order=len(w.pending),
                        raw=raw,
                        kept=[list(x[:2]) for x in b.extra[a]],
                        filter=w.pending[-1],
                        mode=w.mode,
                    )
            return ok

        def observe_prepare(b, a):
            batches.append(b)
            before = b.z.seen.get(a, []).copy()
            prepare(b, a)
            for (actor, p), e in current.items():
                if actor == a:
                    after = b.z.seen.get(a, []).copy()
                    e["phases"].append(2)
                    e.update(
                        seen=[before, after],
                        new_peer=p in after and p not in before,
                        reasons=b.s.routines[a].reasons.copy(),
                        self=status(b, a, p),
                        other=status(b, p, a),
                    )

        def arrive(day, b, contexts, new):
            checks = {a: track(m, b.s, a) for a, m in day.travel.items()}
            arrivals(day, b, contexts, new)
            for a, x in checks.items():
                self.arrivals.append(
                    {
                        "t": b.t,
                        "actor": a,
                        "tests": x,
                        "original": a in contexts,
                        "added": a in new,
                        "seen": b.z.seen.get(a, []),
                        "spent_new": any(
                            w["minute"] == b.t
                            and w["actor"] == a
                            and w["reason"] == "spent_face"
                            and "new_peer" in w["triggers"]
                            for w in day.g.windows.pending
                        ),
                    }
                )

        def request(g, s, contexts, kind, requests, *args):
            if kind == "decide":
                for a, r in requests.items():
                    c = contexts[a]
                    item = {"options": [o.choice for o in c.options]}
                    if r.body:
                        item.update(
                            menu=wire(c, r, batches[-1].bindings if batches else {}),
                            sha=quote(r.body)["sha256"],
                        )
                    self.requests[r.execution] = item
                    for (actor, p), e in current.items():
                        if actor == a:
                            e["phases"].append(3)
                            e.update(
                                _original=item,
                                _key=r.execution,
                                route=review.route(c),
                                context_reasons=c.reasons,
                            )
            return invoke(g, s, contexts, kind, requests, *args)

        def boundary(d, ask):
            s = d.s
            t = s.current_time
            self.n += 1
            for move in d.events:
                if (
                    move.event_type == "RESIDENT_MOVE_COMPLETED"
                    and move.scheduled_minute == t
                ):
                    self.at_arrival[t, move.actor_id, move.location_id] = [
                        aliases(move.actor_id)[v]
                        for v in visible(s, move.actor_id) or ()
                    ]
            batches.clear()
            for a, p in permutations(ACTORS, 2):
                f, h = s.position(a), s.position(p)
                if (
                    t >= 1155
                    and f.location_id
                    and f.location_id == h.location_id
                    and all(
                        x.current_activity not in ("sleep", "move")
                        and not x.destination_id
                        for x in (f, h)
                    )
                ):
                    self.sequence += 1
                    current[a, p] = {
                        "sequence": self.sequence,
                        "moves_before": [
                            [j, move.actor_id]
                            for j, move in enumerate(d.events, 1)
                            if move.event_type == "RESIDENT_MOVE_COMPLETED"
                            and move.scheduled_minute == t
                            and move.location_id == f.location_id
                        ],
                        "phases": [1],
                        "id": f"E{self.n}.{len(current) + 1}",
                        "t": t,
                        "actor": a,
                        "target": p,
                        "room": f.location_id,
                        "perceived": p in [aliases(a)[k] for k in visible(s, a) or ()],
                        "travel": track(day.travel.get(a), s, a),
                        "slot": review.SLOTS.get(t) == a,
                    }
            if current:
                initial = deepcopy(d, {id(d.memory.store): d.memory.store})
            schedule(d, ask)
            for (a, p), e in current.items():
                f = s.position(a)
                e["phases"].append(4)
                e.update(
                    after_window=(s.social.window_state or {}).get(a, {}).copy(),
                    post=[f.current_activity, f.location_id, f.destination_id],
                    peer_post=s.position(p).current_activity,
                )
                if (e.get("filter") and ["talk", p] in e["raw"]) or (
                    "filter" not in e
                    and "seen" in e
                    and p in e["seen"][0]
                    and not e.get("_key")
                ):

                    def fingerprint():
                        return digest(
                            [
                                s.model_dump(),
                                vars(day.book),
                                day.decisions,
                                day.g.pending,
                                d.windows.pending,
                                sorted(day.g.used),
                                {a: p.snapshot() for a, p in day.g.people.items()},
                                random.getstate(),
                                self.requests,
                            ]
                        )

                    old = fingerprint()
                    with (
                        patch.object(parallel.Batch, "prepare", prepare),
                        patch.object(Windows, "filter", filter_),
                    ):
                        e["trial"] = trial(day, initial, e, schedule)
                    require(old == fingerprint())
                self.events.append(e)
            current.clear()

        with (
            patch.object(parallel, "schedule", boundary),
            patch.object(parallel.Batch, "prepare", observe_prepare),
            patch.object(Windows, "filter", observe_filter),
            patch.object(Windows, "resolve", observe_resolve),
            patch.object(Gateway, "invoke_batch", request),
            patch.object(review, "arrivals", arrive),
        ):
            for cmd, kw in cp["commands"][2:]:
                day.execute(cmd, **kw)
        day.finish()
        require(day.checkpoint() == cp)
