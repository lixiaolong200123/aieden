"""Isolated, matched worlds. Only the two accept rows can move on the wire."""

import json
from dataclasses import replace
from pathlib import Path
from random import Random
from unittest.mock import patch

from . import deepseek as ds
from .config import LLM, Config, load
from .decisions import MockDecider, reference
from .engine import Engine
from .gateway import Gateway
from .memory import compact
from .models import Item
from .pilot import offline, require
from .projection import digest
from .scenario import ReadingPlanner
from .smoke import A, B, C, trace

REF = {reference(A, p): p for p in (B, C)}
ROOT = Path(__file__).resolve().parents[3]


def design():
    rng = Random(1)
    cases = []
    for g, blocks in [
        ("E3", [(p, i) for p in (B, C) for i in (1, 2)]),
        ("E1", [0, 1]),
        ("E2", [0, 1]),
        ("E4", [0, 1]),
    ]:
        rng.shuffle(blocks)
        for j, b in enumerate(blocks):
            block = f"{g}-{j + 1}"
            focus = None
            first = B
            acts = {B: "read", C: "read"}
            if g == "E3":
                focus, pos = b
                first = focus if pos == 1 else (C if focus == B else B)
                levels = ["H0", "H1", "H2"]
                levels = levels[j % 3 :] + levels[: j % 3]
            else:
                if g != "E4":
                    acts[[B, C][b]] = "walk"
                first = [B, C][b]
                levels = {"E1": [B, C], "E2": [0.2, 0.8], "E4": [1, 2]}[g]
                if j and g != "E4":
                    levels.reverse()
            for v in levels:
                cases.append(
                    {
                        "case_id": f"{block}-{v}",
                        "group": g,
                        "block": block,
                        "sequence": len(cases) + 1,
                        "seed": 1,
                        "minute": 506
                        if g == "E3"
                        else 551
                        if g == "E4" and v == 2
                        else 422,
                        "focus": focus,
                        "activities": acts,
                        "first": v if g == "E1" else first,
                        "extraversion": v if g == "E2" else None,
                        "history": v if g == "E3" else None,
                        "trajectory": block if g == "E4" else None,
                        "round": v if g == "E4" else None,
                    }
                )
    return cases


def show(body, first):
    data = json.loads(body["messages"][1]["content"])
    rows = data["options"]["accept"]
    require(len(rows) == 2 and {x["peer"] for _, x in rows} == set(REF))
    if REF[rows[0][1]["peer"]] != first:
        rows.reverse()
    return {
        **body,
        "messages": [body["messages"][0], {"role": "user", "content": compact(data)}],
    }


class ExperimentGateway(Gateway):
    def prepare(self, s, a, c, *args):
        r = super().prepare(s, a, c, *args)
        if not r.body:
            return r
        body = show(r.body, self.first)
        return replace(r, body=body, context=digest([r.context, ds.metadata(body)]))


def engine(cfg, case):
    e = Engine(cfg)
    g = ExperimentGateway(e.store.path, cfg.llm)
    g.ledger.world = e.store
    g.first = case["first"]
    e.gateway = g
    return e


