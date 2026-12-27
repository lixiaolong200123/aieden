"""Isolated single-process engine. Each real boundary is a transaction."""

from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from .. import p34a2_route, p34a_run
from ..p34a_route import ACTORS
from ..p34b2.engine import Trial, attach
from ..p34b2.state import visible
from ..pilot import require
from ..projection import digest
from . import review

VERSION = "p34b2a-v1"


def semantic(row):
    return {k: v for k, v in row.items() if k not in ("execution", "adopted")}


class Gateway(Trial):
    def prepare(self, *args):
        r = super().prepare(*args)
        return replace(r, execution=digest([VERSION, self.scope, r.execution]))

    def describe(self, a, c, kind, r):
        row = super().describe(a, c, kind, r)
        if kind == "decide" and c.reasons in ([review.REVIEW], [review.ARRIVAL]):
            row["origin"] = c.reasons[0]
            row["menu"] = [o.model_dump(mode="json") for o in c.options]
        return row

    def invoke_batch(self, s, contexts, kind, requests, *args):
        self.tape = {}
        for a, r in requests.items():
            c = contexts[a]
            row = self.describe(a, c, kind, r)
            if s.current_time < self.cut:
                saved = self.source.get(r.logical)
                if (
                    not saved
                    or r.logical in self.used
                    or any(saved.get(k) != v for k, v in semantic(row).items())
                ):
                    raise ValueError(f"语义映射不符 {s.current_time} {a}")
                self.used.add(r.logical)
                self.tape[r.execution] = saved | {"execution": r.execution}
            elif self.strategy:
                action = (
                    self.strategy(c, r)
                    if r.body
                    else r.view.encode(c, args[0](c.model_copy(deep=True)))
                )
                if row["route"] == "rule":
                    action = {"pick": 1}
                self.tape[r.execution] = row | {"action": action}
            else:
                require(self.adapter is not None)
                self.tape = None
        return super().invoke_batch(s, contexts, kind, requests, *args)


def business(s):
    return digest(
        s.model_dump(
            exclude={
                "world_version",
                "event_sequence",
                "run_id",
                "world_id",
                "branch_id",
            }
        )
    )


