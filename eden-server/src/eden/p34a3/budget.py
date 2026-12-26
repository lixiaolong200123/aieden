"""Disjoint single-use authorizations under the existing project lock."""

from pathlib import Path
from random import Random

from .. import pilot_local
from ..p33br_budget import today
from ..p34a2_budget import terms as previous
from ..p34a_budget import Dynamic, Policy
from ..p34a_route import ROOT
from ..pilot import require
from ..projection import digest
from .route import TEXT, VERSION

CAP = {"A": [8, 50000], "B": [24, 100000]}


def schedule():
    rng = Random(3403)
    result = []
    for n in (1, 2):
        cells = ["A0", "A1", "A2", "A3"]
        rng.shuffle(cells)
        result.extend([k, n] for k in cells)
    return result


def terms():
    old = previous()
    for k in (
        "conditions",
        "order",
        "scheduling_seed",
        "group_calls",
        "group_limit",
        "checked",
    ):
        del old[k]
    files = sorted(Path(__file__).parent.glob("*.py")) + [
        ROOT / "scripts/run_p34a3_local.zsh"
    ]
    return old | {
        "stage": VERSION,
        "extension": digest({p.name: p.read_text() for p in files}),
        "config_digest": digest(
            {p.name: p.read_text() for p in sorted((ROOT / "configs").glob("*.yaml"))}
        ),
        "timezone": "Asia/Shanghai",
        "caps": CAP,
        "calls": 32,
        "target": 150000,
        "seed": 3403,
        "order": schedule(),
        "G3": ["fixed", True],
        "text": [list(i) for i in TEXT.items()],
        "metrics": "A withdraw/valid by cell; B unique proposals and chats, committed prefix, NA for zero",
        "cells": ["original", "original+text", "left1", "left1+text"],
        "stop": "first fault freezes both; no retry/resume; shortage stops before whole batch",
    }


def root(part):
    require(part in CAP)
    return pilot_local.directory().with_name(".eden-" + VERSION + "-" + part)


def policy(part, synthetic):
    n, money = CAP[part]
    return Policy(synthetic, VERSION + "/" + part, money, n)


class Stage(Dynamic):
    def __init__(self, path, part, prior=(0, 0), **kwargs):
        self.part = part
        self.prior = prior
        self.gap = None
        self.plan = []
        super().__init__(path, **kwargs)

    def directory(self, approval):
        require(approval["part"] == self.part)
        return root(self.part)

    def policy_for(self, synthetic):
        return policy(self.part, synthetic)

    def verified_terms(self):
        return self.approval["date"] == today() and self.approval["terms"] == terms()

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        out = super().report(required, now, slots=slots, exclude=exclude)
        why = out["block_reasons"]
        limit = (
            min(150000, self.approval["history"]["available"])
            if self.approval
            else 150000
        )
        left = [
            min(self.policy.attempts, 32 - self.prior[0]) - out["attempts"],
            min(self.policy.limit, limit - self.prior[1]) - out["used"],
        ]
        if slots > left[0] or required > left[1]:
            why.append("可用额度不足")
        if slots and why:
            self.gap = {
                "need": [slots, required],
                "left": left,
                "shortage": [max(0, slots - left[0]), max(0, required - left[1])],
                "reasons": why,
            }
        out["blocked"] = bool(why)
        return out

    def reserve_batch(self, rows, current):
        if self.part == "A":
            i = self.db.execute("SELECT count(*) FROM charges").fetchone()[0]
            require(
                i < 8
                and rows == [self.plan[i]]
                and (not self.approval or self.plan == self.approval["plan"])
            )
        super().reserve_batch(rows, current)
