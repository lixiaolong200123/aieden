"""Scoped observers for one disposable B world. All times are reconstruction ticks."""

import json
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch

from eden.decisions import bind, reference
from eden.memory import MemoryStore, local
from eden.p34a_route import targets
from eden.p34b1 import parallel
from eden.pilot import require
from eden.projection import digest
from eden.world import Draft

from tools.eden_target_branch import observe, world
from tools.eden_target_branch.evidence import CUT
from tools.eden_target_live.runner import Chain

from .journal import Failure, Incomplete


def unique(xs):
    if not xs:
        raise Incomplete("missing source")
    if len(xs) != 1:
        raise Failure("ambiguous source")
    return xs[0]


def classify(a, t, v, writes, reads, formed, frozen, first):
    if v["minute"] > t:
        raise Failure("future")
    w = unique(
        [
            x
            for x in writes
            if x["owner"] == a
            and all(x["view"][k] == v[k] for k in ("episode", "minute", "kind"))
        ]
    )
    if w["view"] != v or not w["authorized"]:
        raise Failure("projection or origin")
    seq = w["ordinal"]
    matches = [
        i
        for i, actor, minute, ordinal, view in reads
        if actor == a
        and minute == t
        and ordinal == seq
        and view == v
        and w["append"] < i < formed
    ]
    if not matches or not formed < frozen < first:
        raise Failure("retrieval or freeze order")
    if v["minute"] < t:
        if not w["append"] < w["commit"] < min(matches):
            raise Failure("uncommitted")
        return "earlier", w, min(matches)
    if (v["kind"], v["knowledge"]) != ("search", "observation") or not w.get(
        "perception"
    ):
        raise Incomplete("unsupported same-minute origin")
    p = w["perception"]
    if not (
        p["actor"] == a
        and p["minute"] == t
        and p["room"] == v["place"]
        and reference(a, p["target"]) == v["peer"]
        and v["outcome"] == ("seen" if p["target"] in p["peers"] else "not_seen")
        and p["enter"] < p["observe"] < w["append"] < first < w["commit"]
    ):
        raise Failure("same-minute rejected")
    return "same_pass", w, min(matches)


