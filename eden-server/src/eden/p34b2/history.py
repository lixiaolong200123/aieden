"""Read-only chain and historical prefixes. No provider or model transport."""

import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import p34a2_route, p34a_run
from ..p33br_audit import DB, protect
from ..p34a2_budget import read
from ..p34a3.history import archive, evidence
from ..p34a_route import targets
from ..p34a_run import save
from ..p34b1 import history, run
from ..pilot import quote, require
from ..projection import digest
from .engine import Trial, attach, simulate
from .probe import nodes, plan
from .state import display


def stamp(f, world):
    paths = [
        f.with_suffix(".consumed"),
        *(
            f / k
            for k in (
                "manifest.json",
                "checkpoint.json",
                "bundle.json",
                "sealed.json",
                DB,
            )
        ),
    ]
    for p in [f, *paths]:
        protect(p, False)
    require(
        not any(
            os.path.lexists(str(f / DB) + suffix) for suffix in ("-wal", "-journal")
        )
    )
    return digest(
        [
            [sha256(p.read_bytes()).hexdigest() for p in paths],
            archive(f, None, False) if world else [],
        ]
    )


def fingerprint(prefix):
    return digest(
        [evidence(prefix, False)[0], history.seals(), stamp(run.root(), True)]
    )


def audit(path, prefix):
    frozen = fingerprint(prefix)
    h, _ = history.audit(path, prefix)
    f = run.root()
    m = read(f / "manifest.json")
    require(
        read(f.with_suffix(".consumed")) == digest(m)
        and m["history"] == h
        and h["project"] == 205677
    )
    v = run.replay(f)
    cost = v["cost"]
    require(
        v["safe"]
        and not cost["unknown"]
        and not cost["held"]
        and [cost["attempts"], cost["estimated"]] == [13, 9402]
    )
    b = read(f / "bundle.json")
    samples = []
    with run.runtime():
        d, ev = simulate(
            path / "prefix", record=b["record"], mode=None, capture=samples
        )
    require(ev == b["events"] and len(samples) == 13 and d["end"] == 1860)
    rows = {
        r["execution"]: r
        for r in d["decisions"]
        if r["route"] == "social" and r["adopted"]
    }
    require(set(rows) == set(b["bills"]) == {r.execution for _, r, _ in samples})
    for _, r, _ in samples:
        require(rows[r.execution]["quote"] == quote(r.body))
    require(fingerprint(prefix) == frozen)
    save(
        path / "reconstruction.json",
        {
            "inner": d["inner"],
            "nodes": [
                [
                    c.minute,
                    c.actor_id,
                    rows[r.execution]["choice"],
                    quote(r.body),
                    display(values),
                ]
                for c, r, values in samples
            ],
            "plan": plan(samples, "offline")[0],
        },
    )
    return {
        "project": 215079,
        "available": h["available"] - 9402,
        "seal": frozen,
        "prefix": digest(d["inner"]),
    }, samples


def branch(folder, record, c, option):
    t = c.minute
    pair = [c.actor_id, targets(c)[option.peer]]
    with run.runtime(), patch.object(p34a2_route, "Trial", Trial):
        e = attach(p34a_run.start(folder, record=record), None, None)
        g = e.gateway
        original = g.invoke_batch

        def prescribe(s, contexts, kind, requests, *args):
            for a, ctx in contexts.items():
                r = requests[a]
                if s.current_time < t or (s.current_time == t and a != pair[0]):
                    continue
                if s.current_time == t:
                    require(ctx == c)
                    i = ctx.options.index(option)
                else:
                    i = next(
                        i
                        for k in ("accept", "stay", "say", "continue")
                        for i, o in enumerate(ctx.options)
                        if o.choice == k
                    )
                g.tape[r.execution] = g.describe(a, ctx, kind, r) | {
                    "action": {"pick": i + 1}
                }
            return original(s, contexts, kind, requests, *args)

        g.invoke_batch = prescribe
        e.execute("start")
        e.execute("social")
        while e._state.current_time < t + 6:
            g.pending = []
            g.windows.pending = []
            e.execute(
                "advance",
                target=min(x.scheduled_minute for x in e._state.pending_events),
            )
        trace = [x for x in g.trace if x["minute"] >= t]
        events = [u for x in trace for u in x["speech"]]
        require(
            [u["speaker"] for u in events] == pair * 2
            and len({u["key"] for u in events}) == 1
        )
        for a in pair:
            require(
                [x["minute"] for x in trace if x["people"][a]["exchange"]] == [t + 3]
            )
            for x in trace:
                interval = x["people"][a]["interval"]
                if interval["goal"] == "eat" and x["minute"] < t + 6:
                    require(
                        trace[trace.index(x) + 1]["people"][a]["interval"]["goal"]
                        == "eat"
                    )
        return {"minute": t, "pair": pair, "trace": trace}


def diagnose(path, samples):
    record = read(run.root() / "bundle.json")["record"]
    branches = []
    for c, _, _ in nodes(samples):
        for o in c.options:
            if o.choice == "talk":
                with TemporaryDirectory() as tmp:
                    branches.append(branch(Path(tmp), record, c, o))
    require(len(branches) == 10)
    save(path / "branches.json", branches)
    return branches
