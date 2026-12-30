"""Owner-only one-shot 4E control gate, review binding, and read-only verification."""

import json
import sys
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path

from eden import pilot_local
from eden.p33br_audit import Prefix
from eden.p33br_budget import exclusive, today
from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_dialogue_trial import privacy as privacy4d
from tools.eden_effects_trial import control as c4c
from tools.eden_effects_trial import ledger as disk
from tools.eden_effects_trial import plan as plan4c

from . import branch, history, journal

ROOT = history.ROOT
PACKAGE = Path(__file__).resolve().parent
OUT = ROOT / "reports/p34b2c4e"
PIN = OUT / "design.json"
PROTOCOL = ROOT / "docs/P3_4B2C4E_PROTOCOL.md"

BASE = history.REPORT_4DR
RELEASE_4DR = history.RELEASE_4DR
REVIEW_4DR = history.REVIEW_4DR
MANIFEST_4DR = history.MANIFEST_4DR

authority = ContextVar("encounter_followup_4e", default=None)

NOT_RUN_TEMPLATE = {
    "stage": "P3.4B-2C-4E",
    "status": "not_run",
    "real": False,
    "outbound": 0,
    "wire_calls": 0,
    "paid_calls": 0,
    "booked": 0,
    "real_reserve_microyuan": 0,
    "key_reads": 0,
    "re_encounter": None,
    "memory_visibility": {
        "A02": {"first_legal_decision": None, "first_peer_facing_decision": None},
        "A03": {"first_legal_decision": None, "first_peer_facing_decision": None},
    },
    "first_new_conversation": {
        "strict_bilateral": None,
        "ordinary_bilateral": None,
    },
    "usage": None,
    "peak_estimate": None,
    "time_estimate": None,
    "supplier_debit": None,
    "unknown": None,
    "confirmed_end": None,
    "sealed": None,
    "attempts": None,
}


def directory():
    """Dedicated 4E one-shot private directory per OS user across all checkouts."""
    return pilot_local.directory().with_name(".aieden-encounter-followup-4e-v1")


def sources():
    """Canonical digest of 4E package + protected runtime/config/shared files."""
    paths = [
        ROOT / "eden-server/src",
        ROOT / "tools",
        ROOT / "configs",
        ROOT / "shared",
    ]
    tracked = set(
        history.git(
            "ls-files", "--", "tools", "eden-server/src", "configs", "shared"
        ).splitlines()
    )
    files = {}
    for p in [PROTOCOL, *sorted({f for d in paths for f in d.rglob("*")})]:
        if (
            "__pycache__" in p.parts
            or ".ruff_cache" in p.parts
            or p.name == ".DS_Store"
        ):
            continue
        require(not p.is_symlink())
        if p.is_file():
            rel = str(p.relative_to(ROOT))
            if rel not in tracked and not p.is_relative_to(PACKAGE) and p != PROTOCOL:
                continue
            files[rel] = sha256(p.read_bytes()).hexdigest()
    return digest(files)


def package_digest():
    files = {}
    for p in sorted(PACKAGE.rglob("*")):
        if (
            "__pycache__" in p.parts
            or ".ruff_cache" in p.parts
            or p.name == ".DS_Store"
        ):
            continue
        require(not p.is_symlink())
        if p.is_file():
            files[str(p.relative_to(PACKAGE))] = sha256(p.read_bytes()).hexdigest()
    return digest(files)


