"""Only the owner console can establish a fresh one-shot 4D capability."""

import json
import sys
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_effects_trial import control as prior

from . import branch as b
from . import privacy
from .journal import LIMIT, PAST, Trial, disk, execute, read

root = b.plan.ROOT
package = Path(__file__).resolve().parent
out = root / "reports/p34b2c4d"
pin = out / "design.json"
base = "86118aa1dfe6a6b2fa56cf46f1cca9beb6e554a5"
git = prior.old.git
authority = ContextVar("dialogue", default=None)


def directory():
    return prior.pilot_local.directory().with_name(".aieden-dialogue-4d-v1")


def inventory():
    f = prior.directory()
    return digest(
        [
            prior.evidence(),
            [
                (x.name, disk.checked(x)[2], sha256(x.read_bytes()).hexdigest())
                for x in [disk.marker(f), *sorted(f.iterdir())]
            ],
        ]
    )


def sources():
    paths = [
        root / "eden-server/src",
        root / "tools",
        root / "configs",
        root / "shared",
    ]
    files = {}
    tracked = set(
        git(
            "ls-files", "--", "tools", "eden-server/src", "configs", "shared"
        ).splitlines()
    )
    for p in [
        root / "docs/P3_4B2C4D_PROTOCOL.md",
        *sorted({f for d in paths for f in d.rglob("*")}),
    ]:
        if "__pycache__" in p.parts or p.name == ".DS_Store":
            continue
        require(not p.is_symlink())
        if p.is_file():
            rel = str(p.relative_to(root))
            if (
                rel not in tracked
                and not p.is_relative_to(package)
                and p.suffix != ".md"
            ):
                continue
            files[rel] = sha256(p.read_bytes()).hexdigest()
    return digest(files)


def review():
    return {
        "wire": dict(b.menu.FIRST_HASHES),
        "privacy": {
            "private_relay_to_public": privacy.whisper_in_public(),
            "paid": False,
        },
        "base": base,
        "source": sources(),
        "public_first": digest(
            json.loads((b.plan.OUT / "live_summary.json").read_bytes())["audit"]
        ),
        "prior_review": digest(json.loads(prior.PIN.read_bytes())),
        "counts": [11, 8],
        "caps": [1300, 1303, 4, 8, 1304],
        "prior_hold_reused": False,
        "start_balance": 1000000 - PAST,
        "full_limit_balance": 1000000 - PAST - LIMIT,
        "daily_limit": 1000000,
        "project_limit": 1000000,
        "entry": "disabled",
        "past_scope": b.h.audit.published()["recovery_status"],
        "original_seal_status": "missing",
        "original_seal_verified": False,
        "official_replay_passed": False,
        "dependencies": git("rev-parse", base + "^{tree}"),
        "evidence": inventory(),
        "rules": digest((root / "docs/P3_4B2C4D_PROTOCOL.md").read_text()),
        "first": {a: list(rows[1]) for a, rows in b.plan.PRICES.items()},
        "round_zero": "P2 / 1300 / 0",
        "projected_consumption": 0,
        "history": PAST,
        "limit": LIMIT,
        "terms": b.plan.SERVICE
        | {
            "pricing": b.plan.SERVICE["pricing"]
            | {"reservation": "4D batch, at most four batches and eight dispatches"}
        },
        "policy": b.plan.SERVICE["pricing"]["bound_mode"],
        "verified_upper_bound": None,
        "hard_bound_verified": False,
    }


def release():
    head = git("rev-parse", "HEAD")
    require(
        git("rev-parse", head + "^") == base
        and git("rev-parse", base + "^^") == b.plan.BASE
    )
    require(
        not git(
            "diff",
            "--name-only",
            base,
            head,
            "--",
            ".",
            ":!tools/eden_dialogue_trial",
            ":!reports/p34b2c4d",
            ":!docs/P3_4B2C4D_*.md",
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
            "docs",
            "reports",
        )
        and not git("diff", "--name-only", "HEAD", "--", ".")
    )
    require(
        git("show", head + ":reports/p34b2c4d/design.json") == pin.read_text().strip()
    )
    return head


