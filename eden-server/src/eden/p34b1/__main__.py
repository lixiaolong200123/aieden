"""Local, one-use console. All modes except the explicit live switch are offline."""

import logging
import os
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from uuid import uuid4

from .. import pilot_local
from ..flash_budget import BJ
from ..p33br_audit import Prefix, protect
from ..p33br_budget import append, exclusive, today
from ..p34a import exists
from ..p34a2_budget import read
from ..p34a3.__main__ import show
from ..p34a3.history import evidence
from ..p34a3.run import costs
from ..p34a_budget import Adapter
from ..pilot import offline, require
from ..projection import digest
from .history import audit, diagnose, seals, verify
from .run import DB, PUBLIC, Stage, dry, execute, replay, root, sample, terms

MODES = (
    "--dry-run",
    "--diagnose-history",
    "--status",
    "--report",
    "--replay",
    "--live",
)


def consume(f, m):
    require(not exists(f))
    append(f.with_suffix(".consumed"), digest(m))
    f.mkdir(mode=0o700)
    append(f / "manifest.json", m)


def authorize(h):
    config = terms()
    print(
        "请本人核对官方资料、服务权限及账户限额，有任何漂移、无法确认或更严限制请退出。"
    )
    print(*config["evidence"], sep="\n")
    print("输入当前模型别名、版本、命中/未命中/输出峰价（元/百万 token，空格分隔）")
    require(
        input("> ").split() == [config["model"], config["service"], "0.04", "2", "8"]
    )
    print("输入官方生效时间（北京时间 YYYY-MM-DD HH:MM）")
    effective = datetime.strptime(input("> "), "%Y-%m-%d %H:%M").replace(tzinfo=BJ)
    require(effective <= datetime.now(BJ))
    m = {
        "run": uuid4().hex,
        "part": "B",
        "source": "真实",
        "plan": [],
        "history": h,
        "terms": config,
        "date": today(),
        "effective": effective.isoformat(),
        "checked_at": datetime.now(BJ).isoformat(),
    }
    show(m)
    print(
        "一个全新自然日。仅发送本人虚构画像、所见、经历、计划、生理和合法选项。首笔可能计费，程序按最坏估算预留，供应商无已核实硬上界。"
    )
    phrase = f"本人已核实官方模型价格、账户和新密钥，同意P3.4B-1最多32次100000微元 {digest(m)}"
    print(phrase)
    require(input("> ") == phrase and pilot_local.terminal())
    return m


def live():
    f = root()
    require(pilot_local.terminal() and not exists(f))
    prefix = Prefix(pilot_local.directory())
    with exclusive(prefix) as lock, TemporaryDirectory() as tmp:
        path = Path(tmp)
        with offline():
            h, b = audit(path, prefix)
            verify(diagnose(path, b))
            require(sample(dry(path / "preflight")) == read(PUBLIC))
            old = evidence(prefix, False)[0]
            frozen = seals()
            require(digest([old, frozen]) == h["seal"] and h["project"] == 205677)
        m = authorize(h)

        def stable():
            return (
                not lock.closed
                and prefix.unchanged()
                and today() == m["date"]
                and terms() == m["terms"]
                and frozen == seals()
                and old == evidence(prefix, False)[0]
            )

        require(stable() and not exists(f))
        secret = pilot_local.read_credential()
        require(stable())
        consume(f, m)

        def authority(preflight=False):
            for p in [f, f.with_suffix(".consumed"), f / "manifest.json"] + (
                [] if preflight else [f / DB]
            ):
                protect(p, False)
            return (
                stable()
                and read(f.with_suffix(".consumed")) == digest(m)
                and read(f / "manifest.json") == m
            )

        stage = Stage(f / DB, approval=m, authority=authority)
        with closing(stage.db):
            show(execute(f, m, stage, Adapter(stage, secret)))


def cli(args):
    if not args:
        print("P3.4B-1 单选，最后一项仅限所有者交互付费", *MODES)
        return
    if len(args) != 1 or args[0] not in MODES:
        raise SystemExit(2)
    mode = args[0]
    if mode == "--live":
        return live()
    with offline(), TemporaryDirectory() as tmp:
        path = Path(tmp)
        f = root()
        if mode == "--dry-run":
            out = Path(mkdtemp(prefix="eden341-synthetic-"))
            results = dry(out)
            show(sample(results))
            print("完整合成报告目录", out)
            return
        if mode == "--diagnose-history":
            out = Path(mkdtemp(prefix="eden341-history-"))
            h, b = audit(out)
            rows = diagnose(out, b)
            print("历史估算微元", h["project"], "私有分支", out)
            for r in rows:
                a, z = r["old"], r["new"]
                print(
                    a["minute"],
                    *a["pair"],
                    a["sent"],
                    a["outcome"],
                    a["delay"],
                    "→",
                    z["outcome"],
                    z["delay"],
                    "首差",
                    r["first"],
                )
            verify(rows)
            return
        if not exists(f) and mode != "--status":
            print("真实实验未执行，真实行为未观测")
            if mode == "--replay":
                require(sample(dry(path)) == read(PUBLIC))
                print("双合成日回放一致，新增请求 0")
            else:
                show(read(PUBLIC))
            return
        if exists(f):
            print("一次性标记或目录存在，禁止重启")
            for p in (f, f.with_suffix(".consumed"), f / "manifest.json", f / DB):
                protect(p, False)
            print("本阶段账本", costs(f))
        h, _ = audit(path)
        print("历史估算微元", h["project"], "本阶段前可用", h["available"])
        if not exists(f):
            print("真实实验未执行，真实行为未观测")
            return
        m = read(f / "manifest.json")
        require(
            read(f.with_suffix(".consumed")) == digest(m)
            and m["history"] == h
            and m["terms"] == terms()
        )
        if mode == "--status":
            return
        result = replay(f)
        print("已提交前缀核验一致，新增请求 0", result["stop"])
        if mode == "--report":
            out = Path(mkdtemp(prefix="eden341-analysis-")) / "analysis.json"
            append(
                out,
                dict(
                    来源="真实单日，已提交前缀，不作因果推断",
                    生成时间=datetime.now(BJ).isoformat(),
                    **result,
                ),
            )
            show(result)
            print("独立脱敏报告", out)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - never print private details
        raise SystemExit(
            "停止。请核对历史证据、版本、官方价格、终端、授权、账本及检查点。未通过核验禁止付费或重发。"
        ) from None
