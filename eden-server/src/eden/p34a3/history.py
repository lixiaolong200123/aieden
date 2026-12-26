"""Read-only evidence chain and disposable one-boundary forks."""

import json
import os
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from .. import p34a
from ..engine import Engine
from ..flash_budget import contract, estimate
from ..ledger import binding
from ..memory import compact
from ..p33_budget import readonly
from ..p33br_audit import DB, protect, receipts
from ..p34a2_budget import audit, read, root, terms, unique
from ..p34a2_route import GROUPS, Trial
from ..p34a2_run import accounting, ledger, replay, summary
from ..p34a_budget import Policy
from ..p34a_route import config
from ..p34a_run import events, start
from ..pilot import require
from ..projection import digest

PRIOR_FINGERPRINT = "88ab8d16f74b46aff38b57d59cda92cedaf5e31fc1090474cb821a0b7a352f4c"
S, R = "A03", "A02"


def verify_db(folder, scope, policy, bills, stop, day):
    path = folder / DB
    require(not any(os.path.lexists(str(path) + s) for s in ("-journal", "-wal")))
    with closing(readonly(path)) as db:
        receipts(db)
        require(
            [tuple(x) for x in db.execute("SELECT * FROM experiments")]
            == [(policy.experiment, int(policy.synthetic))]
            and ledger(db) == bills
            and [tuple(x) for x in db.execute("SELECT * FROM authorization")]
            == [(scope,)]
        )
        seq = []
        for x in db.execute("SELECT * FROM charges ORDER BY rowid"):
            meta = json.loads(x["metadata"])
            require(
                x["experiment"] == policy.experiment
                and x["day"] == day
                and x["binding"] == contract(policy, x["metadata"])
                and meta["scope"] == scope
                and meta["execution"] == x["attempt"]
                and x["status"] == "estimated"
                and x["valid"]
                and not x["faults"]
                and x["confirmed"] is None
                and x["actual_model"] == "deepseek-flash"
                and x["reason"] == "http_200"
                and x["input_bound"] == meta["quote"]["input_estimate"]
                and x["output_bound"] == 256
                and x["reserved"]
                == meta["quote"]["estimated_cost"]
                == estimate(x["input_bound"], 256)
            )
            seq.extend(
                (x["attempt"], s)
                for s in ("reserved", "sent", "http_200", "estimated", "valid")
            )
        # A simultaneous batch reserves all rows before any dispatch.
        actual = [
            tuple(x)
            for x in db.execute("SELECT attempt,state FROM transitions ORDER BY rowid")
        ]
        tail = [("run", stop)]
        if stop.startswith("整批停止 ") and policy.experiment.endswith("/B"):
            tail.insert(0, ("batch", "stopped"))
        require(
            actual[-len(tail) :] == tail and sorted(actual[: -len(tail)]) == sorted(seq)
        )
        for key in bills:
            require(
                [v for k, v in actual if k == key] == [v for k, v in seq if k == key]
            )


def archive(folder, record, full):
    """Immutable mode avoids creating WAL sidecars on sealed originals."""
    folder = folder / "world"
    protect(folder, False)
    seals = []
    for name in ("world.sqlite3", "world.sqlite3.gateway.sqlite3"):
        path = folder / name
        protect(path, False)
        require(not any(os.path.lexists(str(path) + s) for s in ("-journal", "-wal")))
        seals.append(sha256(path.read_bytes()).hexdigest())
        if not full:
            continue
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            require(
                db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                and not db.execute("PRAGMA foreign_key_check").fetchall()
            )
            if name == "world.sqlite3":
                (state,) = db.execute("SELECT state FROM simulation_metadata")
                require(digest(json.loads(state[0])) == record["world"])
                for key, sql in (
                    ("audit", "SELECT * FROM private_log ORDER BY ordinal"),
                    ("events", "SELECT body FROM events ORDER BY sequence"),
                    (
                        "adoptions",
                        "SELECT logical,context,adopted_attempt_id,commit_sequence FROM adoptions ORDER BY rowid",
                    ),
                ):
                    require(digest([dict(v) for v in db.execute(sql)]) == record[key])
            else:
                for v, r in zip(
                    db.execute("SELECT * FROM attempts ORDER BY rowid"),
                    record["decisions"],
                    strict=True,
                ):
                    require(
                        v["status"] == "completed"
                        and v["attempt"] == v["execution"] == r["execution"]
                        and v["context"] == r["context"]
                        and v["logical"] == r["logical"]
                        and v["binding"] == binding(v, v["response"])
                        and v["response"] == compact(r["action"])
                    )
    return seals


