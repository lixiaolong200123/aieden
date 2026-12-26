"""Owner-only P3.4A-2 console. No production route imports this module."""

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

from . import p34a, pilot_local
from .flash_budget import BJ
from .p33_budget import readonly
from .p33br_audit import DB, Prefix, protect
from .p33br_budget import append, exclusive, today
from .p34a2_budget import GroupStage, audit, read, root, terms
from .p34a2_fixture import diagnose
from .p34a2_route import GROUPS
from .p34a2_run import accounting, dry, group, ledger, replay, summary
from .p34a_budget import Adapter
from .p34a_route import ROOT
from .p34a_run import save
from .pilot import offline, require
from .projection import digest

PUBLIC = ROOT / "reports/p34a2"
STRATEGIES = ("continue", "first")
HELP = "scripts/run_p34a2_local.zsh --dry-run | --diagnose-history | --status | --report | --replay | --live"


def show(s):
    print(s["source"], " 模拟分钟 / 节点 / F / 当面选择 / 置换变化 / 峰值批预留微元")
    for g in GROUPS:
        v = s["groups"].get(g)
        if not v:
            print(g, "未观测")
            continue
        t = v["total"]
        print(
            g,
            v["end"],
            t["nodes"],
            t["F"],
            t["face_rate"],
            t["changed"],
            v["max_batch"],
            v["stop"],
            t["support"],
        )
    print("共同截止", s["comparison"].get("end"), "，仅作探索。")


def inspect(out, check):
    m = read(out / "manifest.json")
    real = m.get("source") == "真实"
    if real:
        require(
            read(root().with_suffix(".consumed")) == digest(m) and out.name == m["run"]
        )
    else:
        require(m["terms"] == terms())
    bundles = {}
    for g in m["terms"]["order"]:
        f = out / g
        if real and (f / DB).is_file():
            with closing(readonly(f / DB)) as db:
                print(g, accounting(ledger(db)))
        if not (f / "bundle.json").exists():
            require(real)
            if (f / "checkpoint.json").exists():
                if check:
                    replay(f)
                print(g, "中断，仅有检查点", read(f / "checkpoint.json")["data"]["end"])
            continue
        require(not real or (f / DB).is_file())
        bundles[g] = replay(f) if check else read(f / "bundle.json")
    s = summary(m["source"], bundles)
    if (out / "summary.json").exists():
        require(s == read(out / "summary.json"))
    show(s)
    if check:
        print("离线回放一致，新增请求 0")
    else:
        print(json.dumps(s, ensure_ascii=False, indent=2))


def acceptance():
    return {
        "terms": digest(terms()),
        "samples": {
            st: digest(read(PUBLIC / st / "summary.json")) for st in STRATEGIES
        },
    }


def seal(folder):
    return {
        n: sha256((folder / n).read_bytes()).hexdigest()
        for n in (DB, "bundle.json", "checkpoint.json")
    }


