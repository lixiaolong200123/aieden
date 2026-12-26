"""Manual console only. Never resume or combine paid parts."""

import json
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
from ..p33br_audit import DB, Prefix, protect
from ..p33br_budget import append, exclusive, today
from ..p34a import exists
from ..p34a2_budget import read
from ..p34a_budget import Adapter
from ..pilot import offline, require
from ..projection import digest
from .budget import CAP, PUBLIC, Stage, root, terms
from .history import audit, diagnose, fingerprint
from .history import stamp as freeze
from .probe import plan
from .run import costs, execute, replay
from .validation import dry, mock

OPTIONS = {"--live-probe": "A", "--live-day": "B"}
MODES = ("--dry-run", "--diagnose-history", "--status", "--report", "--replay")


def show(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def marker(part):
    return root(part).with_suffix(".consumed")


def stamp(part):
    f = root(part)
    if not exists(f):
        return None
    return freeze(f, part == "B")


def inspect(part, h, x, strict=False):
    f = root(part)
    for p in (f, marker(part), f / "manifest.json", f / DB):
        protect(p, False)
    m = read(f / "manifest.json")
    require(read(marker(part)) == digest(m) and m["part"] == part and m["history"] == h)
    if strict:
        require(m["peer"] is None and m["prior"] == [0, 0])
    result = replay(f, x if part == "A" else None)
    if strict:
        require(
            stamp(part)
            and result["safe"]
            and not result["cost"]["held"]
            and not result["cost"]["unknown"]
        )
    return result


def authorize(part, h, prior, peer, x):
    frozen = terms()
    run = uuid4().hex
    print(
        "请本人核对官方模型、价格生效时间及账户限制。任何漂移、无法确认或有更严限制均退出。"
    )
    print(*frozen["evidence"], sep="\n")
    print("输入当前别名、版本、命中/未命中/输出峰价（元/百万 token，空格分隔）")
    require(
        input("> ").split() == [frozen["model"], frozen["service"], "0.04", "2", "8"]
    )
    print("输入官网生效时间（北京时间 YYYY-MM-DD HH:MM）")
    effective = datetime.strptime(input("> "), "%Y-%m-%d %H:%M").replace(tzinfo=BJ)
    require(effective <= datetime.now(BJ))
    m = {
        "run": run,
        "source": "真实",
        "part": part,
        "terms": frozen,
        "history": h,
        "prior": list(prior),
        "peer": peer,
        "date": today(),
        "checked_at": datetime.now(BJ).isoformat(),
        "effective": effective.isoformat(),
        "plan": plan(x, run)[0] if part == "A" else [],
    }
    show(m)
    n, amount = CAP[part]
    print(
        "仅授权",
        part,
        "外发虚构居民本人画像、经历、所见、计划、生理、选项及相应本人内在状态。首笔可计费。无硬计费上界。故障停两组，不续跑。",
    )
    phrase = f"本人已核实官方模型价格、账户和新密钥，同意P3.4B-2 {part}最多{n}次{amount}微元 {digest(m)}"
    print(phrase)
    require(
        input("> ") == phrase
        and pilot_local.terminal()
        and m["date"] == today()
        and frozen == terms()
    )
    return m


def consume(part, m):
    f = root(part)
    require(not exists(f))
    append(marker(part), digest(m))
    f.mkdir(mode=0o700)
    append(f / "manifest.json", m)


def live(part):
    f = root(part)
    other = "A" if part == "B" else "B"
    require(pilot_local.terminal() and not exists(f))
    a = Prefix(pilot_local.directory())
    with exclusive(a) as lock, TemporaryDirectory() as tmp:
        path = Path(tmp)
        with offline():
            h, x = audit(path, a)
            require(not exists(f) and dry(path / "preflight") == read(PUBLIC))
            if part == "A":
                require(mock(path / "paired", "H", x)["analysis"]["complete"] == 9)
            peer = stamp(other)
            prior = (0, 0)
            if peer:
                result = inspect(other, h, x, True)
                prior = result["cost"]["attempts"], result["cost"]["estimated"]
        m = authorize(part, h, prior, peer, x)

        def stable():
            return (
                not lock.closed
                and a.unchanged()
                and stamp(other) == peer
                and fingerprint(a) == h["seal"]
                and terms() == m["terms"]
                and today() == m["date"]
            )

        require(stable() and not exists(f))
        secret = pilot_local.read_credential()
        require(stable())
        consume(part, m)

        def authority(preflight=False):
            for p in [marker(part), f, f / "manifest.json"] + (
                [] if preflight else [f / DB]
            ):
                protect(p, False)
            return (
                stable()
                and read(marker(part)) == digest(m)
                and read(f / "manifest.json") == m
            )

        stage = Stage(f / DB, part, prior, approval=m, authority=authority)
        with closing(stage.db):
            show(
                execute(f, x if part == "A" else None, m, stage, Adapter(stage, secret))
            )


def cli(args):
    if not args:
        print(
            "P3.4B-2 单选，前五项离线，最后两项各自仅限本人交互授权付费",
            *MODES,
            *OPTIONS,
        )
        return
    if len(args) != 1 or args[0] not in (*MODES, *OPTIONS):
        raise SystemExit(2)
    mode = args[0]
    if mode in OPTIONS:
        return live(OPTIONS[mode])
    with offline(), TemporaryDirectory() as tmp:
        if mode == "--dry-run":
            out = Path(mkdtemp(prefix="eden342-synthetic-"))
            show(dry(out))
            print("合成目录", out)
            return
        for part in CAP:
            f = root(part)
            if exists(f):
                print(
                    part,
                    "已消费，禁止重启",
                    costs(f) if (f / DB).exists() else "缺少账本",
                )
            else:
                print(part, "未执行，行为未观测")
        out = (
            Path(mkdtemp(prefix="eden342-history-"))
            if mode == "--diagnose-history"
            else Path(tmp)
        )
        h, x = audit(out, Prefix(pilot_local.directory()))
        print(
            "历史估算微元",
            h["project"],
            "阶段前余额",
            h["available"],
            "13 笔 H 一致，真实新增 0",
        )
        if mode == "--diagnose-history":
            print("固定发言推演", len(diagnose(out, x)), "私有诊断目录", out)
            for name in ("full", "short"):
                v = mock(out / name, "H", x, low_usage=name == "full")
                print(name, v["stop"], v["cost"]["attempts"], v["analysis"]["missing"])
                require(
                    v["safe"]
                    and v["cost"]["attempts"] == (27 if name == "full" else 20)
                )
            return
        prior = [0, 0]
        peer = None
        for part in sorted(
            (k for k in CAP if exists(root(k))),
            key=lambda k: read(root(k) / "manifest.json")["peer"] is not None,
        ):
            f = root(part)
            m = read(f / "manifest.json")
            require(m["prior"] == prior and m["peer"] == peer)
            v = inspect(part, h, x)
            cost = v["cost"]
            prior = [prior[0] + cost["attempts"], prior[1] + cost["estimated"]]
            print(
                part,
                v["stop"],
                "封存核验",
                v["safe"],
                "缺口",
                v["gap"],
                "账本领先行",
                v["ledger_ahead"],
            )
            if mode == "--report":
                target = Path(mkdtemp(prefix="eden342-analysis-")) / (part + ".json")
                append(target, {"来源": "真实，限已提交前缀", **v})
                print("私有报告", target)
            if not v["safe"]:
                print("故障冻结两项，仅核查完整前缀")
                return
            peer = stamp(part)
        print(
            "累计估算微元",
            h["project"] + prior[1],
            "估算余额",
            h["available"] - prior[1],
            "供应商金额未确认",
        )
        if peer is None:
            if mode == "--replay":
                require(dry(out / "days") == read(PUBLIC))
                print("三模式合成回放一致")
            if mode == "--report":
                show(read(PUBLIC))


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - suppress private material
        raise SystemExit(
            "停止。请核对终端、授权、历史证据、计价、账本及检查点，禁止重发。"
        ) from None
