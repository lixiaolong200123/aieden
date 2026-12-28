import random
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from eden.p34a_route import ROOT
from eden.p34b2b.__main__ import prepare
from eden.p34b2b.experiment import Adapter, Observed, plan, read, replay, root, runtime
from eden.p34b2b.history import SEAL, STAGES, inventory
from eden.pilot import offline, quote, require
from eden.projection import digest

from .probe import Probe


@contextmanager
def readonly(roots):
    # Additional fail-fast check for Path-based report/copy writes. The original
    # database readers enforce immutable access independently.
    original = Path.open

    def checked(path, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+"):
            resolved = path.resolve()
            if any(resolved.is_relative_to(p) for p in roots):
                raise PermissionError("sealed evidence")
        return original(path, mode, *args, **kwargs)

    with patch.object(Path, "open", checked):
        yield


@contextmanager
def guarded():
    paths = [root(k) for k in "AB"] + [
        root("A").with_name(".eden-" + k) for k in STAGES
    ]
    with (
        offline() as blocked,
        readonly(
            [
                q
                for p in paths
                for q in (p, p.with_suffix(".consumed"), p.with_suffix(".initialized"))
            ]
        ),
    ):

        def deny(*args, **kwargs):
            blocked.append("transport")
            raise RuntimeError("offline")

        with (
            patch.object(Adapter, "exchange", deny),
            patch.object(httpx.Client, "send", deny),
            patch.object(httpx.AsyncClient, "send", deny),
        ):
            yield


def seals():
    require(inventory(root("B").parent) == SEAL)
    rows = []
    for part in "AB":
        f = root(part)
        for p in [f.with_suffix(".consumed"), *sorted(f.rglob("*"))]:
            require(not p.is_symlink())
            if p.is_file():
                rows.append([p.name, sha256(p.read_bytes()).hexdigest()])
    return digest(rows)


def observe(folder, cp):
    require(cp["binding"] == digest({k: v for k, v in cp.items() if k != "binding"}))
    with runtime():
        d = Observed(
            folder, cp, cp["scope"], level=cp["level"], mode=cp.get("mode", "H")
        )
        probe = Probe(d)
        rng = random.getstate()
        probe.run(cp)
        require(random.getstate() == rng)
        from .summary import summarize

        return summarize(d, probe)


def history():
    before = seals()
    try:
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            data = prepare(path)
            results = {k: replay(root(k), data, False) for k in "AB"}
            require([x["stop"] for x in results.values()] == ["完整配对", "完整晚间"])
            costs = {
                k: [v["cost"]["attempts"], v["cost"]["estimated"]]
                for k, v in results.items()
            }
            total = data[2]["project"] + sum(x[1] for x in costs.values())
            am = {
                row["minute"]: quote(r.body)["sha256"]
                for row, r in plan(data[3], read(root("A") / "manifest.json")["run"])
                if row["cell"] == "M"
            }
            answers = {
                n["minute"]: n["choices"]["M"]
                for n in results["A"]["analysis"]["nodes"]
            }
            cps = {"G1": data[1][1], "B": read(root("B") / "checkpoint.json")}
            tracks = {k: observe(path / ("audit" + k), cp) for k, cp in cps.items()}
            public = read(ROOT / "reports/p34b2b-r/experiment-b.json")
            for k, x in tracks.items():
                ref = public["comparison"][k]
                require(
                    x["pairs"] == ref["居民对"]
                    and x["people"] == ref["居留合计"]
                    and x["awake"] == ref["清醒人分钟"]
                )
                require(
                    x["requests"] == ref["请求"]
                    and x["checks"] == ref["检查生成展示提交"]
                )
            hashes = {k: x.pop("_hashes") for k, x in tracks.items()}
            comparisons = []
            for row in public["decisions"]:
                t = row["minute"]
                for label, key in (("G1", "G1_pick"), ("B", "pick")):
                    (actual,) = [
                        d
                        for d in tracks[label]["decisions"]
                        if d["t"] == t and d["actor"] == row["actor"]
                    ]
                    require(actual["chosen"][0] == row[key])
                    if label == "B":
                        require(actual["chosen"][1:3] == [row["choice"], row["target"]])
                same = hashes["G1"][t] == hashes["B"][t]
                require(same == row["same_request_as_G1"])
                check = {"t": t, "G1_equal_B": same}
                if t in am:
                    check.update(M_equal_B=am[t] == hashes["B"][t], M=answers[t])
                    require(check["M_equal_B"] == row["same_request_as_A_M"])
                comparisons.append(check)
            require(
                costs
                == {"A": [18, 8738], "B": [7, public["billing_microyuan"]["peak"]]}
                and total == 261277
            )
            return {
                "stage": "P3.4B-2C-1",
                "outbound": 0,
                "new_microyuan": 0,
                "verified": True,
                "history_costs": costs,
                "project_microyuan": total,
                "tracks": tracks,
                "comparison": comparisons,
            }
    finally:
        require(before == seals())
