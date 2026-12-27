"""Observer-local histories. No world or RNG writes."""

import json
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from ..decisions import observe, reference
from ..memory import compact
from ..p34a_route import ACTORS
from ..p34b1 import parallel
from ..p34b2.state import visible
from ..p34b2a.engine import Day
from ..p34b2a.review import REVIEW
from ..pilot import quote, require
from ..projection import digest

VERSION = "p34b2b-v1"


def aliases(a):
    return {reference(a, b): b for b in ACTORS if b != a}


class Book:
    def __init__(self):
        self.version = VERSION
        self.records = {a: {} for a in ACTORS}
        self.active = {}
        self.evidence = {}
        self.cursor = 420

    def record(self, a, ref):
        require(ref in aliases(a))
        return self.records[a].setdefault(
            ref,
            {
                "name": None,
                "room": None,
                "last": None,
                "segments": 0,
                "minutes": 0,
                "interaction": None,
                "sessions": {},
            },
        )

    def contact(self, a, p, room, public, start, end):
        # [start,end) is settled. An empty interval is a pre-choice sighting.
        row = self.record(a, p.ref)
        require(row["name"] in (None, p.name) and end >= start)
        key = a + "/" + p.ref
        if self.active.get(key) != room:
            row["segments"] += 1
        self.active[key] = room
        row.update(
            name=p.name,
            room=room if public else None,
            last=max(start, end - 1),
            source=[
                max(start, end - 1),
                "minute" if end > start else "perception",
                p.ref,
            ],
        )
        row["minutes"] += end - start

    def see(self, s, end):
        start = s.current_time
        require(start == self.cursor and end >= start)
        peers = {a: visible(s, a) for a in ACTORS}
        active = {}
        for a, refs in peers.items():
            if not refs:
                continue
            obs = observe(s, a)
            for p in obs.peers:
                if p.ref not in refs:
                    continue
                b = aliases(a)[p.ref]
                if reference(b, a) not in (peers[b] or ()):
                    continue
                require(s.position(b).location_id == obs.room)
                self.contact(a, p, obs.room, not s.rooms[obs.room].owner_id, start, end)
                active[a + "/" + p.ref] = obs.room
        self.active = active
        self.cursor = end

    def note(self, a, ref, t, key, kind, direction):
        token = digest([a, ref, key, kind, direction, t if kind == "speech" else None])
        if token in self.evidence:
            return
        r = self.record(a, ref)
        self.evidence[token] = [t, "after", a, ref, key, kind, direction]
        r["interaction"] = [t, kind, direction]
        if kind == "speech":
            r["sessions"][key] = r["sessions"].get(key, 0) | (
                1 if direction == "sent" else 2
            )

    def episode(self, a, event):
        v = event["view"]
        kind = v["kind"]
        if kind not in ("invitation", "counter", "door", "response"):
            return
        sent = v["role"] == "sender"
        if kind == "response":
            kind = v["outcome"]
            if kind not in ("accepted", "declined", "withdrawn", "countered"):
                return
            sent = v["by"] == "self"
        elif kind == "door":
            kind = v["outcome"]
            if kind == "allowed":
                sent = False
        self.note(
            a,
            v["peer"],
            v["minute"],
            event["key"],
            kind,
            "sent" if sent else "received",
        )

    def speech(self, t, u):
        a = u["speaker"]
        require(a in u["members"])
        for b in sorted(
            set(u["members"]).intersection(u["receivers"], u["listeners"]) - {a}
        ):
            self.note(a, reference(a, b), t, u["key"], "speech", "sent")
            self.note(b, reference(b, a), t, u["key"], "speech", "received")

    def lookup(self, a, ref, t, mode):
        require(mode in ("I", "M") and ref in aliases(a))
        r = self.records[a].get(ref, {})
        out = {"peer": ref, "name": r.get("name")}
        if mode == "I":
            return out
        seen = r.get("last")
        x = r.get("interaction")
        require((seen is None or seen <= t) and (not x or x[0] < t))
        return out | {
            "last_seen_room": r.get("room"),
            "last_seen_age_min": None if seen is None else t - seen,
            "encounters": r.get("segments") if seen is not None else None,
            "co_present_min": r.get("minutes") if seen is not None else None,
            "last_interaction": {"kind": x[1], "direction": x[2], "age_min": t - x[0]}
            if x
            else None,
            "bilateral_chats": sum(v == 3 for v in r["sessions"].values())
            if r
            else None,
        }


