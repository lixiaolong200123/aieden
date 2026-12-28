"""Version and owner gates. No paid authority can be loaded from a file."""

import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from eden import deepseek, pilot_local
from eden.p33br_audit import protect
from eden.p33br_budget import today
from eden.pilot import require
from eden.projection import digest

from tools.eden_target_branch.__main__ import design
from tools.eden_target_branch.evidence import (
    ROOT,
    TERMS,
    fingerprint,
    isolated,
    originals,
)

BASE = "50bf881692470a5f9803a3bffd7866eaa7342816"
DESIGN = "6140fdadf16eace72bdcfed146cf777fb7d6529fdd0baaeb08dc62c29b3de5b5"
SOURCE = "546c8cad9d286db1bb147c20fcca69a517cbba894671787b7e2cc79439129e60"
EVIDENCE = "bf05158e6652404289b1fe37b4f1a1a754cae5cb3192bfc95250c2ad617de625"
VERSION = "p34b2c3b-controlled-v1"
PACKAGE = Path(__file__).resolve().parent
TERMS_LIVE = TERMS | {"version": VERSION, "paid": True}


def directory():
    # Fixed per OS user across checkouts. Never enter the historical .eden-* inventory.
    return pilot_local.directory().with_name(".aieden-target-3b-B")


def marker():
    return directory().with_suffix(".consumed")


def fresh():
    return not any(os.path.lexists(p) for p in (directory(), marker()))


def code():
    files = {}
    for p in sorted(PACKAGE.rglob("*")):
        if "__pycache__" in p.parts or p.name == ".DS_Store":
            continue
        require(not p.is_symlink())
        if p.is_file():
            files[str(p.relative_to(PACKAGE))] = sha256(p.read_bytes()).hexdigest()
    return digest(files)


def git(*args):
    return (
        subprocess.check_output(
            ["git", *args],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
            env={"PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0"},
        )
        .decode()
        .strip()
    )


def release():
    head = git("rev-parse", "HEAD")
    require(git("merge-base", BASE, head) == BASE)
    require(
        not git(
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            "tools/eden_target_live",
            "tools/eden_target_branch",
            "reports/p34b2c3b",
        )
    )
    pin = "reports/p34b2c3b-live/source.sha256"
    require(code() == git("show", head + ":" + pin) == (ROOT / pin).read_text().strip())
    return head


def preflight():
    with isolated():
        expected, report = design()
        require(
            report["design"] == DESIGN
            and report["source"] == SOURCE
            and sha256(
                (ROOT / "reports/p34b2c3b/summary.json").read_bytes()
            ).hexdigest()
            == EVIDENCE
        )
        return expected, originals()


def manifest(seal, head, date, mode):
    return {
        "base": BASE,
        "design": DESIGN,
        "acceptance": EVIDENCE,
        "branch": "B",
        "release": head,
        "code": code(),
        "date": date,
        "originals": seal,
        "mode": mode,
        "terms": TERMS_LIVE,
        "project": 265973,
        "available": 734027,
    }


def environment():
    return (
        pilot_local.terminal()
        and not sys.flags.optimize
        and not os.getenv("SSLKEYLOGFILE")
        and deepseek.URL == TERMS_LIVE["endpoint"]
        and deepseek.MODEL == TERMS_LIVE["model"]
        and deepseek.CONNECT == 4
        and deepseek.OUTPUT == 256
        and deepseek.CONTRACT == "pick-v1"
    )


def stable(m, lock, consumed=False):
    require(
        not lock.closed
        and environment()
        and m["mode"] == "live"
        and today() == m["date"]
    )
    with isolated():
        require(
            fingerprint() == SOURCE
            and manifest(originals(), release(), today(), "live") == m
        )
    require(today() == m["date"])
    if consumed:
        folder = directory()
        for p in (marker(), folder, folder / "manifest.json", folder / "audit.sqlite3"):
            protect(p, False)
        from eden.memory import compact

        require(
            marker().read_text() == compact(digest(m)) + "\n"
            and (folder / "manifest.json").read_text() == compact(m) + "\n"
        )
    else:
        require(fresh())


def confirm(m, lock):
    stable(m, lock)
    require(
        input(
            "录入总设计师已批准实付的启用版完整提交号和基线设计摘要，未获批准请退出 > "
        ).split()
        == [m["release"], DESIGN]
    )
    print("当日清单摘要", digest(m))
    print("新 B 单轨 TARGET，原三人个人状态、经历、菜单和后续互动将发送至 DeepSeek。")
    print("开发版", BASE, "设计", DESIGN, "启用版", m["release"], "北京日期", m["date"])
    print(
        "首批 A02、A03 共 34552 微元。项目已用 265973，可用 734027。项目与日限额各 1000000。"
    )
    print("非思考 JSON pick-v1 默认采样，输出 256，连接 4 秒，总时限 60 秒，不重试。")
    print(
        "工程估算不保证实际扣费上限。异常即冻结，不可续发或补样。请核对启用版审查、权限、新密钥及输入输出计费。"
    )
    print("https://api-docs.deepseek.com/zh-cn/quick_start/pricing/")
    print("https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/")
    print(
        deepseek.URL,
        "deepseek-flash",
        TERMS_LIVE["service"],
        "峰价 0.04 2 8，空闲 0.02 1 4 元/百万 Token",
    )
    require(
        input("核对后输入模型别名、版本、峰价三项、空闲三项 > ").split()
        == ["deepseek-flash", TERMS_LIVE["service"], "0.04", "2", "8", "0.02", "1", "4"]
    )
    phrase = f"已确认总设计师通过启用版审查、协议及新密钥，授权新B {m['date']} 最多24次 120000微元 {digest(m)}"
    print(phrase)
    require(input("> ") == phrase)
    stable(m, lock)
