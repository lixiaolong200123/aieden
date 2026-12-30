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
    channel: str | None = None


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

    def entry(self, ordinal, audit=()):
        """Read-only lookup of one private_log row visible on this branch."""
        if type(ordinal) is not int or ordinal <= 0:
            return None
        matches = [
            row for row in audit if row[0] == self.state.run_id and row[1] == ordinal
        ]
        if matches:
            if len(matches) != 1 or ordinal <= self.cutoff:
                raise ValueError("corrupt_pending_ordinal")
            run_id, seq, owner_id, minute, kind, source_sequence, body = matches[0]
            return {
                "run_id": run_id,
                "ordinal": seq,
                "owner_id": owner_id,
                "minute": minute,
                "kind": kind,
                "source_sequence": source_sequence,
                "body": body,
                "pending": True,
            }
        if ordinal > self.cutoff:
            return None
        lineage = self.ancestors()
        for idx, (run, cutoff) in enumerate(lineage):
            if ordinal > cutoff:
                break
            rows = self.store.query(
                """SELECT run_id,ordinal,owner_id,minute,kind,source_sequence,body
                FROM private_log WHERE run_id=? AND ordinal=?""",
                (run, ordinal),
            )
            if rows:
                if len(rows) != 1 or (
                    idx + 1 < len(lineage) and ordinal <= lineage[idx + 1][1]
                ):
                    raise ValueError("corrupt_committed_ordinal")
                row = dict(rows[0])
                row["pending"] = False
                return row
        return None

    def recent(
        self, a, minute, field=None, values=(), limit=8, *, exclude=(), **filters
    ):
        minute = min(minute, self.state.current_time)
        if field:
            filters[field] = values
        if filters.keys() - {
            "peer",
            "episode",
            "kind",
            "outcome",
            "knowledge",
            "activity",
        } or not all(filters.values()):
            return []

        def matches():
            for seq, v in reversed(self.pending[a]):
                if (
                    v["minute"] <= minute
                    and v["episode"] not in exclude
                    and all(v.get(k) in vals for k, vals in filters.items())
                ):
                    yield seq, v
            for run, cutoff in self.ancestors():
                sql = """SELECT ordinal,body FROM private_log WHERE run_id=? AND owner_id=?
                AND kind='episode' AND ordinal<=? AND minute<=?"""
                args = [run, a, cutoff, minute]
                for k, vals in filters.items():
                    sql += f" AND json_extract(body,'$.view.{k}') IN ({','.join('?' for _ in vals)})"
                    args.extend(vals)
                if exclude:
                    sql += f" AND json_extract(body,'$.view.episode') NOT IN ({','.join('?' for _ in exclude)})"
                    args.extend(sorted(exclude))
                for row in self.store.query(
                    sql + " ORDER BY ordinal DESC LIMIT ?", (*args, limit)
                ):
                    yield row["ordinal"], json.loads(row["body"])["view"]

        return list(islice(matches(), limit))


DONE = {
    "kind": ["shared_activity"],
    "outcome": ["completed"],
    "knowledge": ["experience"],
}
DIALOGUE = ["speech", "heard"]
CHANGES = [
    "cancelled",
    "not_seen",
    "exit",
    "countered",
    "withdrawn",
    "expired",
    "blocked",
    "declined",
]