def prepare(folder, case):
    cfg = load(ROOT / "configs")
    cfg.database.path = str(folder / "world.sqlite3")
    cfg.residents = [p for p in cfg.residents if p.identity.resident_id in (A, B, C)]
    cfg.rooms = [r for r in cfg.rooms if r.owner_id in (None, A, B, C)]
    cfg.simulation.population = 3
    cfg.simulation.seed = case["seed"]
    h = case["history"]
    second = case["trajectory"]
    windows = [421, 505] if h else [421, 550] if second else [421]
    cfg.simulation.social.windows = windows
    if h or second:
        cfg.simulation.social.quotas[0] = 2
    cfg.residents[1].identity.name = cfg.residents[2].identity.name = "小宁"
    if case["extraversion"]:
        cfg.residents[0].personality.extraversion = case["extraversion"]
    cfg.llm = LLM(enabled=False, provider="mock", retries=0, concurrency=1)
    cfg = Config.model_validate(cfg.model_dump())
    e = engine(cfg, case)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        p.items[0].room = "LIVING_ROOM"

        def read(start, n, end=700, room="LIVING_ROOM"):
            return Item(goal="read", room=room, earliest=start, latest=end, duration=n)

        if h:
            p.items[:1] = [
                read(420, 2),
                read(423, 20, 444, "STUDY"),
                read(444, 60),
                read(505, 60),
            ]
        if second:
            p.items.insert(1, read(550, 60))
        return p

    def local(c):
        a, t = c.actor_id, c.minute

        def find(k, b=None, activity=None):
            return next(
                (
                    o
                    for o in c.options
                    if o.choice == k
                    and (not b or o.peer == reference(a, b))
                    and (not activity or o.activity == activity)
                ),
                None,
            )

        o = find("abandon") if "expired" in c.reasons else None
        if h and t == 421 and a == A and h != "H0":
            o = find("invite", case["focus"], "read")
        if h and t == 422 and a == case["focus"] and h != "H0":
            o = find("accept" if h == "H1" else "decline", A)
        if t in windows and not (h and t == 421) and a != A:
            o = find("invite", A, case["activities"][a])
        for k in ("go", "stay", "quiet", "continue", "wait"):
            o = o or find(k)
        if not o:
            return MockDecider().decide(c)
        return {"decision_id": c.decision_id, "option_id": o.option_id}

    e.planner.plan_day = plan
    e.decider.decide = local
    e.execute("create")
    e.execute("social")
    e.execute("advance", target=case["minute"] - 1)
    return cfg, e


def preview(e):
    class Captured(Exception):
        pass

    found = []

    def capture(s, c, k, r, *args):
        if r.body:
            found.append(r)
        raise Captured

    e.gateway.smoke_replay = True
    try:
        with patch.object(e.gateway, "invoke", capture):
            e.execute("step")
    except Captured:
        pass
    finally:
        e.gateway.smoke_replay = False
    (r,) = found
    return r


def data(r):
    return json.loads(r.body["messages"][1]["content"])


def replay(cfg, e, case, minutes):
    def deny(*args):
        raise AssertionError("provider")

    with offline():
        config = cfg.model_copy(deep=True)
        config.llm.provider = "replay"
        config.llm.source = e.state.run_id
        r = engine(config, case)
        r.planner.plan_day = r.decider.decide = deny
        r.execute("create")
        r.execute("social")
        for t in minutes:
            r.execute("advance", target=t - 1)
            r.gateway.smoke_replay = True
            r.execute("step")
            r.gateway.smoke_replay = False
        if e.state.current_time > minutes[-1]:
            r.execute("advance", target=e.state.current_time)
        expected = trace(e)
        require(expected == trace(r))
        return expected


def inspect(case, r):
    d = data(r)
    t = case["minute"]
    require(
        d["minute"] == t
        and not d["truncated"]
        and d["room"] == "LIVING_ROOM"
        and not any(k in compact(r.body) for k in (A, B, C, "BEDROOM_"))
    )
    rows = d["options"]["accept"]
    require(
        len(rows) == 2
        and {x["peer"] for _, x in rows} == set(REF)
        and REF[rows[0][1]["peer"]] == case["first"]
    )
    require(all(x["activity"] == case["activities"][REF[x["peer"]]] for _, x in rows))
    if case["group"] in ("E3", "E4"):
        require(
            rows[0][1].keys() == rows[1][1].keys()
            and all(
                rows[0][1][k] == rows[1][1][k]
                for k in rows[0][1]
                if k not in ("peer", "request")
            )
        )
    current = [x for x in d["episodes"] if x["minute"] == t - 1]
    require(
        len(current) == 2
        and {x["episode"] for x in current} == {x["request"] for _, x in rows}
    )
    old = [x for x in d["episodes"] if x not in current]
    h = case["history"]
    if h:
        peer = reference(A, case["focus"])
        require(
            all(
                x["peer"] == peer
                and x["role"] == "sender"
                and x["knowledge"] == "experience"
                and x["activity"] == "read"
                and x["place"] == "STUDY"
                for x in old
            )
        )
        require(
            [(x["kind"], x.get("outcome"), x["minute"], x.get("by")) for x in old]
            == {
                "H0": [],
                "H1": [("shared_activity", "completed", 444, None)],
                "H2": [
                    ("response", "declined", 422, "peer"),
                    ("invitation", None, 421, None),
                ],
            }[h]
        )
    if case["round"] == 2:
        require(old)
    if case["extraversion"]:
        require(d["self"]["personality"]["extraversion"] == case["extraversion"])
    return old


