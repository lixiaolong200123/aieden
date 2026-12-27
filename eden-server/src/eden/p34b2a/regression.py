from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from ..p34a2_budget import read
from ..p34b1.run import runtime
from ..p34b2.budget import root
from ..pilot import require
from .engine import Day


def history():
    return read(root("B") / "bundle.json")["record"]


def regression():
    record = history()
    rng = Random(34024)
    baseline = None
    for split in ("event", 725, 1860, "reopen", 60, 5, "random", 1, "step"):
        with TemporaryDirectory() as tmp, runtime():
            day = Day(Path(tmp), record)
            e = day.e
            if split == "reopen":
                e.execute("advance", target=1150)
                day = Day.reopen(Path(tmp) / "cold", day.checkpoint())
                day.g.source = {x["logical"]: x for x in record["decisions"]}
                e = day.e
            while (t := e._state.current_time) < 1860:
                if split == "step":
                    e.execute("step")
                    continue
                target = min(
                    [1860] + [x.scheduled_minute for x in e._state.pending_events]
                )
                if split == "random":
                    target = min(1860, t + rng.randint(1, 203))
                elif isinstance(split, int):
                    target = (
                        split if split >= 725 and t == 420 else min(1860, t + split)
                    )
                e.execute("advance", target=target)
            sig = day.finish()
            if not baseline:
                require(len(day.points) == len(record["inner"]))
                for row, old in zip(day.g.trace, record["inner"], strict=True):
                    require(all(row[k] == v for k, v in old.items()))
                baseline = sig
            require(sig == baseline and len(day.minutes) == 4320)
            paid = [x for x in day.decisions if x["route"] == "social"]
            require(
                [
                    len(paid),
                    sum("talk" in x["options"] for x in paid),
                    sum(x["options"].count("talk") for x in paid),
                ]
                == [13, 9, 10]
            )
            print(split, len(day.points), sig[:12], flush=True)
    return baseline


if __name__ == "__main__":
    regression()
