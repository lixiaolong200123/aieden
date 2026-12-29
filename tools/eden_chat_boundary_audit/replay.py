"""Replay through 1299 once. Bind display picks only after both requests freeze."""

import json
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from eden.decisions import bind
from eden.p34a_route import targets
from eden.pilot import require
from eden.projection import digest

from tools.eden_target_branch import world
from tools.eden_target_live.runner import Chain
from tools.eden_target_recovery import journal as j

from .observe import L, S, evidence, observe, resident


def prefix(folder, log, answers):
    expected = json.loads(log.rows[0][0])[1][1]
    day = world.build(folder, strategy=lambda c, r: answers.pop(c.actor_id))
    require(world.point(day) == expected)
    log.commit(1218, expected, [])
    invoke = world.Gateway.invoke_batch
    commit = day.commit

    def ask(g, s, c, k, r, *args):
        rows = world.rows_for(s, c, r, k)
        if rows:
            answers.update(log.batch(rows, r))
        return invoke(g, s, c, k, r, *args)

    def publish(cmd, **kw):
        i = len(day.decisions)
        result = commit(cmd, **kw)
        t = day.e._state.current_time
        trace = [
            x
            for x in world.events(day.e.store.private_history(day.e._state.run_id))
            if x["minute"] == t
        ]
        log.commit(
            t,
            world.point(day),
            [
                [x["actor"], x["display_pick"]]
                for x in day.decisions[i:]
                if x.get("quote")
            ],
            trace,
        )
        return result

    with (
        patch.object(world.Gateway, "invoke_batch", ask),
        patch.object(day, "commit", publish),
    ):
        day.execute("advance", target=1299)
    return day


def inputs(f):
    m = j.identity(f)
    entries = j.read_rows(f)
    j.scan(m, entries)
    return Chain(None, m, [x[1:] for x in entries])


@contextmanager
def snapshot(day):
    # Preserve closures over day/engine/gateway but reset their full mutable state.
    e = day.e
    ledger = day.g.ledger
    objects = (day, e, day.g, ledger)
    memo = {id(o): o for o in (*objects, e.lock, ledger.lock, ledger.db)}
    saved = deepcopy([vars(o) for o in objects], memo.copy())
    with (
        closing(sqlite3.connect(":memory:")) as db,
        closing(sqlite3.connect(":memory:")) as store,
        closing(e.store.connect()) as disk,
    ):
        ledger.db.backup(db)
        disk.backup(store)

        def reset():
            db.backup(ledger.db)
            store.backup(disk)
            for obj, attrs in zip(objects, deepcopy(saved, memo.copy())):
                vars(obj).clear()
                vars(obj).update(attrs)

        yield reset


class Unknown(Exception):
    pass


