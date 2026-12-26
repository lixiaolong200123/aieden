"""In-memory policies, never installed by the paid runner."""

import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from . import p34a, pilot
from .memory import compact
from .p34a2_budget import DB, audit
from .p34a2_route import CONTACT, FACE
from .p34a_budget import Adapter, Dynamic
from .p34a_run import run, save
from .pilot import require
from .projection import digest


class Fixture(Adapter):
    def __init__(self, stage, condition, label, strategy, prior=()):
        require(
            stage.policy.synthetic
            and strategy in ("continue", "first", "once", "history")
        )
        super().__init__(stage, handler=self.answer)
        self.condition = condition
        self.ids = [digest([label, strategy, k])[:32] for k in ("run", "world")]
        self.strategy = strategy
        self.prior = {x["logical"]: x for x in prior}
        self.matches = []
        self.started = False
        self.missing = None

    def answer(self, req):
        r = self.request
        groups = json.loads(json.loads(req.content)["messages"][1]["content"])[
            "options"
        ]
        choice = next(iter(groups))
        if self.strategy != "first" and "continue" in groups:
            choice = "continue"
        if self.strategy == "once":
            candidates = ["accept", "stay", "say", "go"] + (
                [] if self.started else ["talk", "invite"]
            )
            choice = next((k for k in candidates if k in groups), choice)
            self.started |= choice in CONTACT
        pick = groups[choice][0][0]
        if self.strategy == "history":
            row = self.prior.get(r.logical)
            if (
                row
                and row["context"] == r.context
                and row["quote"] == pilot.quote(r.body)
                and row["mapping"]
                == {k: v for k, v in r.shuffle.items() if k != "presentation"}
            ):
                pick = row["display_pick"]
                require(row["action"] == {"pick": r.shuffle["inverse"][pick - 1]})
                self.matches.append(r.logical)
            elif "continue" not in groups:
                self.missing = r.logical
                raise ValueError
        packet = pilot.synthetic(req).json()
        packet["choices"][0]["message"]["content"] = compact({"pick": pick})
        return httpx.Response(200, json=packet)


def diagnose(out):
    with pilot.offline():
        h, paid = audit(p34a.Prefix(p34a.pilot_local.directory()))
        require(p34a.replay(p34a.root())["end"] == 1860)
        report = {"source": "历史只读诊断，新增节点固定继续", "project": h["project"]}
        for mode in ("original", "empty", "fixed"):
            with TemporaryDirectory() as tmp:
                folder = Path(tmp)
                stage = Dynamic(folder / DB)
                with closing(stage.db):
                    adapter = Fixture(stage, (mode, False), mode, "history", paid)
                    d, ev = run(folder, adapter)
                    require(
                        not adapter.outbound and (d["end"] == 1860 or adapter.missing)
                    )
                rows = [
                    x for x in d["decisions"] if x["route"] == "social" and x["adopted"]
                ]
                nodes = [
                    [
                        x["minute"],
                        x["actor"],
                        x["choice"],
                        x["logical"] in adapter.matches,
                    ]
                    for x in rows
                ]
                report[mode] = {
                    "nodes": len(rows),
                    "invite": sum("invite" in x["options"] for x in rows),
                    "directed": sum(
                        len(
                            {
                                c["peer"]
                                for k, c in zip(x["options"], x["candidates"])
                                if k in FACE - {"join"}
                            }
                        )
                        for x in rows
                    ),
                    "active": sum(x["choice"] in CONTACT for x in rows),
                    "reused": len(adapter.matches),
                    "missing": adapter.missing,
                    "path": [
                        x
                        for x in d["windows"]
                        if x["actor"] == "A02" and x["minute"] in (670, 725)
                    ],
                    "choices": nodes,
                }
                if mode == "original":
                    require(
                        len(adapter.matches) == len(rows) == 7
                        and [x["action"] for x in rows] == [x["action"] for x in paid]
                    )
                save(out / (mode + ".json"), {"data": d, "events": ev})
        save(out / "diagnosis.json", report)
        return report