class Trace(Chain):
    def __init__(self, m, rows):
        super().__init__(None, m, rows)
        self.ticks = []
        self.writes = []
        self.reads = []
        self.forms = []
        self.batches = []
        self.notes = []
        self.perceptions = []
        self.menus = []
        self.boundaries = []
        self.bindings = []
        self.arbitrations = []

    def tick(self, kind, *evidence):
        self.ticks.append([kind, digest(evidence)])
        return len(self.ticks)

    def write(self, kind, data):
        # The original chain also checks canonical body and hash. Expose the
        # first semantic mismatch without printing a private request or key.
        if self.cursor >= len(self.rows) or self.rows[self.cursor][0] != world.compact(
            [kind, data]
        ):
            raise Failure(f"replay row {self.cursor + 1}")
        super().write(kind, data)

    def settle(self, key, row, receipt):
        self.batches[-1]["answers"].append(self.tick("receipt", row["actor"], receipt))
        return super().settle(key, row, receipt)

    def batch(self, rows, requests):
        batch = {"freeze": self.tick("freeze", rows), "answers": [], "forms": []}
        for row in rows:
            a = row["actor"]
            f = unique(
                [
                    f
                    for f in self.forms
                    if f["logical"] == row["logical"] and f["actor"] == a
                ]
            )
            require(
                f["sha"] == row["quote"]["sha256"]
                and f["body"] == digest(requests[a].body)
            )
            require(
                row["episodes"]
                == [
                    [v["episode"], v["minute"], v["kind"]]
                    for v in f["views"]
                    if v["minute"] >= CUT
                ]
            )
            batch["forms"].append(f)
        self.batches.append(batch)
        result = super().batch(rows, requests)
        batch["mapped"] = self.tick("inverse mapping", result)
        return result

    def commit(self, t, point, decisions, trace=None):
        super().commit(t, point, decisions, trace)
        self.tick("matched commit", t, point)

    def form(self, day, s, a, c, r):
        d = json.loads(r.body["messages"][1]["content"])
        require(d["minute"] == s.current_time == c.minute and c.actor_id == a)
        require(
            d["recent"] == [[x.minute, x.kind, x.detail] for x in c.recent + c.memories]
        )
        require(all(x.minute <= c.minute for x in c.recent + c.memories))
        require(d["episodes"] == c.episodes and d["commitments"] == c.commitments)
        require(
            d["commitments"]
            == [x for x in s.social.agenda.get(a, {}).values() if x["until"] > c.minute]
        )
        refs = targets(c)
        for item in d.get("people", []):
            require(item == day.book.lookup(a, item["peer"], c.minute, "M"))
        peers = sorted(refs[x["ref"]] for x in d["peers"])
        require(peers == sorted(refs[x.ref] for x in c.observation.peers))
        if any(f["logical"] == r.logical for f in self.forms):
            require(
                unique([f for f in self.forms if f["logical"] == r.logical])["body"]
                == digest(r.body)
            )
            return
        for o in c.options:
            if o.choice in ("accept", "decline", "silent", "withdraw"):
                p = unique(
                    [
                        p
                        for p in s.social.pending.values()
                        if local(a, p.key) == o.request
                    ]
                )
                pair = (
                    [p.sender, p.receiver]
                    if o.choice == "withdraw"
                    else [p.receiver, p.sender]
                )
                require(
                    pair == [a, refs[o.peer]]
                    and p.made < c.minute < p.deadline
                    and o.proposal_version == p.version
                )
                self.menus.append((p.key, c.minute, a, o.choice, o.option_id))
        self.forms.append(
            {
                "actor": a,
                "minute": c.minute,
                "logical": r.logical,
                "body": digest(r.body),
                "sha": world.estimate(r.body)["sha256"],
                "views": d["episodes"],
                "peers": peers,
                "room": d["room"],
                "formed": self.tick("formed", a, c.minute, r.body),
            }
        )

    @contextmanager
    def capture(self):
        build = world.build
        prepare = parallel.Batch.prepare
        note = Draft.note
        append = MemoryStore.append
        recent = MemoryStore.recent
        resolve = parallel.Batch.resolve_chats
        commit = world.Experiment.commit

        def instrument(*args, **kwargs):
            day = build(*args, **kwargs)
            original = day.g.prepare

            def request(s, a, c, kind, *rest):
                r = original(s, a, c, kind, *rest)
                if r.body:
                    self.form(day, s, a, c, r)
                return r

            day.g.prepare = request
            return day

        invoke = world.Gateway.invoke_batch

        def bound(g, s, contexts, kind, requests, *args):
            result = invoke(g, s, contexts, kind, requests, *args)
            for a, r in requests.items():
                if s.current_time >= CUT and r.body:
                    c = contexts[a]
                    o = bind(c, result[a][0])
                    require(o is not None)
                    target = targets(c).get(o.peer)
                    self.bindings.append(
                        (
                            c.minute,
                            a,
                            o.choice,
                            target,
                            self.tick("bound", a, o.model_dump()),
                        )
                    )
            return result

        def boundary(day, command, **kw):
            s = day.e._state
            enter = self.tick("boundary", s.model_dump(), kw)
            before = len(self.writes)
            result = commit(day, command, **kw)
            state = day.e._state
            end = self.tick("world commit", state.model_dump())
            for w in self.writes[before:]:
                w["commit"] = end
            self.boundaries.append((state.current_time, enter, end))
            return result

        def perceive(b, a):
            if a in b.z.seeking:
                t = b.t
                room = b.room(a)
                target = b.z.seeking[a]
                peers = sorted(
                    x
                    for x in b.s.rooms[room].occupants
                    if x != a and x in b.s.routines and b.together(a, x)
                )
                require(
                    b.s.position(a).location_id == room
                    and not b.s.position(a).destination_id
                )
                self.perceptions.append(
                    {
                        "actor": a,
                        "minute": t,
                        "room": room,
                        "target": target,
                        "peers": peers,
                        "enter": self.tick("arrived", a, b.s.model_dump()),
                    }
                )
            return prepare(b, a)

        def record(d, a, kind, **body):
            note(d, a, kind, **body)
            if kind in ("search", "personal_fact", "proposal", "episode"):
                i = self.tick(kind, a, d.s.audit_sequence, body)
                self.notes.append(
                    (d.s.audit_sequence, a, d.s.current_time, kind, deepcopy(body), i)
                )

        def written(store, d, a, key, b, kind, *args, **kwargs):
            before = len(store.pending.get(a, ()))
            append(store, d, a, key, b, kind, *args, **kwargs)
            seq, v = deepcopy(store.pending[a][-1])
            t = d.s.current_time
            require(len(store.pending[a]) == before + 1 and seq == d.s.audit_sequence)
            _, _, _, _, event, _ = unique(
                [n for n in self.notes if n[:4] == (seq, a, t, "episode")]
            )
            require(
                event["view"] == v
                and v["peer"] == reference(a, b)
                and v["episode"] == local(a, key)
                and event["key"] == key
            )
            w = {
                "owner": a,
                "ordinal": seq,
                "source": event["source"],
                "view": v,
                "authorized": False,
                "append": self.tick("pending", a, seq, v),
            }
            if kind == "search":
                p = deepcopy(
                    unique(
                        [
                            p
                            for p in self.perceptions
                            if (p["actor"], p["minute"]) == (a, t)
                        ]
                    )
                )
                fact = unique(
                    [
                        n
                        for n in self.notes
                        if n[:4] == (event["source"], a, t, "personal_fact")
                    ]
                )
                obs = unique(
                    [
                        n
                        for n in self.notes
                        if n[:4] == (fact[4]["source"], a, t, "search")
                    ]
                )
                p.update(observe=obs[-1], audit=obs[0])
                found = b in p["peers"]
                require(
                    obs[4] == {"target": b, "room": p["room"], "found": found}
                    and p["target"] == b
                    and p["enter"] < obs[-1] < fact[-1] < w["append"]
                )
                require(
                    key == reference(a, ("seek", t))
                    and v["place"] == p["room"]
                    and v["knowledge"] == "observation"
                    and v["outcome"]
                    == fact[4]["fact"]["detail"]
                    == ("seen" if found else "not_seen")
                )
                w.update(authorized=True, perception=p)
            elif kind in ("invitation", "deadline", "response"):
                proposal = unique(
                    [
                        n[4]
                        for n in self.notes
                        if n[3] == "proposal"
                        and n[4]["key"] == key
                        and n[4]["status"] == "pending"
                    ]
                )
                sender = proposal["sender"] == a
                require(
                    [a, b]
                    == (
                        [proposal["sender"], proposal["receiver"]]
                        if sender
                        else [proposal["receiver"], proposal["sender"]]
                    )
                )
                require(
                    v["role"] == ("sender" if sender else "receiver")
                    and v["activity"] == proposal["activity"]
                    and v["place"] == proposal["room"]
                )
                require(
                    v["knowledge"]
                    == (
                        "direct"
                        if kind == "invitation" and not sender
                        else "experience"
                    )
                )
                if kind == "deadline":
                    require(
                        proposal["deadline"] == t
                        and key in d.s.social.pending
                        and v["outcome"] == "expired"
                    )
                else:
                    require(
                        d.s.position(a).location_id
                        == d.s.position(b).location_id
                        == proposal["room"]
                    )
                    fact = unique(
                        [
                            n
                            for n in self.notes
                            if n[:4] == (event["source"], a, t, "personal_fact")
                        ]
                    )
                    require(
                        fact[4]["source"] == key
                        and fact[4]["fact"]["detail"] == v.get("outcome", v["activity"])
                    )
                    require(
                        any(
                            n[2:4] == (t, "proposal")
                            and n[4]["key"] == key
                            and n[4]["status"] == v.get("outcome", "pending")
                            for n in self.notes
                        )
                    )
                w["authorized"] = True
            self.writes.append(w)

        def read(store, a, minute, *args, **kw):
            result = recent(store, a, minute, *args, **kw)
            for seq, v in result:
                self.reads.append(
                    (
                        self.tick("recent", a, minute, seq, v),
                        a,
                        minute,
                        seq,
                        deepcopy(v),
                    )
                )
            return result

        def arbitrate(b, order):
            for key, t, a, choice, oid in self.menus:
                if b.t == t:
                    require(b.requests[oid] == key)
            actions = deepcopy(b.actions)
            self.arbitrations.append(
                (b.t, self.tick("arbitration", b.t, order, actions), actions)
            )
            return resolve(b, order)

        with (
            patch.object(world.Gateway, "invoke_batch", bound),
            patch.object(world, "build", instrument),
            patch.object(world.Experiment, "commit", boundary),
            patch.object(parallel.Batch, "prepare", perceive),
            patch.object(Draft, "note", record),
            patch.object(MemoryStore, "append", written),
            patch.object(MemoryStore, "recent", read),
            patch.object(parallel.Batch, "resolve_chats", arbitrate),
        ):
            yield

    def verify(self, day):
        evidence = []
        requests = []
        accepted = set()
        history = day.e.store.private_history(day.e._state.run_id)
        episodes = [x for x in history if x["kind"] == "episode"]
        require(len(episodes) == len(self.writes))
        for w in self.writes:
            x = unique([x for x in episodes if x["ordinal"] == w["ordinal"]])
            body = json.loads(x["body"])
            require(
                x["owner_id"] == w["owner"]
                and body["view"] == w["view"]
                and body["source"] == w["source"]
            )
        require(all(w["authorized"] for w in self.writes))
        require(
            len(self.forms) == len(self.bindings) == len(day.batches) == self.adopted
        )
        for number, batch in enumerate(self.batches, 1):
            first = min(batch["answers"])
            freeze = batch["freeze"]
            require(freeze < first <= max(batch["answers"]) < batch["mapped"])
            for f in batch["forms"]:
                t, a = f["minute"], f["actor"]
                _, _, choice, target, bound = unique(
                    [x for x in self.bindings if x[:2] == (t, a)]
                )
                _, entry, commit = unique([x for x in self.boundaries if x[0] == t])
                require(
                    entry < f["formed"] < freeze and batch["mapped"] < bound < commit
                )
                counts = Counter(
                    dict.fromkeys(
                        (
                            "earlier",
                            "same_pass",
                            "same_rejected",
                            "future",
                            "missing",
                            "ambiguous",
                            "unresolved",
                            "prefix",
                        ),
                        0,
                    )
                )
                for v in f["views"]:
                    status, w, read = classify(
                        a, t, v, self.writes, self.reads, f["formed"], freeze, first
                    )
                    require(entry < read)
                    counts[status] += 1
                    if v["minute"] < CUT:
                        counts["prefix"] += 1
                    key = (a, t, v["episode"], v["minute"], v["kind"])
                    require(key not in accepted)
                    accepted.add(key)
                    if status == "same_pass":
                        p = w["perception"]
                        require(
                            p["peers"] == f["peers"]
                            and p["room"] == f["room"]
                            and entry < p["enter"]
                        )
                        seek = unique(
                            [
                                x
                                for x in day.journeys
                                if x.get("arrival") == t and x["actor"] == a
                            ]
                        )
                        require(
                            seek["target"] == p["target"]
                            and seek["peers"] == p["peers"]
                            and seek["dest"] == p["room"]
                        )
                        require(
                            any(
                                x[:4] == (seek["minute"], a, "seek", p["target"])
                                for x in self.bindings
                            )
                        )
                        _, arb, actions = unique(
                            [x for x in self.arbitrations if x[0] == t]
                        )
                        require(actions[a] == choice and bound < arb < commit)
                        later = [
                            x["append"]
                            for x in self.writes
                            if x["view"]["minute"] == t
                            and x["ordinal"] != w["ordinal"]
                            and x["append"] > arb
                        ]
                        evidence.append(
                            {
                                "minute": t,
                                "actor": a,
                                "seek": seek["minute"],
                                "target": p["target"],
                                "peers": p["peers"],
                                "room": p["room"],
                                "outcome": v["outcome"],
                                "kind": v["kind"],
                                "knowledge": v["knowledge"],
                                "audit": [p["audit"], w["source"], w["ordinal"]],
                                "order": {
                                    "boundary": entry,
                                    "arrival": p["enter"],
                                    "observation": p["observe"],
                                    "pending": w["append"],
                                    "recent": read,
                                    "formed": f["formed"],
                                    "freeze": freeze,
                                    "first_answer": first,
                                    "bound": bound,
                                    "arbitration": arb,
                                    "later_pending": later,
                                    "commit": commit,
                                },
                            }
                        )
                requests.append(
                    dict(
                        batch=number,
                        actor=a,
                        minute=t,
                        choice=choice,
                        target=target,
                        **counts,
                    )
                )
        return accepted, requests, evidence


