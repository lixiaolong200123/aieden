"""A disposable engine is never authoritative. Only journal commits survive."""

import json
import random
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eden import deepseek
from eden.memory import compact
from eden.p34a_route import targets
from eden.p34a_run import events
from eden.p34b1.run import runtime
from eden.p34b2a.engine import Gateway, semantic
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.probe import wire
from tools.eden_talk_opportunity.engine import Experiment
from tools.eden_talk_opportunity.state import mutual

from .evidence import CUT, END, checkpoint, prefix
from .ledger import Stop


def build(path, policy="TARGET", strategy=None):
    require(policy in ("TARGET", "BASE"))
    cp = prefix()
    day = Experiment(
        path,
        cp,
        cp["scope"],
        level=2,
        mode="M",
        policy=policy,
        cut=CUT,
        strategy=strategy,
    )
    for cmd, kw in cp["commands"][2:]:
        day.execute(cmd, **kw)
    day.finish()
    require(day.decisions == cp["decisions"] and day.e._state.current_time == 1218)
    return day


def rows_for(s, contexts, requests, kind):
    rows = []
    for a in sorted(requests):
        r = requests[a]
        if r.body is None:
            continue
        require(
            r.body
            == {
                "model": deepseek.MODEL,
                "thinking": {"type": "disabled"},
                "stream": False,
                "max_tokens": 256,
                "response_format": {"type": "json_object"},
                "messages": r.body["messages"],
            }
        )
        c = contexts[a]
        require(
            c.minute == s.current_time
            and all(o.valid_at == c.minute for o in c.options)
        )
        require(kind == "decide" and a == c.actor_id and CUT <= s.current_time < END)
        refs = targets(c)
        bindings = {o.option_id: refs[o.peer] for o in c.options if o.peer}
        menu = sorted(wire(c, r, bindings))
        for i, o in enumerate(c.options):
            pick = r.shuffle["picks"][i]
            require(
                r.original(r.execution, pick) == {"pick": i + 1}
                and menu[pick - 1][1] == o.choice
            )
        data = json.loads(r.body["messages"][1]["content"])
        rows.append(
            {
                "actor": a,
                "minute": s.current_time,
                "phase": kind,
                "world": digest(s.model_dump()),
                "context": r.context,
                "logical": r.logical,
                "semantic": digest([o.model_dump() for o in c.options]),
                "mapping": digest(r.shuffle),
                "menu": menu,
                "quote": estimate(r.body),
                "episodes": [
                    [x["episode"], x["minute"], x["kind"]]
                    for x in data["episodes"]
                    if x["minute"] >= CUT
                ],
                "projected": [
                    refs[x["peer"]]
                    for x in data.get("people", [])
                    if x.get("last_interaction")
                    and s.current_time - x["last_interaction"]["age_min"] >= CUT
                ],
            }
        )
    return rows


def first(day, s, rows):
    require(
        s.seed == 1
        and mutual(s, "A02", "A03")
        and s.position("A02").location_id == "LIVING_ROOM"
    )
    require(
        [s.social.window_state[a]["1080"] for a in ("A02", "A03")] == ["remote", "face"]
    )
    require(day.ledger.shown["1080/A03/A01"] == 1093 and not day.ledger.decisions)
    require([r["actor"] for r in rows] == ["A02", "A03"])
    a, b = rows
    require(
        a["menu"][7][1:3] == ["talk", "A03"]
        and a["menu"][16][1] == "solitude"
        and a["menu"][13][1:4] == ["postpone", None, "eat"]
    )
    require([v[:3] for v in b["menu"]] == [[1, "continue", None], [2, "talk", "A02"]])
    require(
        [r["quote"]["estimated_cost"] for r in rows] == [19284, 15268]
        and b["quote"]["wire_bytes"] == 2793
    )


def point(day):
    s = day.e._state
    return digest(
        [
            s.model_dump(),
            day.ledger.signature(),
            vars(day.book),
            day.events,
            day.actions,
            day.windows,
            day.decisions,
            day.checks,
            {
                k: v
                for k, v in day.g.trace[-1].items()
                if k not in ("ordinal", "binding")
            },
            sorted(day.minutes),
            day.e.store.private_history(s.run_id),
        ]
    )


