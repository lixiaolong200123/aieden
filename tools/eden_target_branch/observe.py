"""Post-commit analysis. Never consulted by the selector."""

from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.decisions import reference
from eden.p34a_run import events
from eden.pilot import require

from tools.eden_encounter_audit.summary import outcomes, timeline
from tools.eden_talk_opportunity.engine import Experiment
from tools.eden_talk_opportunity.run import first

from .evidence import CUT, checkpoint

PAIR = ["A02", "A03"]


def memory(book):
    result = {}
    for a, b in (PAIR, PAIR[::-1]):
        ref = reference(a, b)
        record = book.records[a][ref]
        result[a] = {
            "last": record["interaction"],
            "both": sum(v == 3 for v in record["sessions"].values()),
            "evidence": [
                [t, k, d]
                for t, _, owner, p, _, k, d in book.evidence.values()
                if owner == a and p == ref and t >= CUT
            ],
        }
    return result


def series(day):
    return [
        {
            (x["minute"], x["actor"]): x["quote"]["sha256"]
            for x in day.decisions
            if x.get("quote")
        },
        day.selected,
        day.worlds,
        {(x[0], x[1]): x[2:4] for x in day.minutes},
    ]


@lru_cache(maxsize=1)
def history():
    cp = checkpoint()
    with TemporaryDirectory() as tmp:
        old = Experiment(Path(tmp) / "reference", cp, cp["scope"], mode="M", level=2)
        for cmd, kw in cp["commands"][2:]:
            old.execute(cmd, **kw)
        require(old.checkpoint() == cp)
        return series(old), old.minutes


def spans(minutes, end):
    return [
        [s["start"], s["end"], s["pair"], s["room"]]
        for s in timeline(minutes, {}, CUT, end)[0]
    ]


def comparison(day, end):
    base, minutes = history()

    def common(rows):
        return {k: v for k, v in rows.items() if CUT <= k[0] <= end}

    differences = [
        first(common(x), common(y)) for x, y in zip(series(day), base, strict=True)
    ]
    # Activity rows describe settled minutes, so exclude the open right endpoint.
    if differences[-1] == end:
        differences[-1] = None
    return {
        "end": end,
        "history": spans(minutes, end),
        "branch": spans(day.minutes, end),
        "first": differences,
    }


def strict(speeches, pair=PAIR):
    heard = {a: 0 for a in pair}
    for u in speeches:
        require(set(u["listeners"]) <= set(u["receivers"]))
        for a, b in (pair, pair[::-1]):
            if (
                u["speaker"] == a
                and b in u["members"]
                and b in u["listeners"]
                and b in u["receivers"]
            ):
                heard[a] += 1
    return heard


def analyze(day):
    s = day.e._state
    end = s.current_time
    ev = [
        x for x in events(day.e.store.private_history(s.run_id)) if x["minute"] >= CUT
    ]
    episodes = {
        (x["actor"], x["memory"]["episode"], x["minute"], x["memory"]["kind"]): x["key"]
        for x in ev
        if x["kind"] == "episode"
    }
    decisions = []
    for row in day.batches:
        a, t = row["actor"], row["minute"]
        (x,) = [d for d in day.decisions if d["actor"] == a and d["minute"] == t]
        require(
            all(
                m < t and (a, ident, m, k) in episodes
                for ident, m, k in row["episodes"]
            )
        )
        decisions.append(
            [
                t,
                a,
                x["display_pick"],
                x["choice"],
                [k for _, _, k in row["episodes"]],
                row["projected"],
            ]
        )
    proposals = [
        x
        for x in ev
        if x["kind"] == "proposal"
        and x["status"] == "pending"
        and x["activity"] == "talk"
    ]
    chains = []
    for p in proposals:
        key = p["key"]
        a, b = p["sender"], p["receiver"]
        group = [e for e in ev if e.get("key") == key or e.get("request") == key]
        opened = [e for e in group if e.get("reason") == "opened"]
        speeches = [
            (r["minute"], u)
            for r in day.g.trace
            for u in r["speech"]
            if u["key"] == key
        ]
        require(len(opened) <= 1 and len(speeches) <= 4)
        for t, u in speeches:
            require(
                all(
                    any(
                        e.get("source") == u["id"]
                        and e["actor"] == peer
                        and e["memory"]["kind"] == "heard"
                        for e in group
                    )
                    for peer in u["listeners"]
                )
            )
        counts = strict([u for _, u in speeches], [a, b])
        delivered = any(
            e["actor"] == b
            and e.get("memory", {}).get("kind") == "invitation"
            and e["memory"]["knowledge"] == "direct"
            for e in group
        )
        menus = [
            r["minute"]
            for r in day.batches
            if r["actor"] == b
            and p["minute"] < r["minute"] < p["deadline"]
            and any(
                v[1] in ("accept", "decline", "silent") and v[2] == a for v in r["menu"]
            )
        ]
        interval = [x for x in day.minutes if x[0] == p["minute"] and x[1] in (a, b)]
        present = (
            None
            if len(interval) != 2
            else bool(interval[0][3] and interval[0][3] == interval[1][3])
        )
        require(
            any(x[0] == p["minute"] and x[1] == a and x[3] == "talk" for x in decisions)
        )
        chains.append(
            {
                "together_after": present,
                "main": p["minute"] == CUT and sorted([a, b]) == PAIR,
                "proposal": [p["minute"], a, b],
                "delivered": delivered,
                "menus": menus,
                "status": [[x["minute"], x["status"]] for x in group if "status" in x],
                "responses": [
                    [x["minute"], x["actor"], x["choice"]]
                    for x in group
                    if x["kind"] == "opportunity"
                ],
                "conversation": [
                    [x["minute"], x["reason"], x["members"]]
                    for x in group
                    if x["kind"] == "conversation"
                ],
                "speech": [
                    [t, u["speaker"], u["form"], u["receivers"], u["listeners"]]
                    for t, u in speeches
                ],
                "heard": counts,
                "strict": all(counts.values()),
                "pending": key in s.social.pending or key in s.social.chats,
            }
        )
    main = [x for x in chains if x["main"]]
    incomplete = end < CUT or any(x["pending"] for x in main)
    comparison_data = comparison(day, end)
    instant = [
        r
        for r in day.sightings
        if r[0] < end
        and not any(
            start <= r[0] < stop and pair == r[1] and room == r[2]
            for start, stop, pair, room in comparison_data["branch"]
        )
    ]
    return {
        "instant": instant,
        "decisions": decisions,
        "chains": chains,
        "legacy": outcomes(ev),
        "incomplete": incomplete,
        "strict": None if incomplete else any(x["strict"] for x in main),
        "before": day.before_memory,
        "after": memory(day.book),
        "comparison": comparison_data,
        "checks": [[x["minute"], x["actor"], x.get("choice")] for x in day.checks],
        "added": day.ledger.added,
        "instant_only": end > CUT
        and not any(x[0] == CUT and x[2] == PAIR for x in comparison_data["branch"]),
    }