def build_design(hist_report=None, handoff_anchor=None):
    """Build reviewable 4E design object (excludes HEAD to prevent self-reference)."""
    with offline():
        if hist_report is None:
            hist_report = history.verify_history(ROOT)
        if handoff_anchor is None:

            def _capture(day, reset, answers, meta):
                first = branch.capture_first_boundary(
                    day, reset, answers, meta["handoff"]
                )
                return {"point_1301": meta["point_1301"], "first_1304": first}

            handoff_anchor = history.handoff(_capture, verify=False)

        probe = privacy4d.probe()
        leaked = privacy4d.whisper_in_public() or not all(probe.values())
        first_1304 = handoff_anchor["first_1304"]
        terms = plan4c.SERVICE | {
            "pricing": plan4c.SERVICE["pricing"]
            | {
                "reservation": (
                    "4E dynamic batch, single trajectory [1302,1860), "
                    "at most 10 dispatches and 240000 microyuan stage cap"
                )
            }
        }
        return {
            "stage": "P3.4B-2C-4E",
            "entry": "disabled",
            "base": BASE,
            "release_4dr": RELEASE_4DR,
            "review_4dr": REVIEW_4DR,
            "manifest_4dr": MANIFEST_4DR,
            "dependencies": history.git("rev-parse", BASE + "^{tree}"),
            "source": sources(),
            "package_digest": package_digest(),
            "rules": digest(PROTOCOL.read_text()),
            "evidence_binding": hist_report["evidence_binding"],
            "host_inventory_digest": hist_report["host_inventory_digest"],
            "code_evidence_digest": hist_report["code_evidence_digest"],
            "point_1299": history.POINT_1299,
            "point_1301": handoff_anchor["point_1301"],
            "first_1304": {
                "minute": first_1304["minute"],
                "actor": first_1304["actor"],
                "reasons": first_1304["reasons"],
                "mode": first_1304["mode"],
                "effects_added": first_1304["effects_added"],
                "signature": first_1304["signature"],
                "quote": first_1304["quote"],
                "menu_count": len(first_1304["menu"]),
                "people_targets": first_1304["people_targets"],
                "native_matches_minute_by_minute": first_1304[
                    "native_matches_minute_by_minute"
                ],
            },
            "privacy": {
                "private_relay_to_public": leaked,
                "current": probe,
                "cross_session_private_relay_blocked": True,
                "unreviewed_private_scope_blocked": True,
                "paid": False,
            },
            "research_unit": {
                "actors": ["A01", "A02", "A03"],
                "main_pair": ["A02", "A03"],
                "seed": 1,
                "policy": "TARGET",
                "windows_mode": "fixed",
                "memory_mode": "M",
                "reunion": False,
                "window_start": branch.WINDOW_START,
                "window_end": branch.WINDOW_END,
                "request_window": "[1302,1860)",
                "settlement_only_at_1860": True,
                "max_chat_turns": 4,
                "dynamic_v1_effects": "supported_public_chats_only",
            },
            "budget": {
                "prior_before_4dr": history.PAST_BEFORE_4DR,
                "settled_4dr": history.SETTLED_4DR,
                "prior_4e_total": journal.PAST,
                "prior_4dr_hold_reused": False,
                "start_balance": journal.START_BALANCE,
                "stage_limit": journal.LIMIT,
                "max_dispatches": journal.MAX_DISPATCHES,
                "full_limit_balance": journal.FULL_LIMIT_BALANCE,
                "project_limit": journal.PROJECT_LIMIT,
                "daily_limit": journal.DAILY_LIMIT,
                "policy": plan4c.SERVICE["pricing"]["bound_mode"],
                "verified_upper_bound": None,
                "hard_bound_verified": False,
            },
            "terms": terms,
            "evidence_boundary": hist_report["evidence_boundary"],
        }


