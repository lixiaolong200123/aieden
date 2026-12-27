"""Single-use independent runs, sharing the original project lock and dispatcher."""

import json
import os
from contextlib import closing
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from .. import deepseek, pilot_local
from ..core import Conflict
from ..p33_budget import readonly
from ..p33br_audit import DB, protect
from ..p33br_budget import append, today
from ..p34a2_budget import read
from ..p34a2_run import ledger
from ..p34a3.history import archive, verify_db
from ..p34a_budget import Dynamic, Policy, neutral
from ..p34a_route import ROOT
from ..p34a_run import save
from ..p34b1.run import runtime
from ..p34b2.run import money
from ..p34b2a import experiment as base
from ..pilot import require
from ..projection import digest
from .analysis import answer, paired, trajectory
from .budget import (
    FROZEN,
    STRATEGY,
    VERSION,
    Adapter,
    audit,
    frozen,
    settle,
    validate_quote,
)
from .diagnose import ORDER, plan
from .history import SCRIPTS, SEAL, inventory, sources
from .people import Observed

CAP = {"A": [18, 60000], "B": [24, 90000]}


def root(part):
    require(part in CAP)
    return pilot_local.directory().with_name(".eden-" + VERSION + "-" + part)


def terms():
    paths = [
        *Path(__file__).parent.glob("*.py"),
        *(ROOT / "scripts" / k for k in SCRIPTS),
    ]
    return {
        "version": VERSION,
        "source": digest({p.name: p.read_text() for p in paths}),
        "base": base.terms(),
        "endpoint": deepseek.URL,
        "seed": 34024,
        "order": ORDER,
        "caps": CAP,
        "shared": [42, 150000],
        "project": 1000000,
        "branch": "1135/G1/M/1155-1860",
        "strategy": STRATEGY,
        "ordered_bodies": FROZEN,
    }


def manifest(part, data, mock):
    record, cps, h, nodes, report = data
    run = "mock" if mock else digest([VERSION, today(), part, h.get("seal", None)])
    return {
        "part": part,
        "prior": [0, 0],
        "run": run,
        "date": today(),
        "mock": mock,
        "history": h,
        "terms": terms(),
        "inputs": digest([record, cps, report]),
        "plan": [x for x, _ in plan(nodes, run)],
    }


def preflight(m):
    part = m["part"]
    h = m["history"]
    require(
        part in CAP
        and m["date"] == today()
        and m["terms"] == terms()
        and h["available"] >= 150000
        and 0 <= m["prior"][0] <= 42 - CAP[part][0]
        and 0 <= m["prior"][1] <= 150000 - CAP[part][1]
        and h["project"] + h["available"] <= 1000000
    )
    require(len(m["plan"]) == 18 and len({r["execution"] for r in m["plan"]}) == 18)
    for row in m["plan"]:
        validate_quote(row["quote"])
    if not m["mock"]:
        require(h.get("seal") == SEAL and frozen(m["plan"]) == FROZEN)
    # Never add future quotes to the current hold.
    if part == "A":
        require(m["plan"][0]["quote"]["estimated_cost"] <= CAP["A"][1])


def policy(part, mock):
    n, limit = CAP[part]
    return Policy(mock, VERSION + "/" + part, limit, n)


class Stage(Dynamic):
    def __init__(self, f, m, stable):
        self.m = m
        self.gap = None
        super().__init__(f / DB, approval=None if m["mock"] else m, authority=stable)

        with self.write():
            self.db.execute(
                "CREATE TABLE all_miss(attempt TEXT PRIMARY KEY REFERENCES charges(attempt))"
            )

            self.db.execute(
                "CREATE TABLE invalid_picks(attempt TEXT PRIMARY KEY REFERENCES charges(attempt))"
            )
            self.db.execute(
                "CREATE TABLE settlements(attempt TEXT PRIMARY KEY REFERENCES charges(attempt), period TEXT, usage_cost INTEGER, reserve_minus_cost INTEGER)"
            )

    def event(self, key, state):
        super().event(key, state)
        if state == "estimated":
            settle(self.db, key)

    def _hold(self, key, bound, output, metadata, now):
        metadata["strategy"] = STRATEGY
        super()._hold(key, bound, output, metadata, now)

    def directory(self, approval):
        return root(approval["part"])

    def policy_for(self, synthetic):
        return policy(self.m["part"], synthetic)

    def verified_terms(self):
        return self.m["date"] == today() and self.m["terms"] == terms()

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        r = super().report(required, now, slots=slots, exclude=exclude)
        calls, cost = self.m["prior"]
        if calls + r["attempts"] + slots > 42 or cost + r["used"] + required > min(
            150000, self.m["history"]["available"]
        ):
            r["block_reasons"].append("共享余额不足")
            r["blocked"] = True
        if slots and r["blocked"]:
            self.gap = {"need": [slots, required], "reasons": r["block_reasons"]}
        return r

    def reserve_batch(self, rows, current):
        for row in rows:
            validate_quote(row["quote"])
        if self.m["part"] == "A":
            prior = list(
                self.db.execute(
                    "SELECT attempt,valid,status FROM charges ORDER BY rowid"
                )
            )
            i = len(prior)
            require(
                i < 18
                and rows == [self.m["plan"][i]]
                and all(
                    r["valid"]
                    and r["status"] == "estimated"
                    and r["attempt"] == self.m["plan"][j]["execution"]
                    for j, r in enumerate(prior)
                )
            )
        super().reserve_batch(rows, current)


