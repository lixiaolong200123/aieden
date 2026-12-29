"""Freeze before any batch lookup. Historical checks run in separate lock scopes."""

import json
from copy import deepcopy
from unittest.mock import patch

from eden.memory import compact
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest

from tools.eden_action_effects import history as h
from tools.eden_action_effects import report, review
from tools.eden_target_branch.evidence import TERMS
from tools.eden_target_live.control import ROOT

BASE = "dd6991e4828b180079afcad076542b4cea5d7767"
PUBLIC = ROOT / "reports/p34b2c4b"
OUT = ROOT / "reports/p34b2c4c"
L, S = h.ACTORS
LIMIT = 244044
PAST = 281121
ORDER = ("V0", "V1", "V1", "V0", "V0", "V1")
PRICES = {
    L: [(3586, 8196, 18440), (4495, 10014, 22076)],
    S: [(3579, 8182, 18412), (4581, 10186, 22420)],
}
SERVICE = {
    k: TERMS[k]
    for k in (
        "model",
        "service",
        "endpoint",
        "contract",
        "connect",
        "total",
        "retries",
        "output",
        "pricing",
    )
}
SERVICE["pricing"] = {k: v for k, v in SERVICE["pricing"].items() if k != "B"}
SERVICE["pricing"]["reservation"] = "one plan, six pairs, twelve nonrenewable slots"
SERVICE.update(
    thinking=False, stream=False, sampling="default", redirects=False, proxy=False
)


def budget(past, day, unresolved=0):
    require(
        type(past) is int
        and type(day) is int
        and 0 <= day <= past == PAST
        and type(unresolved) is int
        and unresolved == 0
    )
    require(max(past, day) + LIMIT <= 1000000)
    return {
        "project": past,
        "beijing": day,
        "project_limit": 1000000,
        "daily_limit": 1000000,
        "balance": 1000000 - past,
        "planned": LIMIT,
        "combined": past + LIMIT,
        "remaining": 1000000 - past - LIMIT,
    }


def schedule(quotes):
    slots = []
    for batch, version in enumerate(ORDER, 1):
        actors = (L, S) if batch % 2 else (S, L)
        for actor in actors:
            key = actor + version
            slots.append(
                {
                    "slot": len(slots) + 1,
                    "batch": batch,
                    "round": (batch + 1) // 2,
                    "actor": actor,
                    "version": version,
                    "body": key,
                    "reserve": quotes[key]["estimated_cost"],
                }
            )
    require(len(slots) == 12 and sum(x["reserve"] for x in slots) == LIMIT)
    return slots


def design(bodies, menus):
    quotes = {}
    for actor in (L, S):
        for i, expected in enumerate(PRICES[actor]):
            key = actor + "V" + str(i)
            q = estimate(bodies[key])
            require(tuple(q[k] for k in report.METRICS) == expected)
            quotes[key] = q
    return {
        "stage": "P3.4B-2C-4C",
        "base": BASE,
        "source_4b": digest(json.loads((PUBLIC / "summary.json").read_bytes())),
        "rules": digest((ROOT / "docs/P3_4B2C4C_PROTOCOL.md").read_text()),
        "menu": digest(menus),
        "quotes": quotes,
        "slots": schedule(quotes),
        "terms": SERVICE,
        "budget": budget(PAST, PAST),
        "recovery_status": "recovered_unsealed",
        "original_seal_status": "missing",
        "original_seal_verified": False,
        "official_replay_passed": False,
    }


def boundary(day, log, answers, repeat=False):
    world = h.world
    require(not answers and day.e._state.current_time == 1299)
    frozen = {}
    snapshots = []

    class Captured(Exception):
        pass

    def stop(g, s, c, k, r, *args):
        require(
            g.adapter is None and not answers and s.current_time == 1300 and args[-1]()
        )
        rows = world.rows_for(s, c, r, k)
        require([row["actor"] for row in rows] == [L, S])
        pair = {}
        for a in (L, S):
            menu, effects, quotes, v1 = h.freeze(day, s, a, c[a], r[a])
            review.verify(menu, effects)
            pair[a] = (menu, effects, quotes, compact(r[a].body), v1)
        snapshots.append(rows)
        frozen.update(pair)
        raise Captured

    with (
        h.replay.snapshot(day) as reset,
        patch.object(world.Gateway, "invoke_batch", stop),
    ):
        for _ in range(2):
            reset()
            try:
                day.execute("advance", target=1300)
            except Captured:
                pass
            else:
                raise ValueError
            if not _:
                first = deepcopy(frozen)
            require(first == frozen and not answers)
        reset()
    require(snapshots[0] == snapshots[1] == json.loads(log.rows[log.cursor][0])[1][-1])
    return frozen


def freeze():
    audit = h.audit
    if audit.recovery.control.fresh() or not audit.PROOF.is_file():
        raise audit.j.Incomplete("missing")
    old = audit.published()
    require(old["ledger"]["project_after"] == PAST)
    with audit.j.locked() as (_, inventory):
        before = audit.recovery.control.originals()
        proof = audit.j.checked(audit.PROOF)
    prior = report.build()
    require(prior.pop("cells") == json.loads((PUBLIC / "matrix.json").read_bytes()))
    require(prior == json.loads((PUBLIC / "summary.json").read_bytes()))
    with patch.object(audit, "grid", boundary):
        frozen = audit.history()
    with audit.j.locked() as (_, again):
        require(
            before == audit.recovery.control.originals()
            and inventory == again
            and proof == audit.j.checked(audit.PROOF)
        )
    menus = h.public()["menus"]
    bodies = {}
    for a in (L, S):
        menu, effects, quotes, v0, v1 = frozen[a]
        require([[n, *fields] for n, fields in sorted(menu.items())] == menus[a])
        require(
            [[n, menu[n][0], effects[n]] for n in sorted(menu)] == prior["effects"][a]
        )
        require(quotes == reported(a, prior))
        bodies[a + "V0"] = json.loads(v0)
        bodies[a + "V1"] = json.loads(v1)
    return design(bodies, menus), bodies


def reported(a, prior):
    return [
        [q[k]["value"] for k in report.METRICS] + [q["projection_chars"], q["limit"]]
        for q in (prior["quotes"][a][v] for v in ("V0", "single", "V1"))
    ]
