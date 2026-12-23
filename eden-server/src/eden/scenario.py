"""仅供离线压力测试。每日往返客厅、争用电视，不代表社会行为。"""

from .engine import Engine
from .world import check


def exercise(engine: Engine, days: int) -> None:
    s = engine.state
    if days < 1 or s.current_time + days * 1440 > engine.limit:
        raise ValueError("测试时长超出配置")
    if (
        "TV" not in s.resources
        or s.resources["TV"].room_id != "LIVING_ROOM"
        or s.rooms["LIVING_ROOM"].capacity < len(s.residents)
    ):
        raise ValueError("测试场景需要容纳全员的客厅与电视")
    actors = list(s.residents)
    homes = {r.owner_id: k for k, r in s.rooms.items() if r.owner_id}
    for _ in range(days):
        engine.execute("move", actors=actors, room="LIVING_ROOM")
        engine.execute("advance", minutes=1)
        engine.execute("acquire", actors=actors, resource="TV", duration=5)
        engine.execute("advance", minutes=5)
        for a in actors:
            engine.execute("move", actors=[a], room=homes[a])
        engine.execute("advance", minutes=1434)
        check(engine.state)


class ReadingPlanner:
    """Controlled P2 interruption fixture. Use with initial hunger 0.684."""

    def plan_day(self, m):
        from .models import DayPlan, Item

        return DayPlan(
            version=m.version,
            items=[
                Item(
                    goal="read",
                    room=m.home,
                    earliest=m.minute,
                    latest=m.minute + 180,
                    duration=60,
                ),
                Item(
                    goal="sleep",
                    room=m.home,
                    earliest=m.minute + 900,
                    latest=m.minute + 1500,
                    duration=480,
                    main=True,
                    adjustable=False,
                ),
            ],
        )
