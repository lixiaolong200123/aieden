"""The only owner-operated paid entry. Never loaded by the ordinary service."""

import getpass
import json
import logging
import os
import re
import sqlite3
import sys
import warnings
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock

import httpx

from .flash_budget import Policy, Stage
from .pilot import TARGET, Pilot, PilotStage, dry_run, fresh, require
from .pilot_report import markdown, report, summary

PHRASE = "同意最多两次，接受0.10元为估算目标和可能超支风险"


def directory():
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".eden-flash-stage"


def terminal():
    return all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr))


def authorize(quotes):
    total = sum(q["estimated_cost"] for q in quotes.values())
    require(terminal() and fresh() and total <= TARGET)
    print(
        "首次初始化个人 Flash 阶段账本。仅在此前无真实阶段账本、无历史付费尝试且无更严限制时同意。"
    )
    print(
        "deepseek-flash，T1 最小 JSON 连通性（无居民数据），通过后 T2 仅 A01 第422分钟决策。"
    )
    print(
        "外发虚构姓名、习惯、性格、计划、位置、身体状态、本人经历、匿名同名对象、邀请与合法选项。"
    )
    print(
        f"预计 T1 {quotes['T1']['estimated_cost']}、T2 {quotes['T2']['estimated_cost']}，合计 {total} 微元。"
    )
    print(
        "阶段可用 1000000 微元 / 6 次，本轮目标 100000 微元 / 最多 2 次。无已验证硬上限，可能超支。"
    )
    print(
        "失败、超时、取消或无法证明未发均计次。T1 异常或预算不足立即停止，T2 后必停，不重试。"
    )
    print("确认并提供有效凭据后即可能产生费用。请输入以下完整短语，否则取消：", PHRASE)
    require(input("> ") == PHRASE and terminal())
    return read_credential()


def read_credential():
    require(terminal())
    value = os.getenv("DEEPSEEK_API_KEY")
    if value is None:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass("本地密钥（隐藏输入一次）：")
    require(re.fullmatch(r"[!-~]{16,256}", value))
    return value


def status(root):
    path = root / "stage.sqlite3"
    marker = root.with_suffix(".initialized")
    if not any(os.path.lexists(p) for p in (root, marker)):
        return {
            "mode": "真实 · 未初始化",
            "real_attempts": 0,
            "stopped": True,
            "requests": {"T1": "未执行", "T2": "未执行"},
            "used": 0,
            "freeze": [],
        }
    for p in (root, marker, path):
        require(
            not p.is_symlink()
            and p.stat().st_uid == os.getuid()
            and not p.stat().st_mode & 0o077
        )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
        (experiment,) = db.execute(
            "SELECT id FROM experiments WHERE synthetic=0"
        ).fetchall()
        (scope,) = db.execute("SELECT scope FROM pilot").fetchone()
        require(marker.read_text() == scope)
        stage = Stage.__new__(Stage)
        stage.db, stage.lock, stage.policy = (
            db,
            RLock(),
            Policy(experiment[0], TARGET, 2, False),
        )
        current = summary(stage)
        require(set(current["requests"]) == {"T1", "T2"})
        saved = db.execute("SELECT result FROM outcome").fetchone()
        if saved:
            result = json.loads(saved[0])
            for k, row in current["requests"].items():
                result["requests"][k].update(row)
            current.pop("requests")
            result.update(current)
            return result
        return dict(
            mode="真实 · 尚无结束记录",
            stopped=None,
            stop="运行中或中断，禁止补发。sent 按已尝试待核对，采纳待查。",
            real_attempts=current["attempts"],
            **current,
        )


def initialize(root):
    # Exclusive sibling marker and directory. Losing either never permits reset.
    marker = root.with_suffix(".initialized")
    with marker.open("x") as f:
        f.write("initializing")
    root.mkdir(mode=0o700)
    return marker


def live():
    root = directory()
    if os.path.lexists(root) or os.path.lexists(root.with_suffix(".initialized")):
        return status(root)
    require(terminal())
    if not fresh():
        raise SystemExit("模型或当日价格证据已过期，须重新核实，未发送。")
    logging.disable(logging.CRITICAL)
    os.environ.pop("SSLKEYLOGFILE", None)
    os.umask(0o077)
    with TemporaryDirectory() as tmp:
        pilot = Pilot(Path(tmp))
        secret = authorize(pilot.quotes)
        require(fresh())
        marker = initialize(root)
        stage = PilotStage(
            root / "stage.sqlite3", Policy(os.urandom(16).hex(), TARGET, 2, False)
        )
        with stage.write() as db:
            db.execute("CREATE TABLE outcome(result TEXT)")
        stage.authorize(pilot.quotes)
        marker.write_text(stage.scope)

        def transport():
            require(marker.read_text() == stage.scope and fresh())
            return httpx.AsyncHTTPTransport(verify=True, trust_env=False, retries=0)

        pilot.run_authorized(stage, secret, transport)
        result = report(pilot)
        payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        with stage.write() as db:
            db.execute("INSERT INTO outcome VALUES(?)", (payload,))
        run = root / stage.policy.experiment
        run.mkdir(mode=0o700)
        (run / "report.json").write_text(payload)
        (run / "report.md").write_text(markdown(result))
        return result


def cli(args):
    try:
        if args == ["--dry-run"]:
            result = dry_run()
            require(result["replay"] and result["adoptions"] == 1)
        elif args == ["--status"]:
            result = status(directory())
        elif args == ["--live"]:
            result = live()
        else:
            raise ValueError
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - never print credential or provider exceptions
        raise SystemExit(
            "已阻断或中止。请核对终端、授权、凭据、当日价格及账本状态。禁止自动重试或重建。"
        ) from None
