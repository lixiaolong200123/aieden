"""Frozen offline choices and public aggregates. No provider or authorization path."""

from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.p34a_route import targets
from eden.p34a_run import events
from eden.p34b1.run import runtime
from eden.p34b2b.people import Observed
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.history import ROOT, prepare, read, replay, root, seals
from tools.eden_encounter_audit.summary import outcomes, rate, timeline

from .engine import Experiment
from .state import MODES

SCENARIOS = (
    "keep",
    "accept",
    "decline",
    "silent",
    "withdraw",
    "mutual",
    "depart",
    "later",
)


def strategy(name):
    require(name in SCENARIOS)

    first_offer = {}

    def choose(c, r):
        refs = targets(c)
        # Designate the lexically later endpoint in one-sided test fixtures.
        for i, o in enumerate(c.options):
            if o.choice == "talk" and (
                name == "mutual"
                or (
                    name == "later"
                    and first_offer.setdefault((c.actor_id, o.peer), c.minute)
                    < c.minute
                )
                or (name not in ("keep", "later") and c.actor_id > refs[o.peer])
            ):
                break
        else:
            preferred = {
                "decline": ["decline"],
                "silent": ["silent"],
                "withdraw": ["withdraw", "silent"],
            }.get(name, ["accept"])
            if name == "depart" and any(o.choice == "talk" for o in c.options):
                preferred = ["move"]
            if name == "later":
                preferred.append("solitude")
            order = preferred + [
                "say",
                "stay",
                "continue",
                "quiet",
                "solitude",
                "wait",
                "pass",
                "exit",
            ]

            def rank(o, order=order):
                k = "move" if name == "depart" and o.attempt else o.choice
                return order.index(k) if k in order else len(order)

            i = min(range(len(c.options)), key=lambda j: rank(c.options[j]))
        return r.original(r.execution, r.shuffle["picks"][i])

    choose.first_offer = first_offer
    return choose


def summarize(d):
    log = [x for x in d.log if x["t"] >= 1155]
    additions = [x for x in log if x["extra"]]
    require(
        all(
            x["new"] == (x["independent"] or x["converted"])
            and not (x["converted"] and x["independent"])
            for x in additions
        )
    )
    segs, _, _ = timeline(d.minutes, {}, 1155, 1860)
    directions = {(x["t"], x["a"], p) for x in log for p in x["targets"]}
    spans = []
    for s in segs:
        hit = {
            (t, a, b)
            for t, a, b in directions
            if s["start"] <= t < s["end"] and sorted([a, b]) == s["pair"]
        }
        directions -= hit
        spans.append(
            [s["start"], s["end"], s["room"], s["pair"], sorted({a for t, a, b in hit})]
        )
    rows = [x for x in d.decisions if x["minute"] >= 1155 and x.get("quote")]
    ev = [
        e
        for e in events(d.e.store.private_history(d.e._state.run_id))
        if e["minute"] >= 1155
    ]
    counts = outcomes(ev)
    require(counts["speech"] <= 4 * counts["opened"])
    require(
        counts["submitted"]
        == sum(k == "proposed" and t >= 1155 for t, k, *_ in d.actions)
    )
    require(all(x.get("adopted", True) for x in rows))
    return {
        "end": d.e._state.current_time,
        "segments": spans,
        "coverage": rate(sum(len(x[-1]) for x in spans), 2 * len(spans)),
        "both": rate(sum(len(x[-1]) == 2 for x in spans), len(spans)),
        "instant": sorted(map(list, directions)),
        "unchosen": sum(x["choice"] not in (None, "talk") for x in log),
        "outcomes": counts,
        "checks": len(d.checks),
        "added_request_bytes": sum(x["bytes"] for x in additions if x["new"]),
        "reuse_byte_delta": sum(x["bytes"] for x in additions if not x["new"]),
        "proposed": sum(x[1] == "proposed" and x[0] >= 1155 for x in d.actions),
        "explicit_refusals": sum(
            x[1] == "declined" and x[0] >= 1155 for x in d.actions
        ),
        "requests": len(rows),
        "reserve": sum(x["quote"]["estimated_cost"] for x in rows),
        "response": sum(
            bool(set(x["options"]) & {"accept", "silent", "withdraw", "decline"})
            for x in rows
        ),
        "conversation": sum(
            bool(set(x["options"]) & {"say", "stay", "pass"}) for x in rows
        ),
        "local_conversions": sum(x["converted"] for x in additions),
        "new": sum(x["new"] for x in additions),
        "reuse": sum(not x["new"] for x in additions),
        "merged": sum(len(x["extra"]) - 1 for x in additions),
        "extra_bytes": sum(x["bytes"] for x in additions),
        "extra_reserve": sum(x["reserve"] for x in additions),
        "opportunities": [r for r in d.blocks if r[0] >= 1155],
        # Preserve the published C-2 comparison fingerprint for its CLI only.
        "ledger": digest(asdict(d.ledger) | {"version": "p34b2c2-v1"})[:16],
    }


def first(a, b):
    return next((k[0] for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)), None)