def probe(f, nodes, adapter):
    stage = adapter.stage
    actions = []
    stop = "完整配对"
    save(
        f / "checkpoint.json",
        {"actions": actions, "binding": digest([stage.m, actions])},
    )
    try:
        for row, r in plan(nodes, stage.m["run"]):
            try:
                stage.reserve_batch([row], lambda: True)
            except Conflict:
                if (
                    not stage.gap
                    or stage.batch
                    or set(stage.gap["reasons"])
                    - {"experiment", "experiment_attempts", "共享余额不足"}
                ):
                    raise
                stop = "逐笔余额不足，未完成"
                break
            action = adapter.choose(r)
            answer(nodes, row, r, action)
            with stage.adoption([r.execution]):
                actions.append(action)
                save(
                    f / "checkpoint.json",
                    {"actions": actions, "binding": digest([stage.m, actions])},
                )
            stage.batch = {}
        with stage.write():
            stage.event("run", stop)
        return {"stop": stop, "gap": stage.gap, "bills": ledger(stage.db)}
    except BaseException:
        stage.abort()
        raise


def branch(path, m, record):
    with patch.object(base, "Day", partial(Observed, mode="M")):
        return base.fork(path, record, m, "G1")


def fresh(f):
    return not any(os.path.lexists(p) for p in (f, f.with_suffix(".consumed")))


def authorize(m, unchanged):
    require(not m["mock"] and pilot_local.terminal() and unchanged())
    print(
        "核对官网版本、权限、生效时间、计费范围及所有账户限制。不确定请退出。仅发送虚构个人输入与候选。"
    )
    print(*m["terms"]["base"]["evidence"], sep="\n")
    require(
        input("别名 版本 峰值命中 未命中 输出 空闲命中 未命中 输出元每百万 > ").split()
        == [
            "deepseek-flash",
            "DeepSeek-V4.1-Flash-1214",
            "0.04",
            "2",
            "8",
            "0.02",
            "1",
            "4",
        ]
    )
    n, limit = CAP[m["part"]]
    print(
        "外发虚构居民的个人投影、候选、合法人物资料和五维状态。确认未使用在聊天中出现过的密钥。"
    )
    phrase = f"本人已核实价格参数权限及新密钥，授权 {m['part']} 最多{n}次 {limit}微元 {digest(m)}"
    print(phrase)
    require(input("> ") == phrase and unchanged())
    return pilot_local.read_credential()


def uncached_fixture(request):
    """Fixed synthetic usage for the complete no-cache rehearsal, no change to holds."""
    packet = neutral(request).json()
    packet["usage"].update(
        prompt_tokens=1000, prompt_cache_miss_tokens=1000, total_tokens=1005
    )
    return httpx.Response(200, json=packet)


def execute(f, m, data, *, lock=None, handler=uncached_fixture):
    preflight(m)
    mock = m["mock"]
    require(fresh(f))
    record, cps, h, nodes, report = data
    require(
        m["history"] == h
        and m["inputs"] == digest([record, cps, report])
        and m["plan"] == [x for x, _ in plan(nodes, m["run"])]
    )
    marker = f.with_suffix(".consumed")

    def unchanged():
        return (
            lock
            and not lock.closed
            and pilot_local.terminal()
            and sources()
            and inventory(f.parent) == SEAL
            and m["terms"] == terms()
            and m["date"] == today()
        )

    def stable(preflight=False):
        for p in [f, marker, f / "manifest.json"] + ([] if preflight else [f / DB]):
            protect(p, False)
        return (
            unchanged() and read(marker) == digest(m) and read(f / "manifest.json") == m
        )

    secret = None
    if not mock:
        require(f == root(m["part"]) and unchanged())
        peer = root("B" if m["part"] == "A" else "A")
        if fresh(peer):
            require(m["prior"] == [0, 0])
        else:
            prior = replay(peer, data, False)
            require(
                prior["stop"] in ("完整配对", "完整晚间")
                and m["prior"]
                == [prior["cost"]["attempts"], prior["cost"]["estimated"]]
            )
        print(
            "工程估算无法保证实际计费上限。每笔按最终 UTF-8 字节数 × 2 + 1024 估算输入，全未命中、峰价、输出 256。"
        )
        print(
            VERSION,
            digest(m),
            "历史估算",
            h["project"],
            "A 单笔预留范围",
            report["individual_range"],
            "微元",
        )
        secret = authorize(m, unchanged)
        require(unchanged())
    append(marker, digest(m))
    f.mkdir(mode=0o700)
    append(f / "manifest.json", m)
    stage = Stage(f, m, stable)
    with closing(stage.db), runtime(), TemporaryDirectory() as tmp:
        adapter = Adapter(stage, secret, handler=handler)
        try:
            if m["part"] == "A":
                bundle = probe(f, nodes, adapter)
            else:
                d = branch(f / "world", m, record)
                shadow = branch(Path(tmp) / "shadow", m, record)
                bundle = base.advance(f, d, shadow, adapter)
            require(not mock or not adapter.outbound)
            bundle["accounting"] = digest(audit(stage.db, m, stage.policy, stage.scope))
            append(f / "bundle.json", bundle)
            append(f / "sealed.json", digest([m, read(f / "checkpoint.json"), bundle]))
        finally:
            adapter.secret = None


