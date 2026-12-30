"""Only the owner console can establish a fresh one-shot 4D-R capability."""

import json
import sys
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_effects_trial import control as prior

from . import baseline, privacy
from . import branch as b
from .journal import LIMIT, PAST, Trial, disk, execute, read

root = b.plan.ROOT
package = Path(__file__).resolve().parent
out = root / "reports/p34b2c4d-r"
pin = out / "design.json"
protocol = root / "docs/P3_4B2C4D_R_PROTOCOL.md"
base = baseline.BASELINE
prior_base = baseline.PRIOR_BASE
OLD_REVIEW = baseline.OLD_REVIEW
PRODUCTION_FILES = (
    "eden-server/src/eden/memory.py",
    "eden-server/src/eden/social.py",
)
ALLOWED_EXACT_CHANGES = {
    *PRODUCTION_FILES,
    "eden-server/tests/test_social_privacy.py",
    "eden-server/tests/test_p31.py",
    "eden-server/tests/test_p32_gateway.py",
    "eden-server/tests/test_relay_provenance.py",
}
ALLOWED_PREFIX_CHANGES = (
    "tools/eden_dialogue_trial/",
    "reports/p34b2c4d-r/",
)
git = prior.old.git
authority = ContextVar("dialogue", default=None)


def directory():
    """Keep the exact same 4D one-shot consumption boundary so version changes never grant a second dispatch."""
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
        protocol,
        *sorted({f for d in paths for f in d.rglob("*")}),
    ]:
        if (
            "__pycache__" in p.parts
            or ".ruff_cache" in p.parts
            or p.name == ".DS_Store"
        ):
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


def _allowed_path(rel):
    if rel in ALLOWED_EXACT_CHANGES:
        return True
    if any(rel.startswith(prefix) for prefix in ALLOWED_PREFIX_CHANGES):
        return True
    return rel.startswith("docs/P3_4B2C4D_R_") and rel.endswith(".md")


def production_digests():
    return {
        rel: sha256((root / rel).read_bytes()).hexdigest() for rel in PRODUCTION_FILES
    }


