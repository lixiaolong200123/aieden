"""Offline only. Prescribed policies never enter live worlds."""

import sys
from contextlib import closing
from pathlib import Path

import httpx

from ..p33br_audit import DB
from ..p33br_budget import today
from ..p34a2_budget import read
from ..p34a2_fixture import Fixture
from ..p34a2_route import GROUPS
from ..p34a_budget import Adapter, neutral
from ..p34a_run import save
from ..pilot import offline, require
from ..projection import digest
from .budget import Stage, terms
from .engine import MODES
from .probe import plan
from .run import execute, replay
from .state import VERSION


def cached(req):
    packet = neutral(req).json()
    u = packet["usage"]
    u["prompt_tokens_details"]["cached_tokens"] = u["prompt_cache_hit_tokens"] = u[
        "prompt_tokens"
    ]
    u["prompt_cache_miss_tokens"] = 0
    return httpx.Response(200, json=packet)


def mock(folder, mode, x=None, strategy="once", low_usage=True):
    part = "A" if x else "B"
    folder.mkdir(parents=True, mode=0o700)
    m = {
        "source": "合成",
        "run": "offline",
        "part": part,
        "date": today(),
        "plan": plan(x, "offline")[0] if x else [],
        "terms": terms(),
    }
    save(folder / "manifest.json", m)
    stage = Stage(folder / DB, part)
    with closing(stage.db):
        adapter = (
            Adapter(stage, handler=cached if low_usage else neutral)
            if x
            else Fixture(stage, GROUPS["G3"], VERSION, strategy)
        )
        return execute(folder, x, m, stage, adapter, mode)


def dry(out, verify=False):
    sample = {"来源": "合成三模式，规定选择，真实请求 0", "terms": digest(terms())}
    signatures = set()
    with offline():
        for mode in MODES:
            f = out / mode
            result = replay(f, synthetic=True, mode=mode) if verify else mock(f, mode)
            require(result["safe"] and result["stop"] == "完整一天")
            b = read(f / "bundle.json")
            r = b["record"]
            signatures.add(
                digest(
                    [
                        r["trajectory"],
                        [
                            {
                                k: v
                                for k, v in x.items()
                                if k not in ("digest", "outbound")
                            }
                            for x in r["inner"]
                        ],
                        b["events"],
                        [
                            [d.get(k) for k in ("action", "options", "candidates")]
                            for d in r["decisions"]
                        ],
                    ]
                )
            )
            sample[mode] = {
                "模拟费用": result["cost"]["estimated"],
                "累计模拟预留": result["cost"]["reserve_sum"],
                "模拟请求": result["cost"]["attempts"],
                "发言": sum(len(t["speech"]) for t in r["inner"]),
                "满足": sum(
                    len(p["exchange"]) for t in r["inner"] for p in t["people"].values()
                ),
            }
            require(sample[mode]["发言"] == 4 and sample[mode]["满足"] == 2)
    require(len(signatures) == 1)
    return sample


def checkpoints(out, verify):
    from shutil import copytree
    from unittest.mock import patch

    from .. import p34a_run
    from ..p34b1.validation import inspect

    points = (725, 726, 728, 752)

    def freeze(path, cp):
        save(path, cp)
        minute = cp["data"]["end"]
        if path.parent.name == "DYN" and minute in points:
            copytree(path.parent, out / str(minute))

    with offline(), patch.object(p34a_run, "save", freeze):
        result = dry(out, verify)
    if verify:
        with offline():
            for t in points:
                f = out / str(t)
                world, legacy = inspect(f)
                v = replay(f, synthetic=True)
                cp = read(f / "checkpoint.json")
                require(
                    not v["safe"]
                    and v["cost"] == legacy["cost"]
                    and not v["ledger_ahead"]
                    and world.current_time == t
                    and cp["inner"][-1]["world_version"] == world.world_version
                )
                print("完整前缀重建一致", t)
    return result


if __name__ == "__main__":
    import os

    os.umask(0o077)
    from .budget import PUBLIC

    result = checkpoints(Path(sys.argv[2]), sys.argv[1] == "verify")
    require(result == read(PUBLIC))
    print(result)
