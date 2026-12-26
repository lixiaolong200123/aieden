"""Window treatment and presentation treatment. Nothing here changes a resident profile."""

import json
from dataclasses import replace

from .deepseek import checked_body
from .memory import compact
from .p34a_route import CONTACT, SOCIAL, Residents, mapping, route
from .pilot import quote, require
from .projection import digest

GROUPS = {
    "G0": ("original", False),
    "G1": ("fixed", False),
    "G2": ("original", True),
    "G3": ("fixed", True),
}
FACE = {"invite", "talk", "whisper", "join"}
REMOTE = {"seek", "knock"}
ORDER = "p34a2-groups-v1"


def classify(entries):
    require(CONTACT == FACE | REMOTE)
    for k, b, _ in entries:
        require(k in SOCIAL | {"visit_stay", "leave"} and (k not in CONTACT or b))
    return {
        label: sorted({b for k, b, _ in entries if k in kinds})
        for label, kinds in (
            ("face", FACE - {"join"}),
            ("remote", REMOTE),
            ("join", {"join"}),
        )
    }


class Windows:
    def __init__(self, mode):
        require(mode in ("original", "empty", "fixed"))
        self.mode = mode
        self.pending = []

    def filter(self, b, a, w, visible, reasons):
        z = b.z
        before = (z.window_state or {}).get(a, {}).get(str(w), "open")
        if self.mode == "original":
            require((z.used.get(a, -1) >= w) == (before != "open"))
        entries = b.extra[a]
        raw = classify(entries)
        require(
            set(raw["face"]) <= set(visible) and not set(raw["remote"]) & set(visible)
        )
        blocked = before != "open" and not (self.mode == "fixed" and before == "remote")
        kept = [
            x
            for x in entries
            if x[0] not in CONTACT or not blocked and (before == "open" or x[0] in FACE)
        ]
        b.extra[a] = kept
        final = classify(kept)
        eligible = any(final.values())
        reason = (
            "offer"
            if eligible
            else "spent_" + before
            if blocked or any(raw.values())
            else "empty"
        )
        row = {
            "actor": a,
            "minute": b.t,
            "window": w,
            "triggers": reasons,
            "visible": visible,
            "raw": raw,
            "legal": final,
            "counts": [len(entries), len(kept)],
            "before": before,
            "after": before,
            "reason": reason,
        }
        self.pending.append(row)
        if self.mode == "original" and not blocked:
            z.used[a] = w
            self.commit(z, row, final)
        return not blocked and (eligible or not any(raw.values()))

    @staticmethod
    def commit(z, row, legal):
        state = (
            "face"
            if legal["face"] or legal["join"]
            else "remote"
            if legal["remote"]
            else "empty"
        )
        if z.window_state is None:
            z.window_state = {}
        z.window_state.setdefault(row["actor"], {})[str(row["window"])] = state
        row["after"] = state

    def resolve(self, b, contexts, choices):
        for r in self.pending:
            a = r["actor"]
            if r["minute"] != b.t or r["reason"] != "offer" or self.mode == "original":
                continue
            if a in contexts and choices.get(a):
                opts = contexts[a].options
                legal = classify(
                    [
                        (o.choice, b.bindings[o.option_id], None)
                        for o in opts
                        if o.choice in CONTACT
                    ]
                )
                require(legal == r["legal"])
                self.commit(b.z, r, legal)


def reorder(body, order):
    data = json.loads(body["messages"][1]["content"])
    groups = data["options"]
    require(sorted(order) == sorted(groups))
    data["options"] = {k: groups[k] for k in order}
    body["messages"][1]["content"] = compact(data)


def mirror(c, r, shuffle):
    base = checked_body(r.view, c)
    require(mapping(c, base) == r.shuffle)
    original = list(json.loads(base["messages"][1]["content"])["options"])
    other = sorted(
        original,
        key=lambda k: digest([ORDER, 1, c.minute, c.actor_id, c.decision_id, k]),
    )
    semantic = quote(base)["sha256"]
    reorder(base, other)
    alternative = quote(base)["sha256"]
    reorder(base, original)
    require(
        quote(base)["sha256"] == semantic
        and (alternative != semantic) == (original != other)
    )
    order = other if shuffle else original
    require(quote(r.body)["sha256"] == (alternative if shuffle else semantic))
    return {
        "original": original,
        "order": order,
        "groups": len(order),
        "semantic": semantic,
        "mirror": semantic if shuffle else alternative,
        "mirror_ok": True,
        "continue_rank": order.index("continue") + 1 if "continue" in order else None,
    }


class Trial(Residents):
    local_only = True

    def __init__(self, path, policy, condition):
        super().__init__(path, policy)
        mode, self.shuffle_groups = condition
        self.windows = Windows(mode)

    def prepare(self, s, a, c, kind, *args):
        r = super().prepare(s, a, c, kind, *args)
        if kind == "decide" and route(c) == "social":
            order = list(r.shuffle["rows"])
            if self.shuffle_groups:
                reorder(
                    r.body,
                    sorted(
                        order,
                        key=lambda k: digest([ORDER, 1, c.minute, a, c.decision_id, k]),
                    ),
                )
            meta = mirror(c, r, self.shuffle_groups)
            return replace(
                r,
                execution=digest(["p34a2-v1", r.execution, quote(r.body)["sha256"]]),
                shuffle=r.shuffle | {"presentation": meta},
            )
        return r

    def describe(self, a, c, kind, r):
        row = super().describe(a, c, kind, r)
        if r.body:
            row.update(r.shuffle["presentation"])
        return row

    def invoke_batch(self, *args):
        try:
            return super().invoke_batch(*args)
        finally:
            for row in self.pending:
                if "order" in row and "choice" in row:
                    row["rank"] = row["order"].index(row["choice"]) + 1
