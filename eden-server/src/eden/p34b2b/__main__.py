import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from .. import pilot_local
from ..p33br_audit import DB, Prefix
from ..p33br_budget import append, exclusive
from ..p34a_budget import neutral
from ..p34b2.run import costs
from ..p34b2a.regression import regression
from ..pilot import offline, require
from ..projection import digest
from .analysis import markdown
from .budget import VERSION
from .diagnose import history_report
from .experiment import CAP, execute, fresh, manifest, preflight, replay, root
from .history import verified


def prepare(tmp):
    record, cps, h = verified(tmp)
    nodes, report = history_report(tmp, cps)
    return record, cps, h, nodes, report


def rehearsal(tmp, data):
    for part in CAP:
        f = tmp / part
        m = manifest(part, data, True)
        execute(f, m, data)
        result = replay(f, data, True)
        require(fresh(f) is False and result == replay(f, data, True))
        require(result["stop"] == ("完整配对" if part == "A" else "完整晚间"))
        require(result["cost"]["usage"]["prompt_cache_hit_tokens"] == 0)
        print(
            part, "全未命中内存模拟回放一致", result["stop"], result["cost"]["attempts"]
        )
        if part == "A":
            partial = tmp / "short"
            execute(partial, m, data, handler=neutral)
            stopped = replay(partial, data, True)
            require(
                stopped["stop"] == "逐笔余额不足，未完成"
                and stopped["cost"]["attempts"] < 18
            )
            print("A 额度不足模拟", stopped["cost"]["attempts"], "笔后安全停止")


def publish(part, data):
    f = root(part)
    if (f / DB).exists():
        print(costs(f))
    result = replay(f, data, False)
    out = Path(mkdtemp(prefix="eden-people-audit-")) / "P3_4B2B_R_REAL_ANALYSIS.md"
    out.write_text(markdown(result))
    print("脱敏结果", out, result["stop"])


def cli(args):
    if not args:
        print(
            "离线 --dry-run | --replay-history | --replay A|B  本地独立授权 --live A|B"
        )
        return
    mode = args[0]
    part = args[1] if len(args) == 2 else None
    require(
        (len(args) == 1 and mode in ("--dry-run", "--replay-history"))
        or (part in CAP and mode in ("--live", "--replay"))
    )
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        with offline():
            if part and mode == "--replay" and fresh(root(part)):
                print(part, "未运行")
                return
            try:
                data = prepare(path)
            except FileNotFoundError:
                raise SystemExit(
                    "封存或基线缺失，真实历史未核验，禁止付费。可独立运行合成测试 test_people.py。"
                ) from None
            _, _, h, _nodes, report = data
            print("封存回放通过，历史估算及余额（微元）", h["project"], h["available"])
            print(
                "历史选择",
                report["choices"],
                "移动",
                report["moves"],
                "1219",
                report["ordinary"],
            )
            print(
                VERSION,
                "A 串行滚动预留范围（微元）",
                report["individual_range"],
                "最多",
                CAP["A"][0],
                "笔，上限",
                CAP["A"][1],
            )
            print("工程估算无法保证实际计费上限。B 独立授权，不自动启动。")
            for k in CAP:
                print(k, "未运行" if fresh(root(k)) else "已锁定，请离线审计")
            if mode == "--replay":
                return publish(part, data)
            if part is None:
                if mode == "--dry-run":
                    rehearsal(path, data)
                    regression()
                out = Path(mkdtemp(prefix="eden-people-"))
                append(out / "history.json", report)
                for k in CAP:
                    m = manifest(k, data, False)
                    preflight(m)
                    append(out / (k + ".json"), m)
                    print(k, "预演摘要", digest(m))
                print("私有报告", out, "本次真实出站 0")
                return
            m = manifest(part, data, False)
            preflight(m)
            require(fresh(root(part)))
            require(pilot_local.terminal())
            prefix = Prefix(pilot_local.directory())
        with exclusive(prefix) as lock:
            for other in CAP:
                if not fresh(root(other)):
                    with offline():
                        require(other != part)
                        prior = replay(root(other), data, False)
                        require(prior["stop"] in ("完整晚间", "完整配对"))
                        m["prior"] = [
                            prior["cost"]["attempts"],
                            prior["cost"]["estimated"],
                        ]
            print(part, "授权前摘要", digest(m))
            try:
                execute(root(part), m, data, lock=lock)
            finally:
                if (root(part) / "checkpoint.json").exists():
                    with offline():
                        publish(part, data)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001
        raise SystemExit(
            "核验未完成，禁止付费、重发或续跑。请检查封存、预算及账本。"
        ) from None
