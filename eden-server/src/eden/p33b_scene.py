"""Frozen schedule and reversible wire projection for p33b-v1."""

import json
from collections import Counter
from dataclasses import replace
from itertools import product
from pathlib import Path
from random import Random

from . import deepseek as ds
from . import p33_scene as base
from .flash_budget import RATES, VERSION
from .gateway import Gateway
from .memory import compact
from .p33_scene import REF, ROOT, A, B, C, data, preview
from .pilot import CHECKED, quote, require
from .projection import digest

SCOPE = "p33b-v1"
TARGET = 500000
PEERS = (B, C)
LEVELS = ("数低", "数高", "文低", "文高")
TEXT = {0.2: "外向性较低", 0.8: "外向性较高"}
OLD = ROOT / "reports/p33"
SCENES = ("散步/共读", "共读/散步", "共读/共读")


def design():
    rng = Random(3302)
    cases = []
    counts = Counter()

    def add(group, rep, scene, first, level, focus=None, small=None):
        block = f"{group}-{counts[group]:02}"
        h = level if group == "E7" else "H0" if group == "E5" else None
        cases.append(
            {
                "case_id": f"{block}-{level}",
                "block": block,
                "block_id": block,
                "sequence": len(cases) + 1,
                "group": group,
                "seed": 1,
                "minute": 506 if h else 422,
                "trajectory": None,
                "round": (1 if rep <= 4 else 2 if rep <= 7 else 3)
                if group == "E5"
                else (2 if group == "E8" and scene == 2 else rep),
                "repeat": rep,
                "scene": SCENES[scene],
                "focus": focus,
                "focus_position": (1 if first == focus else 2) if focus else None,
                "activities": {
                    p: "walk" if i == scene else "read" for i, p in enumerate(PEERS)
                },
                "first": first,
                "condition": level,
                "history": h,
                "small": small,
                "extraversion": (0.2 if level.endswith("低") else 0.8)
                if group == "E6"
                else None,
            }
        )

    starts = list(PEERS) * 5
    rng.shuffle(starts)
    strata = list(product(PEERS, (1, 2)))
    for rep, n in enumerate((4, 3, 3), 1):
        rng.shuffle(strata)
        for j, (focus, pos) in enumerate(strata):
            if j < n:
                counts["E5"] += 1
                start = starts.pop()
                for p in (start, C if start == B else B):
                    add("E5", counts["E5"], 2, p, p)
            counts["E7"] += 1
            first = focus if pos == 1 else C if focus == B else B
            for k in range(3):
                add(
                    "E7",
                    rep,
                    2,
                    first,
                    f"H{(rep - 1 + k + pos - 1 + (focus == C)) % 3}",
                    focus,
                )
    for rep in (1, 2):
        scenes = [0, 1, 2]
        mixed = [0, 1]
        rng.shuffle(scenes)
        rng.shuffle(mixed)
        for j, scene in enumerate(scenes):
            counts["E6"] += 1
            for level in rng.sample(LEVELS, 4):
                add("E6", rep, scene, PEERS[(scene + rep - 1) % 2], level)
            if j < 2 or rep == 2:
                counts["E8"] += 1
                for p, s in rng.sample(list(product(PEERS, repeat=2)), 4):
                    add(
                        "E8",
                        rep if j < 2 else 1,
                        mixed[j] if j < 2 else 2,
                        p,
                        p + "-" + s,
                        small=s,
                    )
    return cases


def transform(body, c):
    d = json.loads(body["messages"][1]["content"])
    rows = d["options"]["accept"]
    require(len(rows) == 2 and {REF[o["peer"]] for _, o in rows} == set(PEERS))
    original = {REF[o["peer"]]: i for i, o in rows}
    ids = [i for opts in d["options"].values() for i, _ in opts]
    require(sorted(ids) == list(range(1, len(ids) + 1)))
    inverse = {str(i): i for i in sorted(ids)}
    rows.sort(key=lambda x: REF[x[1]["peer"]] != c["first"])
    if c["small"]:
        for row in rows:
            p = REF[row[1]["peer"]]
            row[0] = sorted(original.values())[int(p != c["small"])]
            inverse[str(row[0])] = original[p]
    if c["group"] == "E6":
        personality = d["self"]["personality"]
        require(personality["extraversion"] == c["extraversion"])
        if c["condition"].startswith("文"):
            personality["extraversion"] = TEXT[c["extraversion"]]
    require(sorted(inverse.values()) == sorted(ids))
    return {
        **body,
        "messages": [body["messages"][0], {"role": "user", "content": compact(d)}],
    }, inverse


class WireGateway(Gateway):
    def prepare(self, s, a, ctx, *args):
        r = super().prepare(s, a, ctx, *args)
        if not r.body:
            return r
        body, mapping = transform(r.body, self.case)
        context = digest([r.context, ds.metadata(body), mapping])
        return replace(
            r,
            body=body,
            context=context,
            execution=digest([r.execution, context, self.case["case_id"]]),
        )


def install(cfg, e, c):
    g = WireGateway(e.store.path, cfg.llm)
    g.ledger.world = e.store
    g.case = c
    e.gateway = g
    return e


def prepare(folder, c):
    cfg, e = base.prepare(folder, c)
    return cfg, install(cfg, e, c)


