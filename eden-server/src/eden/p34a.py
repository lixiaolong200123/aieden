"""Owner console. No service imports this module."""

import json
import logging
import os
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from . import pilot_local
from .p33_budget import readonly
from .p33br_audit import DB, Prefix, protect
from .p33br_budget import append, exclusive, today
from .p34a_budget import CHECKED, Adapter, Dynamic, history, manifest
from .p34a_report import export, replay
from .p34a_route import ROOT
from .p34a_run import run
from .pilot import offline, require
from .projection import digest

PUBLIC = ROOT / "reports/p34a"
PHRASE = "同意 P3.4A 三人24小时动态调用最多60次，目标0.30元，接受估算可能超支和提前终止"


def root():
    return pilot_local.directory().with_name(".eden-p34a-v1")


def exists(folder):
    return any(os.path.lexists(p) for p in (folder, folder.with_suffix(".consumed")))


def dry(out):
    with offline(), TemporaryDirectory() as tmp:
        path = Path(tmp)
        stage = Dynamic(path / DB)
        with closing(stage.db):
            adapter = Adapter(stage)
            data, ev = run(path, adapter)
            require(data["end"] == 1860 and not adapter.outbound)
            s = export(out, data, ev, adapter, manifest())
        require(s == replay(out))
        return s


def acceptance():
    return {
        "terms": digest(manifest()),
        "summary": digest(json.loads((PUBLIC / "summary.json").read_text())),
        "offline": "passed",
    }


def accepted():
    return json.loads((PUBLIC / "acceptance.json").read_text()) == acceptance()


def live():
    require(pilot_local.terminal() and today() == CHECKED and accepted())
    out = root()
    require(not exists(out))
    s = replay(PUBLIC)
    a = Prefix(pilot_local.directory())
    with exclusive(a) as lock, TemporaryDirectory() as tmp:
        h = history(a)
        require(h["available"] > 0 and not exists(out))
        approval = {"history": h, "terms": manifest()}
        marker = out.with_suffix(".consumed")
        auth = out / "approval.json"
        print(
            "仅 A01 林远、A02 陈浩、A03 周言，07:00 至次日 07:00。外发虚构姓名、人格、作息、位置、身体、可见对象、合法动作、本人经历、听闻与履约。"
        )
        print(
            "deepseek-flash / DeepSeek-V4.1-Flash-1214，非思考 JSON，默认采样，最多输出256。每百万 token 峰值人民币 0.04/2/8 元（命中/未命中/输出）。"
        )
        print(
            "动态 0–60 次，估算目标 0–300000 微元。模拟轨迹预留合计",
            s["reserve_sum"],
            "微元。项目历史",
            h["project"],
            "共享剩余",
            1000000 - h["project"],
            "含日限可用",
            h["available"],
        )
        print(
            "无供应商验证硬上限。要求绝不超支、另有更严限制或服务计价已变请退出。批次不足、超时、费用、密钥、协议、授权、版本或回放异常即停，不重试。确认后取密钥，首个合法社交请求派发即可能计费。"
        )
        print(PHRASE)
        require(
            input("> ") == PHRASE
            and pilot_local.terminal()
            and accepted()
            and not exists(out)
            and history(a) == h
        )
        secret = pilot_local.read_credential()
        append(marker, digest(approval))
        out.mkdir(mode=0o700)
        append(auth, approval)

        def authority(preflight=False):
            for p in (
                (out, marker, auth) if preflight else (out, marker, auth, out / DB)
            ):
                protect(p, False)
            return (
                not lock.closed
                and accepted()
                and history(a) == h
                and json.loads(marker.read_text()) == digest(approval)
                and json.loads(auth.read_text()) == approval
            )

        stage = Dynamic(out / DB, approval=approval, authority=authority)
        with closing(stage.db):
            adapter = Adapter(stage, secret)
            try:
                data, ev = run(Path(tmp), adapter, checkpoint=out / "checkpoint.json")
            finally:
                adapter.secret = secret = None
            with stage.write():
                stage.event("run", data["stop"])
            export(out, data, ev, adapter, approval)
        replay(out)
        print((out / "report.md").read_text())


def status(out):
    if not exists(out):
        print("P3.4A 尚未启动，真实派发 0。")
        return
    print("授权已消费或中断，禁止重启。")
    protect(out, False)
    with closing(readonly(out / DB)) as db:
        for row in db.execute(
            "SELECT status,count(*),sum(coalesce(confirmed,cost,reserved)) FROM charges GROUP BY status"
        ):
            print(*row)
        if not db.execute("SELECT 1 FROM transitions WHERE attempt='run'").fetchone():
            print("未正常结束。sent 按已尝试待核，reserved 保留，检查点仅供离线复核。")


def verify_checkpoint(out):
    with offline(), TemporaryDirectory() as tmp:
        cp = json.loads((out / "checkpoint.json").read_text())
        require(cp["digest"] == digest(cp["data"]))
        data, _events = run(Path(tmp), record=cp["data"], prefix=True)
        require(data["world"] == cp["world"])
        return data["end"]


def cli(args):
    if args == ["--live"]:
        return live()
    if args == ["--dry-run"]:
        out = Path(mkdtemp(prefix="eden-p34a-"))
        dry(out)
        print(out)
        print((out / "report.md").read_text())
    elif args == ["--status"]:
        status(root())
    elif args in (["--report"], ["--replay"]):
        out = root() if exists(root()) else PUBLIC
        if out != PUBLIC and not (out / "summary.json").exists():
            status(out)
            if args == ["--replay"]:
                print("仅验证中断前检查点至分钟", verify_checkpoint(out))
        elif args == ["--report"]:
            print((out / "report.md").read_text())
        else:
            print(replay(out)["source"], "世界、个人审计、采纳与六方向回放一致")
    else:
        print(
            "scripts/run_p34a_local.zsh --dry-run | --status | --report | --replay | --live"
        )
        if args:
            raise SystemExit(2)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - never emit provider data
        raise SystemExit(
            "已停止。请核对终端、验收、计价日期、授权和账本状态。未自动重试。"
        ) from None