class Day:
    def __init__(
        self, folder, record, scope="offline", cut=1861, strategy=None, level=0
    ):
        create = p34a_run.create

        def branch(cfg):
            s = create(cfg)
            s.branch_id = record.get("branch", "main")
            return s

        with (
            patch.object(p34a2_route, "Trial", Gateway),
            patch.object(p34a_run, "create", branch),
        ):
            e = p34a_run.start(folder, record=record | {"decisions": []})
        self.e = e
        self.g = g = e.gateway
        g.scope, g.cut, g.strategy = scope, cut, strategy
        rows = [
            x
            for x in record["decisions"]
            if x.get("adopted", True) and x["minute"] < cut
        ]
        g.source = {x["logical"]: x for x in rows}
        require(len(g.source) == len(rows))
        g.used = set()
        self.level = level
        self.points = []
        self.commands = []
        self.decisions = []
        self.windows = []
        self.minutes = []
        self.events = []
        self.travel = {}
        self.journeys = []
        self.checks = []
        self.segment = attach(e, "DYN", None).execute
        e.execute = self.execute
        self.execute("start")
        self.execute("social")
        self.sleep_due = {
            a: next(x.earliest for x in r.plan.items if x.main)
            for a, r in e._state.routines.items()
        }

    def execute(self, command, **kw):
        e = self.e
        self.command_start = start = e._state.current_time
        require(
            command
            in (
                "step",
                "advance",
                "start",
                "social",
                "pause",
                "resume",
                "snapshot",
                "speed",
            )
        )
        if command in ("step", "advance"):
            if command == "step":
                end = min(e.limit, start + e._config.simulation.tick_minutes)
            else:
                n = kw.get("minutes", 0)
                require(type(n) is int)
                end = kw.get("target", start + n)
            require(type(end) is int and start < end <= e.limit)
            self.commands.append([command, kw])
            result = []
            while e._state.current_time < end:
                t = min([end] + [q.scheduled_minute for q in e._state.pending_events])
                if self.level:
                    t = min(
                        [t] + [v for v in review.SLOTS if e._state.current_time < v]
                    )
                result.extend(self.commit("advance", target=t))
            return result
        self.commands.append([command, kw])
        return self.commit(command, **kw)

    def commit(self, command, **kw):
        e, g = self.e, self.g
        g.pending = []
        g.windows.pending = []
        before = e._state
        used = g.used.copy()
        saved = deepcopy((self.travel, self.checks, self.journeys))
        try:
            if not self.level and command == "advance":
                review.sidecar(self, before, kw["target"])
            with review.installed(self):
                events = self.segment(command, **kw)
        except BaseException:
            if command == "advance" and before.current_time > self.command_start:
                self.commands[-1] = ["advance", {"target": before.current_time}]
            else:
                self.commands.pop()
            self.travel, self.checks, self.journeys = saved
            g.used = used
            raise
        s = e._state
        review.track(self, s)
        t = s.current_time
        due = any(q.scheduled_minute == t for q in before.pending_events)
        entry = g.trace[-1]
        entry["ordinal"] = len(self.commands)
        entry["binding"] = digest(
            [entry["digest"], len(self.commands), self.travel, self.checks]
        )
        for x in g.pending:
            if t < g.cut:
                require(semantic(x) == semantic(g.source[x["logical"]]))
        self.decisions.extend(g.pending)
        self.windows.extend(g.windows.pending)
        self.events.extend(
            x.model_dump(exclude={"event_id", "sequence_number", "world_version"})
            for x in events
            if x.category == "business"
        )
        if command == "advance":
            self.sample(before, entry)
        if command in ("start", "social") or (
            command == "advance" and (due or t == e.limit)
        ):
            self.points.append(
                [
                    t,
                    business(s),
                    digest(self.events),
                    {
                        a: {
                            k: v
                            for k, v in p.items()
                            if k not in ("before", "interval")
                        }
                        for a, p in entry["people"].items()
                    },
                    entry["speech"],
                    entry["blocks"],
                    entry["outbound"],
                ]
            )
        if g.adapter:
            g.adapter.stage.batch = {}
        return events

    def sample(self, s, entry):
        from ..p34b2.state import Q, step

        for a in ACTORS:
            row = entry["people"][a]
            v = tuple(map(Q, row["before"]["values"]))
            f = s.position(a)
            interval = row["interval"]
            peers = visible(s, a)
            units = interval["units"]
            for t in range(s.current_time, entry["minute"]):
                self.minutes.append(
                    [
                        t,
                        a,
                        f.current_activity,
                        f.location_id,
                        None if peers is None else sorted(peers),
                        str(v[0]),
                    ]
                )
                v = step(
                    v,
                    self.g.people[a].e,
                    *units,
                    f.current_activity == "sleep",
                    bool(interval["member"]),
                    interval["alone"],
                )
                units = [
                    min(60000, max(0, x + y))
                    for x, y in zip(units, interval["rates"], strict=True)
                ]
            if not row["fresh"]:
                require(list(map(str, v)) == row["pre"]["values"])

    def signature(self):
        return digest(
            [
                self.points,
                sorted(self.minutes),
                self.windows,
                list(map(semantic, self.decisions)),
                self.events,
                [
                    {
                        k: v
                        for k, v in r.items()
                        if k not in ("source_sequence", "run_id")
                    }
                    for r in self.e.store.private_history(self.e._state.run_id)
                ],
            ]
        )

    def finish(self):
        require(self.g.used == set(self.g.source))
        return self.signature()

    def checkpoint(self):
        s = self.e._state
        data = {
            "branch": s.branch_id,
            "version": VERSION,
            "commands": self.commands,
            "ids": [s.run_id, s.world_id],
            "condition": [self.g.windows.mode, self.g.shuffle_groups],
            "scope": self.g.scope,
            "level": self.level,
            "decisions": self.decisions,
            "checks": self.checks,
            "slots": list(map(list, review.SLOTS.items())),
            "journeys": self.journeys,
            "travel": self.travel,
            "boundary": [s.current_time, s.world_version, digest(s.model_dump())],
            "trace": digest(self.g.trace),
            "signature": self.signature(),
            "audit": digest(self.e.store.private_history(s.run_id)),
        }

        return deepcopy(data) | {"binding": digest(data)}

    @classmethod
    def reopen(cls, folder, cp):
        require(
            cp["version"] == VERSION
            and cp["binding"] == digest({k: v for k, v in cp.items() if k != "binding"})
        )
        day = cls(folder, cp, cp["scope"], level=cp["level"])
        for name, kw in cp["commands"][2:]:
            day.execute(name, **kw)
        day.finish()
        require(day.checkpoint() == cp)
        return day
