"""Small engine fixtures. No prefix, journal or model required."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.config import load
from eden.decisions import ActionOption
from eden.engine import Engine
from eden.memory import MemoryStore
from eden.models import Conversation
from eden.p34b1.parallel import Batch
from eden.pilot import require
from eden.world import Draft

from tools.eden_encounter_audit.history import guarded

from .observe import isolated

A, B, C = "A01", "A02", "A03"


def scenario(folder, case, relax=True):
    cfg = load()
    cfg.database.path = str(folder / "synthetic.sqlite3")
    cfg.simulation.social.turns = 4
    e = Engine(cfg)
    try:
        e.execute("create")
        e.execute("social", actors=[A, B, C])
        s = e.state
        for actor in (A, B, C):
            s.rooms[s.residents[actor].physical.location_id].occupants.remove(actor)
            s.residents[actor].physical.location_id = "GARDEN"
            s.rooms["GARDEN"].occupants.append(actor)
        d = Draft(s, cfg)
        d.memory = MemoryStore(e.store, s)
        speaker, listener = (B, A) if case == "reverse" else (A, B)
        members = [speaker, listener] + ([C] if case in ("third_exit", "three") else [])
        h = Conversation(
            key="synthetic",
            room=s.position(A).location_id,
            private=case == "private",
            members=members,
            speaker=speaker,
            turns=3 if case in ("last", "last_bye") else 0,
        )
        s.social.chats[h.key] = h
        b = Batch(d)
        b.moves = {}
        b.starts = {}
        b.actions = {a: "stay" for a in members}
        b.choices = {a: None for a in members}
        goal = {"sleep": "sleep", "eat": "eat", "rest": "rest"}.get(case, "read")
        for a in members:
            s.residents[a].physical.current_activity = goal if a == listener else "read"
        if case == "due":
            s.residents[listener].physical.current_activity = "idle"
            item = s.routines[listener].plan.items[0]
            item.goal = "sleep"
            item.earliest = b.t
        if case == "moving":
            s.residents[listener].physical.destination_id = "LIVING_ROOM"
        if case == "day_end":
            b.t = d.cfg.end
        b.chat_boundary()
        if b.z.chats:
            action = "bye" if case in ("last_bye", "both") else "say"
            o = ActionOption(
                option_id="local",
                choice=action,
                valid_at=b.t,
                content="greeting" if action == "say" else "goodbye",
            )
            b.actions[speaker] = action
            b.choices[speaker] = o
            b.bindings[o.option_id] = listener
            if case in ("invalid", "exit", "active", "both"):
                b.actions[listener] = {"active": "wait", "both": "wait"}.get(case, case)
            if case == "third_exit":
                b.actions[C] = "exit"
            if relax:
                isolated()(b, members.copy())
            else:
                b.resolve_chats(members.copy())
            # The public post-check receives actual allocator failures or starts.
            outcomes = {}
            if case == "conflict":
                key = next(k for k, v in s.resources.items() if not v.holders)
                resource = s.resources[key]
                resource.capacity = 1
                for actor in (speaker, listener):
                    s.residents[actor].physical.location_id = resource.room_id
                outcomes = d.resolve_batch(
                    {}, {a: (key, 10) for a in (speaker, listener)}
                )
                require(
                    sorted(outcomes.values()) == ["OK", "RESOURCE_CONFLICT"]
                    and len(resource.holders) == 1
                )
            if case == "move":
                b.moves[listener] = "LIVING_ROOM"
            if case in ("active", "system", "both"):
                from eden.life import wait

                b.starts[listener] = (wait(h.room, b.t, 15), False)
            b.contexts = {}
            b.active = {}
            b.after(outcomes, b.starts)
            if case in ("eat", "rest"):
                require(listener not in b.starts)
            if case == "third_exit":
                require(C not in h.members)
            if case == "private":
                require(C not in d.memory.pending)
        records = [(a, k, json.loads(body)) for _, _, a, _, k, _, body in d.audit]
        ends = [v["reason"] for _, k, v in records if k == "conversation"]
        speech = [v for _, k, v in records if k == "utterance"]
        heard = [
            a for a, k, v in records if k == "episode" and v["view"]["kind"] == "heard"
        ]
        require(len(ends) <= 1 and len(speech) <= 1 and len(heard) == len(set(heard)))
        if speech:
            require(heard == speech[0]["receivers"] and speaker not in heard)
        if case == "three":
            require(h.members == [A, B, C] and heard == [B, C] and h.speaker == B)
        if case == "third_exit":
            require(C not in h.members and C in heard)
        if case == "private":
            require(C not in d.memory.pending)
        require(bool(b.z.chats) == (not ends))
        return {
            "source": "synthetic",
            "case": case,
            "isolated": relax,
            "finish": h.finish,
            "end": ends,
            "heard": heard,
            "turns": h.turns,
            "speaker": h.speaker,
        }
    finally:
        e.gateway.ledger.db.close()


CASES = [
    "reverse",
    "three",
    "third_exit",
    "private",
    "public",
    "exit",
    "sleep",
    "due",
    "moving",
    "eat",
    "rest",
    "invalid",
    "conflict",
    "move",
    "active",
    "system",
    "last",
    "last_bye",
    "both",
    "day_end",
]


def check():
    with guarded(), TemporaryDirectory() as tmp:
        rows = [scenario(Path(tmp) / case, case) for case in CASES]
        rows.append(scenario(Path(tmp) / "standard", "active", False))
    by = {r["case"]: r for r in rows[:-1]}
    require(
        by["private"]["heard"] == [B]
        and by["public"]["heard"] == [B, C]
        and by["reverse"]["heard"] == [A, C]
    )
    require(by["last"]["finish"] == "limit" and by["last_bye"]["finish"] == "natural")
    require(by["both"]["finish"] == "natural" and by["both"]["end"] == ["schedule"])
    require(not rows[-1]["heard"] and by["active"]["heard"])
    return rows
