import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from .. import pilot_local
from ..p33br_audit import DB, Prefix
from ..p33br_budget import append, exclusive
from ..p34b2.run import costs
from ..p34b2a.regression import regression
from ..pilot import offline, require
from ..projection import digest
from .diagnose import history_report
from .experiment import CAP, execute, fresh, manifest, replay, root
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
        print(part, "内存模拟回放一致", result["stop"], result["cost"]["attempts"])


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
                "A 整组预留估算",
                report["reserve"],
                "上限",
                CAP["A"][1],
                "可信上界",
                manifest("A", data, False)["terms"]["bound"],
            )
            for k in CAP:
                print(k, "未运行" if fresh(root(k)) else "已锁定，请离线审计")
            if mode == "--replay":
                f = root(part)
                if (f / DB).exists():
                    print(costs(f))
                result = replay(f, data, False)
                out = Path(mkdtemp()) / "P3_4B2B_REAL_ANALYSIS.md"
                out.write_text(
                    f"# P3.4B-2B {part} 单组回放\n\n仅描述已提交记录。供应商实扣未确认。\n\n```json\n"
                    + json.dumps(result, ensure_ascii=False, indent=2)
                    + "\n```\n"
                )
                print("脱敏结果", out)
                return
            if part is None:
                if mode == "--dry-run":
                    rehearsal(path, data)
                    regression()
                out = Path(mkdtemp(prefix="eden-people-"))
                append(out / "history.json", report)
                for k in CAP:
                    m = manifest(k, data, False)
                    append(out / (k + ".json"), m)
                    print(k, "预演摘要", digest(m))
                print("私有报告", out, "本次真实出站 0")
                return
            m = manifest(part, data, False)
            print(part, "授权前摘要", digest(m))
            if m["terms"]["bound"] is None or (
                part == "A" and report["reserve"] > CAP["A"][1]
            ):
                raise SystemExit(
                    "可信 token 上界或整组预算不满足，停止在预演，未读取密钥。"
                )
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
            execute(root(part), m, data, lock=lock)
            print("已停止，请离线回放", part)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    try:
        cli(sys.argv[1:])
    except (Exception, KeyboardInterrupt):  # noqa: BLE001
        raise SystemExit(
            "核验未完成，禁止付费、重发或续跑。请检查封存、预算及账本。"
        ) from None
