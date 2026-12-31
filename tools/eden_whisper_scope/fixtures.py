"""Strictly separated synthetic counterexamples, 4D-R 7 privacy probes, and SOCKS proxy isolation for 5C."""

import json
import os
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from eden import p34a_run
from eden.core import Conflict
from eden.decisions import ActionOption, DecisionContext, observe, reference
from eden.memory import compact, local
from eden.pilot import offline, require
from eden.projection import digest
from eden.social import Batch

from tools.eden_crossday_verify import history as history5a
from tools.eden_dialogue_trial import privacy as privacy4d
from tools.eden_encounter_audit.history import guarded
from tools.eden_encounter_followup import menu as menu4e

from . import executor, validator


def _build_synthetic_2105_env(tmp_dir: Path):
    """Build a completely standalone synthetic 2105 two-actor batch (zero host-ledger dependency)."""
    e = p34a_run.start(
        tmp_dir,
        record={
            "ids": [digest("syn5c-run")[:32], digest("syn5c-world")[:32]],
            "decisions": [],
            "condition": ["fixed", False],
        },
    )
    e.gateway.tape = None
    e.execute("start")
    e.execute("social")
    s = e._state
    s.current_time = 2105
    s.social.chats.clear()
    s.social.pending.clear()
    s.social.cooldown.clear()
    s.social.meetings.clear()

    # Place A01 and A02 face-to-face in LIVING_ROOM; A03 alone in BEDROOM_A03
    for rm in s.rooms.values():
        rm.occupants.clear()
    for a, room in (
        ("A01", "LIVING_ROOM"),
        ("A02", "LIVING_ROOM"),
        ("A03", "BEDROOM_A03"),
    ):
        s.residents[a].physical.location_id = room
        s.residents[a].physical.destination_id = None
        s.residents[a].physical.current_activity = "alone"
        s.rooms[room].occupants.append(a)
        s.routines[a].activity = None
    s.social.known["A01"] = {"A02": "LIVING_ROOM", "A03": "STUDY"}
    s.social.known["A02"] = {"A01": "LIVING_ROOM", "A03": "STUDY"}
    s.social.known["A03"] = {"A01": "STUDY", "A02": "STUDY"}

    # Insert one genuine committed public utterance (A03 -> A02 at t=1300) and heard episode for A02
    pub_key = reference("A03", ("proposal", 99))
    utt_seq = s.audit_sequence + 1
    ep_seq = s.audit_sequence + 2
    s.audit_sequence = ep_seq
    utt_body = {
        "key": pub_key,
        "form": "bye",
        "private": False,
        "target": "A02",
        "receivers": ["A02"],
        "content": "SYNTHETIC_PUBLIC_BYE",
        "source": None,
    }
    a02_peer_ref = reference("A02", "A03")
    a02_ep_view = {
        "episode": local("A02", pub_key),
        "minute": 1300,
        "kind": "heard",
        "role": "listener",
        "peer": a02_peer_ref,
        "peer_role": "speaker",
        "channel": "public",
        "knowledge": "direct",
        "content": "SYNTHETIC_PUBLIC_BYE",
        "statement": f"{a02_peer_ref} 说 SYNTHETIC_PUBLIC_BYE",
    }
    ep_body = {"key": pub_key, "source": utt_seq, "view": a02_ep_view}
    with e.store.connect() as conn:
        conn.execute(
            "INSERT INTO private_log(run_id, ordinal, source_sequence, minute, owner_id, kind, body) VALUES(?,?,?,?,?,?,?)",
            (s.run_id, utt_seq, utt_seq, 1300, "A03", "utterance", compact(utt_body)),
        )
        conn.execute(
            "INSERT INTO private_log(run_id, ordinal, source_sequence, minute, owner_id, kind, body) VALUES(?,?,?,?,?,?,?)",
            (s.run_id, ep_seq, ep_seq, 1300, "A02", "episode", compact(ep_body)),
        )
        conn.commit()

    reply_min = e._config.simulation.social.reply_minutes
    win = [2106, 2105 + reply_min]
    contexts = {}
    requests = {}
    bindings_by_actor = {}
    for a, other in (("A01", "A02"), ("A02", "A01")):
        r_state = s.routines[a]
        batch_id = reference(a, ("batch", 2105, r_state.version))
        dec_id = reference(a, batch_id)
        opts = [
            ActionOption(
                option_id=f"{dec_id}/0",
                choice="wait",
                valid_at=2105,
            ),
            ActionOption(
                option_id=f"{dec_id}/1",
                choice="talk",
                peer=reference(a, other),
                activity="talk",
                room="LIVING_ROOM",
                window=win,
                valid_at=2105,
            ),
            ActionOption(
                option_id=f"{dec_id}/2",
                choice="whisper",
                peer=reference(a, other),
                activity="whisper",
                room="LIVING_ROOM",
                window=win,
                valid_at=2105,
            ),
            ActionOption(
                option_id=f"{dec_id}/3",
                choice="knock",
                peer=reference(a, "A03"),
                activity="knock",
                room="BEDROOM_A03",
                window=win,
                valid_at=2105,
            ),
            ActionOption(
                option_id=f"{dec_id}/4",
                choice="seek",
                peer=reference(a, "A03"),
                room="STUDY",
                valid_at=2105,
            ),
            ActionOption(
                option_id=f"{dec_id}/5",
                choice="quiet",
                valid_at=2105,
            ),
        ]
        c = DecisionContext(
            decision_id=dec_id,
            batch_id=batch_id,
            actor_id=a,
            minute=2105,
            version=r_state.version,
            reasons=["new_peer"],
            physical=s.position(a),
            observation=observe(s, a),
            plan=r_state.plan,
            options=opts,
            recent=[],
            episodes=[a02_ep_view] if a == "A02" else [],
            commitments=[],
        )
        req = e.gateway.prepare(
            s,
            a,
            c,
            "decide",
            s.world_version,
            "advance",
            e._config.simulation.start,
            e._config.simulation.social.memory_chars,
        )
        contexts[a] = c
        requests[a] = req
        bindings_by_actor[a] = {
            f"{dec_id}/1": other,
            f"{dec_id}/2": other,
            f"{dec_id}/3": "A03",
            f"{dec_id}/4": "A03",
        }

    class _FakeBatch:
        def __init__(self, bmap):
            self.bindings = dict(bmap)
            self.requests = {}
            self.sources = {}

    class _FakeDay:
        def __init__(self, engine):
            self.e = engine

    batches = {a: _FakeBatch(bindings_by_actor[a]) for a in ("A01", "A02")}
    return _FakeDay(e), s, contexts, requests, batches


