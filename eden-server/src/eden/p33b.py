"""Owner-only P3.3B terminal entry. No service route or automatic resume."""

import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock

import httpx

from . import pilot, pilot_local
from .p33 import existing, freeze, read
from .p33_budget import readonly
from .p33_run import account, sample
from .p33b_budget import Batch, Scope, history, private
from .p33b_report import markdown, save, summarize
from .p33b_run import fixture, run
from .p33b_scene import ROOT, manifest
from .pilot import offline, require
from .projection import digest

EVIDENCE = ROOT / "reports/p33b"
PHRASE = "授权P3.3B最多100次，接受0.50元估算目标、滚动预留、提前停止及可能超支风险"


def dry(out):
    with offline() as blocked, TemporaryDirectory() as tmp:
        folder = Path(tmp)
        m, checks = manifest(folder / "plan")
        out.mkdir(parents=True, exist_ok=True)
        freeze(out, m, checks)
        other = folder / "second"
        other.mkdir()
        freeze(other, *manifest(folder / "repeat"))
        for name in ("manifest.json", "pair_checks.json"):
            require((other / name).read_bytes() == (out / name).read_bytes())
        stage = Batch(
            ":memory:", Scope(True), m, {"used": 0, "charges": {}}, lambda: True
        )
        rows, stop = run(stage, folder / "run", "fixture-credential", fixture("经历"))
        result = save(
            out,
            rows,
            stage,
            stop,
            network_or_key_attempts=len(blocked),
        )
        require(result["complete_blocks"] == 33 and result["attempts"] == 100)
        return result


def status(root, old, report=False):
    with offline():
        h = history(old)
        if not existing(root):
            return {
                "legacy": h,
                "authorized": False,
                "real_attempts": 0,
                "remaining_shared": 1000000 - h["used"],
                "remaining_target": 500000,
                "report": "暂无真实样本",
            }
        marker = root.with_suffix(".initialized")
        private(root)
        m = read(root / "manifest.json")
        require(digest(read(root / "pair_checks.json")) == m["checks"])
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
            for row in items:
                if row["missing"] == "未运行":
                    row["missing"] = stop
            summary = summarize(items, s, stop) | {"legacy": h, "authorized": True}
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
            h = history(old)
            m, checks = manifest(folder / "pre")
            require(
                digest(m) == digest(read(EVIDENCE / "manifest.json"))
                and digest(checks) == m["checks"]
                and digest(read(EVIDENCE / "pair_checks.json")) == m["checks"]
                and read(EVIDENCE / "summary.json")["complete_blocks"] == 33
                and read(EVIDENCE / "summary.json")["manifest"] == digest(m)
                and read(EVIDENCE / "acceptance.json")
                == {"manifest": digest(m), "offline": "passed"}
            )
            freeze(folder, m, checks)
        print(
            f"清单 {digest(m)}，P3.3B 最多 100 次，仅 A01，先 E5/E7 行为波动与记忆，再 E6/E8 人格与偏差。"
        )
        print(
            "deepseek-flash，非思考 JSON，输出上限 256。外发虚构个人画像、状态、地点、计划、本人经历、局部引用与候选。"
        )
        from datetime import datetime

        from .flash_budget import BJ

        daily = 1000000 - sum(
            x["estimated"]
            for x in h["charges"].values()
            if x["day"] == str(datetime.now(BJ).date())
        )
        extrapolated = (
            sum(x["estimated"] for k, x in h["charges"].items() if k.startswith("p33/"))
            * 100
        )
        print(
            f"旧 26 笔未核账估算 {h['used']} 微元，共享余 {1000000 - h['used']}，当日余 {daily}，本轮目标 500000 微元。"
        )
        print(
            f"按上轮外推约 {(extrapolated + 23) // 24} 微元，整批保守预估 {m['total']} 微元，超过 0.50 元目标。"
        )
        print(
            "无可信硬限。若有更严限制或不接受超支请直接退出。整块不足、请求变化、费用或回执异常、冻结、采纳或回放失败即停。可能已发计次，不补发。确认并提供凭据后即可产生费用。"
        )
        print(PHRASE)
        require(input("> ") == PHRASE and pilot_local.terminal() and pilot.fresh())
        secret = pilot_local.read_credential()
        try:
            require(history(old) == h)
            marker = pilot_local.initialize(root)
            freeze(root, m, checks)

            def guard():
                return (
                    marker.read_text() == stage.scope
                    and history(old) == h
                    and digest(read(root / "manifest.json")) == digest(m)
                    and digest(read(root / "pair_checks.json")) == m["checks"]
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
    root = old.with_name(".eden-p33b-v1")
    try:
        if args == ["--dry-run"]:
            from tempfile import mkdtemp

            out = Path(mkdtemp(prefix="eden-p33b-offline-"))
            result = {"output": str(out), "summary": dry(out)}
        elif args in (["--report"], ["--status"]):
            result = status(root, old, args == ["--report"])
        elif args == ["--live"]:
            result = live(root, old)
        else:
            print("scripts/run_p33b_local.zsh --dry-run | --status | --report | --live")
            return
        if isinstance(result, dict) and "E7" in result and args == ["--live"]:
            result = {
                k: result[k]
                for k in (
                    "source",
                    "real_attempts",
                    "valid",
                    "adopted",
                    "replayed",
                    "complete_blocks",
                    "budget",
                    "stop",
                )
            }
        print(
            result
            if isinstance(result, str)
            else json.dumps(result, ensure_ascii=False, indent=2)
        )
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - suppress provider data
        raise SystemExit(
            "已阻断。请核对终端、当日价格、离线证据、授权和三阶段私有账本。保留标记与数据库，人工核对回执及账单，禁止重建、补发。"
        ) from None


if __name__ == "__main__":
    cli(sys.argv[1:])
