"""Personal pick-v1 route. Only installed on the isolated experiment engine."""

import json
from dataclasses import dataclass
from pathlib import Path

from . import deepseek, pilot
from .config import Config, load
from .core import Conflict
from .decisions import bind, observe, reference
from .gateway import Gateway, Request
from .memory import compact
from .pilot import require
from .projection import digest, project
from .social import CONTACT

ROOT = Path(__file__).resolve().parents[3]
ACTORS = ("A01", "A02", "A03")
VERSION = "p34a-sha256-v1"
LOCAL = {"continue", "postpone", "abandon", "replace", "wait", "quiet", "solitude"}
SOCIAL = CONTACT | {
    "exit",
    "stay",
    "defer",
    "go",
    "cancel",
    "skip",
    "withdraw",
    "accept",
    "decline",
    "silent",
    "counter",
    "allow",
    "enter",
    "revoke",
    "leave",
    "visit_stay",
    "pass",
    "say",
    "bye",
    "relay",
    "share",
}


def config():
    c = load(ROOT / "configs")
    c.database.path = "world.sqlite3"
    c.residents = [p for p in c.residents if p.identity.resident_id in ACTORS]
    c.rooms = [r for r in c.rooms if r.owner_id in (None, *ACTORS)]
    c.simulation.population = 3
    c.simulation.duration_days = 1
    c.simulation.social.turns = 4
    require(
        c.simulation.start == 420
        and c.simulation.seed == 1
        and c.simulation.end == 1860
    )
    return Config.model_validate(c.model_dump())


def route(c):
    kinds = {o.choice for o in c.options}
    if not kinds or kinds - (LOCAL | SOCIAL):
        raise Conflict("动作分类缺失")
    if len(c.options) == 1:
        return "rule"
    return "social" if kinds & SOCIAL else "local"


def mapping(c, body):
    data = json.loads(body["messages"][1]["content"])
    seed = [VERSION, 1, c.minute, c.actor_id, c.decision_id, c.version]
    ids = [o.option_id for o in c.options]
    inverse = sorted(range(1, len(ids) + 1), key=lambda i: digest([seed, "pick", i]))
    picks = {i: k for k, i in enumerate(inverse, 1)}
    rows = {}
    for kind, group in data["options"].items():
        group.sort(key=lambda row: digest([seed, "row", kind, row[0]]))
        rows[kind] = [row[0] for row in group]
        for row in group:
            row[0] = picks[row[0]]
    body["messages"][1]["content"] = compact(data)
    return {
        "version": VERSION,
        "ids": ids,
        "rows": rows,
        "picks": [picks[i + 1] for i in range(len(ids))],
        "inverse": inverse,
    }


@dataclass(frozen=True)
class Personal(Request):
    shuffle: dict | None = None

    def original(self, execution, pick):
        inv = self.shuffle["inverse"]
        require(
            execution == self.execution
            and type(pick) is int
            and 1 <= pick <= len(inv)
            and sorted(inv) == list(range(1, len(self.view.ids) + 1))
            and [inv.index(i + 1) + 1 for i in range(len(inv))] == self.shuffle["picks"]
        )
        return {"pick": inv[pick - 1]}


def targets(c):
    refs = {reference(c.actor_id, b): b for b in ACTORS if b != c.actor_id}
    require(all(not o.peer or o.peer in refs for o in c.options))
    return refs


