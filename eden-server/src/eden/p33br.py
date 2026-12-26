"""Local owner console. No network-capable mode except --resume."""

import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

import httpx

from . import pilot_local
from .flash_budget import MODEL
from .p33 import read
from .p33b import EVIDENCE
from .p33b_run import run
from .p33br_audit import KEY, PLAN, Prefix, rebuild
from .p33br_budget import (
    SERVICE,
    Recovery,
    code,
    evidence,
    exclusive,
    limits,
    reconcile,
    terms,
    today,
)
from .p33br_difference import SOURCE, supplied
from .p33br_report import export, merge, render
from .pilot import offline, require
from .projection import digest

MODES = ["--inspect", "--dry-run", "--reconcile", "--resume", "--status", "--report"]
PHRASE = "P3.3B-R，仅第 49–100 笔，最多 52 次，不重试第 48 笔，沿用原 0.50 元目标，接受估算风险和提前停止"


def accepted():
    path = EVIDENCE.parent / "p33br" / "acceptance.json"
    return path.is_file() and read(path) == {
        "source": "模拟",
        "code": code(),
        "plan": PLAN,
        "offline": "passed",
    }


def brief(s):
    result = {
        k: s[k]
        for k in (
            "source",
            "manifest",
            "attempts",
            "replayed",
            "complete_blocks",
            "groups",
            "pairs",
            "actions",
            "prefix_difference",
            "legacy_used",
            "A_estimated",
            "A_held",
            "bill",
            "B_estimated",
            "B_held",
            "budget",
            "original_remaining_estimate",
            "stop",
            "candidate",
            "block_reasons",
            "dispatch_allowed",
        )
    }
    if not accepted():
        result["block_reasons"] = s["block_reasons"] + [
            "本版本离线验收标记缺失或不匹配"
        ]
    result.update(
        B_attempts=s["B"]["attempts"],
        next_sequence=49 + s["B"]["attempts"] if s["candidate"] else None,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def guide(a):
    trace = a.events[KEY]
    print(
        f"第 48 笔 {KEY}，{MODEL}。派发 {trace[1][1]}，超时 {trace[2][1]}，{a.pending['latency_ms']} 毫秒。"
    )
    print("本地请求体 SHA-256", a.pending["quote"]["sha256"])
    print(
        "无 HTTP 状态、供应商请求号或用量。核查本人账户的逐笔明细或向供应商索取唯一归属证明。汇总、余额变化和预留均不可作为账单，无法确认请退出。"
    )


def owner_bill(a):
    require(pilot_local.terminal())
    require(input("核对 case_id > ") == KEY)
    kind = input("供应商证据类型（差额 / 账单 / 未扣费 / 迟到用量）> ")
    if kind in ("差额", SOURCE):
        require(accepted())
        item = supplied(a)
        print(SOURCE, "原始文件与账本联合摘要", item["reference"])
        print("北京时间 2026-12-25 15–16 时，48 次减 47 次。推算用量", item["usage"])
        print(
            "差额",
            item["hundredths_microyuan"] / 100,
            "微元，向上取整计入估算，不确认逐笔扣款。",
        )
        phrase = (
            f"确认该时段仅 Eden 使用此密钥，{KEY} 差额估算 CNY {item['amount']} 微元"
        )
        print("请核对证据和金额后输入", phrase)
        require(
            input("> ") == phrase and pilot_local.terminal() and supplied(a) == item
        )
        reconcile(a, item)
        brief(merge(a)[1])
        return
    ref = input("可回查的脱敏证据编号，至少六字符，仅保存摘要 > ")
    require(input("币种 > ") == "CNY")
    model, usage = MODEL, None
    if kind == "迟到用量":
        model = input("回执模型 > ")
        usage = json.loads(input("仅粘贴 usage 对象，不含聊天和凭据 > "))
        require(isinstance(usage, dict))
        from .flash_budget import price

        try:
            print("按原峰值费率估算微元", price(usage, "peak")[0])
        except (ValueError, KeyError, TypeError):
            print("无法正常计价，记录异常后仍冻结。")
    amount = int(input("整数微元（1 元 = 1000000 微元）> "))
    item = evidence(a, kind, ref, amount, model, usage)
    phrase = f"已核实 {KEY} 唯一对应 {kind} {ref} CNY {amount} 微元"
    print("仅在逐笔证据充分时输入", phrase)
    require(input("> ") == phrase and pilot_local.terminal())
    reconcile(a, item)
    brief(merge(a)[1])


def resume(a, s):
    require(pilot_local.terminal() and accepted())
    with exclusive(a) as lock, TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with offline():
            rebuild(folder / "plan", a.m, a.checks)
            require(merge(a)[1] == s)
        print(
            "请核对当日供应商官方模型与计价文档。服务版本、默认采样或请求语义有变化，无法核实或要求绝不超支时退出。"
        )
        print(
            today(),
            MODEL,
            SERVICE,
            "resident-v1 / pick-v1，非思考、非流式 JSON，最多 256 token，默认采样。",
        )
        if input("当前服务准确版本 > ") != SERVICE:
            raise SystemExit("服务版本与原清单不同，禁止续跑。")
        rates = list(
            map(
                int,
                input(
                    "当日最高适用价格，按每百万 token 的人民币分输入命中、未命中、输出三项整数，空格分隔 > "
                ).split(),
            )
        )
        daily = int(input("当日有效限额（整数微元，最多 1000000，按更严者）> "))
        approval = terms(a, s["bill"]["records"], rates, daily)
        budget = limits(a, s["bill"], daily=daily)
        print("批次摘要", digest(approval), "合并额度（微元）", budget)
        print(
            "原估算",
            s["original_remaining_estimate"],
            "当前保守估算",
            sum(approval["quotes"]),
            "首块",
            sum(approval["quotes"][:2]),
        )
        require(budget["available"] >= sum(approval["quotes"][:2]))
        print(
            "仅发送 A01 的虚构个人状态、局部经历、计划和选项。总时限 60 秒，连接 4 秒。逐笔滚动预留，可能超支。整块不足、费用、通信、协议、采纳或回放异常立即停止。授权一次用尽。"
        )
        print(PHRASE)
        require(
            input("> ") == PHRASE
            and pilot_local.terminal()
            and accepted()
            and approval["date"] == today()
        )
        stage = Recovery(a, approval, lock)
        try:
            secret = pilot_local.read_credential()

            def transport():
                return httpx.AsyncHTTPTransport(verify=True, trust_env=False, retries=0)

            _, stop = run(stage, folder / "world", secret, transport)
            with stage.write():
                stage.event("batch", stop)
        finally:
            secret = None
            stage.db.close()
        with offline():
            rows, s = merge(a)
            export(a.root / "merged", rows, s)
            brief(s)


def cli(args):
    if len(args) != 1 or args[0] not in MODES:
        print("scripts/run_p33br_local.zsh " + " | ".join(MODES))
        if args:
            raise SystemExit(2)
        return
    mode = args[0]
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        if mode == "--dry-run":
            from .p33br_fixture import dry

            out = Path(mkdtemp(prefix="eden-p33br-")) / "offline"
            s = dry(out)
            print("模拟验收", out, s["groups"], s["pairs"])
            return
        with offline():
            a = Prefix(pilot_local.directory())
            rows, s = merge(a)
            if mode == "--report":
                print(render(rows, s))
                return
            brief(s)
            if s["approval"] or mode == "--status":
                return
            guide(a)
            if mode == "--reconcile":
                owner_bill(a)
                return
            if mode != "--resume" or s["bill"]["faults"] or s["bound_warning"]:
                return
        resume(a, s)
    except (Exception, KeyboardInterrupt):  # noqa: BLE001
        raise SystemExit(
            "已阻断或中止。请检查交互终端、离线验收、清单、核账证据、历史及恢复库的一致性。保留原件，禁止重建或补发。"
        ) from None


if __name__ == "__main__":
    cli(sys.argv[1:])
