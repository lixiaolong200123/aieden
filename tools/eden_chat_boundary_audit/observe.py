"""Observers are installed only inside a disposable replay interpreter."""

import inspect
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from types import FunctionType
from unittest.mock import patch

from eden import life
from eden.p34b1 import parallel
from eden.pilot import require
from eden.world import Draft

L, S = "A02", "A03"


def isolated():
    fn = parallel.Batch.resolve_chats
    src = inspect.getsource(fn)
    require(
        sha256(src.encode()).hexdigest()
        == "9c0fd0b6fae587d5cfb076b26dbf39702fab4fb8950d6584007918cb8c380363"
    )
    # Compile the pinned method with one membership literal removed.
    # Reuse its original __class__ cell so super() dispatches as before.
    require(src.count(', "wait"') == 1)
    ns = {}
    exec("class Local:\n" + src.replace(', "wait"', ""), ns)  # noqa: S102 - exact local source and edit checked above
    return FunctionType(
        ns["Local"].resolve_chats.__code__, fn.__globals__, closure=fn.__closure__
    )


@contextmanager
def observe(row, relax=False):
    B = parallel.Batch
    parent = B.__base__
    events = row["order"] = []
    row.update(
        end=None,
        flag=None,
        rotation=None,
        utterance=None,
        heard=[],
        speech=[],
        stages={},
    )
    phase = "boundary"

    def stage(b, name):
        row["stages"][str(b.t) + "_" + name] = bool(b.z.chats)
        events.append([b.t, name])

    def watch(cls, name, fn):
        original = getattr(cls, name)

        def wrap(obj, *args, **kw):
            return fn(original, obj, *args, **kw)

        stack.enter_context(patch.object(cls, name, wrap))

    def boundary(fn, b):
        nonlocal phase
        phase = "boundary"
        fn(b)
        if b.t == 1300:
            (h,) = b.z.chats.values()
            require(
                h.members == [S, L]
                and h.speaker == S
                and not h.private
                and h.turns == 0
            )
            require(not any(b.must_leave(a) for a in h.members))
        stage(b, "boundary")

    def options(fn, b, a, h):
        fn(b, a, h)
        events.append([b.t, "options", a])

    def resolve(fn, b, contexts, choices, *args):
        if b.t == 1300:
            require([choices[a].choice for a in (L, S)] == row["actions"])
            events.append([b.t, "bind"])
            for a, o in choices.items():
                if o.peer:
                    require(
                        b.bindings[o.option_id] == ({L: S, S: L}[a])
                        and b.requests[o.option_id] in b.z.chats
                    )
                if o.choice == "share":
                    fact = b.sources[o.option_id]
                    require(
                        fact in [v.model_dump() for v in b.s.routines[a].recent]
                        and fact["detail"] == o.content
                        and fact["minute"] <= b.t
                    )
                    row["own_source"] = [fact["kind"], fact["minute"]]
        return fn(b, contexts, choices, *args)

    def pre(fn, b, order):
        nonlocal phase
        phase = "pre"
        stage(b, "window_resolved")
        fn(b, order)
        stage(b, "parent_done")

    def base(fn, b, order):
        nonlocal phase
        phase = "parent"
        stage(b, "pre_done")
        return fn(b, order)

    def end(fn, b, h, reason):
        require(row["end"] is None and h.key in b.z.chats)
        row["end"] = [b.t, phase, reason]
        row["at_end"] = [h.turns, h.finish, list(h.members)]
        events.append([b.t, "end", reason])
        fn(b, h, reason)
        require(h.key not in b.z.chats)

    def minute(fn, b, h):
        row["passes"] = h.passes
        events.append([b.t, "chat_minute"])
        result = fn(b, h)
        row["rotation"] = h.speaker
        require(h.speaker == L)
        return result

    def speak(fn, b, h, a, o):
        events.append([b.t, "speak"])
        require(a == h.speaker == S and h.turns == 0)
        fn(b, h, a, o)
        row["flag"] = h.finish
        require(h.turns == 1)

    def after(fn, b, outcomes, starts):
        nonlocal phase
        phase = "after"
        events.append([b.t, "after"])
        if b.t == 1300:
            row["starts"] = {
                a: [v.goal, v.duration, v.resource, planned]
                for a, (v, planned) in starts.items()
            }
            row["participants_before_after"] = [
                list(h.members) for h in b.z.chats.values()
            ]
        if b.t == 1300:
            row["outcomes"] = outcomes.copy()
        fn(b, outcomes, starts)
        stage(b, "after_done")

    def arbitrate(fn, d, moves, claims, *args):
        events.append([d.s.current_time, "resources"])
        if d.s.current_time == 1300:
            row["moves"] = moves.copy()
        if d.s.current_time == 1300:
            row["claims"] = sorted(claims)
        return fn(d, moves, claims, *args)

    def note(fn, d, a, kind, **body):
        result = fn(d, a, kind, **body)
        if kind in ("left", "local", "decide", "interval", "progress", "failure"):
            events.append([d.s.current_time, kind, a])
        if kind == "utterance":
            require(row["utterance"] is None)
            row["utterance"] = [a, body["target"], body["form"], body["receivers"]]
            row["_source"] = (d.s.audit_sequence, body["key"])
        if kind == "episode" and body["view"]["kind"] in ("speech", "heard"):
            require((body["source"], body["key"]) == row["_source"])
            row[body["view"]["kind"]].append(a)
            events.append([d.s.current_time, body["view"]["kind"], a])
        return result

    def stop(fn, d, a, interrupted):
        events.append([d.s.current_time, "stop", a, interrupted])
        return fn(d, a, interrupted)

    def start(fn, d, a, item, planned):
        events.append([d.s.current_time, "start", a, item.goal])
        return fn(d, a, item, planned)

    with ExitStack() as stack:
        if relax:
            stack.enter_context(patch.object(B, "resolve_chats", isolated()))
        for cls, name, observer in [
            (B, "chat_boundary", boundary),
            (B, "chat_options", options),
            (B, "resolve", resolve),
            (B, "resolve_chats", pre),
            (parent, "resolve_chats", base),
            (B, "end_chat", end),
            (B, "chat_minute", minute),
            (parent, "speak", speak),
            (B, "after", after),
            (Draft, "resolve_batch", arbitrate),
            (Draft, "note", note),
            (life, "stop", stop),
            (life, "start", start),
        ]:
            watch(cls, name, observer)
        stack.enter_context(
            patch.dict(parallel.schedule.__globals__, stop=life.stop, start=life.start)
        )
        yield
    row.pop("_source", None)


