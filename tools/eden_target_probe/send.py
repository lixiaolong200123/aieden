"""Single fixed probe. No world, retry, resume or user-provided request."""

import os
from contextlib import closing
from hashlib import sha256

from eden import deepseek, pilot_local
from eden.p33_budget import readonly
from eden.p33br_audit import DB, protect
from eden.p33br_budget import append, today
from eden.p34a_budget import Policy
from eden.p34b2b.budget import STRATEGY, audit
from eden.p34b2b.experiment import Adapter, Stage, fresh, uncached_fixture
from eden.p34b2b.history import STAGES, sources
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.history import ROOT, read, root, seals

from .freeze import SEAL, SEED, VERSION, Ledger, fingerprint, schedule

ALLOW = "93d58aeb2d8bb01558c4f6ecc864016dc5acc6f56d668946716d9ced1c7aa11f"
SERVICE = "DeepSeek-V4.1-Flash-1214"
LIMIT = 40000


def directory():
    return root("A").with_name(".eden-" + VERSION + "-A")


def source():
    files = {}
    for name in (
        "tools/eden_target_probe",
        "tools/eden_talk_opportunity",
        "tools/eden_encounter_audit",
        "eden-server/src/eden",
        "eden-server/tests",
        "configs",
        "shared",
    ):
        for p in sorted((ROOT / name).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.name != ".DS_Store":
                require(not p.is_symlink())
                files[str(p.relative_to(ROOT))] = sha256(p.read_bytes()).hexdigest()
    return digest(files)


def manifest(samples, mock):
    plan = [row for row, _ in schedule(samples)]
    require(len(plan) in (3, 6) and len({r["execution"] for r in plan}) == len(plan))
    if not mock:
        require(fingerprint(samples) == ALLOW)
    return {
        "part": "A",
        "version": VERSION,
        "count": Ledger.version,
        "date": today(),
        "mock": mock,
        "source": source(),
        "seal": SEAL,
        "evidence": digest(
            [
                read(ROOT / "reports" / name / "summary.json")
                for name in ("p34b2c1", "p34b2c2")
            ]
        ),
        "seed": SEED,
        "plan": plan,
        "terms": {
            "endpoint": deepseek.URL,
            "model": deepseek.MODEL,
            "service": SERVICE,
            "contract": deepseek.CONTRACT,
            "connect": 4,
            "total": 60,
            "retries": 0,
            "limit": LIMIT,
            "calls": len(plan),
            "pricing": {k: v for k, v in STRATEGY.items() if k not in ("scope", "B")},
            "scope": VERSION,
            "project": 1000000,
            "daily": 1000000,
        },
        "history": {"project": 261277, "available": 738723},
        "prior": [0, 0],
    }


def policy(m):
    return Policy(m["mock"], VERSION + "/A", LIMIT, len(m["plan"]))


class ProbeStage(Stage):
    def directory(self, approval):
        return directory()

    def policy_for(self, synthetic):
        require(self.m["mock"] is synthetic)
        return policy(self.m)

    def verified_terms(self):
        return (
            self.m["date"] == today()
            and self.m["source"] == source()
            and digest(self.m["plan"]) == ALLOW
        )

    def reserve_batch(self, rows, current):
        # Prior Stage enforces serial settled prefix and exact next row.
        require(
            len(rows) == 1
            and len(self.m["plan"])
            > self.db.execute("SELECT count(*) FROM charges").fetchone()[0]
        )
        super().reserve_batch(rows, current)


def verified(m, samples):
    f = directory()
    allowed = {".eden-" + k for k in STAGES} | {root(k).name for k in "AB"} | {f.name}
    require(
        all(
            p.name.removesuffix(".initialized").removesuffix(".consumed") in allowed
            for p in f.parent.glob(".eden-*")
        )
    )
    for k in "AB":
        base = root(k)
        for p in [base, base.with_suffix(".consumed"), *base.rglob("*")]:
            protect(p, False)
    report = read(ROOT / "reports/p34b2c3/summary.json")
    return (
        report["acceptance"]["passed"]
        and report["acceptance"]["source"] == m["source"]
        and report["design"]["digest"] == ALLOW
        and sources()
        and seals() == SEAL
        and m == manifest(samples, False)
    )


def authorize(m, unchanged):
    require(pilot_local.terminal() and unchanged())
    print(VERSION, SERVICE, deepseek.URL, digest(m))
    print(
        "仅 A 周言 1219，发送个人经历、活动、五维状态及原菜单。G1 2555 字节，B 2793 字节，个人上下文不同。1 继续独处，2 向陈浩交谈。不执行。"
    )
    print(
        "顺序",
        [r["label"] for r in m["plan"]],
        "非思考 JSON pick-v1 默认采样，输出 256，连接 4 秒，总计 60 秒，零重试。",
    )
    print(
        "历史 261277 微元。逐笔按字节×2+1024 全未命中峰价预留，最高 15268，流转 88752。工程估算无法保证实际账单硬上限。异常立即冻结。"
    )
    print(
        "请核对官方端点、协议、版本、价格、用量、账户权限和限额。仅用未在聊天中出现的新密钥。"
    )
    print(
        "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/",
        "https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/",
    )
    require(
        input(
            "别名 版本 峰价命中 未命中 输出 空闲命中 未命中 输出（元/百万）> "
        ).split()
        == ["deepseek-flash", SERVICE, "0.04", "2", "8", "0.02", "1", "4"]
    )
    phrase = f"本人已核实上述条件及新密钥，授权 A 最多{len(m['plan'])}次 {LIMIT}微元 {digest(m)}"
    print(phrase)
    require(input("> ") == phrase and unchanged())
    return pilot_local.read_credential()


def execute(f, samples, m, *, lock=None, handler=uncached_fixture):
    mock = m["mock"]
    marker = f.with_suffix(".consumed")
    require(fresh(f) and m == manifest(samples, mock))

    def unchanged():
        return (
            lock
            and not lock.closed
            and pilot_local.terminal()
            and not os.getenv("SSLKEYLOGFILE")
            and verified(m, samples)
        )

    def stable(preflight=False):
        for p in [f, marker, f / "manifest.json"] + ([] if preflight else [f / DB]):
            protect(p, False)
        return (
            unchanged() and read(marker) == digest(m) and read(f / "manifest.json") == m
        )

    secret = None
    if not mock:
        require(f == directory() and handler is uncached_fixture)
        secret = authorize(m, unchanged)
        require(unchanged())
    append(marker, digest(m))
    f.mkdir(mode=0o700)
    append(f / "manifest.json", m)
    stage = ProbeStage(f, m, stable)
    with closing(stage.db) as db:
        with stage.write():
            db.execute(
                "CREATE TABLE picks(attempt TEXT PRIMARY KEY REFERENCES charges(attempt),pick INTEGER, binding TEXT)"
            )
        adapter = Adapter(stage, secret, handler=handler)
        try:
            for row, r in schedule(samples):
                stage.reserve_batch([row], lambda: True)
                action = adapter.choose(r)
                pick = r.shuffle["picks"][action["pick"] - 1]
                require(r.original(r.execution, pick) == action)
                with stage.adoption([r.execution]):
                    db.execute(
                        "INSERT INTO picks VALUES(?,?,?)",
                        (r.execution, pick, digest([m, row, pick])),
                    )
                stage.batch = {}
            with stage.write():
                stage.event("run", "complete")
            require(not mock or not adapter.outbound)
            append(f / "sealed.json", digest([m, records(db, m)]))
        except BaseException:
            stage.abort()
            raise
        finally:
            adapter.secret = None


def records(db, m):
    scope = db.execute("SELECT scope FROM authorization").fetchone()[0]
    require(m["mock"] or scope == digest(m))
    details = audit(db, m, policy(m), scope)
    charges = [dict(x) for x in db.execute("SELECT * FROM charges ORDER BY rowid")]
    events = [list(x) for x in db.execute("SELECT * FROM transitions ORDER BY rowid")]
    picks = [list(x) for x in db.execute("SELECT * FROM picks ORDER BY rowid")]
    require(
        len(picks) <= len(charges) <= len(m["plan"]) and len(charges) - len(picks) <= 1
    )
    for i, (key, pick, binding) in enumerate(picks):
        row = m["plan"][i]
        require(
            key == row["execution"]
            and charges[i]["valid"]
            and binding == digest([m, row, pick])
            and pick in [x[0] for x in row["menu"]]
        )
    return details, charges, events, picks


def replay(f, samples, mock):
    if not mock:
        require(f == directory())
    m = read(f / "manifest.json")
    require(
        m == dict(manifest(samples, mock), date=m["date"])
        and read(f.with_suffix(".consumed")) == digest(m)
    )
    with closing(readonly(f / DB)) as db:
        data = records(db, m)
    details, charges, events, picks = data
    complete = (f / "sealed.json").exists()
    if complete:
        require(
            read(f / "sealed.json") == digest([m, data])
            and len(picks) == len(m["plan"])
            and events[-1][:2] == ["run", "complete"]
        )
    sent = sum(x[1] == "sent" for x in events)
    require(sent == sum(r["status"] not in ("unsent", "reserved") for r in charges))
    peak = sum(x["cost"] or 0 for x in charges)
    held = sum(x["reserved"] for x in charges if x["cost"] is None)
    contexts = {}
    sequence = []
    for i, row in enumerate(m["plan"]):
        name = row["label"]
        x = contexts.setdefault(
            name,
            {"valid": 0, "talk": 0, "keep": 0, "other": 0, "invalid": 0, "missing": 0},
        )
        x.setdefault("peak", 0)
        x.setdefault("pending", 0)
        if i < len(charges):
            x["peak"] += charges[i]["cost"] or 0
            if charges[i]["cost"] is None:
                x["pending"] += charges[i]["reserved"]
        if i < len(picks):
            pick = picks[i][1]
            action = next(v[1] for v in row["menu"] if v[0] == pick)
            x["valid"] += 1
            x[{"talk": "talk", "continue": "keep"}.get(action, "other")] += 1
        else:
            pick = None
            action = (
                "invalid"
                if any(
                    v["index"] == i + 1 and v.get("reason") == "invalid_pick"
                    for v in details
                )
                else "missing"
            )
            x[action] += 1
        sequence.append([name, pick, action])
    for x in contexts.values():
        x["talk_rate"] = f"{x['talk']}/{x['valid']}" if x["valid"] else "N/A"
    advice = "先审计，B 锁定"
    if complete:
        advice = "先审查菜单成本、活动可中断性与候选信息"
        if any(x["talk"] for x in contexts.values()):
            advice = "仅建议评估 B 固定前缀单分支，须另审另授权"
            if "B" in contexts and not contexts["B"]["talk"]:
                advice += "。仅 G1 出现 talk，B 复现不确定"
    return {
        "mock": mock,
        "complete": complete,
        "dispatches": sent,
        "peak": peak,
        "pending": held,
        "unknown_hold": sum(
            x["reserved"] for x in charges if x["status"] in ("sent", "unknown")
        ),
        "unsent_hold": sum(x["reserved"] for x in charges if x["status"] == "reserved"),
        "over_budget": max(0, peak + held - LIMIT),
        "remaining": 738723 - peak - held,
        "time_estimate": sum(x.get("rate_cost", 0) for x in details),
        "all_miss_fallback": sum(x.get("assume_all_miss", False) for x in details),
        "supplier_verified": False,
        "contexts": contexts,
        "sequence": sequence,
        "recommendation": advice,
    }
