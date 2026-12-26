"""Scoped adaptation for the single-process experimental engine only."""

import inspect
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from random import Random
from unittest.mock import patch

from .. import engine, life, p34a2_route, social, world
from ..decisions import ActionOption
from ..models import Conversation, Item
from ..p34a3.route import ExplainedDay
from ..pilot import require
from ..projection import digest

VERSION = "p34b1-v1"
PARALLEL = {"eat", "rest", "read", "chore"}
PROTECTED = {"eat", "rest"}


class Trial(ExplainedDay):
    def prepare(self, s, a, c, kind, *args):
        r = super().prepare(s, a, c, kind, *args)
        return replace(r, execution=digest([VERSION, r.execution]))

    def describe(self, a, c, kind, r):
        row = super().describe(a, c, kind, r)
        if kind == "decide":
            row["life"] = c.physical.current_activity
            if row.get("eligibility") == "动作范围外" and "wait" not in row["options"]:
                row["eligibility"] = "动作范围外，缺少 wait"
        return row


class Batch(social.Batch):
    def goal(self, a):
        return self.s.position(a).current_activity

    def talkable(self, a):
        return self.available(a) or (
            self.goal(a) in PROTECTED
            and self.room(a)
            and not self.s.position(a).destination_id
            and a not in self.busy
        )

    def prepare(self, a):
        if self.goal(a) not in PROTECTED:
            return super().prepare(a)
        r = self.s.routines[a]
        r.reasons = []
        peers = sorted(
            b
            for b in self.s.rooms[self.room(a)].occupants
            if b != a and b in self.s.routines and self.together(a, b)
        )
        new = set(peers) - set(self.z.seen.get(a, []))
        self.z.seen[a] = peers
        self.z.known.setdefault(a, {}).update(dict.fromkeys(peers, self.room(a)))
        if a in self.busy:
            h = self.busy[a]
            if isinstance(h, Conversation):
                self.chat_options(a, h)
            return
        for p in self.z.pending.values():
            if (
                p.activity != "talk"
                or p.made >= self.t
                or a not in (p.sender, p.receiver)
                or not self.together(p.sender, p.receiver)
                or p.room != self.room(a)
            ):
                continue
            sender = a == p.sender
            for k in ["withdraw"] if sender else ["decline", "silent", "accept"]:
                self.offer(
                    a,
                    k,
                    p.receiver if sender else p.sender,
                    request=p.key,
                    activity="talk",
                    room=p.room,
                    window=[p.due, p.until],
                    deadline=p.deadline,
                    proposal_version=p.version,
                )
            if a not in p.notified:
                p.notified.append(a)
                r.reasons.append("outgoing" if sender else "invitation")
        slots = [
            self.t // 1440 * 1440 + w for w in self.cfg.windows if w <= self.t % 1440
        ]
        if not new or not slots:
            return
        for b in peers:
            if self.cool(a, b, "talk") not in self.z.cooldown:
                self.offer(
                    a,
                    "talk",
                    b,
                    activity="talk",
                    room=self.room(a),
                    window=[self.t + 1, self.t + self.cfg.reply_minutes],
                )
        windows = self.d.windows
        if windows and not windows.filter(self, a, slots[-1], peers, ["new_peer"]):
            return
        if not windows and self.z.used.get(a, -1) >= slots[-1]:
            self.extra[a] = [v for v in self.extra[a] if v[0] != "talk"]
            return
        targets = [b for k, b, _ in self.extra[a] if k == "talk"]
        if targets:
            if not windows:
                self.z.used[a] = slots[-1]
            Random(f"{self.s.seed}/order/{a}/{self.t}").shuffle(targets)
            self.active[a] = {
                "visible": peers,
                "targets": targets,
                "triggers": ["new_peer"],
            }
            r.reasons.append("new_peer")

    def extend(self, c):
        a = c.actor_id
        if self.goal(a) in PROTECTED:
            act = self.s.routines[a].activity
            c.options = [
                ActionOption(
                    option_id=c.decision_id + "/0",
                    choice="continue",
                    valid_at=self.t,
                    item=act.item.model_copy(update={"remaining": act.end - self.t}),
                )
            ]
        ordinary = c.options
        super().extend(c)
        if (
            self.goal(a) in {"read", "chore"}
            and isinstance(self.busy.get(a), Conversation)
            and not self.busy[a].private
        ):
            for o in ordinary:
                if o.choice != "continue":
                    c.options.append(
                        o.model_copy(
                            update={"option_id": f"{c.decision_id}/{len(c.options)}"}
                        )
                    )

    def due(self, a):
        if self.goal(a) != "idle":
            return False
        x = self.s.routines[a].plan.items[0]
        return x.earliest <= self.t and (
            not x.adjustable
            or x.main
            or x.goal == "sleep"
            or self.t + (x.remaining or x.duration) >= x.latest
        )

    def must_leave(self, a):
        if not self.due(a):
            return False
        x = self.s.routines[a].plan.items[0]
        return x.room != self.room(a) or x.goal not in PARALLEL

    def accept(self, p):
        if p.activity != "talk":
            return super().accept(p)
        self.close(p, "accepted", p.receiver)
        if (
            self.together(p.sender, p.receiver)
            and p.room == self.room(p.sender)
            and all(
                self.talkable(a) and not self.must_leave(a)
                for a in (p.sender, p.receiver)
            )
        ):
            self.open_chat(p)
        else:
            self.results[p.receiver] = "blocked"
            self.blocked(p)

    def chat_boundary(self):
        super().chat_boundary()
        for h in list(self.z.chats.values()):
            if self.t == self.d.cfg.end:
                self.end_chat(h, "day_end")
            elif not h.private and any(self.must_leave(a) for a in h.members):
                self.end_chat(h, "schedule")
            elif any(
                self.room(a) != h.room
                or self.goal(a) == "sleep"
                or self.s.position(a).destination_id
                for a in h.members
            ):
                self.end_chat(h, "unavailable")

    def resolve_chats(self, order):
        for h in list(self.z.chats.values()):
            if any(
                self.actions.get(a) in {"replace", "postpone", "abandon", "wait"}
                for a in h.members
            ):
                self.end_chat(h, "schedule")
        super().resolve_chats(order)

    def chat_minute(self, h):
        if h.private:
            return super().chat_minute(h)
        for a in h.members:
            self.busy[a] = h
            o = self.choices.get(a)
            if o and o.listen and a not in h.alerts:
                h.alerts.append(a)
            if self.goal(a) in PARALLEL:
                continue
            if self.goal(a) == "idle":
                x = self.s.routines[a].plan.items[0]
                # A due primary task still goes through the ordinary move/claim batch.
                if self.due(a) or (
                    x.earliest <= self.t and x.room == h.room and x.goal in PARALLEL
                ):
                    continue
            self.stop(a)
            self.starts[a] = (
                Item(
                    goal="talk",
                    room=h.room,
                    earliest=self.t,
                    latest=self.t + 1,
                    duration=1,
                ),
                False,
            )

    def after(self, outcomes, starts):
        super().after(outcomes, starts)
        for h in list(self.z.chats.values()):
            if h.private:
                continue
            if any(
                a in self.moves
                or outcomes.get(a, "OK") != "OK"
                or (a in starts and starts[a][0].goal not in PARALLEL | {"talk"})
                for a in h.members
            ):
                self.end_chat(h, "schedule")
            else:
                self.pulse(self.t + 1)
                goals = {
                    a: starts[a][0].goal if a in starts else self.goal(a)
                    for a in h.members
                }
                self.d.note(h.speaker, "interval", key=h.key, goals=goals)
        self.d.parallel_choices = self.actions