def resident(s, a):
    r = s.routines[a]
    x = r.plan.items[0]
    return [
        s.position(a).location_id,
        s.position(a).destination_id,
        r.activity.item.goal if r.activity else None,
        r.activity.end if r.activity else None,
        x.goal,
        x.remaining,
        x.resource,
        next(v.earliest for v in r.plan.items if v.main),
    ]


def evidence(day, row):
    s = day.e._state
    row["plan_changed"] = [
        row["before"][i][4:7] != resident(s, a)[4:7] for i, a in enumerate((L, S))
    ]
    row["holds"] = {
        a: [k for k, res in s.resources.items() if a in res.holders] for a in (L, S)
    }
    row["life"] = [resident(s, a) for a in (L, S)]
    row["alive"] = bool(s.social.chats)
    row["due"] = min(q.scheduled_minute for q in s.pending_events)
    speech = day.g.trace[-1]["speech"]
    if row["utterance"]:
        (u,) = speech
        require(
            row["speech"] == [S]
            and row["heard"] == u["listeners"] == u["receivers"] == [L]
            and row["utterance"][:2] == [S, L]
        )
    else:
        require(not speech and not row["heard"] and not row["speech"])
    require(
        row["alive"] == (row["end"] is None)
        and row["alive"] == row["stages"]["1300_after_done"]
    )
    row["effective"] = len(row["heard"])
    require(row["due"] == 1301 and all(v == "OK" for v in row["outcomes"].values()))
    left = {event[2] for event in row["order"] if event[:2] == [1300, "left"]}
    social = {L: "not_reached", S: "not_reached"}
    for a in left:
        social[a] = "exit"
    if row["rotation"]:
        social[L] = "stay" if row["actions"][0] == "stay" else "present"
        social[S] = "speak" if row["utterance"] else "pass"
    row["execution"] = social
    require(bool(row["participants_before_after"]) == row["stages"]["1300_parent_done"])
    require(all(not row["holds"][a] or row["life"][i][2] for i, a in enumerate((L, S))))
    row["farewell"] = bool(row["effective"] and row["actions"][1] == "bye")
    row["block"] = None if row["utterance"] else row["end"][1] if row["end"] else "pass"