def adapted(accepted):
    fn = parallel.adapt(
        observe.analyze,
        "cdf87121d9fd5f8e238c9f0488b4771fa199e066f64309da38f1ce5424f31590",
        "m < t and (a, ident, m, k)",
        "(a,t,ident,m,k) in proven and (a, ident, m, k)",
    )
    fn.__globals__["proven"] = frozenset(accepted)
    return fn


def analyze(log, day):
    accepted, requests, evidence = log.verify(day)
    report = adapted(accepted)(day)
    if not evidence:
        require(report == observe.analyze(day))
    for decision, request in zip(report["decisions"], requests, strict=True):
        require(
            [request["minute"], request["actor"], request["choice"]]
            == [decision[0], decision[1], decision[3]]
        )
    ev = [
        x
        for x in world.events(day.e.store.private_history(day.e._state.run_id))
        if x["minute"] >= CUT
    ]
    proposals = [
        x
        for x in ev
        if x["kind"] == "proposal"
        and x["status"] == "pending"
        and x["activity"] == "talk"
    ]
    require(len({p["key"] for p in proposals}) == len(proposals))
    for p, chain in zip(proposals, report["chains"], strict=True):
        key = p["key"]
        menus = [
            [t, k]
            for link, t, a, k, _ in log.menus
            if link == key and a == p["receiver"]
        ]
        require(sorted({t for t, _ in menus}) == chain["menus"])
        chain["bound_menu"] = menus
        chain["menu_accept_rate"] = (
            f"{sum(x[2] == 'accept' for x in chain['responses'])}/{len(chain['menus'])}"
            if menus
            else "N/A"
        )
        chain["explicit_responses"] = [
            x for x in chain["responses"] if x[2] in ("accept", "decline", "silent")
        ]
        for t, a, k in chain["responses"]:
            if k in ("accept", "silent", "decline"):
                require([t, k] in menus and a == p["receiver"])
    require(
        not report["incomplete"] and not any(c["pending"] for c in report["chains"])
    )
    utterances = [x for x in ev if x["kind"] == "utterance"]
    heard = [x for x in ev if x.get("memory", {}).get("kind") == "heard"]
    require(
        len(utterances) == sum(len(c["speech"]) for c in report["chains"])
        and len(heard) == sum(len(s[4]) for c in report["chains"] for s in c["speech"])
    )
    report["actual_heard"] = {
        a: sum(e["actor"] == a for e in heard) for a in sorted(day.e._state.routines)
    }
    report["effective_speech"] = {
        a: sum(e["speaker"] == a for e in utterances)
        for a in sorted(day.e._state.routines)
    }
    comparison = report["comparison"]
    departures = [
        x
        for x in report["instant"]
        if any(x == [end, pair, room] for _, end, pair, room in comparison["branch"])
    ]
    report["departures"] = departures
    report["isolated"] = [x for x in report["instant"] if x not in departures]
    report["minutes"] = {
        k: sum(end - start for start, end, *_ in comparison[k])
        for k in ("branch", "history")
    }
    return {
        "requests": requests,
        "same_minute": evidence,
        "business": report,
        "utterances": len(utterances),
        "heard": len(heard),
    }


def replay(m, rows, expected, split):
    from contextlib import ExitStack

    log = Trace(m, rows)
    with ExitStack() as scope:
        scope.enter_context(log.capture())

        def finish(day):
            scope.close()
            require(
                log.cursor == len(rows)
                and log.head == rows[-1][1]
                and log.reason == "complete"
            )
            return analyze(log, day)

        scope.enter_context(patch.object(observe, "analyze", finish))
        result = world.run(log, expected, split=split)
    return result, log.report(), digest(log.ticks)