def peers(c, r):
    data = json.loads(json.loads(compact(r.body).encode())["messages"][1]["content"])
    result = []
    for kind, rows in data["options"].items():
        for pick, fields in rows:
            opt = c.options[r.original(r.execution, pick)["pick"] - 1]
            require(opt.choice == kind and opt.peer == fields.get("peer"))
            if kind in ("seek", "knock") and opt.peer and opt.peer not in result:
                result.append(opt.peer)
    return result


def variant(c, r, book, mode):
    require(mode in ("H", "I", "M"))
    if mode == "H" or not r.body or c.reasons != [REVIEW]:
        return r
    refs = peers(c, r)
    if not refs:
        return r
    body = deepcopy(r.body)
    user = body["messages"][1]
    data = json.loads(user["content"])
    require("people" not in data)
    people = [book.lookup(c.actor_id, k, c.minute, mode) for k in refs]
    content = compact(data | {"people": people})
    require(
        max(
            len(content),
            len(r.view.payload)
            + len(content)
            - len(compact(json.loads(r.view.payload)["data"])),
        )
        <= r.limits[0]
    )
    user["content"] = content
    context = digest([r.context, quote(body)])
    result = replace(
        r, body=body, context=context, execution=digest([VERSION, r.execution, context])
    )
    wire = json.loads(compact(body).encode())
    actual = json.loads(wire["messages"][1]["content"])
    require(
        actual.pop("people")
        == [book.lookup(c.actor_id, k, c.minute, mode) for k in peers(c, result)]
    )
    wire["messages"][1]["content"] = compact(actual)
    require(compact(wire) == compact(r.body))
    return result


class Observed(Day):
    def __init__(self, *args, mode="H", **kw):
        self.book = Book()
        self.mode = mode
        self.nodes = {}
        super().__init__(*args, **kw)
        prepare = self.g.prepare

        def request(s, a, c, kind, *rest):
            r = prepare(s, a, c, kind, *rest)
            if kind == "decide" and c.reasons == [REVIEW]:
                self.book.see(s, s.current_time)
                self.nodes[c.minute] = (deepcopy(c), deepcopy(r), deepcopy(self.book))
                return variant(c, r, self.book, self.mode)
            return r

        self.g.prepare = request

    def commit(self, command, **kw):
        before = self.e._state
        old = self.book
        self.book = deepcopy(old)
        original = parallel.boundary

        def perceive(d, ask):
            self.book.see(d.s, d.s.current_time)
            return original(d, ask)

        try:
            if command == "advance":
                self.book.see(before, kw["target"])
            with patch.object(parallel, "boundary", perceive):
                events = super().commit(command, **kw)
        except BaseException:
            self.book = old
            self.nodes.pop(kw.get("target"), None)
            raise
        s = self.e._state
        for row in self.e.store.query(
            "SELECT * FROM private_log WHERE run_id=? AND ordinal>? AND kind='episode' ORDER BY ordinal",
            (s.run_id, before.audit_sequence),
        ):
            self.book.episode(row["owner_id"], json.loads(row["body"]))
        for u in self.g.trace[-1]["speech"]:
            self.book.speech(s.current_time, u)
        return events

    def checkpoint(self):
        cp = super().checkpoint()
        if self.mode == "H":
            return cp
        cp.update(people=digest(vars(self.book)), mode=self.mode)
        cp.pop("binding")
        return cp | {"binding": digest(cp)}

    @classmethod
    def restore(cls, path, cp):
        require(cp.get("mode") == "M")
        day = cls(path, cp, cp["scope"], level=cp["level"], mode="M")
        for cmd, kw in cp["commands"][2:]:
            day.execute(cmd, **kw)
        day.finish()
        require(day.checkpoint() == cp)
        return day
