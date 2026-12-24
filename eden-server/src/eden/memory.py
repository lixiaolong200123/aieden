"""Owner-local projections. Only trusted engine code sees audit links."""

import json
from collections import defaultdict
from itertools import islice

from .decisions import reference
from .models import Model


class PersonalMemoryView(Model):
    episode: str
    minute: int
    kind: str
    role: str
    peer: str
    peer_role: str
    knowledge: str
    activity: str | None = None
    place: str | None = None
    start: int | None = None
    end: int | None = None
    outcome: str | None = None
    by: str | None = None
    previous: str | None = None
    content: str | None = None
    statement: str | None = None


class SocialEpisode(Model):
    key: str
    source: int
    view: PersonalMemoryView


def local(owner, key):
    return reference(owner, ("episode", key))


class MemoryStore:
    """One per Draft. Committed rows are read only up to its initial ordinal."""

    def __init__(self, store, state):
        self.store = store
        self.state = state
        self.cutoff = state.audit_sequence
        self.pending = defaultdict(list)
        self.lineage = None

    def append(
        self,
        d,
        a,
        key,
        b,
        kind,
        role,
        peer_role,
        knowledge="experience",
        source=None,
        **fields,
    ):
        if fields.get("place") in d.s.rooms and d.s.rooms[fields["place"]].owner_id:
            fields["place"] = reference(a, ("door", fields["place"]))
        view = PersonalMemoryView(
            episode=local(a, key),
            minute=d.s.current_time,
            kind=kind,
            role=role,
            peer=reference(a, b),
            peer_role=peer_role,
            knowledge=knowledge,
            **fields,
        )
        episode = SocialEpisode(
            key=key,
            source=source if source is not None else d.s.audit_sequence,
            view=view,
        )
        d.note(a, "episode", **episode.model_dump(exclude_none=True))
        self.pending[a].append((d.s.audit_sequence, view.model_dump(exclude_none=True)))

    def ancestors(self):
        if self.lineage is None:
            run, limit = self.state.run_id, self.cutoff
            self.lineage = []
            while run and limit:
                self.lineage.append((run, limit))
                rows = self.store.query(
                    """SELECT w.run_id,json_extract(w.state,'$.audit_sequence') cutoff
                FROM runs r JOIN world_snapshots w ON r.parent_snapshot=w.snapshot_id WHERE r.run_id=?""",
                    (run,),
                )
                if not rows:
                    break
                run, limit = rows[0]["run_id"], min(limit, rows[0]["cutoff"])
        return self.lineage

    def recent(self, a, minute, field=None, values=(), limit=8):
        minute = min(minute, self.state.current_time)

        def matches():
            for seq, v in reversed(self.pending[a]):
                if v["minute"] <= minute and (not field or v[field] in values):
                    yield seq, v
            for run, cutoff in self.ancestors():
                where = ""
                args = (run, a, cutoff, minute)
                if field:
                    assert field in ("peer", "episode") and values
                    where = f" AND json_extract(body,'$.view.{field}') IN ({','.join('?' for _ in values)})"
                    args += tuple(values)
                sql = (
                    """SELECT ordinal,body FROM private_log WHERE run_id=? AND owner_id=?
                AND kind='episode' AND ordinal<=? AND minute<=?"""
                    + where
                    + " ORDER BY ordinal DESC LIMIT ?"
                )
                yield from (
                    (row["ordinal"], json.loads(row["body"])["view"])
                    for row in self.store.query(sql, args + (limit,))
                )

        return list(islice(matches(), limit))


class MemoryRetriever:
    def __init__(self, store):
        self.store = store

    def retrieve(self, owner, minute, peers=(), requests=()):
        def group(field, values, n):
            if field and not values:
                return []
            return self.store.recent(owner, minute, field, sorted(set(values)), n)

        selected = {}
        activities = set()
        for field, values, quota in (
            ("episode", requests, 2),
            ("peer", peers, 3),
            (None, (), 2),
        ):
            # Fetch enough to skip duplicates from higher-priority groups.
            for seq, view in group(field, values, 8):
                if seq in selected:
                    continue
                if view["kind"] == "shared_activity":
                    if view["episode"] in activities:
                        continue
                    activities.add(view["episode"])
                selected[seq] = view
                quota -= 1
                if not quota:
                    break
        return list(selected.values())


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def build(d, a, c):
    z = d.s.social
    if not z:
        return
    t = d.s.current_time
    c.commitments = [v.copy() for v in z.agenda.get(a, {}).values() if v["until"] > t]
    requests = [x["episode"] for x in c.commitments]
    peers = [x.ref for x in c.observation.peers] + [x["peer"] for x in c.commitments]
    focus = z.recall.pop(a, None)
    views = MemoryRetriever(d.memory).retrieve(
        a, t, [focus] if focus else peers, requests
    )
    for view in views:
        if len(compact([*c.episodes, view])) > d.cfg.social.memory_chars:
            c.truncated = True
            break
        c.episodes.append(view.copy())


def measure(d, a, c):
    payload = c.model_dump_json()
    memory = compact(c.episodes)
    d.note(
        a,
        "input_size",
        chars=len(payload),
        bytes=len(payload.encode()),
        memory_chars=len(memory),
        memory_bytes=len(memory.encode()),
        truncated=c.truncated,
    )
