"""Personal fixed point state. One instance per resident per engine."""

import json
from decimal import ROUND_HALF_UP
from decimal import Decimal as Q
from pathlib import Path

from ..decisions import observe
from ..life import SCALE
from ..pilot import require

FILE = Path(__file__).with_name("parameters.json")
P = json.loads(FILE.read_text(), parse_float=Q)
VERSION = P["version"]
NAMES = list(P["initial"])


def quant(x):
    return min(Q(P["limit"]), max(Q(0), Q(x))).quantize(
        Q(P["quantum"]), rounding=ROUND_HALF_UP
    )


INITIAL = tuple(map(quant, P["initial"].values()))


def display(values):
    return {
        "量表": P["scale"],
        **dict(
            zip(
                P["labels"],
                [int(v.to_integral_value(rounding=ROUND_HALF_UP)) for v in values],
                strict=True,
            )
        ),
    }


def step(values, e, energy, hunger, sleep, member, alone):
    """Physiology inputs are integer units of 1/SCALE at minute start."""
    d, f, s, c, m = values
    base, bonus, offset, slope = P["desire"]
    load, recovery, extra = P["fatigue"]
    gain, intercept, factor, relief, rest, tau = P["space"]
    center, decay = P["curiosity"]
    normal, penalty, ht, et, lag = P["comfort"]
    target, reset, loss, relax, slow = P["sleep"]
    c += (center - c) / decay
    if sleep:
        d += (target - d) / reset
        f -= loss
        s += (rest - s) / relax
        m += (normal - m) / slow
    else:
        alone = alone and not member
        if not member:
            d += (base + bonus * alone) * (offset + slope * e)
        f += load if member else -recovery - extra * alone
        s += (
            gain * member * (intercept - factor * e) - relief * alone + (rest - s) / tau
        )
        # Common denominator avoids rounding the two fractions separately.
        h = (1 - ht) * SCALE
        low = et * SCALE
        discomfort = max(0, hunger - ht * SCALE) * low + max(0, low - energy) * h
        m += ((normal - m) * h * low - penalty * discomfort) / (lag * h * low)
    return tuple(map(quant, (d, f, s, c, m)))


def visible(s, a):
    f = s.position(a)
    if not f.location_id or f.destination_id or f.current_activity in ("sleep", "move"):
        return None
    return {p.ref for p in observe(s, a).peers if p.activity not in ("sleep", "move")}


class Person:
    def __init__(self, profile):
        self.e = Q(str(profile.extraversion))
        self.o = Q(str(profile.openness))
        self.values = INITIAL
        self.seen = None
        self.spoke = set()
        self.heard = set()
        self.done = set()
        self.low = list(INITIAL)
        self.high = list(INITIAL)
        self.saturated = [0] * 5
        self.masked = [0] * 5

    def record(self, v, minute=False):
        for i, x in enumerate(v):
            self.low[i] = min(self.low[i], x)
            self.high[i] = max(self.high[i], x)
            if minute:
                self.saturated[i] += x in (0, P["limit"])
                self.masked[i] += x != self.values[i] and x.to_integral_value(
                    rounding=ROUND_HALF_UP
                ) == self.values[i].to_integral_value(rounding=ROUND_HALF_UP)
        self.values = v

    def stats(self):
        return {
            name: [
                str(self.low[i]),
                str(self.high[i]),
                self.saturated[i],
                self.masked[i],
            ]
            for i, name in enumerate(NAMES)
        }

    def snapshot(self):
        return {
            "values": list(map(str, self.values)),
            "display": display(self.values),
            "seen": None if self.seen is None else sorted(self.seen),
            "spoke": sorted(self.spoke),
            "heard": sorted(self.heard),
            "done": sorted(self.done),
        }

    def contact(self, peers):
        if peers is None:
            return []
        fresh = set() if self.seen is None else peers - self.seen
        self.seen = (self.seen or set()) | peers
        if fresh:
            step_size, offset, cap = P["novel"]
            v = list(self.values)
            v[3] += min(cap, len(fresh) * step_size * (offset + self.o))
            self.record(tuple(map(quant, v)))
        return sorted(fresh)

    def settle(self):
        keys = (self.spoke & self.heard) - self.done
        if keys:
            d, c = P["exchange"]
            v = list(self.values)
            v[0] -= len(keys) * d
            v[3] -= len(keys) * c
            self.record(tuple(map(quant, v)))
            self.done.update(keys)
        return sorted(keys)

    def advance(self, s, a, end, cfg):
        f = s.position(a)
        goal = f.current_activity
        members = [h.key for h in s.social.chats.values() if a in h.members]
        alone = visible(s, a) == set() and not members
        units = [round(x * SCALE) for x in (f.energy, f.hunger)]
        rates = cfg.rates[goal]
        require([Q(str(cfg.hunger)), Q(str(cfg.energy))] == P["comfort"][2:4])
        for n in range(end - s.current_time):
            en, hu = [
                max(0, min(SCALE, x + n * y)) for x, y in zip(units, rates, strict=True)
            ]
            self.record(
                step(
                    self.values, self.e, en, hu, goal == "sleep", bool(members), alone
                ),
                True,
            )
        return {
            "start": s.current_time,
            "end": end,
            "goal": goal,
            "member": members,
            "alone": bool(alone),
            "units": units,
            "rates": rates,
        }
