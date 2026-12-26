"""Manual console only. Never resume or combine paid parts."""

import json
import logging
import os
import sys
from contextlib import closing
from datetime import datetime
from hashlib import sha256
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
from ..p34a_route import ROOT
from ..p34a_run import save
from ..pilot import offline, require
from ..projection import digest
from .budget import CAP, Stage, root, terms
from .history import Snapshot, evidence
from .probe import plan
from .report import render
from .run import check, costs, dry, execute, public

PUBLIC = ROOT / "reports/p34a3/sample.json"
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
    paths = [
        marker(part),
        *(
            f / n
            for n in (
                "manifest.json",
                "checkpoint.json",
                "bundle.json",
                DB,
                "sealed.json",
            )
        ),
    ]
    for p in [f, *paths]:
        protect(p, False)
    require(not any(os.path.lexists(str(f / DB) + s) for s in ("-wal", "-journal")))
    return digest([sha256(p.read_bytes()).hexdigest() for p in paths])


def inspect(part, h, x, strict=False):
    f = root(part)
    for p in (f, marker(part), f / "manifest.json", f / "checkpoint.json", f / DB):
        protect(p, False)
    m = read(f / "manifest.json")
    require(read(marker(part)) == digest(m) and m["part"] == part and m["history"] == h)
    if strict:
        require(m["peer"] is None and m["prior"] == [0, 0])
    result = check(f, x, m, archived=not strict)
    if result and (f / "sealed.json").is_file():
        require(
            read(f / "sealed.json")
            == digest([m, read(f / "bundle.json"), read(f / "checkpoint.json")])
        )
    else:
        require(not strict)
        print(part, "未封存，仅核验最后完整前缀，禁止重启或启动另一部分。")
    if strict:
        require(
            result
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
        "外发虚构居民本人画像、经历、所见、计划、生理与选项。首笔可计费。无硬计费上界。故障停两组，不续跑。",
    )
    phrase = f"本人已核实官方模型价格、账户和新密钥，同意{part}最多{n}次{amount}微元 {digest(m)}"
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
            require(not exists(f) and public(dry(path / "preflight")) == read(PUBLIC))
            h, b = evidence(a)
            x = Snapshot(path / "base", b)
            validate(x)
            require(dry(path / "historical", x)["A"]["safe"])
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
                and evidence(a, False)[0] == h
                and terms() == m["terms"]
                and today() == m["date"]
            )

        require(stable() and not exists(f))
        secret = pilot_local.read_credential()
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


def validate(x):
    rows = x.matrix()
    for r in rows:
        choice = r["choice"]
        accepted = r["response"] == "accept" and choice != "withdraw"
        expected = (
            "withdrawn"
            if choice == "withdraw"
            else {"accept": "accepted", "decline": "declined", "silent": "pending"}[
                r["response"]
            ]
        )
        if not (
            r["status"] == expected
            and r["blocked"] == (accepted and choice != "continue")
            and r["chats"] == int(accepted and choice == "continue")
            and not r["speech"]
        ):
            print("裁定首个分叉", r)
            require(False)
    return rows


def cli(args):
    if not args:
        print("P3.4A-3 单选。离线", *MODES, "。仅本人交互付费", *OPTIONS)
        return
    if len(args) != 1 or args[0] not in (*MODES, *OPTIONS):
        raise SystemExit(2)
    mode = args[0]
    if mode in OPTIONS:
        return live(OPTIONS[mode])
    with offline(), TemporaryDirectory() as tmp:
        if mode == "--dry-run":
            out = Path(mkdtemp(prefix="eden343-")) / "synthetic"
            show(public(dry(out)))
            print(out)
            return
        active = [k for k in CAP if exists(root(k))]
        for k in CAP:
            if k not in active:
                print(k, "未执行 / 未观测")
            elif (root(k) / DB).is_file():
                print(k, "已消费", costs(root(k)))
            else:
                print(k, "标记或目录存在，账本缺失，禁止启动")
        if mode == "--status":
            history, _ = evidence(Prefix(pilot_local.directory()), False)
            print(
                "历史核账（微元）",
                history["project"],
                "，本阶段前可用",
                history["available"],
            )
            return
        if not active and mode in ("--report", "--replay"):
            if mode == "--report":
                show(read(PUBLIC))
            else:
                require(public(dry(Path(tmp) / "sample")) == read(PUBLIC))
                print("合成复验一致，新增真实请求 0")
            return
        h, b = evidence(Prefix(pilot_local.directory()))
        x = Snapshot(Path(tmp) / "snapshot", b)
        if mode == "--diagnose-history":
            rows = validate(x)
            out = Path(mkdtemp(prefix="eden343-audit-"))
            save(out / "matrix.json", rows)
            show(
                {
                    "history": h,
                    "branches": len(rows),
                    "probe": plan(x, "diagnostic")[0][:4],
                }
            )
            print("四组回放一致，新增请求 0。分支明细", out)
            return
        for k in active:
            v = inspect(k, h, x)
            if mode == "--report" and v:
                report = dict(
                    part=k,
                    generated=datetime.now(BJ).isoformat(),
                    source="真实，A 的裁定仅为固定对方接受的离线推演。两部分独立，历史非随机对照。",
                    **v,
                )
                show(report)
                save(root(k) / "analysis.json", report)
                path = root(k) / (
                    "analysis-" + datetime.now(BJ).strftime("%Y%m%d-%H%M%S-%f") + ".md"
                )
                with path.open("x") as output:
                    output.write(render(report))
                print(path)
            print(k, "离线回放一致，新增请求 0")


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - suppress private material
        raise SystemExit(
            "停止。请核对终端、授权、历史证据、计价、账本及检查点，禁止重发。"
        ) from None