class MemoryRetriever:
    def __init__(self, store):
        self.store = store

    def dialogues(self, a, t, n, **filters):
        seen = set()
        for _ in range(n):
            last = self.store.recent(a, t, limit=1, exclude=seen, **filters)
            if not last:
                return
            seq, v = last[0]
            seen.add(v["episode"])
            lines = self.store.recent(a, t, limit=6, episode=[v["episode"]], **filters)
            group = v.copy()
            if len(lines) > 1:
                group["earlier"] = [
                    [
                        x["minute"],
                        "self" if x["kind"] == "speech" else x["peer"],
                        x["knowledge"],
                        x["content"],
                    ]
                    for _, x in reversed(lines[1:])
                ]
            yield seq, group

    def query(self, a, t, q, peer=None, kind=None, outcome=None):
        f = {
            k: [v]
            for k, v in {"peer": peer, "kind": kind, "outcome": outcome}.items()
            if v is not None
        }
        if q == "commitments":
            if t != self.store.state.current_time:
                return []
            return [
                v.copy()
                for v in self.store.state.social.agenda.get(a, {}).values()
                if v["until"] > t and (peer is None or peer == v["peer"])
            ]
        if q == "recent_dialogue" and kind and kind not in DIALOGUE:
            return []
        if q == "recent_dialogue":
            return [
                v
                for _, v in self.dialogues(
                    a, t, 2, **dict(f, kind=[kind] if kind else DIALOGUE)
                )
            ]
        if q == "latest_shared_activity":
            if kind and kind != "shared_activity" or outcome and outcome != "completed":
                return []
            return [v for _, v in self.store.recent(a, t, limit=1, **dict(f, **DONE))]
        if q != "recent":
            return []
        result = [v for _, v in self.store.recent(a, t, **f)]
        if peer and not kind and not outcome and len(result) == 8:
            done = self.query(a, t, "latest_shared_activity", peer)
            if done and done[0] not in result:
                result.insert(0, done[0])
        return result

    def retrieve(
        self, owner, minute, peers=(), requests=(), focus=None, quotas=(1, 1, 1, 2, 1)
    ):
        explicit, shared, changes, talk, other = quotas
        selected = {}
        used = set()

        def add(n, **filters):
            for seq, v in self.store.recent(
                owner, minute, limit=n + len(selected), **filters
            ):
                if (
                    seq in selected
                    or v["episode"] in used
                    and v["kind"] in (*DIALOGUE, "shared_activity")
                ):
                    continue
                selected[seq] = v
                if v["kind"] in (*DIALOGUE, "shared_activity"):
                    used.add(v["episode"])
                n -= 1
                if not n:
                    break

        if focus:
            query, _, peer = focus.rpartition(":")
            if query == "recent_dialogue":
                selected.update(
                    self.dialogues(owner, minute, explicit, peer=[peer], kind=DIALOGUE)
                )
            elif query == "recent":
                add(explicit, peer=[peer])
            elif query != "commitments":
                add(explicit, peer=[peer], **DONE)
                if not selected:
                    add(explicit, peer=[peer])
        elif requests:
            add(explicit, episode=requests)
        if peers and not focus:
            add(shared, peer=sorted(set(peers)), **DONE)
        if not any(v.get("outcome") == "completed" for v in selected.values()):
            add(shared, **DONE)
        add(changes, outcome=CHANGES)
        for seq, v in self.dialogues(owner, minute, talk, kind=DIALOGUE):
            selected[seq] = v
            used.add(v["episode"])
        # Include the just-finished negotiation for the current encounter.
        # Older outcomes already carry the actual interval and partner.
        completed = [
            v["episode"]
            for v in selected.values()
            if v.get("outcome") == "completed" and minute - v["minute"] <= 60
        ]
        if completed:
            add(other, episode=completed, kind=["response"], outcome=["accepted"])
            add(2, kind=["invitation", "counter"])
        add(other)
        return list(selected.values())


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fit(views, budget):
    result = []
    truncated = False
    for v in views:
        if len(compact([*result, v])) > budget:
            truncated = True
            if "earlier" in v:
                v = {**v, "truncated": True}
                v["earlier"] = v["earlier"].copy()
                while v["earlier"] and len(compact([*result, v])) > budget:
                    v["earlier"].pop(0)
                if not v["earlier"]:
                    v.pop("earlier")
                if len(compact([*result, v])) <= budget:
                    result.append(v)
                    continue
            if result:
                continue
            v = {
                k: x
                for k, x in v.items()
                if k
                in (
                    "kind",
                    "peer",
                    "minute",
                    "activity",
                    "start",
                    "end",
                    "place",
                    "outcome",
                    "knowledge",
                    "episode",
                )
            }
            v["truncated"] = True
            if len(compact([v])) > budget:
                v = {k: v[k] for k in ("kind", "peer", "minute", "truncated") if k in v}
            if len(compact([v])) > budget:
                break
        result.append(v.copy())
    return result, truncated


def build(d, a, c):
    z = d.s.social
    if not z:
        return
    t = d.s.current_time
    c.commitments = [v.copy() for v in z.agenda.get(a, {}).values() if v["until"] > t]
    requests = [x["episode"] for x in c.commitments]
    peers = [x.ref for x in c.observation.peers] + [x["peer"] for x in c.commitments]
    views = MemoryRetriever(d.memory).retrieve(
        a, t, peers, requests, z.recall.pop(a, None), d.cfg.social.quotas
    )
    c.episodes, c.truncated = fit(views, d.cfg.social.memory_chars)


def measure(d, a, c, view):
    payload = c.model_dump_json()
    envelope = json.loads(view.payload)
    memory = compact(envelope["data"]["episodes"])
    truncated = envelope["data"]["truncated"]
    envelope["data"] = c.model_dump()
    before = compact(envelope)
    d.note(
        a,
        "input_size",
        request="decide" if hasattr(c, "options") else "plan",
        before_chars=len(before),
        before_bytes=len(before.encode()),
        after_chars=len(view.payload),
        after_bytes=len(view.payload.encode()),
        options=len(view.ids),
        semantic=view.semantic,
        chars=len(payload),
        bytes=len(payload.encode()),
        memory_chars=len(memory),
        memory_bytes=len(memory.encode()),
        truncated=truncated,
    )