def live():
    base = root()
    require(pilot_local.terminal() and not p34a.exists(base))
    frozen = terms()
    require(read(PUBLIC / "acceptance.json") == acceptance())
    with offline(), TemporaryDirectory() as tmp:
        checks = {}
        for strategy in STRATEGIES:
            s = dry(Path(tmp) / strategy, strategy)
            require(s == read(PUBLIC / strategy / "summary.json"))
            show(s)
            checks[strategy] = {
                "digest": digest(s),
                "max_batch": {g: v["max_batch"] for g, v in s["groups"].items()},
            }
        require(p34a.replay(p34a.root())["end"] == 1860)
        a = Prefix(pilot_local.directory())
    with exclusive(a) as lock:
        h, _ = audit(a)
        require(h["available"] > 0 and not p34a.exists(base))
        print(
            "请本人查阅下列官方页面核实账户可用模型与当前有效峰价。无法确认、存在更严限制或不一致请退出。"
        )
        print(*frozen["evidence"], sep="\n")
        print(
            "deepseek-flash / DeepSeek-V4.1-Flash-1214，命中、未命中、输出每百万 token 0.04、2、8 元。非思考 JSON，输出最多256。"
        )
        print("请按官网输入当前模型别名、版本、命中/未命中/输出峰价，用空格分隔。")
        require(
            input("> ").split()
            == [frozen["model"], frozen["service"], "0.04", "2", "8"]
        )
        print("输入官方价格生效时间（北京时间 YYYY-MM-DD HH:MM）")
        effective = datetime.strptime(input("> "), "%Y-%m-%d %H:%M").replace(tzinfo=BJ)
        require(effective <= datetime.now(BJ))
        m = {
            "run": uuid4().hex,
            "source": "真实",
            "history": h,
            "terms": frozen,
            "preflight": checks,
            "date": today(),
            "effective": effective.isoformat(),
            "checked_at": datetime.now(BJ).isoformat(),
            "verification": "所有者在本机核实官方来源、账户可用性与新密钥",
        }
        print(json.dumps(m, ensure_ascii=False, indent=2))
        print(
            "外发虚构居民本人画像、所见、作息、生理、经历、听闻及候选。每组24次/10万微元，全轮96次/40万微元，项目100万微元。无供应商硬上限。"
        )
        print(
            "同刻全批预留，仅单组不足时转下一组。共享不足或任何故障停全轮，无重试或续跑。首笔即可能计费。"
        )
        phrase = f"已核实模型价格和新密钥，同意本轮四组最多96次0.40元 {digest(m)}"
        print(phrase)
        require(
            input("> ") == phrase
            and pilot_local.terminal()
            and frozen == terms()
            and audit(a)[0] == h
            and today() == m["date"]
            and not p34a.exists(base)
        )
        secret = pilot_local.read_credential()
        marker = base.with_suffix(".consumed")
        append(marker, digest(m))
        out = base / m["run"]
        out.mkdir(mode=0o700, parents=True)
        auth = out / "manifest.json"
        append(auth, m)
        bundles = {}
        sealed = {}
        prior = (0, 0)
        for g in frozen["order"]:
            folder = out / g
            folder.mkdir()

            def authority(preflight=False, folder=folder):
                for p in [base, marker, out, auth, folder] + (
                    [] if preflight else [folder / DB]
                ):
                    protect(p, False)
                return (
                    not lock.closed
                    and read(marker) == digest(m)
                    and read(auth) == m
                    and audit(a)[0] == h
                    and all(seal(out / k) == v for k, v in sealed.items())
                )

            stage = GroupStage(folder / DB, g, prior, approval=m, authority=authority)
            with closing(stage.db):
                adapter = Adapter(stage, secret)
                try:
                    b = bundles[g] = group(folder, g, stage, adapter)
                finally:
                    adapter.secret = None
                cost = b["summary"]["cost"]
                prior = (
                    prior[0] + cost["attempts"],
                    prior[1] + cost["estimated"] + cost["unknown"] + cost["held"],
                )
                require(authority() and ledger(stage.db) == b["bills"])
            sealed[g] = seal(folder)
            s = summary("真实", bundles)
            save(out / "summary.json", s)
            if b["record"]["stop"] != "完整一天" and not (
                stage.local_stop and b["record"]["stop"].startswith("整批停止 ")
            ):
                break
        show(s)


def cli(args):
    if not args:
        print(HELP)
        return
    if args == ["--live"]:
        return live()
    if len(args) != 1 or args[0] not in (
        "--dry-run",
        "--diagnose-history",
        "--status",
        "--report",
        "--replay",
    ):
        raise SystemExit(2)
    with offline():
        if args[0] in ("--dry-run", "--diagnose-history"):
            out = Path(mkdtemp(prefix="eden-p34a2-"))
            print(out)
            if args[0] == "--diagnose-history":
                print(json.dumps(diagnose(out), ensure_ascii=False, indent=2))
            else:
                for strategy in STRATEGIES:
                    show(dry(out / strategy, strategy))
            return
        if p34a.exists(root()):
            print("授权标记或运行目录存在。仅可离线核查，禁止重启。")
            if not root().is_dir():
                print("仅有消费标记，未能核实账本，停止核查。")
                return
            protect(root(), False)
            (out,) = list(root().iterdir())
            if args[0] == "--status":
                totals = {"attempts": 0, "estimated": 0, "held": 0, "unknown": 0}
                for g in GROUPS:
                    if (out / g / DB).is_file():
                        with closing(readonly(out / g / DB)) as db:
                            cost = accounting(ledger(db))
                            print(g, cost)
                            for key in totals:
                                totals[key] += cost[key]
                print("本轮合计（微元，未知按预留占用）", totals)
                return
            inspect(out, args[0] == "--replay")
        else:
            print("真实实验未执行，真实请求 0。")
            if args[0] != "--status":
                for strategy in STRATEGIES:
                    inspect(PUBLIC / strategy, args[0] == "--replay")


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - suppress provider details
        raise SystemExit(
            "停止。请核对本机终端、私有证据、清单、计价和检查点，禁止重发。"
        ) from None