def _expect_rejected(fn, expected_substr=None):
    try:
        fn()
    except validator.Scope5CRejected as exc:
        if expected_substr and expected_substr not in str(exc):
            raise AssertionError(
                f"expected rejection containing {expected_substr!r}, got {exc!r}"
            ) from exc
        return {"rejected": True, "code": exc.code, "detail": exc.detail}
    raise AssertionError("expected Scope5CRejected but call succeeded")


def _expect_selection_rejected(fn, expected_code=None):
    try:
        fn()
    except executor._BatchSelectionRejected as exc:
        if expected_code and exc.code != expected_code:
            raise AssertionError(
                f"expected selection rejection {expected_code!r}, got {exc.code!r}"
            ) from exc
        return {"rejected": True, "code": exc.code, "detail": exc.detail}
    raise AssertionError("expected _BatchSelectionRejected but call succeeded")


def _mutate_user_json(req, mutator):
    body = deepcopy(req.body)
    data = json.loads(body["messages"][1]["content"])
    mutator(data)
    body["messages"][1]["content"] = compact(data)
    return replace(req, body=body)


def run_all_synthetic_fixtures():
    """Run all Section 8 synthetic counterexamples, 4D-R 7 privacy probes, and SOCKS proxy isolation."""
    cases = {}
    with offline(), history5a.key_sentinel() as key_calls:
        # Baseline check: global 4E/5B constants MUST remain untouched
        require(
            menu4e.PRIVATE_BLOCKED_CHOICES == {"whisper"}
            and "whisper" not in menu4e.SUPPORTED_NON_CHAT
        )
        cases["unchanged_global_4e_5b_constants"] = {
            "synthetic_fixture": True,
            "passed": True,
            "PRIVATE_BLOCKED_CHOICES": sorted(menu4e.PRIVATE_BLOCKED_CHOICES),
            "whisper_in_SUPPORTED_NON_CHAT": "whisper" in menu4e.SUPPORTED_NON_CHAT,
        }

        with TemporaryDirectory() as tmp:
            day, s, contexts, requests, batches = _build_synthetic_2105_env(Path(tmp))

            # Positive sanity on synthetic valid 2105 batch (and old gate still rejects it)
            base_val = validator.validate_5c_batch(
                day,
                s,
                contexts,
                requests,
                batches,
                anchor_verified=True,
                verify_old_gate=True,
            )
            require(base_val["scope_allowed"] is True)
            cases["synthetic_valid_2105_control"] = {
                "synthetic_fixture": True,
                "passed": True,
                "old_5b_gate_still_rejected": True,
                "batch_signature": base_val["batch_signature"],
            }

            # 1. Other minute (e.g. 2106)
            s_other_min = s.model_copy(deep=True)
            s_other_min.current_time = 2106
            cases["counterexample_01_other_minute"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s_other_min, contexts, requests, batches
                    ),
                    "minute_out_of_5c_scope",
                ),
            }

            # 2. Other actor (A03 included in batch)
            req_other_actor = {"A01": requests["A01"], "A03": requests["A02"]}
            ctx_other_actor = {"A01": contexts["A01"], "A03": contexts["A02"]}
            cases["counterexample_02_other_actor"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, ctx_other_actor, req_other_actor, batches
                    ),
                    "actors_out_of_5c_scope",
                ),
            }

            # 3. Missing actor (only A02)
            cases["counterexample_03_missing_actor"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day,
                        s,
                        {"A02": contexts["A02"]},
                        {"A02": requests["A02"]},
                        batches,
                    ),
                    "actors_out_of_5c_scope",
                ),
            }

            # 4. In active chat
            s_chat = s.model_copy(deep=True)
            s_chat.social.chats["fake_chat"] = {"members": ["A01", "A02"]}
            cases["counterexample_04_in_chat"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s_chat, contexts, requests, batches
                    ),
                    "active_chat_out_of_5c_scope",
                ),
            }

            # 5. Invisible target in whisper (targeting A03)
            c_inv = deepcopy(contexts)
            w_opt_idx = next(
                i for i, o in enumerate(c_inv["A02"].options) if o.choice == "whisper"
            )
            c_inv["A02"].options[w_opt_idx] = (
                c_inv["A02"]
                .options[w_opt_idx]
                .model_copy(update={"peer": reference("A02", "A03")})
            )
            r_inv = dict(requests)
            r_inv["A02"] = day.e.gateway.prepare(
                s,
                "A02",
                c_inv["A02"],
                "decide",
                s.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            b_inv = deepcopy(batches)
            b_inv["A02"].bindings[c_inv["A02"].options[w_opt_idx].option_id] = "A03"
            cases["counterexample_05_invisible_whisper_target"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(day, s, c_inv, r_inv, b_inv),
                    "whisper_target_not_visible_peer",
                ),
            }

            # 6. Cooldown active for whisper
            s_cd = s.model_copy(deep=True)
            s_cd.social.cooldown[Batch.cool("A02", "A01", "whisper")] = 2160
            cases["counterexample_06_whisper_cooldown_active"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s_cd, contexts, requests, batches
                    ),
                    "whisper_offered_under_active_cooldown",
                ),
            }

            # 7. Duplicate whisper item for same target
            c_dup = deepcopy(contexts)
            w_opt = next(o for o in c_dup["A01"].options if o.choice == "whisper")
            c_dup["A01"].options.append(
                w_opt.model_copy(update={"option_id": f"{c_dup['A01'].decision_id}/99"})
            )
            r_dup = dict(requests)
            r_dup["A01"] = day.e.gateway.prepare(
                s,
                "A01",
                c_dup["A01"],
                "decide",
                s.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            b_dup = deepcopy(batches)
            b_dup["A01"].bindings[f"{c_dup['A01'].decision_id}/99"] = "A02"
            cases["counterexample_07_duplicate_whisper"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(day, s, c_dup, r_dup, b_dup),
                    "duplicate_whisper_option_for_target",
                ),
            }

            # 8. Swapped target (batch binding disagrees with decoded peer ref)
            b_swap = deepcopy(batches)
            w_oid = next(
                o.option_id for o in contexts["A01"].options if o.choice == "whisper"
            )
            b_swap["A01"].bindings[w_oid] = "A03"
            cases["counterexample_08_swapped_target"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, contexts, requests, b_swap
                    ),
                    "whisper_batch_binding_mismatch",
                ),
            }

            # 9. Display pick misalignment (corrupted shuffle bijection)
            r_mis = dict(requests)
            bad_shuffle = deepcopy(requests["A02"].shuffle)
            bad_shuffle["picks"][0], bad_shuffle["picks"][1] = (
                bad_shuffle["picks"][1],
                bad_shuffle["picks"][0],
            )
            r_mis["A02"] = replace(requests["A02"], shuffle=bad_shuffle)
            cases["counterexample_09_misaligned_display_pick"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, contexts, r_mis, batches, verify_old_gate=False
                    ),
                    "decode_options_failed",
                ),
            }

            # 10. Whisper content / extra field injected into wire payload
            r_cont = dict(requests)
            r_cont["A01"] = _mutate_user_json(
                requests["A01"],
                lambda d: d["options"]["whisper"][0][1].update({"content": "SECRET"}),
            )
            cases["counterexample_10_whisper_content_injected"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, contexts, r_cont, batches, verify_old_gate=False
                    ),
                    "decode_options_failed",
                ),
            }
            # Also test Option-level content injected cleanly through prepare()
            c_cont2 = deepcopy(contexts)
            idx_w1 = next(
                i for i, o in enumerate(c_cont2["A01"].options) if o.choice == "whisper"
            )
            c_cont2["A01"].options[idx_w1] = (
                c_cont2["A01"]
                .options[idx_w1]
                .model_copy(update={"content": "SECRET_WHISPER_TEXT"})
            )
            r_cont2 = dict(requests)
            r_cont2["A01"] = day.e.gateway.prepare(
                s,
                "A01",
                c_cont2["A01"],
                "decide",
                s.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            cases["counterexample_10b_whisper_option_content_via_prepare"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, c_cont2, r_cont2, batches
                    ),
                    "whisper_wire_keys_exceed_minimal_schema",
                ),
            }

            # 11. Private history (channel='whisper' episode) injected into payload
            c_priv = deepcopy(contexts)
            c_priv["A02"].episodes.append(
                {
                    "episode": local("A02", "priv_key"),
                    "minute": 1250,
                    "kind": "heard",
                    "role": "listener",
                    "peer": reference("A02", "A03"),
                    "peer_role": "speaker",
                    "channel": "whisper",
                    "knowledge": "direct",
                    "content": "PRIVATE_SECRET",
                }
            )
            r_priv = dict(requests)
            r_priv["A02"] = day.e.gateway.prepare(
                s,
                "A02",
                c_priv["A02"],
                "decide",
                s.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            cases["counterexample_11_private_history_injected"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, c_priv, r_priv, batches, verify_old_gate=False
                    ),
                    "private_episode_in_payload",
                ),
            }

            # 12. Private-ancestor relay / unverified summary / earlier / effects leak
            # 12a: forged unverified public episode (no committed store provenance!)
            c_forged = deepcopy(contexts)
            c_forged["A02"].episodes.append(
                {
                    "episode": local("A02", "forged_key"),
                    "minute": 1400,
                    "kind": "heard",
                    "role": "listener",
                    "peer": reference("A02", "A03"),
                    "peer_role": "speaker",
                    "channel": "public",
                    "knowledge": "reported",
                    "content": "FORGED_RELAY_SUMMARY",
                }
            )
            r_forged = dict(requests)
            r_forged["A02"] = day.e.gateway.prepare(
                s,
                "A02",
                c_forged["A02"],
                "decide",
                s.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            cases["counterexample_12a_unverified_relay_or_summary"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, c_forged, r_forged, batches, verify_old_gate=False
                    ),
                    "episode_missing_committed_provenance",
                ),
            }
            # 12b: unexpected `earlier` or `effects` top-level key
            r_eff = dict(requests)
            r_eff["A02"] = _mutate_user_json(
                requests["A02"], lambda d: d.update({"effects": {"1": "x"}})
            )
            cases["counterexample_12b_unexpected_effects_key"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, contexts, r_eff, batches, verify_old_gate=False
                    ),
                    "unknown_payload_keys",
                ),
            }
            # 12c: non-past episode (minute == 2105)
            c_fut = deepcopy(contexts)
            c_fut["A02"].episodes.append({**c_fut["A02"].episodes[0], "minute": 2105})
            r_fut = dict(requests)
            r_fut["A02"] = day.e.gateway.prepare(
                s,
                "A02",
                c_fut["A02"],
                "decide",
                s.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            cases["counterexample_12c_non_past_episode"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, c_fut, r_fut, batches, verify_old_gate=False
                    ),
                    "episode_not_strictly_past",
                ),
            }
            # 12d: committed public heard episode whose provenance chain traces to a private whisper ancestor
            w_key = reference("A01", ("proposal", 777))
            pub_relay_key = reference("A03", ("proposal", 778))
            base_seq = s.audit_sequence
            w_utt_seq = base_seq + 1
            w_ep_seq = base_seq + 2
            r_utt_seq = base_seq + 3
            r_ep_seq = base_seq + 4
            s_anc = s.model_copy(deep=True)
            s_anc.audit_sequence = r_ep_seq
            a03_p1 = reference("A03", "A01")
            a02_p3 = reference("A02", "A03")
            w_utt = {
                "key": w_key,
                "form": "say",
                "private": True,
                "target": "A03",
                "receivers": ["A03"],
                "content": "PRIVATE_WHISPER_ROOT",
                "source": None,
            }
            w_ep_view = {
                "episode": local("A03", w_key),
                "minute": 1200,
                "kind": "heard",
                "role": "listener",
                "peer": a03_p1,
                "peer_role": "speaker",
                "channel": "whisper",
                "knowledge": "direct",
                "content": "PRIVATE_WHISPER_ROOT",
                "statement": f"{a03_p1} 说 PRIVATE_WHISPER_ROOT",
            }
            r_utt = {
                "key": pub_relay_key,
                "form": "relay",
                "private": False,
                "target": "A02",
                "receivers": ["A02"],
                "content": "PRIVATE_WHISPER_ROOT",
                "source": w_ep_seq,
            }
            r_ep_view = {
                "episode": local("A02", pub_relay_key),
                "minute": 1210,
                "kind": "heard",
                "role": "listener",
                "peer": a02_p3,
                "peer_role": "speaker",
                "channel": "public",
                "knowledge": "reported",
                "content": "PRIVATE_WHISPER_ROOT",
                "statement": f"{a02_p3} 说 PRIVATE_WHISPER_ROOT",
            }
            with day.e.store.connect() as conn:
                conn.executemany(
                    "INSERT INTO private_log(run_id, ordinal, source_sequence, minute, owner_id, kind, body) VALUES(?,?,?,?,?,?,?)",
                    [
                        (
                            s.run_id,
                            w_utt_seq,
                            w_utt_seq,
                            1200,
                            "A01",
                            "utterance",
                            compact(w_utt),
                        ),
                        (
                            s.run_id,
                            w_ep_seq,
                            w_ep_seq,
                            1200,
                            "A03",
                            "episode",
                            compact(
                                {"key": w_key, "source": w_utt_seq, "view": w_ep_view}
                            ),
                        ),
                        (
                            s.run_id,
                            r_utt_seq,
                            r_utt_seq,
                            1210,
                            "A03",
                            "utterance",
                            compact(r_utt),
                        ),
                        (
                            s.run_id,
                            r_ep_seq,
                            r_ep_seq,
                            1210,
                            "A02",
                            "episode",
                            compact(
                                {
                                    "key": pub_relay_key,
                                    "source": r_utt_seq,
                                    "view": r_ep_view,
                                }
                            ),
                        ),
                    ],
                )
                conn.commit()
            c_anc = deepcopy(contexts)
            c_anc["A02"].episodes.append(r_ep_view)
            r_anc = dict(requests)
            r_anc["A02"] = day.e.gateway.prepare(
                s_anc,
                "A02",
                c_anc["A02"],
                "decide",
                s_anc.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            cases["counterexample_12d_private_ancestor_relay"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s_anc, c_anc, r_anc, batches, verify_old_gate=False
                    ),
                    "private_ancestor",
                ),
            }
            # Clean up injected synthetic rows so subsequent fixtures see clean store
            with day.e.store.connect() as conn:
                conn.execute(
                    "DELETE FROM private_log WHERE run_id=? AND ordinal>?",
                    (s.run_id, base_seq),
                )
                conn.commit()

            # 13. Invisible location leak (seek A03 pointing to hidden BEDROOM_A03 instead of known STUDY)
            c_loc = deepcopy(contexts)
            s_idx = next(
                i for i, o in enumerate(c_loc["A02"].options) if o.choice == "seek"
            )
            c_loc["A02"].options[s_idx] = (
                c_loc["A02"].options[s_idx].model_copy(update={"room": "BEDROOM_A03"})
            )
            r_loc = dict(requests)
            r_loc["A02"] = day.e.gateway.prepare(
                s,
                "A02",
                c_loc["A02"],
                "decide",
                s.world_version,
                "advance",
                day.e._config.simulation.start,
                day.e._config.simulation.social.memory_chars,
            )
            cases["counterexample_13_invisible_location_leak"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(day, s, c_loc, r_loc, batches),
                    "seek_location_leak_or_invalid_known_room",
                ),
            }

            # 14. Signature changed (tampered batch_signature or execution)
            good_r1 = executor.make_simulated_response(base_val, "A01", 1)
            good_r2 = executor.make_simulated_response(base_val, "A02", 1)
            bad_sig_r2 = {**good_r2, "batch_signature": "0" * 64}
            cases["counterexample_14a_batch_signature_changed"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": good_r1, "A02": bad_sig_r2},
                        base_val,
                        contexts,
                        requests,
                    ),
                    "batch_signature_mismatch",
                ),
            }
            bad_exec_r1 = {**good_r1, "execution": "f" * 64}
            cases["counterexample_14b_execution_signature_changed"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": bad_exec_r1, "A02": good_r2},
                        base_val,
                        contexts,
                        requests,
                    ),
                    "execution_signature_mismatch",
                ),
            }

            # 15. Half-batch invalid: missing actor, bool masquerading as int, out-of-range, cross-actor, duplicate, timeout, packet parse
            cases["counterexample_15a_half_batch_missing"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": good_r1}, base_val, contexts, requests
                    ),
                    "half_batch_missing_actor",
                ),
            }
            cases["counterexample_15b_bool_as_int"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": good_r1, "A02": {**good_r2, "pick": True}},
                        base_val,
                        contexts,
                        requests,
                    ),
                    "invalid_pick_type_or_range",
                ),
            }
            cases["counterexample_15c_out_of_range_pick"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": good_r1, "A02": {**good_r2, "pick": 99}},
                        base_val,
                        contexts,
                        requests,
                    ),
                    "invalid_pick_type_or_range",
                ),
            }
            cases["counterexample_15d_cross_actor_response"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": good_r2, "A02": good_r2},
                        base_val,
                        contexts,
                        requests,
                    ),
                    "cross_actor_response",
                ),
            }
            cases["counterexample_15e_duplicate_actor_arrival"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        [("A01", good_r1), ("A01", good_r1)],
                        base_val,
                        contexts,
                        requests,
                    ),
                    "duplicate_response_for_actor",
                ),
            }
            cases["counterexample_15f_timeout_response"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": good_r1, "A02": {"timeout": True}},
                        base_val,
                        contexts,
                        requests,
                    ),
                    "response_error_or_timeout",
                ),
            }
            # Native packet validation (valid & invalid)
            pkt_r1 = executor.make_simulated_response(
                base_val, "A01", 1, as_packet=True
            )
            pkt_r2 = executor.make_simulated_response(
                base_val, "A02", 1, as_packet=True
            )
            p_fwd, _, _ = executor.validate_simulated_responses(
                [("A01", pkt_r1), ("A02", pkt_r2)], base_val, contexts, requests
            )
            p_rev, _, _ = executor.validate_simulated_responses(
                [("A02", pkt_r2), ("A01", pkt_r1)], base_val, contexts, requests
            )
            require(p_fwd == p_rev == {"A01": 1, "A02": 1})
            bad_pkt_r2 = deepcopy(pkt_r2)
            bad_pkt_r2["packet"]["choices"][0]["message"]["content"] = '{"pick":true}'
            cases["counterexample_15g_native_packet_bool_rejected"] = {
                "synthetic_fixture": True,
                "passed": True,
                "valid_packet_order_invariant": True,
                **_expect_selection_rejected(
                    lambda: executor.validate_simulated_responses(
                        {"A01": pkt_r1, "A02": bad_pkt_r2}, base_val, contexts, requests
                    ),
                    "native_parse_failed",
                ),
            }

            # 16. Anchor not verified -> blocked
            cases["counterexample_16_unverified_anchor_blocked"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day, s, contexts, requests, batches, anchor_verified=False
                    ),
                    "historical_anchor_not_verified",
                ),
            }

            # 17. Raw byte diff detected if even 1 byte of r.body changed
            tampered_raw = {
                "A01": compact(requests["A01"].body).encode("utf-8") + b" ",
                "A02": compact(requests["A02"].body).encode("utf-8"),
            }
            cases["counterexample_17_request_byte_diff_rejected"] = {
                "synthetic_fixture": True,
                "passed": True,
                **_expect_rejected(
                    lambda: validator.validate_5c_batch(
                        day,
                        s,
                        contexts,
                        requests,
                        batches,
                        expected_raw_wire_bytes=tampered_raw,
                    ),
                    "request_body_modified_bytes_differ",
                ),
            }

        # 18. 4D-R 7 privacy probes (run fresh)
        probes_4dr = privacy4d.probe()
        leak_pub = privacy4d.whisper_in_public()
        require(all(probes_4dr.values()) and len(probes_4dr) == 7 and not leak_pub)
        cases["privacy_4dr_7probes"] = {
            "synthetic_fixture": True,
            "passed": True,
            "probes": probes_4dr,
            "private_relay_to_public": bool(leak_pub),
        }

        # 19. HTTPX SOCKS proxy isolation test (never mutates global user settings)
        with patch.dict(
            os.environ,
            {
                "ALL_PROXY": "socks5://127.0.0.1:1080",
                "HTTPS_PROXY": "socks5://127.0.0.1:1080",
                "HTTP_PROXY": "socks5://127.0.0.1:1080",
            },
            clear=False,
        ):
            offline_hit = False
            exit_conflict = False
            try:
                with guarded(), httpx.Client(trust_env=False) as client:
                    try:
                        client.get("https://api.deepseek.com/chat/completions")
                    except RuntimeError as exc:
                        offline_hit = str(exc) == "offline"
            except Conflict:
                exit_conflict = True
            require(offline_hit and exit_conflict)
            cases["httpx_socks_proxy_isolation"] = {
                "synthetic_fixture": True,
                "passed": True,
                "offline_sentinel_triggered": offline_hit,
                "context_exit_fail_closed_conflict": exit_conflict,
            }

        require(not key_calls)

    total = len(cases)
    passed = sum(1 for c in cases.values() if c.get("passed") is True)
    return {
        "note": "Strictly separated synthetic counterexamples and privacy probes; zero dependency on host 4E-R ledger.",
        "total": total,
        "passed": passed,
        "all_passed": passed == total,
        "cases": cases,
        "key_reads": 0,
    }