def normalized(case, r):
    old = inspect(case, r)
    d = data(r)
    if case["group"] == "E1":
        d["options"]["accept"].sort(key=lambda x: x[0])
    if case["group"] == "E2":
        del d["self"]["personality"]["extraversion"]
    if case["history"]:
        d["episodes"] = [x for x in d["episodes"] if x not in old]
    return digest(
        compact(
            {
                **r.body,
                "messages": [
                    r.body["messages"][0],
                    {"role": "user", "content": compact(d)},
                ],
            }
        )
    )


def branch(folder, case, pick):
    # Price each hypothetical continuation independently. No chosen branch is saved.
    _, e = prepare(folder, case)
    local = e.decider.decide

    def choose(c):
        if c.actor_id == A and c.minute == 422:
            return {
                "decision_id": c.decision_id,
                "option_id": c.options[pick - 1].option_id,
            }
        return local(c)

    e.decider.decide = choose
    e.execute("step")
    e.execute("advance", target=550)
    return preview(e)


def manifest(folder):
    from .flash_budget import RATES, VERSION
    from .pilot import CHECKED, quote

    cases = design()
    checks = {}
    seen = {}
    for i, c in enumerate(cases):
        key = c["case_id"]
        block = c["block"]
        if c["round"] == 2:
            prior = cases[i - 1]
            bounds = {}
            contexts = {}
            for n in range(1, prior["picks"] + 1):
                r = branch(folder / key / str(n), prior, n)
                inspect(c, r)
                contexts[str(n)] = r.context
                bounds[str(n)] = quote(r.body)["estimated_cost"]
            c.update(
                branch_costs=bounds,
                branch_contexts=contexts,
                order=prior["order"],
                personality=prior["personality"],
                quote=None,
                cost=max(bounds.values()),
                window=[550, 551],
            )
            checks[block]["branches"] = len(bounds)
            continue
        _, e = prepare(folder / key, c)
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
        q = quote(r.body)
        common = normalized(c, r)
        evidence = checks.setdefault(block, {"common": common, "cases": {}})
        require(common == evidence["common"])
        d = data(r)
        evidence["cases"][key] = {
            "raw": q["sha256"],
            "history": inspect(c, r),
            "truncated": d["truncated"],
            "state": d["state"],
            "remaining": d["remaining"],
            "options": d["options"]["accept"],
            "version": d["version"],
        }
        c.update(
            quote=q,
            cost=q["estimated_cost"],
            context=r.context,
            picks=len(r.view.ids),
            personality=d["self"]["personality"]["extraversion"],
            order=[REF[x["peer"]] for _, x in d["options"]["accept"]],
        )
        if c["history"] == "H0":
            c["duplicate_of"] = seen.get(q["sha256"])
            seen[q["sha256"]] = key
    require(len(seen) == 2 and len(cases) == 24)
    return {
        "version": "p33-v1",
        "engine_base": "48bd02dc51099e2f60c7133d74fc3f70cb73a052",
        "engine_digest": digest(
            {p.name: p.read_text() for p in sorted(Path(__file__).parent.glob("*.py"))}
        ),
        "temperature": "provider default",
        "decision_version": 1,
        "model_parameters": {
            "stream": False,
            "thinking": "disabled",
            "max_tokens": 256,
            "response_format": "json_object",
        },
        "seed": 1,
        "seed_rule": "固定场景种子等于总种子，块顺序使用 Random(1)",
        "refs": REF,
        "contract": ds.CONTRACT,
        "prompt": ds.PROMPT,
        "model": ds.MODEL,
        "rate_version": VERSION,
        "rates": RATES,
        "checked": CHECKED,
        "target": 300000,
        "attempts": 24,
        "hard_bound": None,
        "analysis": "E3 采纳后焦点接受率，完整配对 H1-H0/H2-H0/H1-H2；E1/E4 双接受比较对象；E2 高减低",
        "continuation": "同世界首轮任一合法 pick，自然推进，550 客厅双邀，551 同序决策，错过即缺失",
        "cases": cases,
        "total": sum(c["cost"] for c in cases),
        "checks": digest(checks),
    }, checks
