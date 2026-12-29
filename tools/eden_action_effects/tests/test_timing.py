"""Compare the pure timing rule against the unchanged local scheduler."""

from dataclasses import replace
from unittest.mock import patch

import pytest
from eden import life
from eden.config import load
from eden.engine import Engine
from eden.models import Activity, DayPlan
from eden.world import Draft

from tools.eden_action_effects.projection import explain, schedule
from tools.eden_action_effects.synthetic import guarded, person


@pytest.mark.parametrize(
    ("pause", "earliest", "room", "resource", "remaining", "expected"),
    [
        (7, 80, 0, 0, 12, 7),
        (5, 123, 0, 0, 12, 33),
        (12, 80, 137, 0, 12, 47),
        (2, 80, 93, 144, 12, 54),
        (93, 80, 0, 0, 12, 60),
        (11, 80, 0, 0, 31, 60),
        (9, 80, 0, 0, 30, 9),
        (6, 80, 0, 0, 12, 1),
    ],
)
def test_engine(tmp_path, pause, earliest, room, resource, remaining, expected):
    with guarded():
        cfg = load()
        cfg.database.path = str(tmp_path / "case.sqlite3")
        cfg.simulation.physiology.cooldown = pause
        engine = Engine(cfg)
        try:
            engine.execute("create")
            engine.execute("social", actors=["A01", "A02", "A03"])
            s = engine.state
            s.social = None
            a = "A01"
            s.current_time = 90
            s.routines = {a: s.routines[a]}
            r = s.routines[a]
            place = s.position(a).location_id
            head, main = person().plan
            head = head.model_copy(
                update={"room": place, "earliest": earliest, "resource": "DESK"}
            )
            r.plan = DayPlan(version=1, items=[head, main])
            r.version = 1
            r.cooldown = {place: room, "DESK": resource}
            r.activity = Activity(
                start=80, end=90 + remaining, item=head, version=1, interruptible=True
            )
            r.reasons = ["reminder"]
            me = replace(
                person(),
                room=place,
                plan=(head, main),
                remaining=remaining,
                cooldown=r.cooldown.copy(),
                pause=pause,
            )
            first, delay = schedule(me, "wait", None)

            def ask(kind, contexts):
                c = contexts[a]
                option = next(
                    x
                    for x in c.options
                    if x.choice == ("abandon" if conflict else "wait")
                )
                return {
                    a: {"decision_id": c.decision_id, "option_id": option.option_id}
                }

            draft = Draft(s, cfg)
            conflict = expected == 1
            if conflict:
                r.plan.items[0].adjustable = True
                me = replace(
                    me,
                    plan=(
                        head,
                        main.model_copy(
                            update={"room": place, "resource": "DESK", "earliest": 80}
                        ),
                    ),
                )
                r.plan.items[1] = me.plan[1]
                first, delay = schedule(me, "abandon", None)
                assert delay == 0 and "申请失败" in explain(me, "abandon")
            with (
                patch.object(life, "start") as start,
                patch.object(Draft, "release"),
                patch.object(
                    draft,
                    "resolve_batch",
                    return_value={a: "CONFLICT"} if conflict else {},
                ) as resolve,
            ):
                life.boundary(draft, ask)
            if conflict:
                assert resolve.call_args.args[1][a][0] == "DESK"
                assert (
                    r.cooldown["DESK"] == 90 + pause
                    and start.call_args.args[2].duration == 1
                )
                return
            _, actor, item, planned = start.call_args.args
            assert actor == a and not planned and item.goal == "wait"
            assert delay == expected == item.duration and first == r.plan.items[0]
            assert f"{expected}分钟至{90 + expected}" in explain(me, "wait")
        finally:
            engine.gateway.ledger.db.close()