class Residents(Gateway):
    listener_choices = True

    def prepare(self, s, a, c, kind, version, command, start, memory_limit):
        self.origin[a] = (version, command, start, memory_limit)
        require(
            a in ACTORS
            and c.minute == s.current_time
            and c.observation == observe(s, a)
        )
        if kind == "plan":
            require(c.profile.identity.resident_id == a)
            return super().prepare(s, a, c, kind, version, command, start, memory_limit)
        require(
            kind == "decide"
            and c.actor_id == a
            and c.version == s.routines[a].version
            and c.batch_id == reference(a, ("batch", c.minute, c.version))
            and c.decision_id == reference(a, c.batch_id)
        )
        aliases = targets(c)
        require(
            c.physical == s.position(a)
            and c.plan == s.routines[a].plan
            and all(
                x.get("peer") in aliases
                for x in c.episodes + c.commitments
                if "peer" in x
            )
        )
        if route(c) != "social":
            return super().prepare(s, a, c, kind, version, command, start, memory_limit)
        limits = (self.policy.request_chars, memory_limit)
        view = project(s, a, c, *limits, personal=True)
        body = deepseek.checked_body(view, c)
        shuffle = mapping(c, body)
        logical = digest([kind, a, c.minute, c.version, c.decision_id])
        context = digest([logical, view.semantic, deepseek.metadata(body), shuffle])
        execution = digest(
            [logical, context, s.run_id, s.branch_id, s.world_version, version, command]
        )
        return Personal(
            logical,
            context,
            execution,
            s.run_id,
            (c.minute - start) // 1440,
            view,
            body,
            limits,
            shuffle,
        )

    def describe(self, a, c, kind, r):
        row = {
            "actor": a,
            "minute": c.minute,
            "logical": r.logical,
            "context": r.context,
            "execution": r.execution,
            "route": "plan" if kind == "plan" else route(c),
        }
        if kind == "decide":
            refs = targets(c)
            row.update(
                reasons=c.reasons,
                candidates=[
                    {
                        "peer": refs.get(o.peer),
                        "activity": o.activity,
                        "request": o.request,
                        "deadline": o.deadline,
                    }
                    for o in c.options
                ],
                chat=next(
                    (
                        o.request
                        for o in c.options
                        if o.choice in ("pass", "stay") and not o.activity
                    ),
                    None,
                ),
                targets=sorted(
                    {refs[o.peer] for o in c.options if o.choice in CONTACT}
                ),
                options=[o.choice for o in c.options],
                visible=[refs[x.ref] for x in c.observation.peers],
            )
        if r.body:
            d = json.loads(r.body["messages"][1]["content"])
            row.update(
                mapping=r.shuffle,
                quote=pilot.quote(r.body),
                truncated=d["truncated"],
                memory=[
                    {
                        k: v
                        for k, v in x.items()
                        if k
                        in (
                            "episode",
                            "minute",
                            "kind",
                            "peer",
                            "knowledge",
                            "role",
                            "outcome",
                            "status",
                        )
                    }
                    for x in d["episodes"] + d["commitments"]
                ],
            )
        return row

    def invoke_batch(self, s, contexts, kind, requests, provider, current):
        rows = {a: self.describe(a, contexts[a], kind, r) for a, r in requests.items()}
        self.pending.extend(rows.values())
        paid = [x for x in rows.values() if x["route"] == "social"]
        if paid and self.adapter:
            self.adapter.stage.reserve_batch(paid, current)
        responses = {}
        for a in sorted(contexts):
            c, r, row = contexts[a], requests[a], rows[a]
            key = r.execution
            require(current())
            self.ledger.reserve(r, live=True, attempt_id=key)
            try:
                if self.tape is not None:
                    saved = self.tape[key]
                    require(all(saved[k] == v for k, v in row.items()))
                    data = saved["action"]
                elif r.body:
                    require(r == self.prepare(s, a, c, kind, *self.origin[a]))
                    data = self.adapter.choose(r)
                elif row["route"] == "rule":
                    data = {"pick": 1}
                else:
                    data = r.view.encode(c, provider(c.model_copy(deep=True)))
                reply = self.validate(s, c, kind, r, data)
                row["action"] = data
                if r.body:
                    row["display_pick"] = r.shuffle["picks"][data["pick"] - 1]
                if kind == "decide":
                    o = bind(c, reply)
                    require(o is not None)
                    row.update(
                        choice=o.choice,
                        peer=targets(c).get(o.peer),
                        option_id=o.option_id,
                        activity=o.activity,
                        request=o.request,
                    )
                require(current())
            except BaseException:
                self.ledger.finish(key, "error")
                raise
            require(self.ledger.finish(key, "completed", response=compact(data)))
            responses[a] = (reply, key)
        return responses
