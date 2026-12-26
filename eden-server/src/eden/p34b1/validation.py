"""Synthetic-only checkpoint capture and independent, zero-dispatch verification."""

import sys
from contextlib import closing
from pathlib import Path
from shutil import copytree
from unittest.mock import patch

from .. import p34a_run
from ..engine import Engine
from ..p33_budget import readonly
from ..p34a2_budget import read
from ..p34a2_run import ledger, package
from ..p34a3.run import money
from ..p34a_route import config
from ..p34a_run import save
from ..pilot import offline, require
from ..projection import digest
from .parallel import installed
from .report import analysis
from .run import DB, PUBLIC, dry, intervals, replay, sample


def inspect(folder):
    cp = read(folder / "checkpoint.json")
    c = config()
    c.database.path = str(folder / "world/world.sqlite3")
    with installed():
        e = Engine(c, reopen=True)
    s = e.state
    require(
        cp["world"] == digest(s.model_dump()) and cp["digest"] == digest(cp["data"])
    )
    with closing(readonly(folder / DB)) as db:
        bills = ledger(db)
    ev = intervals(e.store.private_history(s.run_id))
    return s, {
        "cost": money(bills),
        "analysis": analysis(package(cp["data"], ev, bills, None)),
    }


def prepare(out):
    times = {}

    def freeze(path, cp):
        save(path, cp)
        if path.parent.name != "once":
            return
        t = cp["data"]["end"]
        if not times and any(
            r.get("choice") == "talk" for r in cp["data"]["decisions"]
        ):
            times.update({t: "pending", t + 1: "opened", t + 3: "middle"})
        if t in times:
            f = copytree(path.parent, out / times[t])
            s, v = inspect(f)
            if times[t] == "pending":
                (p,) = s.social.pending.values()
                times[s.routines[p.sender].activity.end] = "ended"
            elif times[t] == "opened":
                require(
                    len(s.social.chats) == 1
                    and not v["analysis"]["分组"]["全部"]["有发言"]
                )
            elif times[t] == "middle":
                require(next(iter(s.social.chats.values())).turns == 2)
            else:
                require(not s.social.chats)
            save(f / "expected.json", v)

    with patch.object(p34a_run, "save", freeze):
        results = dry(out)
    require(sample(results) == read(PUBLIC))
    counts = results["once"]["analysis"]["分组"]["全部"]
    require(
        counts["双方发言"] == 1
        and counts["进食发言"] == 4
        and counts["双餐分钟"] == 5
        and counts["并行人分钟"] == 10
    )


def verify(out):
    for label in ("pending", "opened", "middle", "ended"):
        f = out / label
        s, v = inspect(f)
        check = replay(f, True)
        require(
            v == read(f / "expected.json") == {k: check[k] for k in v}
            and not check["safe"]
        )
        print(
            "独立重开",
            label,
            s.current_time,
            "世界、任务、会话、资源、映射、统计与费用一致",
        )
    summary = read(out / "summary.json")
    for label in ("continue", "once"):
        require(replay(out / label, True) == summary[label])
        print(label, "独立完整回放一致，新增请求 0")


if __name__ == "__main__":
    with offline():
        {"prepare": prepare, "verify": verify}[sys.argv[1]](Path(sys.argv[2]))