def replay(f, data, mock):
    record, cps, h, nodes, report = data
    m = read(f / "manifest.json")
    require(
        m["mock"] is mock
        and (mock or f == root(m["part"]))
        and read(f.with_suffix(".consumed")) == digest(m)
        and m["terms"] == terms()
        and m["history"] == h
        and m["inputs"] == digest([record, cps, report])
    )
    if not mock:
        require(frozen(m["plan"]) == FROZEN and h.get("seal") == SEAL)
    requests = list(plan(nodes, m["run"]))
    require(m["plan"] == [x for x, _ in requests])
    with closing(readonly(f / DB)) as db:
        scope = db.execute("SELECT scope FROM authorization").fetchone()[0]
        details = audit(db, m, policy(m["part"], mock), scope)
        bills = ledger(db)
    require(mock or scope == digest(m))
    cp = read(f / "checkpoint.json")
    sealed = (f / "sealed.json").exists()
    if sealed:
        b = read(f / "bundle.json")
        require(
            read(f / "sealed.json") == digest([m, cp, b])
            and b["bills"] == bills
            and b["accounting"] == digest(details)
        )
        verify_db(f, scope, policy(m["part"], mock), bills, b["stop"], m["date"])
    if m["part"] == "A":
        require(cp["binding"] == digest([m, cp["actions"]]))
        cp = cp["actions"]
        require(len(cp) <= 18)
        if sealed:
            require(
                (len(cp) == 18 and b["stop"] == "完整配对")
                or (
                    len(cp) < 18
                    and b["stop"] == "逐笔余额不足，未完成"
                    and sum(v["cost"] for v in bills.values())
                    + m["plan"][len(cp)]["quote"]["estimated_cost"]
                    > CAP["A"][1]
                )
            )
        rows = m["plan"][: len(cp)]
        results = {
            (row["minute"], row["cell"]): answer(nodes, row, r, action)
            for (row, r), action in zip(requests, cp)
        }
        invalid = None
        if len(cp) < 18 and details and details[-1].get("reason") == "invalid_pick":
            x = m["plan"][len(cp)]
            invalid = (x["minute"], x["cell"])
        analysis = paired(report, results, invalid)
    else:
        with TemporaryDirectory() as tmp, runtime():
            d = Observed.restore(Path(tmp), cp)
            require(cp["scope"] == digest([m["run"], "G1"]) and cp["level"] == 2)
            with TemporaryDirectory() as prefix_tmp:
                prefix = branch(Path(prefix_tmp) / "start", m, record)
                require(
                    prefix.decisions == d.decisions[: len(prefix.decisions)]
                    and prefix.points == d.points[: len(prefix.points)]
                    and prefix.checkpoint()["ids"] == cp["ids"]
                    and cp["branch"] == cp["scope"][:16]
                )
            if sealed:
                require(
                    archive(f, None, False) == b["archive"]
                    and d.g.trace == b["trace"]
                    and d.events == b["events"]
                    and d.windows == b["windows"]
                    and base.metrics(d) == b["report"]
                )
            rows = [
                x for x in d.decisions if x["minute"] >= 1155 and x["route"] == "social"
            ]
            analysis = trajectory(d, cps[1])
            if d.e._state.current_time > 1155:
                old = base.Day.reopen(Path(tmp) / "historical", cps[1])
                analysis["historical_pairs"] = base.metrics(
                    old, end=d.e._state.current_time
                )["居民对"]
    if sealed:
        require(set(bills) == {x["execution"] for x in rows})
    for row in rows:
        bill = bills[row["execution"]]
        meta = json.loads(bill["metadata"])
        require(
            bill["valid"]
            and all(
                row[k] == meta[k]
                for k in ("actor", "minute", "context", "logical", "execution", "quote")
            )
        )
    usage = money(bills)
    require(usage["attempts"] <= CAP[m["part"]][0])
    usage["time_rate_estimate"] = sum(x.get("rate_cost", 0) for x in details)
    usage["over_budget"] = max(
        0, usage["estimated"] + usage["unknown"] + usage["held"] - CAP[m["part"]][1]
    )
    if sealed:
        require(not usage["over_budget"])
    return {
        "part": m["part"],
        "mock": mock,
        "stop": b["stop"] if sealed else "故障冻结，仅核验已提交前缀",
        "cost": usage,
        "details": details,
        "strategy": STRATEGY,
        "analysis": analysis,
    }
