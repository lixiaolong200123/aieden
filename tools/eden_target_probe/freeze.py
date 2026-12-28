"""Rebuild the sealed prefixes in isolation. Stop before any 1219 answer."""

from dataclasses import replace
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eden.memory import compact
from eden.p34b1.run import runtime
from eden.p34b2a.engine import Gateway
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.history import (
    guarded,
    prepare,
    read,
    replay,
    root,
    seals,
)
from tools.eden_encounter_audit.probe import wire
from tools.eden_talk_opportunity.engine import Experiment
from tools.eden_talk_opportunity.state import Ledger

VERSION = "p34b2c3-target-v1"
SEAL = "00bc1df68f09fe81fa07548a6ddfd426d3233b881968443fcaf0833cd384c717"
SEED = 34025


class Frozen(Exception):
    pass


def capture(path, cp):
    require(cp["binding"] == digest({k: v for k, v in cp.items() if k != "binding"}))
    require([x["actor"] for x in cp["decisions"] if x["minute"] == 1219] == ["A02"])
    day = Experiment(
        path,
        cp,
        cp["scope"],
        level=cp["level"],
        mode=cp.get("mode", "H"),
        policy="TARGET",
        cut=1219,
    )
    invoke = Gateway.invoke_batch

    def stop(g, s, contexts, kind, requests, *args):
        if s.current_time < 1219:
            return invoke(g, s, contexts, kind, requests, *args)
        require(
            s.current_time == 1219
            and kind == "decide"
            and set(requests) == {"A02", "A03"}
        )
        require(not day.ledger.decisions and day.ledger.shown["1080/A03/A01"] == 1093)
        require(
            [s.social.window_state[a]["1080"] for a in ("A03", "A02")]
            == ["face", "remote"]
        )
        require(all(s.position(a).location_id == "LIVING_ROOM" for a in requests))
        c, r = contexts["A03"], requests["A03"]
        require(c.actor_id == "A03" and c.reasons == ["new_peer"])
        keep, talk = c.options
        require(keep.choice == "continue" and talk.choice == "talk")
        # Experiment.verify has already checked actual batch bindings and body.
        menu = sorted(wire(c, r, {talk.option_id: "A02"}))
        require(all(x.valid_at == 1219 for x in c.options))
        raise Frozen(r, menu, estimate(requests["A02"].body)["sha256"])

    with patch.object(Gateway, "invoke_batch", stop):
        try:
            for cmd, kw in cp["commands"][2:]:
                day.execute(cmd, **kw)
        except Frozen as e:
            return e.args
    raise ValueError("missing boundary")


def freeze():
    with guarded(), TemporaryDirectory() as tmp:
        require(seals() == SEAL)
        path = Path(tmp)
        data = prepare(path)
        h = data[2]
        total = h["project"]
        for part in "AB":
            result = replay(root(part), data, False)
            bill = result["cost"]
            require(
                result["stop"] == {"A": "完整配对", "B": "完整晚间"}[part]
                and not bill["unknown"]
                and not bill["held"]
            )
            total += bill["estimated"]
        require(total == 261277 and h["available"] - (total - h["project"]) >= 40000)
        cps = {"G1": data[1][1], "B": read(root("B") / "checkpoint.json")}
        samples = {}
        with runtime():
            for label, cp in cps.items():
                samples[label] = capture(path / ("target" + label), cp)
        require(samples["G1"][2] == samples["B"][2] and seals() == SEAL)
        return samples


def schedule(samples):
    names = ["G1", "B"]
    a, b = [samples[k] for k in names]
    if compact(a[0].body) == compact(b[0].body):
        require(a[1] == b[1] and a[0].shuffle == b[0].shuffle)
        names = ["G1"]
    Random(SEED).shuffle(names)
    pairs = []
    for block in range(1, 4):
        for label in names:
            r, menu, _ = samples[label]
            row = {
                "actor": "A03",
                "minute": 1219,
                "context": r.context,
                "logical": r.logical,
                "quote": estimate(r.body),
                "menu": menu,
                "label": label,
                "block": block,
                "index": len(pairs) + 1,
            }
            key = digest([VERSION, Ledger.version, SEED, row])
            pairs.append((dict(row, execution=key), replace(r, execution=key)))
        names.reverse()
    return pairs


def fingerprint(samples):
    return digest([row for row, _ in schedule(samples)])