def adapt(fn, fingerprint, old, new):
    # Only compile the pinned local baseline. Fail closed even on a whitespace change.
    source = inspect.getsource(fn)
    require(
        sha256(source.encode()).hexdigest() == fingerprint and source.count(old) == 1
    )
    namespace = fn.__globals__.copy()
    exec(compile(source.replace(old, new), inspect.getfile(fn), "exec"), namespace)  # noqa: S102 - source and single edit are pinned above
    return namespace[fn.__name__]


check = adapt(
    world.check,
    "189aeb2fcdbfdcbf6f8cbfc42a1975b341d4e1b4c5690a71f41adc4c14a604e8",
    's.position(a).current_activity == "talk"',
    's.position(a).current_activity == "talk" or (not h.private and s.position(a).current_activity in ("eat","rest","read","chore") and any(q.event_type=="SOCIAL" and q.scheduled_minute==s.current_time+1 for q in s.pending_events))',
)
schedule = adapt(
    life.boundary,
    "723d6b5ed28b47cfe4f7d13b02b5aa53930fac9ac5981d94ac4a8f08efcba2c2",
    "r.activity and not r.activity.interruptible",
    'r.activity and not r.activity.interruptible and not (social and r.activity.item.goal in ("eat","rest"))',
)


def boundary(d, ask):
    saved = {
        a: r.reasons.copy()
        for a, r in d.s.routines.items()
        if r.activity and r.activity.item.goal in PARALLEL and d.s.social
    }
    schedule(d, ask)
    for a, reasons in saved.items():
        r = d.s.routines[a]
        if r.activity and r.activity.item.goal in PROTECTED:
            r.reasons = reasons
        elif (
            r.activity
            and r.activity.item.goal in PARALLEL
            and d.parallel_choices.get(a)
            in social.RESPONSES
            | {
                "talk",
                "withdraw",
                "say",
                "stay",
                "pass",
                "exit",
                "bye",
                "relay",
                "share",
                "join",
            }
        ):
            r.reasons.extend(k for k in reasons if k not in r.reasons)


@contextmanager
def installed():
    with (
        patch.object(world, "check", check),
        patch.object(engine, "check", check),
        patch.object(life, "boundary", boundary),
        patch.object(social, "Batch", Batch),
        patch.object(p34a2_route, "Trial", Trial),
    ):
        yield