def preflight():
    a = b.h.audit
    require(a.published()["ledger"]["project_after"] == b.plan.PAST)
    if (
        not b.h.audit.PROOF.is_file()
        or b.h.audit.recovery.control.fresh()
        or disk.fresh(prior.directory())
    ):
        raise b.h.audit.j.Incomplete("missing audit input")
    before = inventory()
    frozen, bodies = b.plan.freeze()
    require(json.loads(prior.PIN.read_bytes()) == prior.pin(digest(frozen)))
    opening = {a: b.estimate(bodies[a + "V1"])["sha256"] for a in b.actors}
    require(frozen["quotes"] == b.plan.design(bodies, b.h.public()["menus"])["quotes"])
    v = prior.verify()
    public = json.loads((b.plan.OUT / "live_summary.json").read_bytes())
    require(
        v["status"] == "complete"
        and v["valid"] == 12
        and v["complete_pairs"] == 6
        and v["sealed"] is True
        and v["risk"] == 0
        and v["settled"] == 5560
        and b.plan.PAST + v["settled"] == PAST
    )
    for pair in v["pairs"]:
        left, right = sorted(
            [x for x in v["records"] if (x["slot"] + 1) // 2 == pair["batch"]],
            key=lambda x: x["actor"],
        )
        require(
            left["version"] == right["version"] == pair["version"]
            and left["round"] == right["round"]
        )
        pair.update({x["actor"]: x["pick"] for x in (left, right)}, round=left["round"])
    require(
        all(public[k] == x for k, x in v.items()) and public["project_after"] == PAST
    )
    require(
        public["release"] == git("rev-parse", base + "^")
        and public["review"] == digest(json.loads(prior.PIN.read_bytes()))
    )
    require(
        before == inventory()
        and public["audit"]["original_inventory_matches"]
        and public["audit"]["marker_matches"]
        and public["audit"]["head_matches_seal"]
    )
    b.menu.FIRST_HASHES.update(opening)
    return opening


def start(folder, work):
    log = b.prefix_only(folder)

    with TemporaryDirectory() as tmp, b.world.runtime():
        answers = {}
        day = b.h.replay.prefix(Path(tmp) / "world", log, answers)
        require(not answers and log.cursor == len(log.rows))
        with b.h.replay.snapshot(day) as reset:
            return work(day, reset, answers)


def manifest():
    design = review()
    privacy.clear()
    require(json.loads(pin.read_bytes()) == design)
    return {
        "mode": "live",
        "release": release(),
        "date": prior.today(),
        "review": digest(design),
        "design": design,
        "limit": LIMIT,
        "prior": PAST,
        "day_prior": PAST,
    }


def active(folder, m, secret):
    return (
        not privacy.whisper_in_public()
        and folder == directory()
        and authority.get() == (digest(m), id(secret))
        and secret is not None
    )


def approve(m):
    require(
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and prior.old.environment()
        and disk.fresh(directory())
    )
    print(
        "北京日期",
        m["date"],
        "送审提交",
        m["release"],
        "审查摘要",
        m["review"],
        "执行清单",
        digest(m),
    )
    print(
        "向 DeepSeek 外发两人背景、身体状态、日程、局部关系、听闻、记忆、菜单和说明。请复核授权、条款、当日服务版本、输出计费、轮换与估算超支风险。"
    )
    print(
        "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/ https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/"
    )
    print(m["design"]["terms"])
    require(
        input("录入总设计师本次明确批准的完整提交、设计摘要、阶段额度 > ").split()
        == [m["release"], m["review"], str(LIMIT)]
    )
    terms = b.plan.SERVICE
    require(
        input("录入今日核实的模型、版本、峰价与闲价各三项 > ").split()
        == [terms["model"], terms["service"], "0.04", "2", "8", "0.02", "1", "4"]
    )
    require(
        input("核对全项目账、当日保守账、其余未结和风险微元 > ").split()
        == [str(PAST), str(PAST), "0", "0"]
    )
    require(
        input(
            "请逐项录入实验阶段、单分支数、出站上限、阶段微元、轮换确认、估计超支承担确认及当日清单摘要 > "
        ).split()
        == ["4D", "1", "8", str(LIMIT), "已轮换", "承担", digest(m)]
    )


def launch():
    privacy.clear()
    require(prior.old.environment() and disk.fresh(directory()))
    with offline():
        require(preflight() == json.loads(pin.read_bytes())["wire"])
        prefix = prior.Prefix(prior.pilot_local.directory())
    with prior.exclusive(prefix) as lock:
        m = manifest()

        def guard():
            with offline():
                require(
                    not lock.closed
                    and prior.old.environment()
                    and prefix.unchanged()
                    and m == manifest()
                )

        approve(m)
        guard()
        secret = prior.key()
        token = authority.set((digest(m), id(secret)))
        try:

            def branch(day, reset, answers):
                def stable():
                    guard()
                    require(
                        active(directory(), m, secret) and not day.e.lock._is_owned()
                    )

                trial = Trial(directory(), m, stable, secret=secret)
                try:
                    return execute(trial, day, reset, answers)
                finally:
                    trial.secret = None

            report = start(prior.old.directory(), branch)
        finally:
            authority.reset(token)
            secret = None
    with offline():
        require(verify() == report)
    return report


def verify():
    f = directory()
    if disk.fresh(f):
        return {
            "status": "not_run",
            "strict": None,
            "ordinary": None,
            "usage": None,
            "actual_charge": None,
            "paid_calls": 0,
            "booked": 0,
            "outbound": 0,
            "holds": None,
            "confirmed_end": None,
            "sealed": None,
            "risk": None,
            "attempts": None,
        }
    if not (f / "proof").is_file():
        from .journal import prefix_report

        return prefix_report(f)
    m, original = read(f, True)
    preflight()
    require(
        m["mode"] == "live"
        and m["review"] == digest(review())
        and m["design"] == review()
        and m["release"] == release()
    )
    report = b.history(
        lambda day, reset, answers: execute(
            Trial(f, m, lambda: None, replay=True), day, reset, answers
        )
    )
    require(read(f, True) == (m, original))
    return report
