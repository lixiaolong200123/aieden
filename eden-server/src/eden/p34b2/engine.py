"""Scoped hooks for the isolated B-1 runner. No state on the production engine."""

import json
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from .. import life, p34a2_route, p34a_run, social
from ..memory import compact
from ..p34a3.history import payload
from ..p34a_route import ACTORS
from ..p34b1 import parallel
from ..pilot import quote, require
from ..projection import digest
from .state import INITIAL, VERSION, Person, display, visible

MODES = ["H", "N", "DYN"]


def transform(r, mode, values, scope):
    require(mode in MODES)
    body = deepcopy(r.body)
    data = payload(r)
    require("inner_state" not in data)
    if mode != "H":
        data["inner_state"] = display(INITIAL if mode == "N" else values)
        content = compact(data)
        body["messages"][1]["content"] = content
        del data["inner_state"]
        require(
            compact(data) == r.body["messages"][1]["content"]
            and max(
                len(content), len(r.view.payload) + len(content) - len(compact(data))
            )
            <= r.limits[0]
        )
    require(len(body["messages"][1]["content"]) <= r.limits[0])
    context = digest([r.context, quote(body)])
    return replace(
        r,
        body=body,
        context=context,
        execution=digest([VERSION, scope, mode, r.execution, context]),
    )


class Trial(parallel.Trial):
    def prepare(self, s, a, c, kind, *args):
        r = super().prepare(s, a, c, kind, *args)
        if not r.body or self.mode is None:
            return r
        return transform(r, self.mode, self.people[a].values, ["B", s.run_id])

    def invoke_batch(self, s, contexts, kind, requests, *args):
        for a, r in requests.items():
            if r.body:
                self.outgoing.append((contexts[a], r, self.people[a].values))
        return super().invoke_batch(s, contexts, kind, requests, *args)


def receive(people, event):
    key = event["key"]
    members = set(event["members"])
    speaker = event["speaker"]
    require(speaker in members)
    people[speaker].spoke.add(key)
    for a in members.intersection(event["receivers"], event["listeners"]) - {speaker}:
        people[a].heard.add(key)


def attach(e, mode, capture):
    g = e.gateway
    g.mode = mode
    g.people = {
        a: Person(e._state.residents[a].personality)
        for a in (e._state.routines or ACTORS)
    }
    g.trace = []
    original = e.execute

    def execute(command, **kwargs):
        before = e._state
        saved = g.people
        g.people = deepcopy(saved)
        g.outgoing = []
        speech = []
        blocks = []
        rows = {a: {"before": p.snapshot()} for a, p in saved.items()}

        def perceive(s):
            for a, p in g.people.items():
                peers = visible(s, a)
                rows[a].update(
                    visible=None if peers is None else sorted(peers),
                    fresh=p.contact(peers),
                    pre=p.snapshot(),
                )

        def boundary(d, ask):
            perceive(d.s)
            parallel.boundary(d, ask)

        class Evidence(parallel.Batch):
            def speak(self, h, a, o):
                start = len(self.d.audit)
                super().speak(h, a, o)
                records = [
                    (x[1], x[2], x[4], json.loads(x[6])) for x in self.d.audit[start:]
                ]
                ((idx, speaker, _, u),) = [x for x in records if x[2] == "utterance"]
                require(speaker == a and h.key == u["key"])
                listeners = [
                    b
                    for _, b, k, v in records
                    if k == "episode"
                    and v.get("source") == idx
                    and v["key"] == h.key
                    and v["view"]["kind"] == "heard"
                    and v["view"]["role"] == "listener"
                ]
                speech.append(
                    {
                        "id": idx,
                        "key": h.key,
                        "speaker": a,
                        "members": list(h.members),
                        "receivers": u["receivers"],
                        "listeners": listeners,
                        "form": o.choice,
                        "private": h.private,
                    }
                )

            def blocked(self, p):
                blocks.append(
                    {
                        "key": p.key,
                        "busy": [
                            getattr(self.busy.get(a), "key", None)
                            for a in (p.sender, p.receiver)
                        ],
                        "actions": [
                            self.actions.get(a) for a in (p.sender, p.receiver)
                        ],
                    }
                )
                super().blocked(p)

        try:
            if command == "advance":
                for a, p in g.people.items():
                    rows[a]["interval"] = p.advance(
                        before, a, kwargs["target"], e._config.simulation.physiology
                    )
            with (
                patch.object(life, "boundary", boundary),
                patch.object(social, "Batch", Evidence),
            ):
                result = original(command, **kwargs)
        except BaseException:
            g.people = saved
            g.outgoing = []
            raise
        s = e._state
        if "pre" not in rows[ACTORS[0]]:
            if s.current_time == e.limit:
                for a, p in g.people.items():
                    rows[a].update(visible=None, fresh=[], pre=p.snapshot())
            else:
                perceive(s)
        for event in speech:
            receive(g.people, event)
        for a, p in g.people.items():
            rows[a].update(exchange=p.settle(), post=p.snapshot(), stats=p.stats())
        outbound = [
            {
                "actor": c.actor_id,
                "fields": payload(r).get("inner_state"),
                "quote": quote(r.body),
            }
            for c, r, _ in g.outgoing
        ]
        entry = {
            "version": VERSION,
            "world_version": s.world_version,
            "world": digest(s.model_dump()),
            "minute": s.current_time,
            "command": command,
            "people": rows,
            "speech": speech,
            "blocks": blocks,
            "outbound": outbound,
        }
        entry["digest"] = digest(entry)
        g.trace.append(entry)
        if capture is not None:
            capture.extend(g.outgoing)
        return result

    e.execute = execute
    return e


def simulate(
    folder,
    adapter=None,
    record=None,
    checkpoint=None,
    prefix=False,
    *,
    mode="DYN",
    capture=None,
    expected=None,
):
    engines = []
    start = p34a_run.start

    def create(*args, **kw):
        e = attach(start(*args, **kw), mode, capture if not engines else None)
        if engines:
            shadow_execute = e.execute

            def verify_step(*args, **kwargs):
                result = shadow_execute(*args, **kwargs)
                require(e.gateway.trace[-1] == engines[0].gateway.trace[-1])
                return result

            e.execute = verify_step
        engines.append(e)
        return e

    save = p34a_run.save

    def persist(path, cp):
        trace = engines[0].gateway.trace
        require(trace[-1]["world"] == cp["world"])
        save(
            path,
            cp
            | {
                "inner": trace,
                "binding": digest([cp["digest"], cp["world"], trace[-1]["digest"]]),
            },
        )

    if record and "inner" in record:
        expected = record["inner"]
        record = {k: v for k, v in record.items() if k != "inner"}
    with (
        patch.object(p34a2_route, "Trial", Trial),
        patch.object(p34a_run, "start", create),
        patch.object(p34a_run, "save", persist),
    ):
        data, ev = p34a_run.run(folder, adapter, record, checkpoint, prefix)
    main = engines[0].gateway
    if len(engines) > 1:
        require(engines[1].gateway.trace == main.trace)
    if expected is not None:
        require(expected == main.trace)
    data["inner"] = main.trace
    return data, ev