def differences(d, base):
    def series(day):
        rows = [x for x in day.decisions if x["minute"] >= 1155]
        return [
            {(x["minute"], x["actor"]): x["context"] for x in rows},
            {k: v for k, v in day.selected.items() if k[0] >= 1155},
            {k: v for k, v in day.worlds.items() if k[0] >= 1155},
            {(x[0], x[1]): x[2:4] for x in day.minutes if x[0] >= 1155},
        ]

    return [first(a, b) for a, b in zip(series(d), series(base), strict=True)]


def fixed(path, cps):
    result = {}
    with runtime():
        for label, cp in cps.items():
            group = result[label] = {}
            for mode, n in [
                ("BASE", 30),
                ("TARGET", 30),
                *(("REUNION", v) for v in (15, 30, 45)),
            ]:
                key = mode + (str(n) if mode == "REUNION" else "")
                d = Experiment(
                    path / (label + key),
                    cp,
                    cp["scope"],
                    level=cp["level"],
                    mode=cp.get("mode", "H"),
                    policy=mode,
                    threshold=n,
                    shadow=True,
                )
                for cmd, kw in cp["commands"][2:]:
                    d.execute(cmd, **kw)
                d.finish()
                require(d.checkpoint() == cp)
                group[key] = summarize(d)
                group[key]["constructible_total"] = (
                    group[key]["requests"] + group[key]["new"]
                )
                group[key]["prefix_talk"] = [
                    [x["t"], x["a"], x["targets"]]
                    for x in d.log
                    if 1080 <= x["t"] < 1155
                ]
                group[key]["prior_segments"] = [
                    [s["start"], s["end"], s["pair"]]
                    for s in timeline(d.minutes, {}, 1080, 1155)[0]
                ]
    return result


def branches(path, cp, prefix):
    result = {}
    with runtime():
        original = Experiment(
            path / "reference",
            cp,
            cp["scope"],
            level=cp["level"],
            mode="M",
            shadow=True,
        )
        for cmd, kw in cp["commands"][2:]:
            original.execute(cmd, **kw)
        require(original.checkpoint() == cp)
        for name in SCENARIOS:
            group = result[name] = {}
            for mode in MODES:
                d = Experiment(
                    path / (mode + name),
                    cp,
                    cp["scope"],
                    cut=1155,
                    strategy=strategy(name),
                    level=2,
                    mode="M",
                    policy=mode,
                )
                d.execute("advance", target=prefix["cut"])
                require(
                    d.finish() == prefix["prefix"]
                    and d.points[-1][1] == prefix["world"]
                )
                d.execute("advance", target=1860)
                d.finish()
                if mode == "BASE":
                    base = d
                x = group[mode] = summarize(d)
                x.update(
                    first=differences(d, base),
                    versus_B=differences(d, original),
                    delta=x["requests"] - group["BASE"]["requests"],
                )
    return result


def history(include_fixed, include_branches):
    for folder in (root("A"), root("B")):
        if not folder.is_dir():
            raise FileNotFoundError
    before = seals()
    try:
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            data = prepare(path)
            costs = {}
            for part in "AB":
                result = replay(root(part), data, False)
                require(result["stop"] == {"A": "完整配对", "B": "完整晚间"}[part])
                costs[part] = [result["cost"]["attempts"], result["cost"]["estimated"]]
            old = read(ROOT / "reports/p34b2c1/summary.json")
            require(costs == old["history_costs"])
            cp = read(root("B") / "checkpoint.json")
            anchors = [
                {
                    "id": r["request"]["id"],
                    "actor": r["request"]["actor"],
                    "minute": r["request"]["t"],
                    "window_state": r["commit"][-1],
                    "talk": [
                        item[:3] for item in r["request"]["menu"] if item[1] == "talk"
                    ],
                    "choice": r["request"]["chosen"][:2],
                }
                for r in old["tracks"]["B"]["sources"]
            ]
            output = {
                "audit_anchors": anchors,
                "verified": True,
                "history_costs": costs,
                "project_microyuan": old["project_microyuan"],
            }
            if include_fixed:
                output["fixed"] = fixed(path, {"B": cp, "G1": data[1][1]})
            if include_branches:
                output["branches"] = branches(path, cp, data[2])
            return output
    finally:
        require(before == seals())


def fixture():
    return {
        "ids": [digest(x)[:32] for x in ("synthetic", "world")],
        "condition": ["fixed", True],
        "decisions": [],
    }


def synthetic():
    with TemporaryDirectory() as tmp, runtime():
        path = Path(tmp)
        opts = {"cut": 420, "strategy": strategy("keep"), "level": 2, "mode": "M"}
        original = Observed(path / "original", fixture(), **opts)
        original.execute("advance", target=1860)
        res = {}
        for mode in MODES:
            d = Experiment(path / mode, fixture(), policy=mode, **opts)
            d.execute("advance", target=1860)
            d.finish()
            if mode == "BASE":
                require(d.checkpoint() == original.checkpoint())
            res[mode] = summarize(d)
        return res
