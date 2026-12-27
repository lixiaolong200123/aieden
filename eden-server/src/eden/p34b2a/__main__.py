"""Owner-operated terminal. Offline modes do not access credentials."""

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from uuid import uuid4

from .. import pilot_local
from ..flash_budget import BJ, estimate
from ..p33br_audit import DB, Prefix, protect
from ..p33br_budget import append, exclusive, today
from ..p34a import exists
from ..p34a2_budget import read
from ..p34a_route import config
from ..p34b2.run import costs
from ..pilot import offline, require
from ..projection import digest
from .experiment import ORDER, PUBLIC, pair, root, terms
from .history import diagnose, history, seals, verify
from .regression import regression
from .validation import dry

MODES = (
    "--dry-run",
    "--diagnose-history",
    "--status",
    "--report",
    "--replay",
    "--live",
)


def show(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def marker():
    return root().with_suffix(".consumed")


def consume(m):
    f = root()
    require(not exists(f))
    append(marker(), digest(m))
    f.mkdir(mode=0o700)
    append(f / "manifest.json", m)


def authorize(h):
    frozen = terms()
    print(
        "本人核查官方模型、权限、价格生效时间与账户限制。有漂移、无法确认或存在更严限制请退出。"
    )
    print(*frozen["evidence"], sep="\n")
    require(
        input("当前别名 版本 命中 未命中 输出峰价（元/百万 token）> ").split()
        == [frozen["model"], frozen["service"], "0.04", "2", "8"]
    )
    effective = datetime.strptime(
        input("官网生效时间（北京时间 YYYY-MM-DD HH:MM）> "), "%Y-%m-%d %H:%M"
    ).replace(tzinfo=BJ)
    require(effective <= datetime.now(BJ))
    # At most three actors, four UTF-8 bytes per user character, plus envelope.
    from ..deepseek import SYSTEM

    upper = 3 * estimate(
        2 * (4 * config().llm.request_chars + len(SYSTEM.encode()) + 1024) + 1024, 256
    )
    m = {
        "source": "真实",
        "run": uuid4().hex,
        "date": today(),
        "terms": frozen,
        "history": h,
        "effective": effective.isoformat(),
        "max_batch": upper,
    }
    show(m)
    print(
        "仅外发虚构居民本人画像、所见、经历、计划、生理、候选与本人五维展示。最大批为字符上界估算，逐批按最终字节报价。供应商实扣无硬保证。禁止使用曾在聊天发送的密钥。"
    )
    phrase = f"本人已核实官方模型价格、生效时间、权限、账户限额和新密钥，同意P3.4B-2A双世界合计最多40次150000微元 {digest(m)}"
    print(phrase)
    require(input("> ") == phrase and pilot_local.terminal())
    return m


def rehearsal(path, h):
    m = {
        "source": "合成",
        "date": today(),
        "run": "offline",
        "history": h,
        "terms": terms(),
    }
    result = pair(path, m, history())
    require(pair(path, m, None, replay=True) == result)
    append(path / "comparison.json", result)
    print("模拟双世界回放一致", ORDER)


def live():
    f = root()
    require(pilot_local.terminal() and not exists(f))
    prefix = Prefix(pilot_local.directory())
    with exclusive(prefix) as lock, TemporaryDirectory() as tmp:
        path = Path(tmp)
        with offline():
            h = diagnose(path, prefix)
            require(h["available"] >= 150000 and not exists(f))
            regression()
            require(dry(path / "dry") == read(PUBLIC))
            rehearsal(path / "mock", h)
        m = authorize(h)

        def unchanged():
            return (
                not lock.closed
                and prefix.unchanged()
                and seals(prefix) == h["seal"]
                and m["date"] == today()
                and terms() == m["terms"]
            )

        def stable():
            for p in (f, marker(), f / "manifest.json"):
                protect(p, False)
            return (
                unchanged()
                and read(marker()) == digest(m)
                and read(f / "manifest.json") == m
            )

        require(unchanged() and not exists(f))
        secret = pilot_local.read_credential()
        require(unchanged())
        consume(m)
        require(stable())
        result = pair(f, m, history(), secret=secret, stable=stable)
        append(f / "comparison.json", result)
        show(result["费用"])
        print("共同终点", result["对照"]["共同终点"], "只读报告请使用 --report")


def cli(args):
    if not args:
        print("P3.4B-2A 单选，前五项离线，最后一项仅限所有者交互授权", *MODES)
        return
    if len(args) != 1 or args[0] not in MODES:
        raise SystemExit(2)
    mode = args[0]
    if mode == "--live":
        return live()
    with offline(), TemporaryDirectory() as tmp:
        f = root()
        if mode == "--dry-run":
            out = Path(mkdtemp(prefix="eden342a-dry-"))
            sample = dry(out)
            require(sample == read(PUBLIC))
            show(sample)
            print("合成目录", out)
            return
        if mode == "--diagnose-history":
            out = Path(mkdtemp(prefix="eden342a-history-"))
            h = diagnose(out)
            regression()
            rehearsal(out / "mock", h)
            print(
                "历史完整，估算微元",
                h["project"],
                "余额",
                h["available"],
                "私有目录",
                out,
            )
            return
        if exists(f):
            print("已消费，禁止重启")
            for g in ORDER:
                print(g, costs(f / g) if (f / g / DB).exists() else "未建账本")
        else:
            print("本阶段真实实验未执行，真实行为未观测")
        h = verify(Path(tmp), Prefix(pilot_local.directory()))
        print("历史估算微元", h["project"], "余额", h["available"])
        if mode == "--status":
            return
        if not exists(f):
            if mode == "--report":
                show(read(PUBLIC))
            else:
                print("旧 A/B 封存回放通过")
                regression()
            return
        m = read(f / "manifest.json")
        require(
            read(marker()) == digest(m)
            and m["source"] == "真实"
            and all(m["history"][k] == v for k, v in h.items())
        )
        if not all((f / g / "sealed.json").exists() for g in ORDER):
            from ..p34b1.run import runtime
            from .engine import Day

            with runtime():
                for g in ORDER:
                    cp = f / g / "checkpoint.json"
                    if cp.exists():
                        d = Day.reopen(Path(tmp) / g, read(cp))
                        print(g, "最后核验完整前缀", d.e._state.current_time)
            print("故障冻结，账本可能领先，禁止续跑")
            return
        result = pair(f, m, None, replay=True)
        require(result == read(f / "comparison.json"))
        print("双世界回放一致")
        if mode == "--report":
            out = Path(mkdtemp(prefix="eden342a-report-")) / "comparison.json"
            append(out, result)
            print("私有报告", out)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001
        raise SystemExit(
            "已停止，请核查历史、清单、价格、权限及账本。不得重发。"
        ) from None
