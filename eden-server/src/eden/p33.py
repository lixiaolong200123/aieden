"""Owner-only P3.3 terminal entry. No service route or automatic resume."""

import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock

import httpx

from . import pilot, pilot_local
from .p33_budget import Batch, Scope, legacy, readonly
from .p33_report import analyze, markdown, save
from .p33_run import account, run, sample
from .p33_scene import ROOT, manifest
from .pilot import offline, require
from .projection import digest

EVIDENCE = ROOT / "reports/p33"
PHRASE = "授权P3.3最多24次，接受0.30元估算目标、滚动预留、提前停止及可能超支风险"


def freeze(out, m, checks):
    for name, obj in [("manifest", m), ("pair_checks", checks)]:
        path = out / (name + ".json")
        with path.open("x") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        path.chmod(0o400)


def read(path):
    return json.loads(path.read_text())


def dry(out):
    with offline(), TemporaryDirectory() as tmp:
        folder = Path(tmp)
        m, checks = manifest(folder / "plan")
        out.mkdir(parents=True, exist_ok=True)
        freeze(out, m, checks)
        history = {"used": 0, "charges": {}, "synthetic": True}
        stage = Batch(":memory:", Scope(True), m, history, lambda: True)
        rows, stop = run(
            stage,
            folder / "run",
            "fixture-credential",
            httpx.MockTransport(pilot.synthetic),
        )
        result = save(out, rows, stage, stop)
        require(result["complete_blocks"] == 10 and result["attempts"] == 24)
        return result


def existing(root):
    return os.path.lexists(root) or os.path.lexists(root.with_suffix(".initialized"))


def status(root, old, report=False):
    with offline():
        h = legacy(old)
        if not existing(root):
            return {
                "legacy": h,
                "authorized": False,
                "real_attempts": 0,
                "remaining_shared": 1000000 - h["used"],
                "remaining_target": 300000,
                "report": "暂无真实样本",
            }
        marker = root.with_suffix(".initialized")
        for p in (root, marker, root / "stage.sqlite3", root / "manifest.json"):
            require(
                not p.is_symlink()
                and p.stat().st_uid == os.getuid()
                and not p.stat().st_mode & 0o077
            )
        m = read(root / "manifest.json")
        s = Batch.__new__(Batch)
        s.policy = Scope(False)
        s.history = h
        s.manifest = m
        s.scope = marker.read_text()
        s.guard = lambda: True
        s.lock = RLock()
        s.db = readonly(root / "stage.sqlite3")
        try:
            budget = s.report(0, slots=0)
            require("authorization" not in budget["block_reasons"])
            rows = {c["case_id"]: sample(c, "真实") for c in m["cases"]}
            for r in s.db.execute("SELECT * FROM results"):
                rows[r["id"]] = json.loads(r["body"])
            account(s.db, rows)
            for row in rows.values():
                if row["attempted"] and row["missing"] == "未运行":
                    row["missing"] = "已派发，采纳待查"
            end = s.db.execute(
                "SELECT state FROM transitions WHERE attempt='batch'"
            ).fetchone()
            stop = end[0] if end else "运行中或中断，禁止补发，须人工核对"
            items = list(rows.values())
            summary = analyze(items) | {
                "legacy": h,
                "authorized": True,
                "budget": budget,
                "stop": stop,
                "total": m["total"],
                "scope": s.scope,
            }
            return markdown(summary, items) if report else summary
        finally:
            s.db.close()


def live(root, old):
    if existing(root):
        return status(root, old)
    require(pilot_local.terminal() and pilot.fresh())
    logging.disable(logging.CRITICAL)
    os.environ.pop("SSLKEYLOGFILE", None)
    os.umask(0o077)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with offline():
            h = legacy(old)
            m, checks = manifest(folder / "pre")
            require(
                digest(m) == digest(read(EVIDENCE / "manifest.json"))
                and digest(checks) == m["checks"]
                and read(EVIDENCE / "summary.json")["complete_blocks"] == 10
            )
            freeze(folder, m, checks)
        print(f"清单 {digest(m)}，P3.3 最多 24 次，仅 A01，E3 → E1 → E2 → E4。")
        print(
            "deepseek-flash，非思考 JSON，输出上限 256。外发虚构个人画像、状态、地点、计划、本人经历、局部引用与候选。"
        )
        print(
            f"旧阶段两笔未核账估算 {h['used']} 微元，共享余 {1000000 - h['used']} 微元。"
        )
        print(
            f"按 T2 外推 {24 * h['charges']['T2']['estimated']} 微元，全未命中保守合计 {m['total']} 微元，超过 300000 微元目标。"
        )
        print(
            "无可信硬上限，滚动预留，整块余额不足或异常立即停止。失败与超时计次，不补发。确认并提供凭据后即可产生费用。"
        )
        print(PHRASE)
        require(input("> ") == PHRASE and pilot_local.terminal() and pilot.fresh())
        secret = pilot_local.read_credential()
        try:
            require(legacy(old) == h)
            marker = pilot_local.initialize(root)
            freeze(root, m, checks)

            def guard():
                return (
                    marker.read_text() == stage.scope
                    and legacy(old) == h
                    and digest(read(root / "manifest.json")) == digest(m)
                )

            stage = Batch(root / "stage.sqlite3", Scope(False), m, h, guard)
            marker.write_text(stage.scope)

            def transport():
                return httpx.AsyncHTTPTransport(verify=True, trust_env=False, retries=0)

            rows, stop = run(stage, folder / "run", secret, transport)
        finally:
            secret = None
        with stage.write():
            stage.event("batch", stop)
        return save(root, rows, stage, stop)


def cli(args):
    old = pilot_local.directory()
    root = old.with_name(".eden-p33-v1")
    try:
        if args == ["--dry-run"]:
            from tempfile import mkdtemp

            out = Path(mkdtemp(prefix="eden-p33-offline-"))
            result = {"output": str(out), "summary": dry(out)}
        elif args in (["--report"], ["--status"]):
            result = status(root, old, args == ["--report"])
        elif args == ["--live"]:
            result = live(root, old)
        else:
            print("scripts/run_p33_local.zsh --dry-run | --status | --report | --live")
            return
        print(
            result
            if isinstance(result, str)
            else json.dumps(result, ensure_ascii=False, indent=2)
        )
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - suppress provider data
        raise SystemExit(
            "已阻断。请核对终端、当日价格、离线证据、授权和两阶段私有账本。保留标记与数据库，人工核对回执及账单，禁止重建、补发。"
        ) from None


if __name__ == "__main__":
    cli(sys.argv[1:])