def check(c, r):
    d = data(r)
    original = json.loads(r.view.payload)["data"]
    body, mapping = transform(
        {
            **r.body,
            "messages": [
                r.body["messages"][0],
                {"role": "user", "content": compact(original)},
            ],
        },
        c,
    )
    require(
        compact(body) == compact(r.body) and d["state"]["current_activity"] == "read"
    )
    old = base.inspect(
        {
            **c,
            "round": None,
            "focus": c["focus"] or B,
            "group": "E3" if c["history"] else c["group"],
            "extraversion": None,
        },
        r,
    )
    if c["history"] == "H1":
        require((old[0]["start"], old[0]["end"]) == (424, 444))
    detail = {
        "history": old,
        "state": d["state"],
        "remaining": d["remaining"],
        "options": d["options"]["accept"],
        "truncated": d["truncated"],
        "version": d["version"],
        "personality": d["self"]["personality"]["extraversion"],
    }
    # Restore every row by its original number, checking semantic equality.
    for action, opts in d["options"].items():
        restored = sorted([mapping[str(i)], o] for i, o in opts)
        require(restored == original["options"][action])
    if c["group"] in ("E8", "E5"):
        d["options"]["accept"] = original["options"]["accept"]
        field = "options.accept"
    elif c["group"] == "E6":
        del d["self"]["personality"]["extraversion"]
        field = "self.personality.extraversion"
    else:
        d["episodes"] = [x for x in d["episodes"] if x not in old]
        field = "episodes.history"
    common = digest(
        compact(
            {
                **body,
                "messages": [
                    body["messages"][0],
                    {"role": "user", "content": compact(d)},
                ],
            }
        )
    )
    return mapping, detail, common, field


def validate(cases):
    require(
        [{k: c[k] for k in raw} for raw, c in zip(design(), cases, strict=True)]
        == design()
    )
    require(
        len({c["case_id"] for c in cases}) == 100
        and len({c["block"] for c in cases}) == 33
    )
    for groups, n in [(("E7",), 6), (("E5", "E7"), 16)]:
        require(
            sorted(
                Counter(
                    c["quote"]["sha256"] for c in cases if c["group"] in groups
                ).values()
            )
            == [3] * 8 + [n] * 2
        )


def manifest(folder):
    old = json.loads((OLD / "manifest.json").read_text())
    require(
        digest(old)
        == "ce6d9b8a8842e30cf5dff75dba94bf7c7d0e09f14cfd5ea6c69bc4a7b953cde8"
    )
    cases = design()
    checks = {}
    for c in cases:
        _, e = prepare(folder / c["case_id"], c)
        s = e.state
        require(
            len(s.social.pending) == 2
            and not s.social.meetings
            and not s.social.cooldown
            and not any(v.holders for v in s.resources.values())
            and all(
                s.position(a).location_id == "LIVING_ROOM"
                and s.routines[a].activity.interruptible
                for a in (A, B, C)
            )
        )
        r = preview(e)
        mapping, detail, common, field = check(c, r)
        q = quote(r.body)
        refs = [
            x["case_id"]
            for x in old["cases"]
            if x["group"] == "E3" and x["quote"]["sha256"] == q["sha256"]
        ]
        if c["history"]:
            require(len(refs) == (2 if c["history"] == "H0" else 1))
            require(
                any(
                    x["case_id"] in refs
                    and (not c["focus"] or x["focus"] == c["focus"])
                    and x["first"] == c["first"]
                    and x["history"] == c["history"]
                    for x in old["cases"]
                )
            )
        c.update(
            quote=q,
            model_parameters=old["model_parameters"],
            cost=q["estimated_cost"],
            context=r.context,
            engine_context=r.view.semantic,
            mapping=mapping,
            original_stimuli=refs,
            order=[REF[o["peer"]] for _, o in detail["options"]],
            accept_ids=[i for i, _ in detail["options"]],
        )
        block = checks.setdefault(
            c["block"], {"common": common, "only_difference": field, "cases": {}}
        )
        require(block["common"] == common)
        block["cases"][c["case_id"]] = dict(raw=q["sha256"], **detail)
    validate(cases)
    return {
        "version": SCOPE,
        "target": TARGET,
        "attempts": 100,
        "hard_bound": None,
        "seed": 1,
        "schedule_seed": 3302,
        "engine_digest": digest(
            {p.name: p.read_text() for p in sorted(Path(__file__).parent.glob("*.py"))}
        ),
        "model": ds.MODEL,
        "contract": ds.CONTRACT,
        "prompt": ds.PROMPT,
        "model_parameters": old["model_parameters"],
        "sampling": "供应商默认，省略 temperature/top_p/seed",
        "rates": RATES,
        "rate_version": VERSION,
        "checked": CHECKED,
        "analysis": "采纳回放一致，缺失排除。E5 三类 D。E7 四层等权配对 H1−H0 主，H2−H0、H1−H2 次，E5 替代敏感性。E6 完整块文字高低差减数值高低差。E8 完整块固定另一因素比较 A02 接受差。",
        "stop": "整块不足、超限、冻结、请求变化、通信、回执、采纳或回放异常即停，不续跑。",
        "cases": cases,
        "total": sum(c["cost"] for c in cases),
        "checks": digest(checks),
    }, checks