def execute(day, reset, answers, baseline, picks=None, relax=False, trace=True):
    reset()
    require(not answers and world.point(day) == baseline["prefix"])
    invoke = world.Gateway.invoke_batch
    row = {}

    def ask(g, s, c, k, r, *args):
        require(g.adapter is None and not answers)
        rows = world.rows_for(s, c, r, k)
        if rows:
            if s.current_time > 1300:
                row["next_request"] = [s.current_time, [x["actor"] for x in rows]]
                raise Unknown
            require(rows == baseline["rows"] and not answers and args[-1]())
            row["order"].append([1300, "freeze"])
            sig = digest(
                [
                    s.model_dump(),
                    [r[a].body for a in (L, S)],
                    vars(day.book),
                    day.ledger.signature(),
                ]
            )
            require(sig == baseline.setdefault("sig", sig))
            row["before"] = [resident(s, a) for a in (L, S)]
            if picks is None:
                answers.update(baseline["log"].batch(rows, r))
            else:
                answers.update(
                    {a: r[a].original(r[a].execution, n) for a, n in zip((L, S), picks)}
                )
            row["actions"] = [
                c[a].options[answers[a]["pick"] - 1].choice for a in (L, S)
            ]
            row["order"].append([1300, "choices"])
            if "menus" not in baseline:
                baseline["menus"] = {}
                for a in (L, S):
                    v = r[a]
                    data = json.loads(v.body["messages"][1]["content"])
                    baseline.setdefault("projection", {})[a] = {
                        "role": data["reasons"],
                        "activity": data["state"]["current_activity"],
                        "remaining": data["remaining"],
                        "place": data["room"],
                        "main": next(item[2] for item in data["plan"] if item[6]),
                        "quoted": True,
                    }
                    require(data["minute"] == 1300 and data["room"] == "GARDEN")
                    require(
                        [targets(c[a])[p["ref"]] for p in data["peers"]]
                        == [S if a == L else L]
                    )
                    require(
                        not any(
                            token in v.body["messages"][0]["content"]
                            for token in (
                                "wait",
                                "stay",
                                "bye",
                                "exit",
                                "15",
                                "中断",
                                "结束",
                            )
                        )
                    )
                    menu = []
                    for n in range(1, len(c[a].options) + 1):
                        o = c[a].options[v.original(v.execution, n)["pick"] - 1]
                        kind, fields = next(
                            (k, fields)
                            for k, items in data["options"].items()
                            for pick, fields in items
                            if pick == n
                        )
                        require(o.choice == kind and not o.listen)
                        require(
                            fields.get("content") == o.content
                            and bool(fields.get("peer")) == bool(o.peer)
                        )
                        require(
                            fields.get("peer") == o.peer
                            and fields.get("request") == o.request
                        )
                        require(
                            not o.item
                            or fields["item"][:2] == [o.item.goal, o.item.room]
                        )
                        if kind == "wait":
                            require(not fields)
                        menu.append(
                            [
                                n,
                                kind,
                                o.content if kind == "say" else None,
                                o.item.goal if o.item else None,
                                o.item.room if o.item else None,
                            ]
                        )
                    baseline["menus"][a] = menu
                baseline["start"] = [resident(s, a) for a in (L, S)]
        result = invoke(g, s, c, k, r, *args)
        if rows:
            require(
                [bind(c[a], result[a][0]).choice for a in (L, S)] == row["actions"]
                and not answers
            )
            row["order"].append([1300, "adopt"])
        return result

    i = len(day.decisions)
    with (
        patch.object(world.Gateway, "invoke_batch", ask),
        observe(row, relax) if trace else nullcontext(),
    ):
        row.setdefault("order", [])
        day.execute("advance", target=1300)
        point = world.point(day)
        if picks is None:
            log = baseline["log"]
            trace_events = [
                x
                for x in world.events(day.e.store.private_history(day.e._state.run_id))
                if x["minute"] == 1300
            ]
            log.commit(
                1300,
                point,
                [
                    [x["actor"], x["display_pick"]]
                    for x in day.decisions[i:]
                    if x.get("quote")
                ],
                trace_events,
            )
        if trace:
            evidence(day, row)
            row["adopted"] = [
                [x["actor"], x["display_pick"], x["choice"]]
                for x in day.decisions[i:]
                if x.get("quote")
            ]
            require(
                [v[2] for v in row["adopted"]] == row["actions"]
                and [v[1] for v in row["adopted"]] == list(picks or (11, 5))
            )
            row["next_request"] = None
            row["variables"] = sum(x != y for x, y in zip(picks or (11, 5), (11, 5)))
            if row["due"] == 1301:
                try:
                    day.execute("advance", target=1301)
                except Unknown:
                    pass
                else:
                    row["next_alive"] = bool(day.e._state.social.chats)
                    row["next_life"] = [resident(day.e._state, a) for a in (L, S)]
    return row, point


def grid(day, log, answers, repeat=False):
    baseline = {
        "rows": json.loads(log.rows[log.cursor][0])[1][-1],
        "prefix": world.point(day),
    }
    require(
        day.e._state.current_time == 1299
        and [len(v["menu"]) for v in baseline["rows"]] == [11, 8]
    )
    # The only journal row set offered to a branch ends at the real commit.
    log = deepcopy(log)
    log.rows = log.rows[: log.cursor + 6]
    require(json.loads(log.rows[-1][0])[:1] == ["commit"])
    with snapshot(day) as reset:

        def run(p=None, relax=False, trace=True):
            if p is None:
                baseline["log"] = deepcopy(log)
            row, pt = execute(day, reset, answers, baseline, p, relax, trace)
            if trace:
                row.update(
                    picks=list(p or (11, 5)),
                    source="isolated"
                    if relax
                    else "fixed"
                    if p and p != (11, 5)
                    else "observed",
                )
            return row, pt

        actual, pt = run()
        require(actual["end"] == [1300, "pre", "schedule"] and not actual["utterance"])
        require(run(trace=False)[1] == pt)
        pairs = list(product(*[[v[0] for v in baseline["menus"][a]] for a in (L, S)]))
        require(len(set(pairs)) == 88)
        cells = {p: run(p)[0] for p in pairs}
        require(actual == cells[11, 5])
        if repeat:
            for p in reversed(pairs):
                require(run(p)[0] == cells[p])
        trials = [run(p, True)[0] for p in [(11, k) for k in range(1, 9)] + [(6, 5)]]
        require(trials[-1] == cells[6, 5] | {"source": "isolated"})
        reset()
        require(world.point(day) == baseline["prefix"])
    require(not answers)
    return {
        "menus": baseline["menus"],
        "projection": baseline["projection"],
        "start": baseline["start"],
        "cells": list(cells.values()),
        "isolated": trials,
    }