def evidence(a, full=True):
    h, paid = audit(a)
    base = root()
    marker = base.with_suffix(".consumed")
    (out,) = base.iterdir()
    for p in (base, marker, out, out / "manifest.json", out / "summary.json"):
        protect(p, False)
    seal = read(marker)
    require(digest(seal) == PRIOR_FINGERPRINT)
    m = read(out / "manifest.json")
    require(
        m["run"] == out.name
        and digest(m) == seal
        and m["terms"] == terms()
        and h["seal"] == m["history"]["seal"]
        and h["project"] == 134274
    )
    bundles = {}
    seals = []
    keys = (
        [c["case_id"] for c in a.cases]
        + list(a.history["charges"])
        + [x["execution"] for x in paid]
    )
    for g in m["terms"]["order"]:
        f = out / g
        for p in (f, f / DB, f / "bundle.json", f / "checkpoint.json"):
            protect(p, False)
        b = bundles[g] = replay(f) if full else read(f / "bundle.json")
        require(b["record"]["end"] == 1860 and b["record"]["stop"] == "完整一天")
        cp = read(f / "checkpoint.json")
        require(
            cp["digest"] == digest(cp["data"])
            and cp["world"] == b["record"]["world"]
            and all(v == b["record"][k] for k, v in cp["data"].items())
        )
        verify_db(
            f,
            seal,
            Policy(False, "p34a2-v1/" + g, 100000, 24),
            b["bills"],
            "完整一天",
            m["date"],
        )
        seals.extend(archive(f, b["record"], full))
        seals.extend(
            sha256((f / name).read_bytes()).hexdigest()
            for name in (DB, "checkpoint.json", "bundle.json")
        )
        keys.extend(b["bills"])
    unique(keys)
    if full:
        require(p34a.replay(p34a.root())["end"] == 1860)
    require(summary("真实", bundles) == read(out / "summary.json"))
    bills = {k: v for b in bundles.values() for k, v in b["bills"].items()}
    require(len(bills) == 42 and accounting(bills)["estimated"] == 55130)
    return {
        "project": 189404,
        "available": min(810596, h["available"] - 55130),
        "seal": digest([h["seal"], seal, seals]),
    }, bundles["G3"]


def payload(r):
    return json.loads(r.body["messages"][1]["content"])


class Snapshot:
    def __init__(self, path, bundle, minute=1223):
        self.minute = minute
        self.path = path
        self.record = bundle["record"]
        e = start(path, record=self.record)
        g = e.gateway
        self.views = {}
        invoke = g.invoke_batch

        def capture(s, contexts, kind, requests, *args):
            if s.current_time in (self.minute - 1, self.minute):
                for a, c in contexts.items():
                    self.views[s.current_time, a] = (
                        s.model_copy(deep=True),
                        c.model_copy(deep=True),
                        requests[a],
                    )
            return invoke(s, contexts, kind, requests, *args)

        g.invoke_batch = capture
        e.execute("start")
        e.execute("social")
        while e.state.current_time < self.minute - 1:
            t = min(x.scheduled_minute for x in e.state.pending_events)
            require(t <= self.minute - 1)
            e.execute("advance", target=t)
        self.before = e.state
        self.tape = g.tape
        require(
            events(e.store.private_history(e.state.run_id))
            == [x for x in bundle["events"] if x["minute"] <= self.minute - 1]
        )
        original = self.fork({}, capture=True)
        require(
            original["events"]
            == digest([v for v in bundle["events"] if v["minute"] == self.minute])
        )
        self.world, self.context, self.request = self.views[self.minute, S]
        self.responses = self.views[self.minute, R][2]
        (self.key,) = self.world.social.pending
        for _, c, r in self.views.values():
            d = payload(r)
            require(
                d["episodes"] == c.episodes
                and d["commitments"] == c.commitments
                and d["reasons"] == c.reasons
            )
        require(
            self.tape[self.responses.execution]["choice"] == "accept"
            and self.tape[self.request.execution]["choice"] == "withdraw"
        )

    def fork(self, picks, reverse=False, capture=False):
        with TemporaryDirectory() as tmp:
            folder = copytree(self.path, Path(tmp) / "copy")
            c = config()
            c.database.path = str(folder / "world.sqlite3")
            e = Engine(c, reopen=True)
            require(e.state == self.before)
            g = e.gateway = Trial(e.store.path, c.llm, GROUPS["G3"])
            g.ledger.world = e.store
            g.origin, g.pending, g.adapter, g.tape = {}, [], None, self.tape.copy()
            invoke = g.invoke_batch

            def branch(s, contexts, kind, requests, *args):
                require(set(contexts) == {S, R} and s.current_time == self.minute)
                for a, r in requests.items():
                    if capture:
                        self.views[self.minute, a] = (
                            s.model_copy(deep=True),
                            contexts[a].model_copy(deep=True),
                            r,
                        )
                    require(self.views[self.minute, a] == (s, contexts[a], r))
                    if a in picks:
                        g.tape[r.execution] = self.tape[r.execution] | {
                            "action": r.original(r.execution, picks[a])
                        }
                if reverse:
                    contexts = dict(reversed(contexts.items()))
                    requests = dict(reversed(requests.items()))
                result = invoke(s, contexts, kind, requests, *args)
                return dict(reversed(result.items())) if reverse else result

            g.invoke_batch = branch
            e.execute("advance", target=self.minute)
            s = e.state
            ev = [
                x
                for x in events(e.store.private_history(s.run_id))
                if x["minute"] == self.minute
            ]
            (key,) = self.before.social.pending
            return {
                "status": next(
                    (
                        x["status"]
                        for x in ev
                        if x["kind"] == "proposal" and x["key"] == key
                    ),
                    "pending",
                ),
                "blocked": any(
                    x["kind"] == "execution" and x["status"] == "blocked" for x in ev
                ),
                "chats": len(s.social.chats),
                "speech": sum(x["kind"] == "utterance" for x in ev),
                "activities": {a: s.position(a).current_activity for a in (S, R)},
                "plans": {a: digest(s.routines[a].model_dump()) for a in (S, R)},
                "events": digest(ev),
                "world": digest(s.model_dump()),
            }

    def matrix(self):
        rows = []
        for action, options in payload(self.request)["options"].items():
            for n, _ in options:
                for reply in ("accept", "decline", "silent"):
                    picks = {S: n, R: payload(self.responses)["options"][reply][0][0]}
                    result = self.fork(picks)
                    require(result == self.fork(picks, True))
                    rows.append(dict(choice=action, pick=n, response=reply, **result))
        return rows
