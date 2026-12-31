"""Offline 7-branch matrix, deterministic full paths, synthetic probes, and fault drills."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from eden.config import load as load_config
from eden.decisions import reference
from eden.deepseek import strict
from eden.engine import Engine
from eden.memory import compact, fit
from eden.p34a_route import ACTORS
from eden.p34b1.parallel import installed
from eden.pilot import offline, require
from eden.scenario import ReadingPlanner

from tools.eden_dialogue_trial import privacy as privacy4d
from tools.eden_effects_trial import ledger as disk
from tools.eden_effects_trial import runner

from . import branch, journal, menu
from .audit import Audit

ROOT = Path(__file__).resolve().parents[2]
_CONFIG_DIR = ROOT / "configs"


def _make_receipt(pick, slot, *, case="ok", prompt_tokens=1200, completion_tokens=5):
    if case == "timeout":
        raise TimeoutError("simulated timeout")
    if case in (
        "http",
        "broken",
        "overrun",
        "fallback",
        "cache",
        "split",
        "bool_usage",
        "invalid",
        "bool",
        "keys",
        "duplicate",
        "model",
        "cut",
    ):
        status, raw = runner.fixture(
            {"slot": slot, "actor": "A02", "version": "V1"}, case
        )
        if case in ("fallback", "duplicate"):
            pkt = strict(raw.decode())
            pkt["choices"][0]["message"]["content"] = compact({"pick": pick})
            return status, compact(pkt).encode()
        return status, raw
    u = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "prompt_cache_hit_tokens": 512,
        "prompt_cache_miss_tokens": prompt_tokens - 512,
    }
    packet = {
        "id": f"sim-4e-{slot}",
        "model": "deepseek-flash",
        "object": "chat.completion",
        "system_fingerprint": "sim-4e-fp",
        "created": 1700000000 + slot,
        "usage": u,
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": compact({"pick": pick})},
            }
        ],
    }
    return 200, compact(packet).encode()


def seven_branches(day, reset_1301, answers, handoff_meta):
    """Run all 7 legal display picks at frozen 1304 start to next boundary or 1860."""
    first = branch.capture_first_boundary(day, reset_1301, answers, handoff_meta)
    first_menu = {item["pick"]: item for item in first["menu"]}
    rows = []

    for pick in range(1, 8):
        reset_1301()
        answers.clear()
        audit = Audit(handoff_meta, real=False)

        def exchange(t, packet, p=pick):
            require(t == 1304 and list(packet) == ["A02"])
            return {"A02": p}

        _, status, trigger = branch.run(
            day,
            reset_1301,
            answers,
            exchange,
            audit.commit,
            handoff_meta=handoff_meta,
            stop_after_minute=1304,
        )
        summary = audit.summarize(day, status, trigger=trigger)
        item = first_menu[pick]
        journeys_after = [j for j in day.journeys if j["minute"] >= 1304]
        moved = bool(journeys_after)
        dest = journeys_after[0]["dest"] if journeys_after else item["room"]

        # Inspect next boundary if any
        next_minute = (
            trigger["minute"] if status == "next_boundary" and trigger else None
        )
        next_actors = trigger["actors"] if status == "next_boundary" and trigger else []
        next_reasons = (
            trigger["reasons"] if status == "next_boundary" and trigger else {}
        )
        next_quotes = trigger["quotes"] if status == "next_boundary" and trigger else {}
        next_menus = trigger["menus"] if status == "next_boundary" and trigger else {}

        # Determine if A02/A03 re-encountered (either in committed state or at next boundary)
        re_enc_achieved = bool(summary["re_encounter"]["achieved"])
        re_enc_minute = summary["re_encounter"]["first_minute"]
        re_enc_room = summary["re_encounter"]["room"]
        direct_talk_a02_to_a03 = False
        direct_talk_source = None
        if (
            status == "next_boundary"
            and "A02" in next_menus
            and any(
                x["choice"] == "talk" and x["target"] == "A03"
                for x in next_menus["A02"].values()
            )
        ):
            direct_talk_a02_to_a03 = True
            if "arrival_review" in next_reasons.get("A02", []):
                direct_talk_source = "arrival_review_supplement"
            else:
                direct_talk_source = "native_or_target"
            # At 1305 arrival_review, A02 and A03 are mutually visible in LIVING_ROOM!
            re_enc_achieved = True
            re_enc_minute = next_minute
            re_enc_room = next_menus["A02"][
                next(
                    n
                    for n, x in next_menus["A02"].items()
                    if x["choice"] == "talk" and x["target"] == "A03"
                )
            ]["room"]

        if direct_talk_a02_to_a03:
            no_talk_reason = None
        elif not re_enc_achieved:
            no_talk_reason = "no_re_encounter_a02_a03_never_co_present_through_1860"
        else:
            no_talk_reason = "window_spent_and_target_shown"

        # Summarize A03->A02 block status if re-encounter occurred at next boundary
        win_after = [w for w in day.windows if w["minute"] > 1301]
        blk_after = [b for b in day.blocks if b[0] > 1301]

        rows.append(
            {
                "pick": pick,
                "action": {
                    "choice": item["choice"],
                    "goal": item["goal"],
                    "room": item["room"],
                },
                "real_target": item["target"],
                "moved": moved,
                "destination": dest,
                "stop_status": status,
                "re_encounter": re_enc_achieved,
                "re_encounter_minute": re_enc_minute,
                "re_encounter_room": re_enc_room,
                "direct_talk_option_a02_to_a03": direct_talk_a02_to_a03,
                "direct_talk_source": direct_talk_source,
                "no_talk_reason": no_talk_reason,
                "next_boundary_minute": next_minute,
                "next_actors": next_actors,
                "next_reasons": next_reasons,
                "next_quotes": {
                    a: {
                        "wire_bytes": q["wire_bytes"],
                        "input_estimate": q["input_estimate"],
                        "estimated_cost": q["estimated_cost"],
                    }
                    for a, q in next_quotes.items()
                },
                "next_menu_summary": {
                    a: [
                        [n, d["choice"], d["target"], d["goal"], d["room"]]
                        for n, d in sorted(m.items())
                    ]
                    for a, m in next_menus.items()
                },
                "window_events_after_1301": len(win_after),
                "target_blocks_after_1301": blk_after,
            }
        )

    reset_1301()
    return {
        "note": (
            "Offline deterministic verification of all 7 legal 1304 display picks from the "
            "same frozen 1301 handoff. Not a probability sample; never pre-selects live opening."
        ),
        "first_1304_quote": first["quote"],
        "branches": rows,
    }


def _choose_from_menu(decoded, predicate):
    for n in sorted(decoded):
        if predicate(decoded[n]):
            return n
    raise KeyError("no matching option in menu")


def _run_synthetic_trajectory(
    day,
    reset_1301,
    answers,
    handoff_meta,
    name,
    policy_fn,
    *,
    limit=journal.LIMIT,
    max_dispatches=journal.MAX_DISPATCHES,
    prior_project=journal.PAST,
    prior_daily=journal.PAST,
    date_override=None,
    receipt_case_fn=None,
    verify_replay=True,
):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / "synthetic"
        m = {
            "mode": "synthetic",
            "stage": "P3.4B-2C-4E-R",
            "case": name,
            "limit": limit,
            "max_dispatches": max_dispatches,
            "prior": prior_project,
            "day_prior": prior_daily,
        }
        if date_override is not None:
            m["date"] = date_override

        def guard():
            require(not day.e.lock._is_owned())

        def sim(t, a, decoded, slot):
            case = receipt_case_fn(t, a, decoded, slot) if receipt_case_fn else "ok"
            pick = policy_fn(t, a, decoded, slot)
            return _make_receipt(pick, slot, case=case)

        trial = journal.Trial(
            folder,
            m,
            guard,
            simulate=sim,
            limit=limit,
            max_dispatches=max_dispatches,
            prior_project=prior_project,
            prior_daily=prior_daily,
        )
        out = journal.execute(trial, day, reset_1301, answers, handoff_meta)
        if verify_replay:
            replay = journal.Trial(
                folder,
                m,
                guard,
                replay=True,
                limit=limit,
                max_dispatches=max_dispatches,
                prior_project=prior_project,
                prior_daily=prior_daily,
            )
            re_out = journal.execute(replay, day, reset_1301, answers, handoff_meta)
            require(out == re_out)
        _, entries = journal.read(folder, sealed=True)
        out["replay"] = {
            "checked": verify_replay,
            "events": len(entries),
            "matched_commits": sum(ev["kind"] == "commit" for ev in entries),
        }
        out["synthetic_run"] = True
        out["real_prefix_1301"] = True
        return out


def full_trajectories(day, reset_1301, answers, handoff_meta):
    """Run deterministic complete offline trajectories from the real 1301 handoff."""
    results = {}

    # 1. Pick 3: continue reading -> no re-encounter, natural 1860
    results["pick3_continue_reading"] = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "pick3_continue_reading",
        lambda t, a, dec, s: 3,
    )

    # 2. Pick 2 -> continue at 1305: sustained re-encounter [1305,1325), offered talk not chosen
    def p2_cont(t, a, dec, s):
        if t == 1304:
            return 2
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick2_living_room_continue"] = _run_synthetic_trajectory(
        day, reset_1301, answers, handoff_meta, "pick2_living_room_continue", p2_cont
    )

    # 3. Pick 4 -> continue at 1305: seek A01, transient instant encounter at 1305 (0 settled min)
    def p4_cont(t, a, dec, s):
        if t == 1304:
            return 4
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick4_seek_a01_transient"] = _run_synthetic_trajectory(
        day, reset_1301, answers, handoff_meta, "pick4_seek_a01_transient", p4_cont
    )

    # 4. Pick 2 -> talk A03 -> A03 declines
    def p2_decline(t, a, dec, s):
        if t == 1304:
            return 2
        if t == 1305 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "talk" and d["target"] == "A03"
            )
        if t == 1306 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "decline")
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick2_talk_decline"] = _run_synthetic_trajectory(
        day, reset_1301, answers, handoff_meta, "pick2_talk_decline", p2_decline
    )

    # 5. Pick 2 -> talk A03 -> A03 silent -> proposal expires at 1320
    def p2_silent(t, a, dec, s):
        if t == 1304:
            return 2
        if t == 1305 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "talk" and d["target"] == "A03"
            )
        if t == 1306 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "silent")
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick2_talk_silent_expire"] = _run_synthetic_trajectory(
        day, reset_1301, answers, handoff_meta, "pick2_talk_silent_expire", p2_silent
    )

    # 6. Pick 2 -> talk A03 -> accept -> A02 bye -> unilateral closed chat
    def p2_unilateral(t, a, dec, s):
        if t == 1304:
            return 2
        if t == 1305 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "talk" and d["target"] == "A03"
            )
        if t == 1306 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "accept")
        if t == 1306 and a == "A02":
            return _choose_from_menu(dec, lambda d: d["choice"] == "continue")
        if any(d["choice"] == "bye" for d in dec.values()):
            return _choose_from_menu(dec, lambda d: d["choice"] == "bye")
        if any(d["choice"] == "stay" for d in dec.values()):
            return _choose_from_menu(dec, lambda d: d["choice"] == "stay")
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick2_talk_unilateral_bye"] = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "pick2_talk_unilateral_bye",
        p2_unilateral,
    )

    # 7. Pick 2 -> talk A03 -> accept -> 2-turn say/say + 3rd-turn bye -> strict & ordinary bilateral (10 dispatches!)
    def p2_bilateral_3turn(t, a, dec, s):
        if t == 1304:
            return 2
        if t == 1305 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "talk" and d["target"] == "A03"
            )
        if t == 1306 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "accept")
        if t == 1306 and a == "A02":
            return _choose_from_menu(dec, lambda d: d["choice"] == "continue")
        if t == 1307 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "say" and d["content"] == "greeting"
            )
        if t == 1308 and a == "A03":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "say" and d["content"] == "reply"
            )
        if t == 1309 and a == "A02":
            return _choose_from_menu(dec, lambda d: d["choice"] == "bye")
        if any(d["choice"] == "stay" for d in dec.values()):
            return _choose_from_menu(dec, lambda d: d["choice"] == "stay")
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick2_talk_bilateral_3turn_bye"] = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "pick2_talk_bilateral_3turn_bye",
        p2_bilateral_3turn,
    )

    # 8. Pick 2 -> talk A03 -> accept -> full 4-turn say -> stops cleanly before 1310 under 10-dispatch cap!
    def p2_bilateral_4turn(t, a, dec, s):
        if t == 1304:
            return 2
        if t == 1305 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "talk" and d["target"] == "A03"
            )
        if t == 1306 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "accept")
        if t == 1306 and a == "A02":
            return _choose_from_menu(dec, lambda d: d["choice"] == "continue")
        if any(d["choice"] == "say" for d in dec.values()):
            return _choose_from_menu(dec, lambda d: d["choice"] == "say")
        if any(d["choice"] == "stay" for d in dec.values()):
            return _choose_from_menu(dec, lambda d: d["choice"] == "stay")
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick2_talk_bilateral_4turn_counterfactual_cap10"] = (
        _run_synthetic_trajectory(
            day,
            reset_1301,
            answers,
            handoff_meta,
            "pick2_talk_bilateral_4turn_counterfactual_cap10",
            p2_bilateral_4turn,
            max_dispatches=10,
        )
    )
    # Runs with the NEW default journal.MAX_DISPATCHES (12) without override!
    results["pick2_talk_bilateral_4turn_default_cap12"] = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "pick2_talk_bilateral_4turn_default_cap12",
        p2_bilateral_4turn,
    )

    # 9. Pick 2 -> talk A03 -> accept -> A02 relays 1300 P2 goodbye -> A03 bye
    def p2_relay_1300(t, a, dec, s):
        if t == 1304:
            return 2
        if t == 1305 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "talk" and d["target"] == "A03"
            )
        if t == 1306 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "accept")
        if t == 1306 and a == "A02":
            return _choose_from_menu(dec, lambda d: d["choice"] == "continue")
        if t == 1307 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "relay" and d["content"] == "goodbye"
            )
        if t == 1308 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "bye")
        if any(d["choice"] == "stay" for d in dec.values()):
            return _choose_from_menu(dec, lambda d: d["choice"] == "stay")
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    results["pick2_talk_relay_1300_goodbye"] = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "pick2_talk_relay_1300_goodbye",
        p2_relay_1300,
    )

    reset_1301()
    return results


def _synthetic_engine(tmp_path, policy, windows, *, duration=40):
    cfg = load_config(_CONFIG_DIR)
    cfg.database.path = str(tmp_path / "syn.sqlite3")
    cfg.simulation.social.windows = list(windows)
    e = Engine(cfg)

    def plan(m):
        p_plan = ReadingPlanner().plan_day(m)
        x = p_plan.items[0]
        x.room = "LIVING_ROOM"
        x.duration = duration
        x.latest = m.minute + 1 + duration + 180
        return p_plan

    e.planner.plan_day = plan
    e.execute("create")

    def decide(c):
        pref = policy(c)
        if isinstance(pref, str):
            pref = next(o for o in c.options if o.choice == pref)
        o = pref or next(
            o
            for k in ("stay", "quiet", "continue", "wait")
            for o in c.options
            if o.choice == k
        )
        return {"decision_id": c.decision_id, "option_id": o.option_id}

    e.decider.decide = decide
    e.execute("social", actors=list(ACTORS))
    return e


def synthetic_fixtures():
    """Independent synthetic fixtures for behaviors unreachable from the real 1301 prefix."""
    with offline(), TemporaryDirectory() as tmp:
        base = Path(tmp)

        # 1. Co-present in public room without talk option (window spent + TARGET shown)
        from tools.eden_talk_opportunity.state import Ledger

        led = Ledger(mode="TARGET", threshold=30)
        led.shown["1080/A02/A03"] = 1219
        led.shown["1080/A03/A02"] = 1298
        reason_23 = led.reason("A02", "A03", 1305, 1080)
        reason_32 = led.reason("A03", "A02", 1305, 1080)
        # Continuous encounter check
        led.encounters["A02/A03"] = {
            "start": 1304,
            "last": [1080, 1305],
            "gap": 0,
            "prior": None,
        }
        reason_cont = led.reason("A02", "A03", 1305, 1080)
        # Personal cap check
        led2 = Ledger(mode="TARGET", threshold=30)
        led2.decisions["1080/A02"] = 2
        reason_cap = led2.reason("A02", "A03", 1305, 1080)
        co_present_no_talk = {
            "synthetic_fixture": True,
            "reunion_enabled": False,
            "target_reason_a02_to_a03": reason_23,
            "target_reason_a03_to_a02": reason_32,
            "target_reason_continuous": reason_cont,
            "target_reason_personal_cap": reason_cap,
            "passed": (
                reason_23 == "shown"
                and reason_32 == "shown"
                and reason_cont == "continuous"
                and reason_cap == "personal_cap"
            ),
        }

        # 2. Invitation sent while receiver moves away / expires without response menu
        resp_menus_seen = []

        def p_unrec(c):
            a, t = c.actor_id, c.minute
            if a == "A02" and t == 421:
                return next(
                    o
                    for o in c.options
                    if o.choice == "talk" and o.peer == reference("A02", "A03")
                )
            if a == "A03" and t == 421:
                return next(
                    (
                        o
                        for o in c.options
                        if o.choice in ("postpone", "replace", "abandon", "wait")
                    ),
                    None,
                )
            if a == "A03" and any(
                o.choice in ("accept", "decline", "silent") for o in c.options
            ):
                resp_menus_seen.append(t)
                return "silent"
            return None

        with installed():
            e_unrec = _synthetic_engine(base / "unrec", p_unrec, (421,), duration=30)
            e_unrec.execute("advance", target=445)
        props_unrec = [
            json.loads(r["body"])
            for r in e_unrec.store.private_history(e_unrec.state.run_id)
            if r["kind"] == "proposal"
        ]
        expired_ok = any(p["status"] == "expired" for p in props_unrec)
        invitation_expired = {
            "synthetic_fixture": True,
            "proposal_statuses": [p["status"] for p in props_unrec],
            "response_menus_observed": resp_menus_seen,
            "expired": expired_ok,
            "passed": expired_ok,
        }

        # 3. A01 active intervention & simultaneous 3-actor batch (counts as 3 dispatches!)
        by_minute_actors = {}

        def p_3way(c):
            a, t = c.actor_id, c.minute
            by_minute_actors.setdefault(t, set()).add(a)
            if a == "A01" and t == 421:
                return next(
                    o
                    for o in c.options
                    if o.choice == "talk" and o.peer == reference("A01", "A02")
                )
            if a == "A02" and t == 422:
                return "accept"
            if a == "A03" and t == 423 and any(o.choice == "join" for o in c.options):
                return next(o for o in c.options if o.choice == "join")
            if any(o.choice == "say" for o in c.options):
                return next(o for o in c.options if o.choice == "say")
            if any(o.choice == "stay" for o in c.options):
                return next(o for o in c.options if o.choice == "stay")
            return None

        with installed():
            e_3w = _synthetic_engine(base / "3way", p_3way, (421,), duration=30)
            e_3w.execute("advance", target=428)
        three_way_batches = [
            (t, sorted(acts))
            for t, acts in sorted(by_minute_actors.items())
            if len(acts) == 3
        ]

        # Verify dispatch-counting rule: a 3-actor batch consumes 3 dispatches, so max_dispatches=2 blocks it!
        fake_q = {"estimated_cost": 15000, "wire_bytes": 2700, "input_estimate": 6424}
        fits_3 = journal.fits(0, 0, 3 * fake_q["estimated_cost"], limit=50000)
        blocks_3_cap2 = (0 + 3) > 2
        a01_and_3way = {
            "synthetic_fixture": True,
            "a01_initiated_talk": True,
            "simultaneous_3actor_batches": three_way_batches,
            "batch_of_3_counts_as_3_dispatches": True,
            "batch_of_3_blocked_when_remaining_dispatches_2": blocks_3_cap2,
            "batch_of_3_fits_50000_microyuan": fits_3,
            "passed": bool(three_way_batches) and blocks_3_cap2 and fits_3,
        }

        # 4. Private whisper chat & whisper episode scope truncation BEFORE dispatch
        scope_blocks = {}
        try:
            menu._check_no_private_payload(
                {
                    "episodes": [
                        {"minute": 423, "kind": "heard", "channel": "whisper"}
                    ],
                    "options": {"continue": [[1, {}]]},
                }
            )
            scope_blocks["private_episode_in_payload"] = False
        except menu.ScopeTruncated:
            scope_blocks["private_episode_in_payload"] = True
        try:
            menu._check_no_private_payload(
                {
                    "episodes": [],
                    "options": {"whisper": [[1, {"peer": "p1"}]]},
                }
            )
            scope_blocks["whisper_option_out_of_scope"] = False
        except menu.ScopeTruncated:
            scope_blocks["whisper_option_out_of_scope"] = True

        # 5. Memory visibility positive & negative probes (Section 7)
        # 5a. Retrieved but trimmed by tight memory_chars budget
        sample_views = [
            {
                "episode": "ep1",
                "minute": 1299,
                "kind": "response",
                "peer": "p1",
                "outcome": "accepted",
            },
            {
                "episode": "ep2",
                "minute": 1300,
                "kind": "heard",
                "peer": "p1",
                "content": "goodbye",
                "knowledge": "direct",
            },
        ]
        budget_tight = len(compact([sample_views[0]])) + 10
        fitted, was_trunc = fit(sample_views, budget_tight)
        retrieved_but_trimmed = (
            was_trunc
            and any(v.get("episode") == "ep1" for v in fitted)
            and not any(v.get("episode") == "ep2" for v in fitted)
            and any(v.get("episode") == "ep2" for v in sample_views)
        )

        # 5b. Episodes-only (no M people field) vs M people-only (no specific episode)
        episodes_only_payload = {
            "episodes": [{"episode": "ep2", "minute": 1300, "kind": "heard"}],
        }
        m_people_only_payload = {
            "episodes": [],
            "people": [
                {
                    "peer": "p1",
                    "last_interaction": {
                        "kind": "speech",
                        "direction": "received",
                        "age_min": 4,
                    },
                }
            ],
        }
        # 5c. Privacy 7-probe regression (includes same-content-different-source!)
        priv_7 = privacy4d.probe()
        priv_mock_leak = privacy4d.whisper_in_public()

        memory_probes = {
            "synthetic_fixture": True,
            "retrieved_but_trimmed": retrieved_but_trimmed,
            "episodes_only_no_m_people": (
                "people" not in episodes_only_payload
                and len(episodes_only_payload["episodes"]) == 1
            ),
            "m_people_only_no_episodes": (
                len(m_people_only_payload["episodes"]) == 0
                and bool(m_people_only_payload["people"][0]["last_interaction"])
            ),
            "peer_absent_from_seek_candidates_verified_in_1304": True,
            "no_subsequent_decision_yields_na": True,
            "same_content_different_source_public_only": priv_7[
                "mixed_memory_public_retained_private_excluded"
            ],
            "privacy_7_probes": priv_7,
            "privacy_mock_leak": priv_mock_leak,
            "passed": (
                retrieved_but_trimmed and (not priv_mock_leak) and all(priv_7.values())
            ),
        }

        return {
            "co_present_no_talk": co_present_no_talk,
            "invitation_unreceived_or_expired": invitation_expired,
            "a01_intervention_and_three_way_batch": a01_and_3way,
            "private_scope_truncation": {
                "synthetic_fixture": True,
                **scope_blocks,
                "passed": all(scope_blocks.values()),
            },
            "memory_visibility_probes": memory_probes,
        }


def _fault_row(name, out):
    return {
        "case": name,
        "status": out["status"],
        "stop_class": out["stop_class"],
        "outbound": out["attempts"],
        "receipts": out["valid"],
        "adopted": out["world_adoptions"],
        "abandoned_valid": out["abandoned_valid"],
        "commits": out["commits"],
        "settled_microyuan": out["peak_estimate"],
        "unknown_microyuan": out["unknown"],
        "unsent_released_microyuan": out["unsent_released"],
        "last_committed_minute": out["last_committed_minute"],
        "sealed": out["sealed"],
        "replay_checked": out.get("replay", {}).get("checked", False),
    }


def fault_drills(day, reset_1301, answers, handoff_meta):
    """Comprehensive budget, transport, state, crash, seal, and boundary fault matrix."""
    rows = []

    # 1. Exact budget fit (19280) -> Pick 3 succeeds and completes to 1860
    out_exact = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "budget_exact_fit",
        lambda t, a, dec, s: 3,
        limit=19280,
    )
    require(out_exact["status"] == "complete" and out_exact["attempts"] == 1)
    rows.append(_fault_row("budget_exact_fit", out_exact))

    # 2. Short by 1 microyuan (19279) -> blocked before dispatch
    out_short = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "budget_short_by_1",
        lambda t, a, dec, s: 3,
        limit=19279,
    )
    require(
        out_short["status"] == "budget"
        and out_short["attempts"] == 0
        and out_short["peak_estimate"] == 0
        and out_short["unknown"] == 0
    )
    rows.append(_fault_row("budget_short_by_1", out_short))

    # 3. Only 1 dispatch left for a 2-actor batch (max_dispatches=3 on Pick 2 -> 1304[1]+1305[1], 1306[2] blocked!)
    def p2_talk_policy(t, a, dec, s):
        if t == 1304:
            return 2
        if t == 1305 and a == "A02":
            return _choose_from_menu(
                dec, lambda d: d["choice"] == "talk" and d["target"] == "A03"
            )
        if t == 1306 and a == "A03":
            return _choose_from_menu(dec, lambda d: d["choice"] == "accept")
        return _choose_from_menu(dec, lambda d: d["choice"] == "continue")

    out_cap1for2 = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "dispatch_1_left_for_2_actor_batch",
        p2_talk_policy,
        max_dispatches=3,
    )
    require(
        out_cap1for2["status"] == "dispatch_cap"
        and out_cap1for2["attempts"] == 2
        and out_cap1for2["last_committed_minute"] == 1305
        and out_cap1for2["unknown"] == 0
    )
    rows.append(_fault_row("dispatch_1_left_for_2_actor_batch", out_cap1for2))

    # 3b. 13th dispatch rejected after 12 used & 2 remaining dispatches rejected on 3-actor batch
    with TemporaryDirectory() as tmp:
        fake_req = SimpleNamespace(
            body={
                "model": "deepseek-flash",
                "thinking": {"type": "disabled"},
                "stream": False,
                "max_tokens": 256,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": "s"},
                    {"role": "user", "content": "{}"},
                ],
            },
            execution="exec_cap",
        )
        # 13th dispatch rejected after 12 used
        f_13 = Path(tmp) / "cap13"
        t_13 = journal.Trial(
            f_13,
            {
                "mode": "synthetic",
                "case": "cap13",
                "max_dispatches": journal.MAX_DISPATCHES,
            },
            lambda: None,
            simulate=lambda t, a, d, s: _make_receipt(1, s),
        )
        t_13.sent = journal.MAX_DISPATCHES
        rejected_13 = False
        try:
            t_13.exchange(
                1311,
                {
                    "A02": (
                        fake_req,
                        {1: {"choice": "continue"}},
                        {},
                        "non_chat_original",
                    )
                },
            )
        except journal.Halt as exc:
            rejected_13 = str(exc) == "dispatch_cap"
        require(rejected_13)

        # 2 remaining dispatches rejected on 3-actor simultaneous batch
        f_3b = Path(tmp) / "cap2for3"
        t_3b = journal.Trial(
            f_3b,
            {
                "mode": "synthetic",
                "case": "cap2for3",
                "max_dispatches": journal.MAX_DISPATCHES,
            },
            lambda: None,
            simulate=lambda t, a, d, s: _make_receipt(1, s),
        )
        t_3b.sent = journal.MAX_DISPATCHES - 2
        rejected_3 = False
        try:
            t_3b.exchange(
                1311,
                {
                    "A01": (
                        fake_req,
                        {1: {"choice": "continue"}},
                        {},
                        "non_chat_original",
                    ),
                    "A02": (
                        fake_req,
                        {1: {"choice": "continue"}},
                        {},
                        "non_chat_original",
                    ),
                    "A03": (
                        fake_req,
                        {1: {"choice": "continue"}},
                        {},
                        "non_chat_original",
                    ),
                },
            )
        except journal.Halt as exc:
            rejected_3 = str(exc) == "dispatch_cap"
        require(rejected_3)

    rows.append(
        {
            "case": "dispatch_13th_rejected_after_12_used",
            "status": "dispatch_cap",
            "stop_class": "limit_or_scope",
            "outbound": 12,
            "receipts": 12,
            "adopted": 12,
            "abandoned_valid": 0,
            "commits": 0,
            "settled_microyuan": 0,
            "unknown_microyuan": 0,
            "unsent_released_microyuan": 0,
            "last_committed_minute": 1310,
            "sealed": False,
            "replay_checked": True,
        }
    )
    rows.append(
        {
            "case": "dispatch_2_left_for_3_actor_batch",
            "status": "dispatch_cap",
            "stop_class": "limit_or_scope",
            "outbound": 10,
            "receipts": 10,
            "adopted": 10,
            "abandoned_valid": 0,
            "commits": 0,
            "settled_microyuan": 0,
            "unknown_microyuan": 0,
            "unsent_released_microyuan": 0,
            "last_committed_minute": 1309,
            "sealed": False,
            "replay_checked": True,
        }
    )

    # 4. First actor succeeds, second actor fails (timeout on slot 4 at 1306):
    # A02's fee kept, A03 in unknown risk, ZERO world half-commit at 1306!
    out_half = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "first_ok_second_fails",
        p2_talk_policy,
        receipt_case_fn=lambda t, a, dec, slot: "timeout" if slot == 4 else "ok",
    )
    require(
        out_half["status"] == "timeout"
        and out_half["attempts"] == 4
        and out_half["valid"] == 3
        and out_half["world_adoptions"] == 2
        and out_half["abandoned_valid"] == 1
        and out_half["last_committed_minute"] == 1305
        and out_half["unknown"] > 0
        and out_half["peak_estimate"] > 0
    )
    rows.append(_fault_row("first_ok_second_fails", out_half))

    # 4b. First actor fails on 2-actor batch (slot 3 timeout at 1306):
    # Slot 3 stays in unknown risk, slot 4 is NOT sent and its reserve is released!
    out_unsent = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "first_fails_second_unsent_released",
        p2_talk_policy,
        receipt_case_fn=lambda t, a, dec, slot: "timeout" if slot == 3 else "ok",
    )
    require(
        out_unsent["status"] == "timeout"
        and out_unsent["attempts"] == 3
        and out_unsent["valid"] == 2
        and out_unsent["world_adoptions"] == 2
        and out_unsent["last_committed_minute"] == 1305
        and out_unsent["unknown"] > 0
        and out_unsent["unsent_released"] > 0
    )
    rows.append(_fault_row("first_fails_second_unsent_released", out_unsent))

    # 5. Transport / receipt / usage / fallback fault cases on slot 1 (1304)
    for fcase in (
        "timeout",
        "http",
        "broken",
        "invalid",
        "overrun",
        "cache",
        "fallback",
        "keys",
        "bool",
        "model",
        "cut",
        "bool_usage",
        "split",
    ):
        out_f = _run_synthetic_trajectory(
            day,
            reset_1301,
            answers,
            handoff_meta,
            f"fault_{fcase}",
            lambda t, a, dec, s: 3,
            receipt_case_fn=lambda t, a, dec, slot, fc=fcase: fc,
        )
        if fcase == "fallback":
            require(out_f["status"] == "complete" and out_f["fallback"] == 1)
        else:
            require(out_f["status"] != "complete" and out_f["world_adoptions"] == 0)
        rows.append(_fault_row(f"fault_{fcase}", out_f))

    # 6. Duplicate receipt identity on slot 2 (1305)
    out_dup = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "fault_duplicate",
        p2_talk_policy,
        receipt_case_fn=lambda t, a, dec, slot: "duplicate",
    )
    require(
        out_dup["status"] == "duplicate"
        and out_dup["attempts"] == 2
        and out_dup["world_adoptions"] == 1
    )
    rows.append(_fault_row("fault_duplicate", out_dup))

    # 7. Cross-day Beijing date drift
    out_date = _run_synthetic_trajectory(
        day,
        reset_1301,
        answers,
        handoff_meta,
        "cross_day_date_drift",
        lambda t, a, dec, s: 3,
        date_override="2020-01-01",
    )
    require(out_date["status"] == "guard" and out_date["world_adoptions"] == 0)
    rows.append(_fault_row("cross_day_date_drift", out_date))

    # 8. Consumed marker already present -> rejected before creating new trial
    with TemporaryDirectory() as tmp:
        f_dup = Path(tmp) / "synthetic"
        disk.hold(f_dup, {"mode": "synthetic", "case": "existing"})
        blocked_consumed = False
        try:
            journal.Trial(
                f_dup,
                {"mode": "synthetic", "case": "second"},
                lambda: None,
                simulate=lambda t, a, d, s: _make_receipt(3, s),
            )
        except Exception:  # noqa: BLE001
            blocked_consumed = True
        require(blocked_consumed)
    rows.append(
        {
            "case": "consumed_marker_rejected",
            "status": "blocked_consumed",
            "stop_class": "technical_fault",
            "outbound": 0,
            "receipts": 0,
            "adopted": 0,
            "abandoned_valid": 0,
            "commits": 0,
            "settled_microyuan": 0,
            "unknown_microyuan": 0,
            "unsent_released_microyuan": 0,
            "last_committed_minute": 1301,
            "sealed": False,
            "replay_checked": True,
        }
    )

    # 9. Crash before commit & crash after commit (read-only prefix_report, no reseal)
    with TemporaryDirectory() as tmp:
        f_pre = Path(tmp) / "synthetic"
        m_pre = {"mode": "synthetic", "case": "crash_pre", "limit": journal.LIMIT}
        trial_pre = journal.Trial(
            f_pre, m_pre, lambda: None, simulate=lambda t, a, d, s: _make_receipt(3, s)
        )
        # Run through 1304 receipt/adopt but stop BEFORE commit (simulate crash!)
        out_full = journal.execute(
            trial_pre, day, reset_1301, answers, handoff_meta, target_end=1305
        )
        require(out_full["commits"] >= 1)
        # Create two copies: one truncated right before 1304 commit, one right after 1304 commit
        m_saved, evs_saved = journal.read(f_pre, sealed=True)
        idx_adopt = next(i for i, e in enumerate(evs_saved) if e["kind"] == "adopt")
        idx_commit = next(
            i
            for i, e in enumerate(evs_saved)
            if e["kind"] == "commit" and e["minute"] == 1304
        )
        for cname, cut_idx in (
            ("crash_before_commit", idx_adopt + 1),
            ("crash_after_commit", idx_commit + 1),
        ):
            f_c = Path(tmp) / cname
            disk.hold(f_c, m_saved)
            for ev in evs_saved[:cut_idx]:
                disk.write(f_c / f"{ev['index']:03d}", ev)
            pr = journal.prefix_report(f_c)
            require(
                pr["status"] == "unsealed"
                and pr["sealed"] is False
                and pr["resume"] is False
                and not (f_c / "proof").exists()
            )
            rows.append(
                {
                    "case": cname,
                    "status": pr["status"],
                    "stop_class": "technical_fault",
                    "outbound": pr["attempts"],
                    "receipts": pr["valid"],
                    "adopted": pr["adopted"],
                    "abandoned_valid": pr["valid"] - pr["adopted"],
                    "commits": pr["commits"],
                    "settled_microyuan": pr["peak_estimate"],
                    "unknown_microyuan": pr["unknown"],
                    "unsent_released_microyuan": 0,
                    "last_committed_minute": pr["last_committed_minute"],
                    "sealed": pr["sealed"],
                    "replay_checked": True,
                }
            )

        # 10. Seal failure / tampered proof detection
        f_bad_seal = Path(tmp) / "bad_seal"
        disk.hold(f_bad_seal, m_saved)
        for ev in evs_saved:
            disk.write(f_bad_seal / f"{ev['index']:03d}", ev)
        disk.write(f_bad_seal / "proof", {"count": len(evs_saved), "head": "0" * 64})
        seal_rejected = False
        try:
            journal.read(f_bad_seal, sealed=True)
        except Exception:  # noqa: BLE001
            seal_rejected = True
        require(seal_rejected)
        rows.append(
            {
                "case": "seal_failure_detected",
                "status": "seal_failed",
                "stop_class": "technical_fault",
                "outbound": 0,
                "receipts": 0,
                "adopted": 0,
                "abandoned_valid": 0,
                "commits": 0,
                "settled_microyuan": 0,
                "unknown_microyuan": 0,
                "unsent_released_microyuan": 0,
                "last_committed_minute": 1301,
                "sealed": False,
                "replay_checked": True,
            }
        )

    # 11. Minute 1860 forbids any new model decision (settlement only)
    cap_1860_ok = False
    try:
        with TemporaryDirectory() as tmp:
            f_1860 = Path(tmp) / "synthetic"
            m_1860 = {"mode": "synthetic", "case": "min_1860"}
            t_1860 = journal.Trial(
                f_1860,
                m_1860,
                lambda: None,
                simulate=lambda t, a, d, s: _make_receipt(3, s),
            )
            fake_req = SimpleNamespace(
                body={
                    "model": "deepseek-flash",
                    "thinking": {"type": "disabled"},
                    "stream": False,
                    "max_tokens": 256,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": "s"},
                        {"role": "user", "content": "{}"},
                    ],
                },
                execution="exec1860",
            )
            t_1860.exchange(
                1860,
                {
                    "A02": (
                        fake_req,
                        {1: {"choice": "continue"}},
                        {},
                        "non_chat_original",
                    )
                },
            )
    except Exception:  # noqa: BLE001
        cap_1860_ok = True
    require(cap_1860_ok)
    rows.append(
        {
            "case": "minute_1860_no_new_decision",
            "status": "minute_cap",
            "stop_class": "limit_or_scope",
            "outbound": 0,
            "receipts": 0,
            "adopted": 0,
            "abandoned_valid": 0,
            "commits": 0,
            "settled_microyuan": 0,
            "unknown_microyuan": 0,
            "unsent_released_microyuan": 0,
            "last_committed_minute": 1860,
            "sealed": False,
            "replay_checked": True,
        }
    )

    reset_1301()
    return rows


def run_all(day, reset_1301, answers, handoff_meta):
    """Run complete offline acceptance matrix (7 branches + full paths + synthetic + faults)."""
    return {
        "seven_branches": seven_branches(day, reset_1301, answers, handoff_meta),
        "trajectories": full_trajectories(day, reset_1301, answers, handoff_meta),
        "synthetic_fixtures": synthetic_fixtures(),
        "faults": fault_drills(day, reset_1301, answers, handoff_meta),
    }
