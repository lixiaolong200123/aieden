"""One sidecar per branch. Time advances only over already settled intervals."""

from dataclasses import asdict, dataclass, field
from itertools import combinations

from eden.decisions import reference
from eden.p34b2.state import visible
from eden.pilot import require
from eden.projection import digest

MODES = ("BASE", "TARGET", "REUNION")


def pair(a, p):
    return "/".join(sorted((a, p)))


def mutual(s, a, p):
    room = s.position(a).location_id
    return bool(
        room
        and room == s.position(p).location_id
        and not s.rooms[room].owner_id
        and all(reference(x, y) in (visible(s, x) or ()) for x, y in ((a, p), (p, a)))
    )


@dataclass
class Ledger:
    mode: str = "BASE"
    threshold: int = 30
    version: str = "p34b2c3-count-v1"
    encounters: dict = field(default_factory=dict)
    shown: dict = field(default_factory=dict)
    reunions: dict = field(default_factory=dict)
    refused: dict = field(default_factory=dict)
    decisions: dict = field(default_factory=dict)
    added: dict = field(default_factory=dict)

    def __post_init__(self):
        require(
            self.mode in MODES
            and self.threshold in (15, 30, 45)
            and self.version == "p34b2c3-count-v1"
        )

    def signature(self):
        return digest(asdict(self))

    def interval(self, key, t, end, w, same, legal):
        # A zero-duration observation may end a gap, never establish a prior minute.
        x = self.encounters.setdefault(
            key, {"start": None, "last": None, "gap": 0, "prior": None}
        )
        if same:
            if x["start"] is None:
                prior = x["last"]
                if prior and prior[1] != t - x["gap"]:
                    prior = None
                x.update(start=t, prior=prior, arrival_gap=x["gap"], gap=0)
            if legal and end > t:
                x["last"] = [w, end]
        elif end > t:
            x.update(start=None, prior=None)
            x["gap"] += end - t
        return x

    def settle(self, s, end, windows):
        t = s.current_time
        while t < end:
            base = t // 1440 * 1440
            edges = [base + v for v in windows] + [base + 1440]
            stop = min([end] + [u for u in edges if u > t])
            w = max((u for u in edges if u <= t), default=None)
            for a, p in combinations(sorted(s.routines), 2):
                f, g = s.position(a), s.position(p)
                same = bool(f.location_id and f.location_id == g.location_id)
                self.interval(pair(a, p), t, stop, w, same, mutual(s, a, p))
            t = stop

    def meet(self, a, p, t, w):
        x = self.interval(pair(a, p), t, t, w, True, False)
        return x

    def reason(self, a, p, t, w):
        k = pair(a, p)
        x = self.meet(a, p, t, w)
        if self.mode == "BASE":
            return "disabled"
        if x["start"] != t:
            return "continuous"
        if self.refused.get(f"{w}/{k}"):
            return "refusal"
        if self.decisions.get(f"{w}/{a}", 0) >= 2:
            return "personal_cap"
        last = self.shown.get(f"{w}/{a}/{p}")
        if last is None:
            return "target"
        if last == t or self.mode == "TARGET":
            return "shown"
        if not x["prior"] or x["prior"][0] != w:
            return "no_prior"
        if x["arrival_gap"] < self.threshold:
            return "short"
        if f"{w}/{k}" in self.reunions:
            return "pair_cap"
        return "reunion"

    def admit(self, t, new):
        return len(new) + self.added.get(str(t // 1440), 0) <= 6

    def record(self, t, w, a, targets, extras, new):
        key = f"{w}/{a}"
        if any(self.shown.get(f"{key}/{p}") != t for p in extras):
            require(self.decisions.get(key, 0) < 2 and (not new or self.admit(t, {a})))
        fresh = False
        for p in sorted(targets):
            k = f"{w}/{a}/{p}"
            if self.shown.get(k) == t:
                continue
            self.shown[k] = t
            if p in extras:
                fresh = True
                if extras[p] == "reunion":
                    key = f"{w}/{pair(a, p)}"
                    require(self.reunions.setdefault(key, t) == t)
        if fresh:
            key = f"{w}/{a}"
            self.decisions[key] = self.decisions.get(key, 0) + 1
            if new:
                day = str(t // 1440)
                self.added[day] = self.added.get(day, 0) + 1