def release():
    """Strict release lock for live dispatch only (never reused after report commit)."""
    head = history.git("rev-parse", "HEAD")
    require(history.git("rev-parse", head + "^") == BASE)
    changed = [
        line
        for line in history.git(
            "diff", "--name-only", BASE, head, "--", "."
        ).splitlines()
        if line
    ]
    require(bool(changed) and all(history.allowed_4e_path(rel) for rel in changed))
    require(
        not history.git(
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
        and not history.git("diff", "--name-only", "HEAD", "--", ".")
    )
    require(
        history.git("show", head + ":reports/p34b2c4e/design.json")
        == PIN.read_text().strip()
    )
    return head


def preflight():
    """Offline read-only preflight check. Never enables dispatch or reads keys."""
    with offline():
        hist = history.verify_history(ROOT)

        def _capture(day, reset, answers, meta):
            first = branch.capture_first_boundary(day, reset, answers, meta["handoff"])
            return {"point_1301": meta["point_1301"], "first_1304": first}

        anchor = history.handoff(_capture, verify=False)
        design = build_design(hist, anchor)
        review_digest = digest(design)
        pin_matches = PIN.is_file() and json.loads(PIN.read_bytes()) == design
        leaked = bool(design["privacy"]["private_relay_to_public"])
        fresh_dir = disk.fresh(directory())
        try:
            rel_head = release()
            release_ok = True
        except Exception:  # noqa: BLE001
            rel_head = history.git("rev-parse", "HEAD")
            release_ok = False
        tech_ok = (not leaked) and pin_matches and fresh_dir and release_ok
        blocker = (
            "private_relay_to_public"
            if leaked
            else "ledger_already_consumed"
            if not fresh_dir
            else "design_pin_mismatch"
            if not pin_matches
            else "release_gate_not_committed"
            if not release_ok
            else "owner_authorization"
        )
        return {
            "status": "verified" if tech_ok else "blocked",
            "stage": "P3.4B-2C-4E",
            "release": rel_head,
            "release_gate_passed": release_ok,
            "base": BASE,
            "review": review_digest,
            "pin_matches": pin_matches,
            "ledger_fresh": fresh_dir,
            "point_1301": anchor["point_1301"],
            "first_1304_quote": anchor["first_1304"]["quote"],
            "private_relay_to_public": leaked,
            "technical_checks_passed": tech_ok,
            "authorized": False,
            "eligible": False,
            "dispatch": False,
            "blocker": blocker,
            "outbound": 0,
            "real_reserve_microyuan": 0,
            "key_reads": 0,
        }


def manifest():
    design = build_design()
    privacy4d.clear()
    review_digest = digest(design)
    require(json.loads(PIN.read_bytes()) == design)
    return {
        "mode": "live",
        "stage": "P3.4B-2C-4E",
        "release": release(),
        "date": today(),
        "review": review_digest,
        "design": design,
        "limit": journal.LIMIT,
        "max_dispatches": journal.MAX_DISPATCHES,
        "prior": journal.PAST,
        "day_prior": journal.PAST,
    }


def active(folder, m, secret):
    return (
        not privacy4d.whisper_in_public()
        and folder == directory()
        and authority.get() == (digest(m), id(secret))
        and secret is not None
    )


def approve(m):
    """Interactive owner console consent covering all 3 residents, budget, terms, and rotated key."""
    require(
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and c4c.old.environment()
        and disk.fresh(directory())
    )
    print(
        "北京日期",
        m["date"],
        "启用提交",
        m["release"],
        "审查摘要",
        m["review"],
        "执行清单",
        digest(m),
    )
    print(
        "数据范围确认：将向 DeepSeek 外发全部三位居民（A01 林远、A02 陈浩、A03 周言）"
        "在合法模型决策中可能产生的个人背景、身体状态、计划、个人经历、局部同伴引用、菜单与公开会话后果说明。"
        "不继承 4D 仅两人授权。"
    )
    print(
        "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/ "
        "https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/"
    )
    print(m["design"]["terms"])
    require(
        input(
            "录入总设计师明确批准的完整提交、设计摘要、阶段微元与最大出站次数 > "
        ).split()
        == [m["release"], m["review"], str(journal.LIMIT), str(journal.MAX_DISPATCHES)]
    )
    terms = plan4c.SERVICE
    require(
        input("录入今日核实的模型、版本、峰价与闲价各三项 > ").split()
        == [terms["model"], terms["service"], "0.04", "2", "8", "0.02", "1", "4"]
    )
    require(
        input("核对全项目账、当日保守账、其余未结和风险微元 > ").split()
        == [str(journal.PAST), str(journal.PAST), "0", "0"]
    )
    require(
        input(
            "逐项录入阶段、三人授权确认、单分支数、出站上限、阶段微元、密钥轮换确认、超支风险承担及当日清单摘要 > "
        ).split()
        == [
            "4E",
            "三人A01A02A03",
            "1",
            str(journal.MAX_DISPATCHES),
            str(journal.LIMIT),
            "已轮换",
            "承担",
            digest(m),
        ]
    )


def launch():
    """Owner-only live execution entry. Disabled unless interactive terminal approves."""
    privacy4d.clear()
    require(c4c.old.environment() and disk.fresh(directory()))
    with offline():
        pf = preflight()
        require(pf["technical_checks_passed"])
        prefix = Prefix(pilot_local.directory())
    with exclusive(prefix) as lock:
        m = manifest()

        def guard():
            with offline():
                privacy4d.clear()
                require(
                    not lock.closed
                    and c4c.old.environment()
                    and prefix.unchanged()
                    and m == manifest()
                )

        approve(m)
        guard()
        secret = c4c.key()
        token = authority.set((digest(m), id(secret)))
        try:

            def _run_branch(day, reset_1301, answers, meta):
                def stable():
                    guard()
                    require(
                        active(directory(), m, secret) and not day.e.lock._is_owned()
                    )

                trial = journal.Trial(directory(), m, stable, secret=secret)
                try:
                    return journal.execute(
                        trial, day, reset_1301, answers, meta["handoff"]
                    )
                finally:
                    trial.secret = None

            report = history.handoff(_run_branch, verify=False)
        finally:
            authority.reset(token)
            secret = None
    with offline():
        require(verify() == report)
    return report


def verify():
    """Read-only post-run verifier. Works both on release HEAD and after report commits."""
    f = directory()
    if disk.fresh(f):
        return dict(NOT_RUN_TEMPLATE)
    if not (f / "proof").is_file():
        return journal.prefix_report(f)
    m, original = journal.read(f, sealed=True)
    require(m["mode"] == "live" and m["stage"] == "P3.4B-2C-4E")
    # Verify historical lineage and that m["release"] is an ancestor of current HEAD
    head = history.git("rev-parse", "HEAD")
    require(history.git("merge-base", m["release"], head) == m["release"])
    require(
        m["review"] == digest(m["design"])
        and digest(
            json.loads(
                history.git("show", m["release"] + ":reports/p34b2c4e/design.json")
            )
        )
        == m["review"]
    )

    def _replay(day, reset_1301, answers, meta):
        trial = journal.Trial(f, m, lambda: None, replay=True)
        return journal.execute(trial, day, reset_1301, answers, meta["handoff"])

    report = history.handoff(_replay, verify=True)
    require(journal.read(f, sealed=True) == (m, original))
    return report