def attest(sample):
    class Frozen(Exception):
        pass

    with TemporaryDirectory() as tmp, runtime():
        base = build(Path(tmp) / "base", "BASE")
        day = build(Path(tmp) / "target")
        for t in sorted(set(day.worlds) | set(base.worlds)):
            if day.worlds.get(t) != base.worlds.get(t):
                raise ValueError(f"前缀世界分歧 {t[0]}")
        require(
            day.checkpoint() == base.checkpoint()
            and day.minutes == base.minutes
            and day.selected == base.selected
            and point_without_policy(day) == point_without_policy(base)
        )
        (j,) = day.journeys
        require(
            [j[k] for k in ("minute", "actor", "target", "arrival", "peers")]
            == [1169, "A03", "A02", 1170, []]
        )
        require(
            any(
                x["minute"] == 1093
                and x["actor"] == "A03"
                and x["choice"] == "replace"
                and x["display_pick"] == 13
                for x in day.decisions
            )
        )
        require(
            any(
                x["minute"] == 1135
                and x["actor"] == "A02"
                and x["choice"] == "continue"
                and x["display_pick"] == 2
                for x in day.decisions
            )
        )
        require(
            any(
                x["t"] == 1093 and x["a"] == "A03" and x["targets"] == ["A01"]
                for x in day.log
            )
        )
        before = point(day)

        def freeze(g, s, c, k, r, *args):
            rows = rows_for(s, c, r, k)
            first(day, s, rows)
            require(rows == rows_for(s, c, dict(reversed(list(r.items()))), k))
            (old,) = [x for x in checkpoint()["decisions"] if x["minute"] == CUT]
            require(
                all(
                    old[key] == v
                    for key, v in semantic(
                        g.describe("A02", c["A02"], k, r["A02"])
                    ).items()
                )
            )
            ref, menu, sha = sample
            require(
                rows[0]["quote"]["sha256"] == sha
                and compact(ref.body) == compact(r["A03"].body)
                and ref.shuffle == r["A03"].shuffle
                and menu == rows[1]["menu"]
            )
            raise Frozen(rows)

        with patch.object(Gateway, "invoke_batch", freeze):
            try:
                day.execute("advance", target=CUT)
            except Frozen as result:
                require(before == point(day))
                return before, result.args[0]
        raise ValueError("未到分叉点")


def point_without_policy(day):
    return digest(
        [
            day.log,
            day.actions,
            day.ledger.shown,
            day.ledger.encounters,
            day.ledger.refused,
        ]
    )


def run(log, expected, split=False):
    with TemporaryDirectory() as tmp, runtime():
        answers = {}
        day = build(Path(tmp) / "world", strategy=lambda c, r: answers.pop(c.actor_id))
        require(point(day) == expected[0])
        day.batches = []
        day.sightings = []
        from .observe import memory

        day.before_memory = memory(day.book)
        log.commit(1218, expected[0], [])
        original = Gateway.invoke_batch
        commit = day.commit
        batch = []
        sightings = []

        def invoke(g, s, c, k, r, provider, current):
            require(g.adapter is None and current() and not answers)
            rows = rows_for(s, c, r, k)

            for a, b in combinations(sorted(s.routines), 2):
                if mutual(s, a, b):
                    sightings.append(
                        [s.current_time, [a, b], s.position(a).location_id]
                    )
            if s.current_time == CUT:
                first(day, s, rows)
                require(rows == expected[1])
            if rows:
                require(not batch and not log.pending)
                require(
                    all(
                        g.describe(a, c[a], k, r[a])["route"] == "social"
                        for a in r
                        if r[a].body
                    )
                )
                batch.extend(rows)
                before = digest(
                    [
                        s.model_dump(),
                        vars(day.book),
                        day.ledger.signature(),
                        day.decisions,
                    ]
                )
                answers.update(log.batch(rows, r))
                require(
                    current()
                    and before
                    == digest(
                        [
                            s.model_dump(),
                            vars(day.book),
                            day.ledger.signature(),
                            day.decisions,
                        ]
                    )
                    and rows == rows_for(s, c, r, k)
                )
            result = original(g, s, c, k, r, provider, current)
            require(not answers)
            return result

        def publish(command, **kw):
            rng = random.getstate()
            i = len(day.decisions)
            result = commit(command, **kw)
            require(
                random.getstate() == rng and not day.ledger.reunions and not answers
            )
            decisions = [
                [x["actor"], x["display_pick"]]
                for x in day.decisions[i:]
                if x.get("quote")
            ]
            require([x[0] for x in decisions] == [x["actor"] for x in batch])
            state = day.e._state
            t = state.current_time
            day.batches.extend(batch)
            day.sightings.extend(sightings)
            trace = [
                x
                for x in events(day.e.store.private_history(state.run_id))
                if x["minute"] == t
            ]
            log.commit(t, point(day), decisions, trace)
            sightings.clear()
            batch.clear()
            return result

        day.commit = publish
        with patch.object(Gateway, "invoke_batch", invoke):
            try:
                if split:
                    for t in (1219, 1290):
                        day.execute("advance", target=t)
                day.execute("advance", target=END)
                day.finish()
                require(len(day.checks) == 6)
                log.stop("complete")
            except Stop as exc:
                log.stop(str(exc))
        if log.last != day.e._state.current_time:
            return None
        from .observe import analyze

        return analyze(day)
