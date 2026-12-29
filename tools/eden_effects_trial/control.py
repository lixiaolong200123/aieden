"""Human review is a local trust boundary, never an automated signature."""

import getpass
import json
import os
import sys
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path

from eden import pilot_local
from eden.p33br_audit import Prefix
from eden.p33br_budget import exclusive, today
from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_target_live import control as old

from . import ledger, plan
from .analysis import analyze

PACKAGE = Path(__file__).resolve().parent
PIN = plan.OUT / "design.json"
_active = ContextVar("trial", default=None)


def directory():
    return pilot_local.directory().with_name(".aieden-effects-4c-v1")


def source():
    files = {}
    for p in sorted(PACKAGE.rglob("*")):
        if "__pycache__" in p.parts or p.name == ".DS_Store":
            continue
        require(not p.is_symlink())
        if p.is_file():
            files[str(p.relative_to(PACKAGE))] = sha256(p.read_bytes()).hexdigest()
    return digest(files)


def release():
    git = old.git
    head = git("rev-parse", "HEAD")
    require(
        git("rev-parse", head + "^") == plan.BASE
        and git("rev-parse", plan.BASE + "^")
        == "5c5a7fc444ffb212dbd70f85b1c507c1ba522138"
    )
    require(
        not git(
            "diff",
            "--name-only",
            plan.BASE,
            head,
            "--",
            ".",
            ":!tools/eden_effects_trial",
            ":!reports/p34b2c4c",
            ":!docs/P3_4B2C4C_*.md",
        )
    )
    require(
        not git(
            "status",
            "--porcelain",
            "-uall",
            "--",
            "tools",
            "eden-server/src",
            "configs",
            "shared",
            "reports",
            "docs",
        )
    )
    require(not git("diff", "--name-only", "HEAD", "--", "."))
    require(
        git("show", head + ":reports/p34b2c4c/design.json") == PIN.read_text().strip()
    )
    return head


def pin(plan_id):
    return {"freeze": plan_id, "source": source(), "base": plan.BASE}


def evidence():
    j = plan.h.audit.j
    proof = plan.h.audit.PROOF
    return digest(
        [
            old.originals(),
            j.inventory(old.directory()),
            j.checked(proof),
            sha256(proof.read_bytes()).hexdigest(),
        ]
    )


def manifest(d, head, inventory):
    return {
        "mode": "live",
        "release": head,
        "date": today(),
        "originals": inventory,
        "design": digest(d),
        "plan": d,
        "review": digest(pin(digest(d))),
        "source": source(),
    }


def stable(m, lock):
    require(
        lock is not None
        and not lock.closed
        and old.environment()
        and not sys.flags.optimize
    )
    with offline():
        require(m == manifest(m["plan"], release(), evidence()))
        require(json.loads(PIN.read_bytes()) == pin(m["design"]))


def approve(m, lock):
    stable(m, lock)
    require(ledger.fresh(directory()))
    print(
        "北京日期",
        m["date"],
        "启用版",
        m["release"],
        "设计",
        m["review"],
        "当日清单",
        digest(m),
    )
    print("仅在总设计师已明确批准本提交和设计实付时继续。")
    require(
        input("人工录入批准的完整提交与设计摘要 > ").split()
        == [m["release"], m["review"]]
    )
    print(
        "向 DeepSeek 外发 A02、A03 的人物背景、状态、计划、经历、局部同伴引用、菜单与候选动作说明。"
    )
    print("请重核官方服务条款、版本、输出计费范围、权限和费率。差异或不明请退出。")
    print(
        "按供应商官方文档逐项复核 https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
    )
    print("https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/")
    print(plan.SERVICE, m["plan"]["budget"], m["plan"]["slots"])
    print("请核对全项目及当日账目、其他未结风险、密钥轮换与本机唯一消费目录。")
    require(
        input("录入核实的模型、服务版本、峰价和闲价各三项 > ").split()
        == [
            plan.SERVICE["model"],
            plan.SERVICE["service"],
            "0.04",
            "2",
            "8",
            "0.02",
            "1",
            "4",
        ]
    )
    require(
        input("录入累计峰价微元、其他未对账用量和未结预留微元 > ").split()
        == [str(plan.PAST), "0", "0"]
    )
    phrase = f"本人已核对批准与条款及新密钥，承担估算超支风险，授权4C最多12次244044微元，异常即停永不续发 {digest(m)}"
    print(phrase)
    require(input("> ") == phrase)
    stable(m, lock)
    require(ledger.fresh(directory()))


def key():
    import termios

    fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    try:
        require(
            os.isatty(fd) and os.tcgetpgrp(fd) == os.getpgrp() and termios.tcgetattr(fd)
        )
        with patch_fallback():
            value = getpass.getpass("仅限已轮换的新密钥 > ")
        require(
            16 <= len(value) <= 256
            and value.isascii()
            and value.isprintable()
            and " " not in value
        )
        return value
    finally:
        os.close(fd)


def patch_fallback():
    from unittest.mock import patch

    return patch.object(getpass, "fallback_getpass", side_effect=PermissionError)


def active(m, secret):
    auth = _active.get()
    return auth is not None and auth == (digest(m), id(secret))


def launch():
    from .runner import run

    require(old.environment() and ledger.fresh(directory()))
    with offline():
        head = release()
        before = evidence()
        d, bodies = plan.freeze()
        prefix = Prefix(pilot_local.directory())
    with exclusive(prefix) as lock:
        m = manifest(d, head, before)
        approve(m, lock)
        require(prefix.unchanged())
        secret = key()
        token = _active.set((digest(m), id(secret)))

        def guard():
            require(active(m, secret) and prefix.unchanged())
            stable(m, lock)

        try:
            run(directory(), m, bodies, guard, secret=secret)
        finally:
            _active.reset(token)
            secret = None
        return verify()


def verify():
    f = directory()
    if ledger.fresh(f):
        return analyze()
    m = ledger.read(f / "hold")
    require(m["mode"] == "live" and m["review"] == digest(pin(m["design"])))
    require(m["design"] == json.loads(PIN.read_bytes())["freeze"])
    require(m["plan"]["menu"] == digest(plan.h.public()["menus"]))
    return analyze(ledger.inspect(f, m))
