from pathlib import Path
from tempfile import TemporaryDirectory

from ..p34a2_budget import read
from ..p34a_run import save
from ..p34b1.run import runtime
from ..pilot import offline, require
from ..projection import digest
from .engine import Day, semantic
from .report import compare, metrics
from .review import ARRIVAL, REVIEW

POLICIES = ("continue", "public", "seek", "alone", "dialogue", "mutual")


def strategy(name):
    def choose(c, r):
        if c.reasons == [REVIEW]:
            for i, o in enumerate(c.options, 1):
                if (name == "seek" and o.choice == "seek") or (
                    name in ("public", "alone", "dialogue", "mutual") and o.attempt
                ):
                    return {"pick": i}
        choices = ["accept", "say", "stay", "continue"]
        if name == "mutual" or (
            name == "dialogue"
            and c.minute >= 1155
            and (c.reasons == [ARRIVAL] or "new_peer" in c.reasons)
        ):
            choices.insert(0, "talk")
        if name == "alone" and "new_peer" in c.reasons:
            choices.insert(0, "solitude")
        return {
            "pick": next(
                (
                    i
                    for k in choices
                    for i, o in enumerate(c.options, 1)
                    if k == o.choice
                ),
                1,
            )
        }

    return choose


def synthetic(folder, name, level):
    record = {
        "ids": [digest(x)[:32] for x in ("synthetic", "world")],
        "condition": ["fixed", True],
        "decisions": [],
    }
    d = Day(folder, record, cut=420, strategy=strategy(name), level=level)
    d.execute("advance", target=1860)
    d.finish()
    return d


def invariant(d):
    return digest(
        [
            sorted(d.minutes),
            d.events,
            d.windows,
            [semantic(x) for x in d.decisions if not x.get("origin")],
            [x[:6] for x in d.points],
            [
                {k: v for k, v in r.items() if k != "source_sequence"}
                for r in d.e.store.private_history(d.e._state.run_id)
            ],
        ]
    )


def dry(out, verify=False):
    result = {}
    with offline(), runtime(), TemporaryDirectory() as tmp:
        for name in POLICIES:
            result[name] = []
            for level in range(3):
                label = f"{name}-{level}"
                f = out / label
                if verify:
                    d = Day.reopen(Path(tmp) / label, read(f / "checkpoint.json"))
                else:
                    d = synthetic(f, name, level)
                    save(f / "checkpoint.json", d.checkpoint())
                if not level:
                    base = d
                if name == "continue":
                    require(invariant(base) == invariant(d))
                m = metrics(d)
                if not verify:
                    save(f / "report.json", m)
                else:
                    require(m == read(f / "report.json"))
                result[name].append(
                    [
                        m["相遇"],
                        len(m["移动"]),
                        m["目标命中"],
                        m["补充"],
                        len(m["提议"]),
                        m["实际发言"],
                        compare(base, d)["首个分钟分叉"],
                    ]
                )
    return {
        "来源": "离线合成，每策略依次关闭、仅复议、复议加抵达",
        "列": [
            "相遇",
            "公共移动含寻找",
            "目标命中",
            "补充",
            "提议",
            "实际发言",
            "首个分钟分叉",
        ],
        "结果": result,
    }


if __name__ == "__main__":
    import sys

    from .experiment import PUBLIC

    action, folder = sys.argv[1:]
    require(action in ("prepare", "verify"))
    result = dry(Path(folder), action == "verify")
    require(result == read(PUBLIC))
    print(action, "18 个合成世界通过")