def review():
    probe = privacy.probe()
    leaked = privacy.whisper_in_public() or not all(probe.values())
    design = {
        "stage": "P3.4B-2C-4D-R",
        "wire": dict(b.menu.FIRST_HASHES),
        "privacy": {
            "private_relay_to_public": leaked,
            "baseline_private_relay_to_public": True,
            "current": probe,
            "paid": False,
        },
        "base": base,
        "prior_base": prior_base,
        "rejected_prior_review": OLD_REVIEW,
        "production_files": list(PRODUCTION_FILES),
        "production_digests": production_digests(),
        "relay_policy": "public_provenance_chain_only_no_whisper_relay",
        "handoff": dict(b.HANDOFF),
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
        "rules": digest(protocol.read_text()),
        "prior_rules": digest((root / "docs/P3_4B2C4D_PROTOCOL.md").read_text()),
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
    require(digest(design) != OLD_REVIEW)
    return design


def release():
    head = git("rev-parse", "HEAD")
    require(
        git("rev-parse", head + "^") == base
        and git("rev-parse", base + "^") == prior_base
        and git("rev-parse", prior_base + "^^") == b.plan.BASE
    )
    changed = [
        line
        for line in git("diff", "--name-only", base, head, "--", ".").splitlines()
        if line
    ]
    require(bool(changed) and all(_allowed_path(rel) for rel in changed))
    require(
        not git(
            "status",
            "--porcelain",
            "-uall",
            "--",
            "tools",
            "eden-server/src",
            "eden-server/tests",
            "configs",
            "shared",
            "docs",
            "reports",
        )
        and not git("diff", "--name-only", "HEAD", "--", ".")
    )
    require(
        git("show", head + ":reports/p34b2c4d-r/design.json") == pin.read_text().strip()
    )
    require(digest(json.loads(pin.read_bytes())) != OLD_REVIEW)
    return head


def evidence_content():
    f = prior.directory()
    return digest(
        [
            prior.old.originals(),
            b.h.audit.j.inventory(prior.old.directory()),
            sha256(b.h.audit.PROOF.read_bytes()).hexdigest(),
            [
                (x.name, disk.checked(x)[2], sha256(x.read_bytes()).hexdigest())
                for x in [disk.marker(f), *sorted(f.iterdir())]
            ],
        ]
    )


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
    content_before = evidence_content()
    handoff = baseline.baseline_handoff(root, base)
    require(content_before == handoff["evidence_content"])
    public = json.loads((b.plan.OUT / "live_summary.json").read_bytes())
    require(
        public["project_after"] == PAST
        and public["release"] == git("rev-parse", prior_base + "^")
        and public["review"] == digest(json.loads(prior.PIN.read_bytes()))
        and public["audit"]["original_inventory_matches"]
        and public["audit"]["marker_matches"]
        and public["audit"]["head_matches_seal"]
    )
    opening = handoff["opening"]

    def check_new_opening(day, reset, answers):
        class Frozen(Exception):
            pass

        def capture(t, packet):
            require(t == 1300 and list(packet) == list(b.actors))
            exc = Frozen()
            exc.opening = {
                actor: b.estimate(packet[actor][0].body)["sha256"] for actor in b.actors
            }
            exc.point = b.world.point(day)
            raise exc

        try:
            b.run(day, reset, answers, capture, None)
        except Frozen as exc:
            require(exc.point == handoff["point_1299"] and exc.opening == opening)
            return exc.point
        raise ValueError("opening freeze did not trigger")

    point_new = b.history(check_new_opening, handoff=handoff)
    require(before == inventory())
    b.menu.FIRST_HASHES.clear()
    b.menu.FIRST_HASHES.update(opening)
    b.HANDOFF.clear()
    b.HANDOFF.update(
        {
            "baseline_commit": handoff["baseline_commit"],
            "baseline_source": handoff["baseline_source"],
            "baseline_review": handoff["baseline_review"],
            "inventory_3br": handoff["inventory_3br"],
            "point_1299": point_new,
            "new_engine_matches_1299": point_new == handoff["point_1299"],
            "new_engine_matches_opening": True,
        }
    )
    return opening


def start(folder, work, *, expected_point=None):
    log = b.prefix_only(folder)

    with TemporaryDirectory() as tmp, b.world.runtime():
        answers = {}
        day = b.h.replay.prefix(Path(tmp) / "world", log, answers)
        require(not answers and log.cursor == len(log.rows))
        if expected_point is not None:
            require(b.world.point(day) == expected_point)
        with b.h.replay.snapshot(day) as reset:
            return work(day, reset, answers)


def manifest():
    design = review()
    privacy.clear()
    review_digest = digest(design)
    require(review_digest != OLD_REVIEW)
    require(json.loads(pin.read_bytes()) == design)
    return {
        "mode": "live",
        "stage": "P3.4B-2C-4D-R",
        "release": release(),
        "date": prior.today(),
        "review": review_digest,
        "design": design,
        "limit": LIMIT,
        "prior": PAST,
        "day_prior": PAST,
    }


def active(folder, m, secret):
    return (
        not privacy.whisper_in_public()
        and m.get("review") != OLD_REVIEW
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
        and m["review"] != OLD_REVIEW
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
        == ["4D-R", "1", "8", str(LIMIT), "已轮换", "承担", digest(m)]
    )


def launch():
    privacy.clear()
    require(prior.old.environment() and disk.fresh(directory()))
    with offline():
        require(preflight() == json.loads(pin.read_bytes())["wire"])
        expected_point = b.HANDOFF["point_1299"]
        prefix = prior.Prefix(prior.pilot_local.directory())
    with prior.exclusive(prefix) as lock:
        m = manifest()

        def guard():
            with offline():
                privacy.clear()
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

            report = start(prior.old.directory(), branch, expected_point=expected_point)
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
        and m["review"] != OLD_REVIEW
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
