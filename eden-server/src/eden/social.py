"""Private social decisions at a life boundary. Only bound options reach resolution."""

import json
from collections import defaultdict
from dataclasses import dataclass
from random import Random

from . import life
from .core import Conflict
from .decisions import ActionOption, reference
from .memory import local
from .models import Conversation, Fact, Item, Meeting, Memory, Permit, Proposal


@dataclass(frozen=True)
class RelayCheck:
    allowed: bool
    reason: str
    corrupt: bool = False
    hops: int = 0
    root_utterance: int | None = None
    chain: tuple[int, ...] = ()


def verify_relay_source(
    d,
    actor,
    ordinal,
    view=None,
    *,
    max_minute=None,
    strict_past=False,
    expected_origin=None,
):
    """Read-only provenance verifier for a candidate relay heard episode."""
    memory = getattr(d, "memory", None)
    if (
        memory is None
        or not hasattr(memory, "entry")
        or getattr(memory, "store", None) is None
        or getattr(memory, "state", None) is None
    ):
        if isinstance(view, dict) and view.get("channel") == "whisper":
            return RelayCheck(False, "private_channel", corrupt=False)
        return RelayCheck(False, "unverifiable_store", corrupt=False)

    audit = getattr(d, "audit", ())
    state = memory.state
    current_time = state.current_time
    limit_minute = current_time if max_minute is None else min(max_minute, current_time)
    upper_seq = state.audit_sequence

    cur_owner = actor
    cur_seq = ordinal
    cur_view = view
    upper_minute = limit_minute
    visited_episodes = set()
    visited_utterances = set()
    chain = []
    hop = 0

    while True:
        if type(cur_seq) is not int or cur_seq <= 0:
            return RelayCheck(
                False,
                "invalid_episode_ordinal",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if cur_seq in visited_episodes:
            return RelayCheck(
                False, "cycle_detected", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if cur_seq > upper_seq:
            return RelayCheck(
                False,
                "non_monotonic_ordinal",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        visited_episodes.add(cur_seq)

        try:
            ep_row = memory.entry(cur_seq, audit)
        except ValueError as exc:
            return RelayCheck(
                False, str(exc), corrupt=True, hops=hop, chain=tuple(chain)
            )
        if ep_row is None:
            return RelayCheck(
                False, "missing_episode", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if ep_row["owner_id"] != cur_owner:
            return RelayCheck(
                False,
                "episode_owner_mismatch",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if ep_row["kind"] != "episode":
            return RelayCheck(
                False, "not_episode", corrupt=True, hops=hop, chain=tuple(chain)
            )
        try:
            ep_body = json.loads(ep_row["body"])
        except (ValueError, TypeError):
            return RelayCheck(
                False, "malformed_episode", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if (
            not isinstance(ep_body, dict)
            or not isinstance(ep_body.get("key"), str)
            or not ep_body["key"]
            or not isinstance(ep_body.get("view"), dict)
        ):
            return RelayCheck(
                False, "malformed_episode", corrupt=True, hops=hop, chain=tuple(chain)
            )

        v = ep_body["view"]
        ep_key = ep_body["key"]
        utt_seq = ep_body.get("source")
        if cur_view is not None and v != cur_view:
            return RelayCheck(
                False, "view_mismatch", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v.get("kind") != "heard":
            return RelayCheck(
                False, "not_heard", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v.get("episode") != local(cur_owner, ep_key):
            return RelayCheck(
                False,
                "episode_ref_mismatch",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if type(v.get("minute")) is not int or v["minute"] != ep_row["minute"]:
            return RelayCheck(
                False, "minute_mismatch", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if hop == 0 and strict_past and v["minute"] >= limit_minute:
            return RelayCheck(
                False, "not_past_minute", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v["minute"] > upper_minute:
            return RelayCheck(
                False, "future_episode", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v.get("role") not in ("listener", "bystander"):
            return RelayCheck(
                False, "invalid_role", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v.get("peer_role") != "speaker":
            return RelayCheck(
                False, "invalid_peer_role", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v.get("knowledge") not in ("direct", "reported"):
            return RelayCheck(
                False, "invalid_knowledge", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v.get("channel") not in ("public", "whisper"):
            return RelayCheck(
                False, "unknown_channel", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if not isinstance(v.get("content"), str) or not v["content"]:
            return RelayCheck(
                False, "missing_content", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if not isinstance(v.get("peer"), str) or not v["peer"]:
            return RelayCheck(
                False, "missing_peer", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if (
            hop == 0
            and expected_origin is not None
            and reference(cur_owner, (v["episode"], v["minute"], v["peer"]))
            != expected_origin
        ):
            return RelayCheck(
                False, "origin_mismatch", corrupt=True, hops=hop, chain=tuple(chain)
            )

        if type(utt_seq) is not int or utt_seq <= 0:
            return RelayCheck(
                False,
                "invalid_utterance_ordinal",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if utt_seq in visited_utterances:
            return RelayCheck(
                False, "cycle_detected", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if utt_seq >= cur_seq:
            return RelayCheck(
                False,
                "non_monotonic_ordinal",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        visited_utterances.add(utt_seq)

        try:
            utt_row = memory.entry(utt_seq, audit)
        except ValueError as exc:
            return RelayCheck(
                False, str(exc), corrupt=True, hops=hop, chain=tuple(chain)
            )
        if utt_row is None:
            return RelayCheck(
                False, "missing_utterance", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if utt_row["kind"] != "utterance":
            return RelayCheck(
                False,
                "source_not_utterance",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        try:
            u = json.loads(utt_row["body"])
        except (ValueError, TypeError):
            return RelayCheck(
                False, "malformed_utterance", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if not isinstance(u, dict):
            return RelayCheck(
                False, "malformed_utterance", corrupt=True, hops=hop, chain=tuple(chain)
            )

        speaker = utt_row["owner_id"]
        if u.get("key") != ep_key:
            return RelayCheck(
                False,
                "conversation_key_mismatch",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if utt_row["minute"] != v["minute"]:
            return RelayCheck(
                False,
                "utterance_minute_mismatch",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if speaker == cur_owner:
            return RelayCheck(
                False, "self_heard", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v["peer"] != reference(cur_owner, speaker):
            return RelayCheck(
                False,
                "speaker_peer_mismatch",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        receivers = u.get("receivers")
        if (
            not isinstance(receivers, list)
            or not all(isinstance(x, str) and x for x in receivers)
            or len(receivers) != len(set(receivers))
            or cur_owner not in receivers
            or speaker in receivers
        ):
            return RelayCheck(
                False, "not_a_receiver", corrupt=True, hops=hop, chain=tuple(chain)
            )
        target = u.get("target")
        if not isinstance(target, str) or not target or target == speaker:
            return RelayCheck(
                False, "invalid_target", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if cur_owner == target and v["role"] != "listener":
            return RelayCheck(
                False,
                "target_role_conflict",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if u.get("content") != v["content"]:
            return RelayCheck(
                False, "content_mismatch", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if (
            v.get("statement") is not None
            and v["statement"] != f"{v['peer']} 说 {v['content']}"
        ):
            return RelayCheck(
                False, "statement_mismatch", corrupt=True, hops=hop, chain=tuple(chain)
            )

        private = u.get("private")
        if type(private) is not bool:
            return RelayCheck(
                False,
                "invalid_private_flag",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if v["channel"] != ("whisper" if private else "public"):
            return RelayCheck(
                False,
                "channel_private_conflict",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        form = u.get("form")
        if form not in ("say", "bye", "share", "relay"):
            return RelayCheck(
                False, "invalid_form", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if v["knowledge"] != ("reported" if form == "relay" else "direct"):
            return RelayCheck(
                False,
                "knowledge_form_conflict",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )

        chain.extend((cur_seq, utt_seq))
        hop += 1
        if private:
            if v["role"] != "listener" or receivers != [target]:
                return RelayCheck(
                    False,
                    "private_receiver_conflict",
                    corrupt=True,
                    hops=hop,
                    chain=tuple(chain),
                )
            return RelayCheck(
                False,
                "private_channel" if hop == 1 else "private_ancestor",
                corrupt=False,
                hops=hop,
                chain=tuple(chain),
            )

        if form in ("say", "bye", "share"):
            u_src = u.get("source")
            if form == "share":
                if (
                    not isinstance(u_src, dict)
                    or set(u_src) != {"minute", "kind", "detail"}
                    or type(u_src["minute"]) is not int
                    or u_src["minute"] > utt_row["minute"]
                    or u_src["kind"]
                    not in ("ACTIVITY_ENDED", "RESIDENT_MOVE_COMPLETED")
                    or u_src["detail"] != u["content"]
                ):
                    return RelayCheck(
                        False,
                        "invalid_share_source",
                        corrupt=True,
                        hops=hop,
                        chain=tuple(chain),
                    )
            elif u_src is not None:
                return RelayCheck(
                    False,
                    "unexpected_utterance_source",
                    corrupt=True,
                    hops=hop,
                    chain=tuple(chain),
                )
            return RelayCheck(
                True,
                "ok",
                corrupt=False,
                hops=hop,
                root_utterance=utt_seq,
                chain=tuple(chain),
            )

        next_seq = u.get("source")
        if type(next_seq) is not int or next_seq <= 0:
            return RelayCheck(
                False,
                "invalid_relay_source",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        if next_seq in visited_episodes:
            return RelayCheck(
                False, "cycle_detected", corrupt=True, hops=hop, chain=tuple(chain)
            )
        if next_seq >= utt_seq:
            return RelayCheck(
                False,
                "non_monotonic_ordinal",
                corrupt=True,
                hops=hop,
                chain=tuple(chain),
            )
        cur_owner = speaker
        cur_seq = next_seq
        cur_view = None
        upper_seq = utt_seq - 1
        upper_minute = utt_row["minute"]


# Static affordances. Real availability is checked only by the batch allocator.
JOINT = {
    "walk": ("GARDEN", None, 15),
    "eat": ("KITCHEN_DINING", "DINING", 30),
    "read": ("STUDY", "DESK", 20),
}
CONTACT = {"invite", "talk", "whisper", "join", "seek", "knock"}
RESPONSES = {"accept", "decline", "silent", "counter"}
FREE = {"read", "alone", "wait"}


class Batch:
    def __init__(self, d):
        self.d = d
        self.s = d.s
        self.z = d.s.social
        self.t = d.s.current_time
        self.cfg = d.cfg.social
        self.busy = {}
        self.handled = set()
        self.resumed = set()
        self.extra = defaultdict(list)
        self.active = {}
        self.bindings = {}
        self.results = {}
        self.sources = {}
        self.requests = {}
        self.relay_diagnostics = defaultdict(list)
        for agenda in self.z.agenda.values():
            for key in list(agenda):
                if agenda[key]["until"] <= self.t:
                    del agenda[key]
        self.groups = {}
        self.starting = []
        self.z.cooldown = {k: v for k, v in self.z.cooldown.items() if v > self.t}
        for p in list(self.z.pending.values()):
            if p.deadline <= self.t:
                if p.activity == "knock" and self.room(p.sender) == "LIVING_ROOM":
                    self.remember(p.sender, "door", "no_answer", p.key)
                    self.event(p, p.sender, "door", "no_answer")
                if p.activity != "knock":
                    for who in (p.sender, p.receiver):
                        self.event(p, who, "deadline", "expired")
                self.close(p, "expired")
        for m in list(self.z.meetings.values()):
            if m.end == self.t:
                self.finish(m, "completed")
            elif not m.start and m.proposal.until <= self.t:
                self.finish(m, "no_show")
            else:
                for a in m.participants:
                    if a not in m.absent:
                        self.busy[a] = m
        self.chat_boundary()

    def pulse(self, t):
        if t > self.t and not any(
            e.event_type == "SOCIAL" and e.scheduled_minute == t
            for e in self.d.tasks.queue
        ):
            self.d.tasks.add("SOCIAL", t, 3)

    def room(self, a):
        return self.s.residents[a].physical.location_id

    def available(self, a, group=None):
        act = self.s.routines[a].activity
        return (
            self.room(a) is not None
            and not self.s.position(a).destination_id
            and (not act or act.interruptible)
            and self.busy.get(a) is group
        )

    def together(self, a, b):
        return (
            self.room(a)
            and self.room(a) == self.room(b)
            and all(
                self.s.residents[x].physical.current_activity != "sleep" for x in (a, b)
            )
        )

    def event(self, p, a, kind, outcome=None, **fields):
        b = p.receiver if a == p.sender else p.sender
        roles = ("sender", "receiver") if a == p.sender else ("receiver", "sender")
        self.d.memory.append(
            self.d,
            a,
            p.key,
            b,
            kind,
            *roles,
            activity=p.activity,
            place=p.room,
            outcome=outcome,
            **fields,
        )

    def remember(self, a, kind, detail, source, content=None):
        fact = Fact(minute=self.t, kind=kind, detail=detail)
        self.d.note(a, "personal_fact", fact=fact.model_dump(), source=source)
        self.z.memory[a] = (
            self.z.memory.get(a, [])
            + [Memory(fact=fact, ordinal=self.s.audit_sequence, content=content)]
        )[-8:]

    def close(self, p, status, by=None):
        del self.z.pending[p.key]
        p.status = status
        self.d.note(by or p.receiver, "proposal", **p.model_dump())
        if by:
            for a in (p.sender, p.receiver):
                if by == a or self.together(p.sender, p.receiver):
                    self.remember(a, "proposal", status, p.key)
                    self.event(
                        p, a, "response", status, by="self" if by == a else "peer"
                    )
                    self.z.agenda.setdefault(a, {}).pop(p.key, None)
        if status == "declined":
            self.z.cooldown[self.cool(p.sender, p.receiver, p.activity)] = (
                self.t + self.cfg.cooldown
            )

    @staticmethod
    def cool(a, b, activity):
        return repr((a, b, activity))

    def propose(self, a, b, o, previous=None):
        n = self.z.serial.get(a, 0) + 1
        self.z.serial[a] = n
        p = Proposal(
            key=reference(a, ("proposal", n)),
            sender=a,
            receiver=b,
            activity=o.activity,
            room=o.room,
            made=self.t,
            due=o.window[0],
            until=o.window[1],
            deadline=self.t + self.cfg.reply_minutes,
            previous=previous.key if previous else None,
            version=previous.version + 1 if previous else 1,
        )
        self.z.pending[p.key] = p
        self.d.note(a, "proposal", **p.model_dump())
        self.results[a] = p.key
        if p.activity == "knock":
            self.event(p, a, "door", "knocked")
        else:
            for who in (a, b):
                self.remember(who, "proposal", p.activity, p.key)
                self.event(
                    p,
                    who,
                    "counter" if previous else "invitation",
                    knowledge="experience" if who == a else "direct",
                    previous=local(who, previous.key) if previous else None,
                )
                self.agenda(p, who, "pending", p.deadline)
        self.pulse(self.t + 1)
        self.pulse(p.deadline)

    def agenda(self, p, a, status, until):
        b = p.receiver if a == p.sender else p.sender
        self.z.agenda.setdefault(a, {})[p.key] = {
            "episode": local(a, p.key),
            "peer": reference(a, b),
            "role": "sender" if a == p.sender else "receiver",
            "activity": p.activity,
            "place": p.room,
            "status": status,
            "due": p.due,
            "until": until,
        }

    def finish(self, m, reason, by=None):
        del self.z.meetings[m.proposal.key]
        for a in m.participants:
            if a in m.absent:
                self.d.note(a, "meeting", key=m.proposal.key, status=reason, by=by)
                continue
            if m.start and self.s.routines[a].activity:
                life.stop(self.d, a, True)
                self.resumed.add(a)
            self.busy.pop(a, None)
            self.d.note(
                a,
                "meeting",
                key=m.proposal.key,
                status=reason,
                by=by,
                arrivals=m.arrivals,
                start=m.start,
                end=self.t,
                resource=m.resource,
            )
            if (
                a == by
                or m.start
                or reason == "cancelled"
                and self.together(*m.participants)
                or a in m.arrivals
                and reason in ("blocked", "no_show")
            ):
                outcome = "not_seen" if reason == "no_show" else reason
                self.remember(a, "meeting", outcome, m.proposal.key)
                self.event(
                    m.proposal,
                    a,
                    "shared_activity" if m.start else "appointment",
                    outcome,
                    start=m.start,
                    end=self.t,
                    by=("self" if a == by else "peer") if by else None,
                )
                self.z.agenda.setdefault(a, {}).pop(m.proposal.key, None)

    def offer(self, a, choice, b=None, **fields):
        self.extra[a].append((choice, b, fields))

    def fits(self, a, activity, due):
        if activity not in JOINT:
            return True
        room, key, n = JOINT[activity]
        plan = self.s.routines[a].plan
        return (
            room in self.s.rooms
            and self.s.rooms[room].capacity >= 2
            and not self.s.rooms[room].owner_id
            and (
                not key
                or key in self.s.resources
                and self.s.resources[key].room_id == room
                and self.s.resources[key].capacity >= 2
            )
            and max(self.t + 1, due) + 1 + n
            <= plan.items[-1].latest - plan.items[-1].duration
        )

    def prepare(self, a):
        t = self.t
        r = self.s.routines[a]
        room = self.room(a)
        peers = sorted(
            b
            for b in self.s.rooms[room].occupants
            if b != a and b in self.s.routines and self.together(a, b)
        )
        if a in self.z.seeking:
            target = self.z.seeking.pop(a)
            self.d.note(a, "search", target=target, room=room, found=target in peers)
            self.remember(
                a,
                "search",
                "seen" if target in peers else "not_seen",
                self.s.audit_sequence,
            )
            self.d.memory.append(
                self.d,
                a,
                reference(a, ("seek", t)),
                target,
                "search",
                "seeker",
                "target",
                "observation",
                place=room,
                outcome="seen" if target in peers else "not_seen",
            )
        new = set(peers) - set(self.z.seen.get(a, []))
        self.z.seen[a] = peers
        known = self.z.known.setdefault(a, {})
        known.update(dict.fromkeys(peers, room))
        if (
            a in self.s.admissions
            and not r.activity
            and a not in self.busy
            and self.s.admissions[a].issued + 5 > t
        ):
            self.offer(a, "visit_stay")
            self.offer(a, "leave")
            r.reasons.append("visit")
        if a in self.busy:
            m = self.busy[a]
            if isinstance(m, Meeting):
                p = m.proposal
                peer = p.receiver if a == p.sender else p.sender
                if m.start or a in m.going:
                    if m.review.get(a) == t:
                        del m.review[a]
                        r.reasons.append("reminder")
                    if m.start and new - set(m.participants):
                        r.reasons.append("environment")
                    for k in ("stay", "exit", "defer"):
                        self.offer(
                            a, k, peer, request=p.key, activity=p.activity, room=p.room
                        )

                elif t >= p.due:
                    for k in ("go", "cancel", "skip"):
                        self.offer(
                            a,
                            k,
                            peer,
                            request=p.key,
                            activity=p.activity,
                            room=p.room,
                            window=[p.due, p.until],
                        )
                    r.reasons.append("appointment")
            else:
                self.chat_options(a, m)
        for p in self.z.pending.values():
            if p.made >= t or a not in (p.sender, p.receiver):
                continue
            if p.activity == "knock":
                self.door_options(a, p)
                continue
            if not self.together(p.sender, p.receiver):
                continue
            fields = {
                "request": p.key,
                "activity": p.activity,
                "room": p.room,
                "window": [p.due, p.until],
                "deadline": p.deadline,
                "proposal_version": p.version,
            }
            if a == p.sender:
                self.offer(a, "withdraw", p.receiver, **fields)
            else:
                for k in ("decline", "silent"):
                    self.offer(a, k, p.sender, **fields)
                if self.available(a) and self.fits(a, p.activity, p.due):
                    self.offer(a, "accept", p.sender, **fields)
                    if (
                        p.activity in JOINT
                        and p.version <= self.cfg.counter_limit
                        and self.fits(a, p.activity, p.due + 15)
                    ):
                        self.offer(
                            a,
                            "counter",
                            p.sender,
                            **dict(fields, window=[p.due + 15, p.until + 15]),
                        )
            if a not in p.notified:
                p.notified.append(a)
                r.reasons.append("invitation" if a == p.receiver else "outgoing")
        self.visit_options(a)
        if a in self.busy:
            return
        slots = [t // 1440 * 1440 + w for w in self.cfg.windows if w <= t % 1440]
        x = r.plan.items[0]
        free = not r.activity and x.goal in FREE and x.room == room and x.earliest <= t
        joinable = any(
            not h.private and h.room == room and h.turns == 0
            for h in self.z.chats.values()
        )
        if not slots or not (free or new or joinable):
            return
        windows = getattr(self.d, "windows", None)
        if windows is None:
            if self.z.used.get(a, -1) >= slots[-1]:
                return
            self.z.used[a] = slots[-1]
        reasons = (["new_peer"] if new else []) + (["free_start"] if free else [])
        if joinable:
            reasons.append("public_chat")
        for b in peers:
            for activity in JOINT:
                if self.cool(a, b, activity) not in self.z.cooldown and self.fits(
                    a, activity, t + 2
                ):
                    self.offer(
                        a,
                        "invite",
                        b,
                        activity=activity,
                        room=JOINT[activity][0],
                        window=[t + 2, t + self.cfg.reply_minutes + 12],
                    )
        self.contacts(a, peers)
        if windows and not windows.filter(self, a, slots[-1], peers, reasons):
            return
        targets = list(dict.fromkeys(b for k, b, _ in self.extra[a] if k in CONTACT))
        Random(f"{self.s.seed}/order/{a}/{t}").shuffle(targets)
        self.active[a] = {"visible": peers, "targets": targets, "triggers": reasons}
        if targets:
            r.reasons.extend(reasons)
            self.offer(a, "quiet")
            self.offer(a, "solitude")

    def extend(self, c):
        a = c.actor_id

        if not self.extra[a]:
            return
        if a in self.busy and any(
            k in ("stay", "go", "pass") for k, _, _ in self.extra[a]
        ):
            c.options = []
        if "visit" in c.reasons:
            c.options = []
        c.draw = Random(f"{self.s.seed}/social/{a}/{self.t}").getrandbits(63)
        order = self.active.get(a, {}).get("targets", [])
        for k, b, fields in sorted(
            self.extra[a], key=lambda x: order.index(x[1]) if x[1] in order else -1
        ):
            oid = f"{c.decision_id}/{len(c.options)}"
            fields = fields.copy()
            if "request" in fields:
                self.requests[oid] = fields["request"]
                fields["request"] = local(a, fields["request"])
            if "source" in fields:
                self.sources[oid] = fields.pop("source")
            self.bindings[oid] = b
            c.options.append(
                ActionOption(
                    option_id=oid,
                    choice=k,
                    valid_at=self.t,
                    peer=reference(a, b) if b else None,
                    **fields,
                )
            )

    def stop(self, a):
        assert self.available(a, self.busy.get(a))
        if self.s.routines[a].activity:
            life.stop(self.d, a, True)
        self.handled.add(a)

    def blocked(self, p):
        self.d.note(p.receiver, "execution", key=p.key, status="blocked")
        for who in (p.sender, p.receiver):
            self.event(p, who, "execution", "blocked")

    def accept(self, p):
        self.close(p, "accepted", p.receiver)
        if (
            not all(self.available(a) for a in (p.sender, p.receiver))
            or not self.together(p.sender, p.receiver)
            or (p.activity not in JOINT and p.room != self.room(p.sender))
            or (
                p.activity in JOINT
                and not all(
                    self.fits(a, p.activity, p.due) for a in (p.sender, p.receiver)
                )
            )
        ):
            self.results[p.receiver] = "blocked"
            self.blocked(p)
            return
        if p.activity not in JOINT:
            self.open_chat(p)
            return
        m = Meeting(
            proposal=p,
            participants=[p.sender, p.receiver],
            resource=JOINT[p.activity][1],
        )
        self.z.meetings[p.key] = m
        for a in m.participants:
            self.busy[a] = m
            self.agenda(p, a, "agreed", p.until)
            self.d.note(a, "meeting", key=p.key, status="agreed", due=p.due)
        self.pulse(max(self.t + 1, p.due))
        self.pulse(p.until)

    def resolve(self, contexts, choices, moves, starts, claims):
        self.moves, self.starts = moves, starts
        choices = {
            a: o.model_copy(update={"request": self.requests[o.option_id]})
            if o and o.option_id in self.requests
            else o
            for a, o in choices.items()
        }
        self.choices = choices
        if getattr(self.d, "windows", None):
            self.d.windows.resolve(self, contexts, choices)
        for a, option in choices.items():
            if (
                option
                and option.recall
                and any(
                    reference(a, b) == option.recall for b in self.z.known.get(a, {})
                )
            ):
                self.z.recall[a] = (
                    (option.recall_query or "latest_shared_activity")
                    + ":"
                    + option.recall
                )
        self.actions = {a: o.choice if o else "invalid" for a, o in choices.items()}
        order = sorted(contexts)
        Random(f"{self.s.seed}/arbitration/{self.t}").shuffle(order)
        for a in order:
            o = choices[a]
            if (
                o
                and o.choice == "withdraw"
                and (p := self.z.pending.get(o.request))
                and p.sender == a
                and p.version == o.proposal_version
                and self.t < p.deadline
            ):
                self.close(self.z.pending[o.request], "withdrawn", a)
        self.resolve_chats(order)
        for m in list(self.z.meetings.values()):
            self.attend(m, claims)
        for a in order:
            o = choices[a]
            if not o:
                continue
            b = self.bindings.get(o.option_id)
            if o.choice == "join" and a not in self.results:
                self.results[a] = "closed"
            if o.choice in RESPONSES:
                p = self.z.pending.get(o.request)
                if not p:
                    self.results[a] = "withdrawn"
                elif (
                    p.receiver != a
                    or p.sender != b
                    or (p.activity != "knock" and o.proposal_version != p.version)
                    or not p.made < self.t < p.deadline
                    or (p.activity != "knock" and not self.together(a, b))
                ):
                    self.results[a] = "invalid"
                elif o.choice == "decline":
                    self.close(p, "declined", a)
                elif o.choice == "counter":
                    self.close(p, "countered", a)
                    self.propose(a, b, o, p)
                elif o.choice == "accept":
                    if self.actions.get(b) in (
                        "replace",
                        "postpone",
                        "abandon",
                        "wait",
                        "solitude",
                        "seek",
                        "enter",
                        "join",
                        "leave",
                        "visit_stay",
                        "invalid",
                        "exit",
                        "cancel",
                    ):
                        self.close(p, "accepted", a)
                        self.results[a] = "conflict"
                        self.blocked(p)
                    else:
                        self.accept(p)
            elif o.choice in ("invite", "talk", "whisper", "knock"):
                self.propose(a, b, o)
                if (
                    a not in self.handled
                    and not self.s.routines[a].activity
                    and (
                        o.choice == "knock"
                        or self.s.routines[a].plan.items[0].room != self.room(a)
                    )
                ):
                    self.handled.add(a)
                    starts[a] = (life.wait(self.room(a), self.t, 2), False)
            elif o.choice == "solitude":
                self.stop(a)
                starts[a] = (
                    Item(
                        goal="alone",
                        room=self.room(a),
                        earliest=self.t,
                        latest=self.t + 15,
                        duration=15,
                    ),
                    False,
                )
            else:
                self.visit(a, b, o)
        self.contexts = contexts

    def record(self, outcomes):
        contexts = self.contexts
        choices = self.choices
        for a in sorted(set(contexts) | self.active.keys()):
            c = contexts.get(a)
            o = choices.get(a)
            action = self.actions.get(a, "none")
            if a in self.active or self.extra[a]:
                self.d.note(
                    a,
                    "opportunity",
                    channels={
                        channel: sorted(
                            {
                                peer
                                for k, peer, _ in self.extra[a]
                                if k in actions and peer
                            }
                        )
                        for channel, actions in (
                            ("direct", CONTACT - {"seek", "knock"}),
                            ("seek", {"seek"}),
                            ("knock", {"knock"}),
                        )
                    },
                    **self.active.get(a, {"visible": self.z.seen.get(a, [])}),
                    reasons=c.reasons if c else self.active[a]["triggers"],
                    options=[x.choice for x in c.options] if c else ["continue"],
                    choice=action,
                    selected=self.bindings.get(o.option_id)
                    if action in CONTACT
                    else None,
                    request=o.request if o else None,
                    activity=o.activity if o else None,
                    result=outcomes.get(a)
                    if outcomes.get(a, "OK") != "OK"
                    else self.results.get(a, action),
                    presented=[
                        {
                            "choice": x.choice,
                            "peer": x.peer,
                            "activity": x.activity,
                            "room": x.room,
                            "request": x.request,
                            "window": x.window,
                            "deadline": x.deadline,
                            "goal": x.item.goal if x.item else None,
                            "destination": x.item.room if x.item else x.room,
                        }
                        for x in c.options
                    ]
                    if c
                    else [],
                )

    def attend(self, m, claims):
        p = m.proposal
        if self.t < p.due:
            return
        for a in m.participants:
            action = self.actions.get(a)
            if a not in m.absent and action == "defer" and m.end and self.t + 5 < m.end:
                m.review[a] = self.t + 5
                self.pulse(self.t + 5)
            if a not in m.absent and action in ("exit", "cancel"):
                if not m.start and not self.together(*m.participants):
                    m.absent.append(a)
                    m.arrivals.pop(a, None)
                    if a in m.going:
                        m.going.remove(a)
                    self.busy.pop(a, None)
                    self.z.agenda[a].pop(p.key, None)
                    self.event(p, a, "appointment", "cancelled")
                    self.d.note(a, "meeting", key=p.key, status="cancelled")
                    continue
                self.finish(m, "exit" if m.start else "cancelled", a)
                return
        if m.start:
            for a, delay in m.leave_after.items():
                if self.t == m.start + delay:
                    self.finish(m, "exit", a)
                    return
            self.handled.update(m.participants)
            return
        for a in m.participants:
            if a in m.absent:
                continue
            if not self.available(a, m):
                continue
            if a not in m.going:
                action = self.actions.get(a)
                if action == "skip":
                    self.event(p, a, "appointment", "skipped")
                    self.z.agenda[a].pop(p.key, None)
                    m.absent.append(a)
                    self.busy.pop(a, None)
                    self.d.note(a, "meeting", key=p.key, status="skipped")
                    continue
                if action != "go":
                    continue
                delay = self.choices[a].leave_after
                if delay and delay < JOINT[p.activity][2]:
                    m.leave_after[a] = delay
                m.going.append(a)
                self.d.note(a, "meeting", key=p.key, status="going")
            self.stop(a)
            if self.room(a) != p.room:
                self.moves[a] = (
                    p.room
                    if p.room in self.s.rooms[self.room(a)].connected_rooms
                    else "LIVING_ROOM"
                )
                self.d.note(a, "local", goal="move")
            elif a not in m.arrivals:
                m.arrivals[a] = self.t
                self.d.note(a, "meeting", key=p.key, status="arrived")
        if len(m.arrivals) == 2 and all(
            self.available(a, m) and self.room(a) == p.room for a in m.participants
        ):
            self.starting.append(m)
            if m.resource:
                self.groups.update(dict.fromkeys(m.participants, p.key))
                for a in m.participants:
                    claims[a] = (m.resource, JOINT[p.activity][2])
        else:
            for a in m.arrivals:
                self.starts[a] = (life.wait(p.room, self.t, 1), False)

    def after(self, outcomes, starts):
        for a in self.handled:
            for waiting in self.s.waiting_since.values():
                waiting.pop(a, None)
        self.record(outcomes)
        for a in self.moves:
            if outcomes.get(a) == "OK":
                if self.actions.get(a) == "seek":
                    self.z.seeking[a] = self.bindings[self.choices[a].option_id]
                if self.actions.get(a) == "enter":
                    self.d.note(a, "admitted", key=self.choices[a].request)
                    opt = self.choices[a]
                    self.d.memory.append(
                        self.d,
                        a,
                        opt.request,
                        self.bindings[opt.option_id],
                        "door",
                        "visitor",
                        "host",
                        place=opt.room,
                        outcome="admitted",
                    )
                self.z.seen.pop(a, None)
                for peers in self.z.seen.values():
                    if a in peers:
                        peers.remove(a)
        for m in list(self.z.meetings.values()):
            if any(outcomes.get(a, "OK") != "OK" for a in m.going):
                if m.resource:
                    for a in m.participants:
                        self.s.waiting_since.get(m.resource, {}).pop(a, None)
                self.finish(m, "blocked")
                continue
            if m not in self.starting:
                continue
            p = m.proposal
            n = JOINT[p.activity][2]
            m.start, m.end = self.t, self.t + n
            for a in m.participants:
                self.agenda(p, a, "started", m.end)
                self.event(p, a, "shared_activity", "started", start=self.t)
                starts[a] = (
                    Item(
                        goal=p.activity,
                        room=p.room,
                        resource=m.resource,
                        earliest=self.t,
                        latest=m.end,
                        duration=n,
                    ),
                    False,
                )
                self.d.note(
                    a,
                    "meeting",
                    key=p.key,
                    status="started",
                    end=m.end,
                    resource=m.resource,
                )
            for delay in m.leave_after.values():
                self.pulse(self.t + delay)

        # Keep a shared wake-up only while at least one live obligation needs it.
        needed = set()
        for proposal in self.z.pending.values():
            needed.update((proposal.made + 1, proposal.deadline))
        for meeting in self.z.meetings.values():
            if meeting.start:
                needed.update(meeting.start + n for n in meeting.leave_after.values())
                needed.update(meeting.review.values())
            else:
                needed.update((meeting.proposal.until, meeting.proposal.due))
                if meeting.proposal.due <= self.t and not meeting.going:
                    needed.add(self.t + 1)
        for guests in self.s.permissions.values():
            for permit in guests.values():
                needed.update((permit.issued + 1, permit.expires))
        for task in list(self.d.tasks.queue):
            if task.event_type == "SOCIAL" and task.scheduled_minute not in needed:
                self.d.tasks.cancel(task.event_id)

    def contacts(self, a, peers):
        room = self.room(a)
        for b in peers:
            for k in ("talk", "whisper"):
                if self.cool(a, b, k) not in self.z.cooldown:
                    self.offer(
                        a,
                        k,
                        b,
                        activity=k,
                        room=room,
                        window=[self.t + 1, self.t + self.cfg.reply_minutes],
                    )
        for h in self.z.chats.values():
            if not h.private and h.room == room:
                self.offer(a, "join", h.speaker, request=h.key)
        for b, last in self.z.known[a].items():
            if b in peers:
                continue
            if room == "LIVING_ROOM":
                door = next(k for k, r in self.s.rooms.items() if r.owner_id == b)
                if not any(
                    p.activity == "knock" and p.sender == a and p.room == door
                    for p in self.z.pending.values()
                ):
                    self.offer(
                        a,
                        "knock",
                        b,
                        activity="knock",
                        room=door,
                        window=[self.t + 1, self.t + self.cfg.reply_minutes],
                    )
            if (
                room != last
                and not self.s.rooms[last].owner_id
                and self.s.entry_reason(a, last, personal=True) == "TRY"
            ):
                self.offer(a, "seek", b, room=last)

    def door_options(self, a, p):
        if (
            a == p.receiver
            and self.room(a) == p.room
            and self.room(p.sender) == "LIVING_ROOM"
        ):
            if a not in self.busy and p.sender not in self.s.permissions.get(
                p.room, {}
            ):
                self.offer(
                    a,
                    "allow",
                    p.sender,
                    request=p.key,
                    room=p.room,
                    deadline=p.deadline,
                    proposal_version=p.version,
                )
            self.offer(
                a,
                "silent",
                p.sender,
                request=p.key,
                room=p.room,
                deadline=p.deadline,
                proposal_version=p.version,
            )
            if a not in p.notified:
                self.event(p, a, "door", "knock")
                p.notified.append(a)
                self.s.routines[a].reasons.append("visitor")

    def visit_options(self, a):
        if a in self.busy:
            return
        for room, guests in self.s.permissions.items():
            for b, permit in guests.items():
                if a == permit.owner:
                    self.offer(
                        a,
                        "revoke",
                        b,
                        room=room,
                        request=permit.request,
                        deadline=permit.expires,
                    )
                elif a == b and self.room(a) == "LIVING_ROOM":
                    self.offer(
                        a,
                        "enter",
                        permit.owner,
                        room=room,
                        request=permit.request,
                        deadline=permit.expires,
                    )
                else:
                    continue
                if permit.issued + 1 == self.t:
                    self.s.routines[a].reasons.append("permission")

    def visit(self, a, b, o):
        if o.choice == "visit_stay":
            self.stop(a)
            self.starts[a] = (life.wait(self.room(a), self.t, 5), False)
        elif o.choice == "leave":
            self.stop(a)
            self.moves[a] = "LIVING_ROOM"
        elif o.choice == "allow":
            p = self.z.pending[o.request]
            self.close(p, "accepted", a)
            self.event(p, b, "door", "allowed")
            self.s.permissions.setdefault(p.room, {})[b] = Permit(
                owner=a,
                guest=b,
                room=p.room,
                source="knock",
                issued=self.t,
                expires=self.t + 15,
                request=p.key,
            )
            self.pulse(self.t + 1)
            self.pulse(self.t + 15)
        elif o.choice == "revoke":
            self.s.permissions[o.room].pop(b)
            self.d.note(a, "revoked", key=o.request)
        elif o.choice in ("seek", "enter"):
            self.stop(a)
            self.moves[a] = o.room
            self.d.note(a, "local", goal="move")

    def chat_boundary(self):
        for h in list(self.z.chats.values()):
            if h.finish:
                self.end_chat(h, h.finish)
            else:
                for a in h.members:
                    self.busy[a] = h

    def end_chat(self, h, reason):
        del self.z.chats[h.key]
        for a in h.members:
            self.busy.pop(a, None)
        self.d.note(h.speaker, "conversation", **h.model_dump(), reason=reason)

    def chat_minute(self, h):
        for a in h.members:
            o = self.choices.get(a)
            if o and o.listen and a not in h.alerts:
                h.alerts.append(a)
            self.busy[a] = h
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

    def open_chat(self, p):
        h = Conversation(
            key=p.key,
            room=self.room(p.sender),
            private=p.activity == "whisper",
            members=[p.sender, p.receiver],
            speaker=p.sender,
        )
        self.z.chats[h.key] = h
        self.d.note(p.sender, "conversation", **h.model_dump(), reason="opened")
        self.chat_minute(h)

    def chat_options(self, a, h):
        b = h.members[(h.members.index(a) + 1) % len(h.members)]
        if a == h.speaker:
            self.s.routines[a].reasons.append("turn")
        elif getattr(self.d, "listener_choices", False) or (
            h.last and h.last != a and a in h.alerts
        ):
            self.s.routines[a].reasons.append("heard_turn")
        self.offer(a, "exit", b, request=h.key)
        if a != h.speaker:
            self.offer(a, "stay", h.speaker, request=h.key)
            return
        self.offer(a, "pass", b, request=h.key)
        for value in ("greeting", "question", "reply"):
            self.offer(a, "say", b, request=h.key, content=value)
        self.offer(a, "bye", b, request=h.key, content="goodbye")
        diagnostics = getattr(self, "relay_diagnostics", None)
        for ordinal, view in self.d.memory.recent(a, self.t):
            if view["kind"] == "heard":
                check = verify_relay_source(self.d, a, ordinal, view)
                if not check.allowed:
                    if diagnostics is not None:
                        diagnostics[a].append((ordinal, check.reason, check.corrupt))
                    continue
                self.offer(
                    a,
                    "relay",
                    b,
                    request=h.key,
                    content=view["content"],
                    origin=reference(
                        a, (view["episode"], view["minute"], view["peer"])
                    ),
                    source=ordinal,
                )
        for fact in self.s.routines[a].recent:
            if fact.kind in ("ACTIVITY_ENDED", "RESIDENT_MOVE_COMPLETED"):
                self.offer(
                    a,
                    "share",
                    b,
                    request=h.key,
                    content=fact.detail,
                    origin=reference(a, (fact.kind, fact.minute, fact.detail)),
                    source=fact.model_dump(),
                )

    def speak(self, h, a, o):
        if o.choice == "relay":
            if (
                o.option_id not in self.sources
                or o.option_id not in self.bindings
                or self.requests.get(o.option_id) != h.key
                or reference(a, self.bindings[o.option_id]) != o.peer
                or not o.origin
            ):
                raise Conflict("invalid relay binding")
            check = verify_relay_source(
                self.d,
                a,
                self.sources[o.option_id],
                expected_origin=o.origin,
            )
            if not check.allowed:
                raise Conflict(f"relay source rejected: {check.reason}")
        receivers = [
            b
            for b in (
                h.members if h.private else sorted(self.s.rooms[h.room].occupants)
            )
            if b != a and b in self.s.routines and self.together(a, b)
        ]
        h.turns += 1
        h.last = a
        h.passes = 0
        self.d.note(
            a,
            "utterance",
            key=h.key,
            private=h.private,
            target=self.bindings[o.option_id],
            turn=h.turns,
            receivers=receivers,
            form=o.choice,
            content=o.content,
            source=self.sources.get(o.option_id),
        )
        source = self.s.audit_sequence
        self.d.memory.append(
            self.d,
            a,
            h.key,
            self.bindings[o.option_id],
            "speech",
            "speaker",
            "addressee",
            source=source,
            channel="whisper" if h.private else "public",
            place=h.room,
            content=o.content,
        )
        for b in receivers:
            statement = f"{reference(b, a)} 说 {o.content}"
            self.remember(b, "heard", statement, source, o.content)
            self.d.memory.append(
                self.d,
                b,
                h.key,
                a,
                "heard",
                "listener" if b in h.members else "bystander",
                "speaker",
                "reported" if o.choice == "relay" else "direct",
                source=source,
                channel="whisper" if h.private else "public",
                place=h.room,
                content=o.content,
                statement=statement,
            )
        if o.choice == "bye":
            h.finish = "natural"
        elif h.turns >= self.cfg.turns:
            h.finish = "limit"

    def resolve_chats(self, order):
        for h in list(self.z.chats.values()):
            if any(self.actions.get(a) == "invalid" for a in h.members):
                self.end_chat(h, "technical")
                continue
            old = list(h.members)
            for a in old:
                if self.actions.get(a) == "exit":
                    h.members.remove(a)
                    self.busy.pop(a, None)
                    self.d.note(a, "left", key=h.key)
            if len(h.members) < 2:
                self.end_chat(h, "exit")
                continue
            speaker = h.speaker
            o = self.choices[speaker]
            h.last = None
            if (
                speaker in h.members
                and o.choice in ("say", "bye", "relay", "share")
                and self.bindings[o.option_id] in h.members
            ):
                self.speak(h, speaker, o)
            else:
                h.passes += 1
                if h.passes >= len(h.members):
                    self.end_chat(h, "natural")
                    continue
            for a in order:
                o = self.choices[a]
                if (
                    o
                    and o.choice == "join"
                    and h.key == o.request
                    and self.available(a)
                    and self.room(a) == h.room
                    and not h.private
                    and not h.finish
                ):
                    h.members.append(a)
                    self.d.note(a, "joined", key=h.key)
                    self.results[a] = "joined"
            idx = old.index(speaker)
            h.speaker = next(
                b
                for b in old[idx + 1 :]
                + [b for b in h.members if b not in old]
                + old[: idx + 1]
                if b in h.members
            )
            self.chat_minute(h)
