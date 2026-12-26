"""Advance one engine boundary per transaction. Replay uses only adopted actions."""

import json
import os
from itertools import permutations

from .engine import Engine
from .memory import compact
from .p34a_route import ACTORS, Residents, config
from .pilot import require
from .projection import digest
from .world import Draft, create


def save(path, data):
    tmp = path.with_suffix(".next")
    with tmp.open("w") as f:
        f.write(compact(data) + "\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def start(folder, adapter=None, record=None):
    c = config()
    c.database.path = str(folder / "world.sqlite3")
    e = Engine(c)
    c = config()
    s = create(c)
    condition = (
        record.get("condition") if record else getattr(adapter, "condition", None)
    )
    if record:
        s.run_id, s.world_id = record["ids"]
    elif adapter.stage.policy.synthetic:
        s.run_id, s.world_id = digest("offline-run")[:32], digest("offline-world")[:32]
        if condition:
            s.run_id, s.world_id = adapter.ids
    d = Draft(s, c)
    d.emit("WORLD_CREATED", control=True)
    if condition and not record and not adapter.stage.policy.synthetic:
        require(
            digest(s.model_dump(exclude={"run_id", "world_id"}))
            == adapter.stage.approval["terms"]["initial"]
        )
    e.store.commit(s, c, d.events, [], None, None)
    e._state, e._config = e.store.load()
    if condition:
        from .p34a2_route import Trial

        g = e.gateway = Trial(e.store.path, c.llm, condition)
    else:
        g = e.gateway = Residents(e.store.path, c.llm)
    g.ledger.world = e.store
    g.origin = {}
    g.pending = []
    g.adapter = adapter
    g.tape = (
        None
        if not record
        else {x["execution"]: x for x in record["decisions"] if x["adopted"]}
    )
    return e


def run(folder, adapter=None, record=None, checkpoint=None, prefix=False):
    e = start(folder, adapter, record)
    g = e.gateway
    stage = adapter.stage if adapter else None
    data = {
        "ids": [e.state.run_id, e.state.world_id],
        "initial": digest(e.state.model_dump()),
        "initial_state": e.state.model_dump(mode="json"),
        "decisions": [],
        "end": 420,
        "together": {a + b: 0 for a, b in permutations(ACTORS, 2)},
        "stop": "完整一天",
    }
    if hasattr(g, "windows"):
        data.update(
            condition=[g.windows.mode, g.shuffle_groups], windows=[], trajectory=[]
        )
    shadow = start(folder / "verify", record=data) if stage else None
    end = record["end"] if record else e.limit

    def command(name, **kwargs):
        g.pending = []
        if "windows" in data:
            g.windows.pending = []
        before = e._state
        if stage:
            stage.world_ok = lambda: (
                e._state is before
                and e.store.query(
                    "SELECT version FROM simulation_metadata WHERE run_id=?",
                    (before.run_id,),
                )
                == [{"version": before.world_version}]
            )
        try:
            e.execute(name, **kwargs)
        except Exception as exc:
            if not stage:
                raise
            stage.abort()
            if "windows" in data:
                data["failed_windows"] = [
                    x | {"after": x["before"]} for x in g.windows.pending
                ]
            data["stop"] = (
                str(exc) if str(exc).startswith("整批停止 ") else "批次中断，未采纳"
            )
            data["decisions"].extend(x | {"adopted": False} for x in g.pending)
            return False
        if stage:
            stage.batch = {}
            stage.world_ok = lambda: True
        for x in g.pending:
            data["decisions"].append(x | {"adopted": True})
        s = e._state
        for a, b in permutations(ACTORS, 2):
            room = before.position(a).location_id
            if (
                room
                and room == before.position(b).location_id
                and all(before.position(k).current_activity != "sleep" for k in (a, b))
            ):
                data["together"][a + b] += s.current_time - before.current_time
        data["end"] = s.current_time
        if "windows" in data:
            data["windows"].extend(g.windows.pending)
            state = s.model_dump(
                exclude={
                    "run_id",
                    "world_id",
                    "audit_sequence",
                    "event_sequence",
                    "world_version",
                }
            )
            if state["social"]:
                for key in ("used", "window_state"):
                    state["social"].pop(key, None)
            data["trajectory"].append([s.current_time, digest(state)])
        if checkpoint:
            save(
                checkpoint,
                {"data": data, "digest": digest(data), "world": digest(s.model_dump())},
            )
        if shadow:
            try:
                shadow.gateway.pending = []
                shadow.gateway.tape = {x["execution"]: x for x in g.pending}
                if "windows" in data:
                    shadow.gateway.windows.pending = []
                shadow.execute(name, **kwargs)
                require(shadow._state == s and shadow.gateway.pending == g.pending)
                if "windows" in data:
                    require(shadow.gateway.windows.pending == g.windows.pending)
                if g.pending:
                    require(
                        shadow.store.private_history(s.run_id)
                        == e.store.private_history(s.run_id)
                    )
            except Exception:  # noqa: BLE001 - fail closed on offline divergence
                stage.abort()
                data["stop"] = "采纳后回放不符，冻结"
                return False
        return True

    require(command("start") and command("social"))
    while e._state.current_time < end:
        t = min([end] + [x.scheduled_minute for x in e._state.pending_events])
        if not command("advance", target=t):
            break
    s = e.state
    audit = e.store.private_history(s.run_id)
    adopted = e.store.query(
        "SELECT logical,context,adopted_attempt_id,commit_sequence FROM adoptions ORDER BY rowid"
    )
    require(
        [r["adopted_attempt_id"] for r in adopted]
        == [x["execution"] for x in data["decisions"] if x["adopted"]]
    )
    data.update(
        world=digest(s.model_dump()),
        audit=digest(audit),
        adoptions=digest(adopted),
        events=digest(e.store.query("SELECT body FROM events ORDER BY sequence")),
    )
    if prefix:
        require(all(data[k] == v for k, v in record.items()))
    elif record:
        require(
            data
            == {k: v for k, v in record.items() if k != "failed_windows"}
            | {
                "stop": "完整一天",
                "decisions": [x for x in record["decisions"] if x["adopted"]],
            }
        )
    return data, events(audit)


def events(audit):
    out = []
    fields = [
        "key",
        "sender",
        "receiver",
        "activity",
        "previous",
        "status",
        "by",
        "start",
        "end",
        "due",
        "deadline",
        "version",
        "members",
        "speaker",
        "turns",
        "reason",
        "target",
        "form",
        "receivers",
        "turn",
        "private",
        "choice",
        "result",
        "selected",
        "request",
        "found",
        "visible",
        "targets",
        "channels",
        "reasons",
        "options",
        "code",
    ]
    for x in audit:
        if x["kind"] not in (
            "episode",
            "proposal",
            "execution",
            "meeting",
            "utterance",
            "conversation",
            "left",
            "joined",
            "search",
            "opportunity",
            "admitted",
            "revoked",
            "failure",
        ):
            continue
        d = json.loads(x["body"])
        row = {
            "id": x["ordinal"],
            "actor": x["owner_id"],
            "minute": x["minute"],
            "kind": x["kind"],
        }
        row.update({k: d[k] for k in fields if k in d})
        if "view" in d:
            row.update(
                source=d["source"],
                memory={
                    k: v
                    for k, v in d["view"].items()
                    if k in ("kind", "peer", "role", "knowledge", "outcome", "episode")
                },
            )
        out.append(row)
    return out
