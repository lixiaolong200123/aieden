from collections import Counter
from dataclasses import replace
from itertools import permutations
from random import Random
from unittest.mock import patch

from ..memory import compact
from ..p34a3.history import payload
from ..p34b1.run import runtime
from ..p34b2a import review
from ..p34b2a.engine import Day
from ..p34b2a.experiment import next_time
from ..pilot import quote, require
from ..projection import digest
from .budget import STRATEGY, VERSION, estimate
from .people import Observed, aliases, peers, variant

ORDER = list(map("".join, permutations("HIM")))
Random(34024).shuffle(ORDER)


def plan(nodes, run):
    for (t, (c, base, book)), order in zip(nodes.items(), ORDER, strict=True):
        for cell in order:
            r = variant(c, base, book, cell)
            r = replace(r, execution=digest([VERSION, run, "A", t, cell, r.execution]))
            yield (
                {
                    "minute": t,
                    "actor": c.actor_id,
                    "cell": cell,
                    "logical": r.logical,
                    "execution": r.execution,
                    "context": r.context,
                    "quote": estimate(r.body),
                },
                r,
            )


class Stop(Exception):
    pass


def force(path, cp, c, base, index):
    t = c.minute
    found = []
    original = review.arrivals

    def capture(day, b, contexts, new):
        original(day, b, contexts, new)
        if day.journeys and day.journeys[-1]["status"] != "出发":
            found.append(day.journeys[-1].copy())
            raise Stop

    def strategy(ctx, r):
        if ctx != c:
            raise Stop
        require(quote(r.body) == quote(base.body))
        return {"pick": index + 1}

    d = Day(path, cp, cp["scope"], t, strategy, level=2)
    with patch.object(review, "arrivals", capture):
        try:
            for cmd, kw in cp["commands"][2:]:
                d.execute(cmd, **kw)
                if d.e._state.current_time >= t:
                    break
            while d.travel:
                d.execute("advance", target=next_time(d))
        except Stop:
            pass
    if not found:
        return ["未抵达" if d.journeys and not d.travel else "无法判定", None]
    mark = found[0]
    if mark["status"] != "抵达":
        return ["未抵达", None]
    return [
        "目标在场" if mark["found"] else "仅其他人" if mark["peers"] else "无人",
        mark["arrival"],
    ]


def history_report(path, cps):
    with runtime():
        d = Observed.reopen(path / "G1", cps[1])
        old = d.checkpoint()

        def ordinary(cp):
            (row,) = [
                x
                for x in cp["decisions"]
                if x["minute"] == 1219 and x["route"] == "social"
            ]
            return row["quote"]["sha256"], row["display_pick"]

        left, right = map(ordinary, cps)
        require(left[0] == right[0] and left[1] != right[1])
        result = {
            "ordinary": [left[1], right[1]],
            "nodes": [],
            "choices": dict(Counter(x["choice"] for x in d.checks)),
            "moves": len(d.journeys),
        }
        for t, (c, r, book) in d.nodes.items():
            a = c.actor_id
            refs = peers(c, r)
            extra = payload(r)
            extra.pop("options")
            saved = next(x for x in d.decisions if x["logical"] == r.logical)
            require(saved["quote"] == quote(r.body))
            items = []
            for i, o in enumerate(c.options):
                if o.choice not in ("seek", "knock"):
                    continue
                b = aliases(a)[o.peer]
                all_rooms = max(
                    (
                        (m, room)
                        for m, who, _, room, seen, _ in d.minutes
                        if m < t and who == a and o.peer in (seen or ())
                    ),
                    default=None,
                )
                last = max(
                    (
                        (m, room)
                        for m, who, _, room, seen, _ in d.minutes
                        if m < t
                        and who == a
                        and (o.choice == "knock" or room == o.room)
                        and o.peer in (seen or ())
                    ),
                    default=None,
                )
                mem = book.lookup(a, o.peer, t, "M")
                observed = (
                    t - mem["last_seen_age_min"]
                    if mem["last_seen_age_min"] is not None
                    else None
                )
                events = [
                    [e["actor_id"], e["event_type"]]
                    for e in d.events
                    if e["scheduled_minute"] == observed and e.get("actor_id") in (a, b)
                ]
                if observed is not None and observed != (
                    all_rooms[0] if all_rooms else None
                ):
                    require(
                        any(
                            x["minute"] == observed
                            and o.peer in (x["people"][a]["visible"] or ())
                            for x in d.g.trace
                        )
                    )
                items.append(
                    dict(
                        kind=o.choice,
                        target=b,
                        pick=r.shuffle["picks"][i],
                        minute_start=last,
                        any_room=all_rooms,
                        boundary=events,
                        age=t - last[0] if last else None,
                        overlap=o.peer in compact(extra),
                        name_overlap=bool(
                            mem["name"] and mem["name"] in compact(extra)
                        ),
                        **{k: v for k, v in mem.items() if k != "peer"},
                        reach=force(path / f"{t}-{i}", cps[1], c, r, i)
                        if o.choice == "seek"
                        else None,
                    )
                )
            sizes = {}
            for cell in "HIM":
                q = estimate(variant(c, r, book, cell).body)
                delta = q["wire_bytes"] - saved["quote"]["wire_bytes"]
                sizes[cell] = [
                    delta,
                    2 * delta,
                    q["input_estimate"],
                    q["estimated_cost"],
                    q["sha256"],
                ]
            result["nodes"].append(
                {
                    "t": t,
                    "actor": a,
                    "order": ORDER[len(result["nodes"])],
                    "old": saved["display_pick"],
                    "sizes": sizes,
                    "coverage": [
                        sum(bool(book.lookup(a, k, t, "I")["name"]) for k in refs),
                        len(refs),
                    ],
                    "items": items,
                }
            )
        require(old == d.checkpoint() and list(d.nodes) == list(review.SLOTS))
        holds = [x["quote"]["estimated_cost"] for x, _ in plan(d.nodes, "offline")]
        result.update(
            strategy=STRATEGY,
            individual_range=[min(holds), max(holds)],
            sum_of_quotes=sum(holds),
        )
        return d.nodes, result
