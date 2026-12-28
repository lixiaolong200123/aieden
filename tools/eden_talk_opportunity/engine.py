"""Offline adapter installed for one Day.commit at a time (single process)."""

import json
from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import asdict
from itertools import combinations
from unittest.mock import patch

from eden import social
from eden.core import Conflict
from eden.decisions import bind, reference
from eden.p34a2_route import Windows
from eden.p34b1 import parallel
from eden.p34b2a import review
from eden.p34b2a.engine import Gateway, business
from eden.p34b2b.people import Observed, variant
from eden.pilot import quote, require
from eden.projection import digest

from tools.eden_encounter_audit.probe import wire

from .state import Ledger, mutual, pair


def window(b):
    return max(
        (b.t // 1440 * 1440 + w for w in b.cfg.windows if w <= b.t % 1440), default=None
    )


def removed(win, b, a, w, peers, triggers, raw, blocks):
    if (
        win.mode == "fixed"
        and win.pending[-1]["reason"] == "spent_face"
        and w == window(b)
    ):
        if peers and not any(k == "talk" for k, _, _ in raw):
            blocks.append([b.t, a, None, "no_raw_talk"])
        for k, p, f in raw:
            if k != "talk" or any(x[:2] == (k, p) for x in b.extra[a]):
                continue
            if p in b.previous or p not in peers or "new_peer" not in triggers:
                blocks.append([b.t, a, p, "not_new"])
            else:
                b.filtered[a, p] = deepcopy(f)


def check(b, a, p, fields, c):
    t = b.t
    if (
        fields
        != {
            "activity": "talk",
            "room": b.room(a),
            "window": [t + 1, t + b.cfg.reply_minutes],
        }
        or b.cfg.reply_minutes <= 1
    ):
        return "invalid"
    if not mutual(b.s, a, p):
        return "visibility"
    for x, y in ((a, p), (p, a)):
        if review.busy(b.s, x) or x in b.busy:
            return "busy"
        if not b.talkable(x) or b.must_leave(x):
            return "life"
        if b.cool(x, y, "talk") in b.z.cooldown:
            return "cooldown"
    if c:
        if any(o.choice == "talk" and o.peer == reference(a, p) for o in c.options):
            return "original"
        if any(
            o.choice
            in social.RESPONSES
            | {
                "withdraw",
                "say",
                "stay",
                "pass",
                "exit",
                "bye",
                "cancel",
                "go",
                "leave",
                "visit_stay",
            }
            for o in c.options
        ):
            return "priority"
    return None


def projected(day, b, c):
    g = copy(day.g)
    g.origin = {}
    a = c.actor_id
    r = Gateway.prepare(
        g,
        b.s,
        a,
        c,
        "decide",
        "offline",
        "offline",
        b.d.cfg.start,
        b.d.cfg.social.memory_chars,
    )
    if c.reasons == [review.REVIEW]:
        book = deepcopy(day.book)
        book.see(b.s, b.t)
        r = variant(c, r, book, day.mode)
    require((r.body is not None) == (review.route(c) == "social"))
    return r


def preview(day, b, c, bindings):
    r = projected(day, b, c)
    if r.body is None:
        return None
    menu = wire(c, r, bindings)
    data = json.loads(r.body["messages"][1]["content"])
    data.pop("options")
    # Reject any extra trimming during projection, including a local-to-social conversion.
    require(len(data["episodes"]) == len(c.episodes))
    return quote(r.body), menu, data


def candidates(b, contexts, ledger, rows):
    result = {}
    w = window(b)
    for (a, p), fields in sorted(b.filtered.items()):
        reason = check(b, a, p, fields, contexts.get(a)) or ledger.reason(a, p, b.t, w)
        rows.append([b.t, a, p, reason])
        if reason in ("target", "reunion"):
            result.setdefault(a, {})[p] = reason
    return result


def construct(day, b, contexts, ledger, rows):
    plans = {}
    for a, extra in candidates(b, contexts, ledger, rows).items():
        old = contexts.get(a)
        c = deepcopy(old) if old else review.context(b.s, a, "new_peer")
        if not old:
            if not c.options and b.goal(a) in parallel.PROTECTED:
                act = b.s.routines[a].activity
                review.add(
                    c,
                    "continue",
                    item=act.item.model_copy(update={"remaining": act.end - b.t}),
                )
            if not c.options and b.goal(a) == "idle":
                x = c.plan.items[0]
                if x.earliest > b.t:
                    review.add(
                        c,
                        "continue",
                        item=review.life.wait(
                            b.room(a), b.t, min(60, x.earliest - b.t)
                        ),
                    )
            review.enrich(b.d, c)
        if not any(o.choice == "continue" and o.valid_at == b.t for o in c.options):
            rows.append([b.t, a, None, "no_keep"])
            continue
        bindings = {}
        for p in extra:
            review.add(c, "talk", p, **b.filtered[a, p])
            bindings[c.options[-1].option_id] = p
        try:
            prior = preview(day, b, old, b.bindings) if old else None
            built = preview(day, b, c, b.bindings | bindings)
            require(built is not None)
            q, menu, data = built
            if prior:
                require(prior[2] == data)
            require(all(sum(x[1:3] == ["talk", p] for x in menu) == 1 for p in extra))
        except (Conflict, ValueError, KeyError, IndexError):
            rows.append([b.t, a, None, "construction"])
            continue
        plans[a] = (c, bindings, extra, q, prior)
    new = {a for a, plan in plans.items() if plan[4] is None}
    if not ledger.admit(b.t, new):
        for a in sorted(new):
            del plans[a]
            rows.append([b.t, a, None, "global_cap"])
    return plans


class Experiment(Observed):
    def __init__(
        self, *args, policy="BASE", threshold=30, shadow=False, begin=1155, **kw
    ):
        self.ledger = Ledger(policy, threshold)
        self.shadow = shadow
        self.begin = begin
        self.log = []
        self.blocks = []
        self.actions = []
        self.worlds = {}
        self.selected = {}
        super().__init__(*args, **kw)
        require(self.g.adapter is None and self.g.windows.mode == "fixed")

    def snapshot(self):
        data = {
            "day": self.checkpoint(),
            "ledger": asdict(self.ledger),
            "begin": self.begin,
            "shadow": self.shadow,
            "cut": self.g.cut,
        }
        return data | {"digest": digest(data)}

    @classmethod
    def resume(cls, path, snap, strategy=None):
        require(
            digest({k: v for k, v in snap.items() if k != "digest"}) == snap["digest"]
        )
        cp = snap["day"]
        state = Ledger(**deepcopy(snap["ledger"]))
        day = cls(
            path,
            cp,
            cp["scope"],
            level=cp["level"],
            mode=cp.get("mode", "H"),
            cut=snap["cut"],
            strategy=strategy,
            policy=state.mode,
            threshold=state.threshold,
            begin=snap["begin"],
            shadow=snap["shadow"],
        )
        for cmd, kw in cp["commands"][2:]:
            day.execute(cmd, **kw)
        require(day.snapshot() == snap)
        return day

    def commit(self, command, **kw):
        ledger = deepcopy(self.ledger)
        log, blocks, actions = [], [], []
        if command == "advance":
            ledger.settle(
                self.e._state, kw["target"], self.e._config.simulation.social.windows
            )
        installed = review.installed
        schedule = parallel.schedule
        prepare = parallel.Batch.prepare
        filter_ = Windows.filter
        close = social.Batch.close
        propose = social.Batch.propose
        invoke = Gateway.invoke_batch
        batch = None
        ordinary = None
        planned = {}
        actual = {}
        expected = {}
        selected = {}

        def capture(b, a):
            nonlocal batch
            if batch is not b:
                batch = b
                b.filtered = {}
                for u, v in combinations(sorted(b.s.routines), 2):
                    if b.room(u) and b.room(u) == b.room(v):
                        ledger.meet(u, v, b.t, window(b))
            b.previous = set(b.z.seen.get(a, ()))
            return prepare(b, a)

        def filtered(win, b, a, w, peers, triggers):
            raw = list(b.extra[a])
            ok = filter_(win, b, a, w, peers, triggers)
            removed(win, b, a, w, peers, triggers, raw, blocks)
            return ok

        def opened(b, a, p, o, previous=None):
            result = propose(b, a, p, o, previous)
            if o.choice == "talk":
                actions.append([b.t, "proposed", a, p])
            return result

        def closed(b, p, status, by=None):
            if status in ("declined", "withdrawn") and window(b) is not None:
                ledger.refused[f"{window(b)}/{pair(p.sender, p.receiver)}"] = True
            if p.activity == "talk":
                actions.append([b.t, status, p.sender, p.receiver])
            return close(b, p, status, by)

        def scheduled(d, ask):
            def remember(kind, contexts):
                nonlocal ordinary
                if kind == "decide":
                    ordinary = contexts
                return ask(kind, contexts)

            return schedule(d, remember)

        def verify(g, s, contexts, kind, requests, *rest):
            if kind == "decide":
                if planned:
                    require(set(contexts) == set(requests) == set(expected))
                    require(
                        {
                            a: quote(r.body) if r.body is not None else None
                            for a, r in requests.items()
                        }
                        == expected
                    )
                for a, r in requests.items():
                    if not r.body:
                        continue
                    c = contexts[a]
                    menu = wire(c, r, batch.bindings if batch else {})
                    q = quote(r.body)
                    if a in planned and not self.shadow:
                        require(q == planned[a][3])
                    actual[a] = [menu, q]
            responses = invoke(g, s, contexts, kind, requests, *rest)
            if kind == "decide":
                for a, c in contexts.items():
                    o = bind(c, responses[a][0])
                    require(o is not None)
                    selected[c.minute, a] = digest(o.model_dump(exclude={"option_id"}))
            return responses

        def merge(ask, kind, contexts):
            if kind != "decide" or not batch:
                return ask(kind, contexts)
            b = batch
            if b.t >= self.begin and self.ledger.mode != "BASE":
                planned.update(construct(self, b, contexts, ledger, blocks))
            independent = set(planned) - contexts.keys()
            sent = dict(contexts)
            if planned:
                for a, c in contexts.items():
                    if a in planned:
                        prior = planned[a][4]
                        expected[a] = prior[0] if prior else None
                    else:
                        r = projected(self, b, c)
                        expected[a] = quote(r.body) if r.body is not None else None
            if not self.shadow:
                for a, (c, bindings, _, q, _) in planned.items():
                    expected[a] = q
                    b.bindings.update(bindings)
                    if a in contexts:
                        contexts[a].options = c.options
                    else:
                        sent[a] = c
            replies = ask(kind, dict(sorted(sent.items())))
            require(set(actual) == {a for a, q in expected.items() if q} or not planned)
            for a in sorted(set(actual) | planned.keys()):
                extra = {}
                delta = cost = 0
                if a in planned:
                    c, _, extra, q, prior = planned[a]
                    delta = q["wire_bytes"] - (prior[0]["wire_bytes"] if prior else 0)
                    cost = q["estimated_cost"] - (
                        prior[0]["estimated_cost"] if prior else 0
                    )
                targets = {x[2] for x in actual.get(a, [[]])[0] if x[1] == "talk"}
                if a in actual:
                    o = bind(sent[a], replies[a])
                    require(o is not None)
                    choice = o.choice
                else:
                    choice = None
                if extra and not self.shadow:
                    require(set(extra) <= targets)
                    if a in independent:
                        if choice == "continue":
                            replies.pop(a)
                        else:
                            require(choice == "talk")
                            ordinary[a] = sent[a]
                            b.resumed.add(a)
                targets.update(extra)
                if targets:
                    new = bool(extra and prior is None)
                    ledger.record(b.t, window(b), a, targets, extra, new)
                    log.append(
                        {
                            "t": b.t,
                            "a": a,
                            "targets": sorted(targets),
                            "extra": extra,
                            "new": new,
                            "independent": a in independent,
                            "converted": bool(
                                extra and a not in independent and not prior
                            ),
                            "choice": choice,
                            "bytes": delta,
                            "reserve": cost,
                        }
                    )
            return replies

        @contextmanager
        def scope(day):
            with installed(day):
                original = parallel.boundary

                def boundary(d, ask):
                    return original(d, lambda k, c: merge(ask, k, c))

                with patch.object(parallel, "boundary", boundary):
                    yield

        with (
            patch.object(review, "installed", scope),
            patch.object(parallel, "schedule", scheduled),
            patch.object(parallel.Batch, "prepare", capture),
            patch.object(Windows, "filter", filtered),
            patch.object(social.Batch, "close", closed),
            patch.object(social.Batch, "propose", opened),
            patch.object(Gateway, "invoke_batch", verify),
        ):
            # The later-offer fixture remembers only successfully committed observations.
            offers = getattr(self.g.strategy, "first_offer", {})
            saved = offers.copy()
            try:
                events = super().commit(command, **kw)
            except BaseException:
                offers.clear()
                offers.update(saved)
                raise
        self.ledger = ledger
        self.log.extend(log)
        self.blocks.extend(blocks)
        self.actions.extend(actions)
        self.selected.update(selected)
        self.worlds[self.e._state.current_time,] = business(self.e._state)
        return events
