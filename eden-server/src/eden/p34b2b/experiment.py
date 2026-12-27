"""Single-use independent runs, sharing the original project lock and dispatcher."""

import json
import os
from contextlib import closing
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from .. import deepseek, pilot_local
from ..p33_budget import readonly
from ..p33br_audit import DB, protect, receipts
from ..p33br_budget import append, today
from ..p34a2_budget import read
from ..p34a2_run import ledger
from ..p34a3.history import archive, verify_db
from ..p34a_budget import Adapter, Dynamic, Policy
from ..p34a_route import ROOT
from ..p34a_run import save
from ..p34b1.run import runtime
from ..p34b2.run import money
from ..p34b2.validation import cached
from ..p34b2a import experiment as base
from ..pilot import require
from ..projection import digest
from .analysis import answer, paired, trajectory
from .diagnose import ORDER, plan
from .history import SCRIPTS, SEAL, inventory, sources
from .people import VERSION, Observed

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
        "bound": deepseek.trusted_bound(),
    }


def manifest(part, data, mock):
    record, cps, h, nodes, report = data
    run = "mock" if mock else uuid4().hex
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
    if part == "A":
        require(len(m["plan"]) == 18 and len({r["execution"] for r in m["plan"]}) == 18)
        # In-memory fixture always returns 1500 cached input tokens. Still
        # allow all 256 output tokens in the mock group check.
        total = sum(
            60 + 256 * 8 if m["mock"] else x["quote"]["estimated_cost"]
            for x in m["plan"]
        )
        require(total <= CAP[part][1])
    if not m["mock"]:
        require(
            h.get("seal") == SEAL
            and deepseek.trusted_bound() is not None
            and all(
                x["quote"]["verified_upper_bound"] is not None
                and type(x["quote"]["verified_upper_bound"]) is int
                and 0
                < x["quote"]["verified_upper_bound"]
                <= x["quote"]["input_estimate"]
                for x in m["plan"]
            )
        )


def policy(part, mock):
    n, limit = CAP[part]
    return Policy(mock, VERSION + "/" + part, limit, n)


class Stage(Dynamic):
    def __init__(self, f, m, stable):
        self.m = m
        self.gap = None
        super().__init__(f / DB, approval=None if m["mock"] else m, authority=stable)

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
        if self.m["part"] == "A":
            i = self.db.execute("SELECT count(*) FROM charges").fetchone()[0]
            require(rows == [self.m["plan"][i]])
        if not self.m["mock"]:
            require(
                all(
                    type(r["quote"]["verified_upper_bound"]) is int
                    and 0
                    < r["quote"]["verified_upper_bound"]
                    <= r["quote"]["input_estimate"]
                    for r in rows
                )
            )
        super().reserve_batch(rows, current)


def probe(f, nodes, adapter):
    stage = adapter.stage
    actions = []
    save(
        f / "checkpoint.json",
        {"actions": actions, "binding": digest([stage.m, actions])},
    )
    try:
        for row, r in plan(nodes, stage.m["run"]):
            stage.reserve_batch([row], lambda: True)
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
            stage.event("run", "完整配对")
        return {"stop": "完整配对", "bills": ledger(stage.db)}
    except BaseException:
        stage.abort()
        raise


def branch(path, m, record):
    with patch.object(base, "Day", partial(Observed, mode="M")):
        return base.fork(path, record, m, "G1")


def fresh(f):
    return not any(os.path.lexists(p) for p in (f, f.with_suffix(".consumed")))


def execute(f, m, data, *, lock=None, handler=cached):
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
        print(
            "核对官网版本、权限、生效时间、计费范围及所有账户限制。不确定请退出。仅发送虚构个人输入与候选。"
        )
        print(*m["terms"]["base"]["evidence"], sep="\n")
        require(
            input("别名 版本 峰值命中 未命中 输出元每百万 > ").split()
            == ["deepseek-flash", "DeepSeek-V4.1-Flash-1214", "0.04", "2", "8"]
        )
        n, limit = CAP[m["part"]]
        print(
            "外发虚构居民的个人投影、候选、合法人物资料和五维状态。确认未使用在聊天中出现过的密钥。"
        )
        phrase = f"本人已核实价格参数权限及新密钥，授权 {m['part']} 最多{n}次 {limit}微元 {digest(m)}"
        print(phrase)
        require(input("> ") == phrase and unchanged())
        secret = pilot_local.read_credential()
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
    requests = list(plan(nodes, m["run"]))
    require(m["plan"] == [x for x, _ in requests])
    with closing(readonly(f / DB)) as db:
        scope = db.execute("SELECT scope FROM authorization").fetchone()[0]
        receipts(db)
        bills = ledger(db)
    require(mock or scope == digest(m))
    cp = read(f / "checkpoint.json")
    sealed = (f / "sealed.json").exists()
    if sealed:
        b = read(f / "bundle.json")
        require(read(f / "sealed.json") == digest([m, cp, b]) and b["bills"] == bills)
        verify_db(f, scope, policy(m["part"], mock), bills, b["stop"], m["date"])
    if m["part"] == "A":
        require(cp["binding"] == digest([m, cp["actions"]]))
        cp = cp["actions"]
        require(len(cp) <= 18 and (not sealed or len(cp) == 18))
        rows = m["plan"][: len(cp)]
        results = {
            (row["minute"], row["cell"]): answer(nodes, row, r, action)
            for (row, r), action in zip(requests, cp)
        }
        invalid = None
        if len(cp) < 18:
            x = m["plan"][len(cp)]
            bill = bills.get(x["execution"], {})
            if bill.get("reason") == "http_200" and not bill.get("valid"):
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
    require(
        usage["attempts"] <= CAP[m["part"]][0]
        and usage["estimated"] + usage["unknown"] + usage["held"] <= CAP[m["part"]][1]
    )
    return {
        "part": m["part"],
        "mock": mock,
        "stop": b["stop"] if sealed else "故障冻结，仅核验已提交前缀",
        "cost": money(bills),
        "analysis": analysis,
    }
