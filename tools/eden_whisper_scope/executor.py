"""Strict 5-step selection, whisper-intent interception, atomic rollback, and 2105 isolated execution."""

from copy import deepcopy
from unittest.mock import patch

from eden import social
from eden.decisions import bind
from eden.deepseek import parse, strict
from eden.memory import MemoryRetriever
from eden.p34a_route import ACTORS
from eden.p34b1 import parallel
from eden.pilot import require
from eden.projection import digest

from tools.eden_crossday_verify import audit as audit5a
from tools.eden_dialogue_trial import branch as b4d
from tools.eden_target_branch import world as w3b

from . import handoff, validator

ACTORS_2105 = validator.ALLOWED_5C_ACTORS  # ("A01", "A02")


class _Freeze2105(Exception):
    def __init__(self, result):
        super().__init__("freeze_2105")
        self.result = result


class _BatchSelectionRejected(ValueError):
    def __init__(self, code, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}:{detail}" if detail is not None else code)


class _WhisperIntentStop(Exception):
    def __init__(self, payload):
        super().__init__("private_intent_stop")
        self.payload = payload


class _ExtraBatchAt2105(RuntimeError):
    pass


class _ExecutionAnomaly(RuntimeError):
    def __init__(self, code, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}:{detail}" if detail is not None else code)


def freeze_validated_2105(
    day,
    reset_2104,
    handoff_1301,
    *,
    expected_raw_wire_bytes=None,
    anchor_verified=True,
):
    """Advance once from 2104 to 2105 pre-choice, run full 5C validation, then roll back to 2104."""
    reset_2104()
    require(day.e._state.current_time == handoff.COMMITTED_BASE_MINUTE)
    state_2104 = handoff.snapshot_world_state(day, handoff_1301)

    orig_prepare_batch = parallel.Batch.prepare
    orig_retrieve = MemoryRetriever.retrieve

    batches = {}
    retrieved = {}
    prepare_actors = []

    def cap_prepare(b, a):
        batches[a] = b
        prepare_actors.append(a)
        return orig_prepare_batch(b, a)

    def cap_retrieve(store, a, *args, **kwargs):
        views = orig_retrieve(store, a, *args, **kwargs)
        retrieved[a] = views
        return views

    def freeze_invoke(g, s, c, k, r, *args):
        require(s.current_time == handoff.TARGET_MINUTE and k == "decide")
        validation = validator.validate_5c_batch(
            day,
            s,
            c,
            r,
            batches,
            anchor_verified=anchor_verified,
            expected_raw_wire_bytes=expected_raw_wire_bytes,
            verify_old_gate=True,
        )
        payload_a02 = strict(r["A02"].body["messages"][1]["content"])
        a02_farewell = audit5a.inspect_farewell_in_request(
            day,
            s,
            "A02",
            s.current_time,
            r["A02"],
            payload_a02,
            retrieved.get("A02", []),
            {},
            handoff_1301["farewell_memories"]["A02"],
        )
        a03_storage = audit5a.storage_memory_status(
            day, handoff_1301, handoff.TARGET_MINUTE
        )["A03"]
        anchors = validator.check_independent_2105_anchors(validation, a02_farewell)
        prechoice = {
            "minute": handoff.TARGET_MINUTE,
            "transient_world_version": s.world_version,
            "prepare_actors_once": sorted(prepare_actors) == list(ACTORS)
            and len(prepare_actors) == len(ACTORS),
            "a02_farewell_audit": a02_farewell,
            "a03_storage_only_audit": {
                "location_id": s.position("A03").location_id,
                "current_activity": s.position("A03").current_activity,
                "in_model_batch": False,
                "model_request": "N/A",
                "storage_memory": a03_storage,
            },
            "independent_anchor_checks": anchors,
        }
        raise _Freeze2105((validation, prechoice))

    try:
        with (
            patch.object(parallel.Batch, "prepare", cap_prepare),
            patch.object(MemoryRetriever, "retrieve", cap_retrieve),
            patch.object(b4d.world.Gateway, "invoke_batch", freeze_invoke),
        ):
            day.execute("advance", target=handoff.TARGET_MINUTE)
        raise RuntimeError("expected 2105 model batch did not occur")
    except _Freeze2105 as exc:
        validation, prechoice = exc.result
    finally:
        reset_2104()

    after_2104 = handoff.snapshot_world_state(day, handoff_1301)
    require(after_2104 == state_2104)
    return validation, prechoice, state_2104


def make_simulated_response(
    validation, actor, pick, *, state_2104=None, as_packet=False
):
    """Build a canonical simulated local response bound to actor, execution, and batch_signature."""
    pa = validation["per_actor"][actor]
    if as_packet:
        return {
            "actor": actor,
            "minute": validation["minute"],
            "execution": pa["execution"],
            "batch_signature": validation["batch_signature"],
            "base_world_version": state_2104["world_version"] if state_2104 else None,
            "packet": {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": f'{{"pick":{pick}}}',
                        },
                    }
                ]
            },
        }
    return {
        "actor": actor,
        "minute": validation["minute"],
        "execution": pa["execution"],
        "batch_signature": validation["batch_signature"],
        "base_world_version": state_2104["world_version"] if state_2104 else None,
        "pick": pick,
    }


def validate_simulated_responses(
    responses,
    validation,
    contexts,
    requests,
    *,
    expected_base_world_version=None,
):
    """Validate both mutually-blind simulated responses atomically before any engine execution.

    Accepts either {actor: resp} or an ordered arrival sequence [(actor, resp), ...].
    Rejects missing actor, duplicate actor, cross-actor, wrong signature/execution, stale state,
    bool-as-int, out-of-range, extra keys, timeout, or invalid native binding.
    """
    if isinstance(responses, dict):
        items = list(responses.items())
    elif isinstance(responses, (list, tuple)):
        items = list(responses)
    else:
        raise _BatchSelectionRejected("invalid_responses_container")

    by_actor = {}
    for entry in items:
        if not (isinstance(entry, (list, tuple)) and len(entry) == 2):
            raise _BatchSelectionRejected("malformed_response_entry")
        actor, resp = entry
        if actor not in ACTORS_2105:
            raise _BatchSelectionRejected("unexpected_response_actor", actor)
        if actor in by_actor:
            raise _BatchSelectionRejected("duplicate_response_for_actor", actor)
        by_actor[actor] = resp

    if sorted(by_actor) != list(ACTORS_2105):
        missing = [a for a in ACTORS_2105 if a not in by_actor]
        raise _BatchSelectionRejected("half_batch_missing_actor", missing)

    picks = {}
    bound_opts = {}
    orig_payloads = {}
    for a in ACTORS_2105:
        resp = by_actor[a]
        pa = validation["per_actor"][a]
        c = contexts[a]
        r = requests[a]
        count = pa["menu_count"]

        if resp is None:
            raise _BatchSelectionRejected("null_or_timeout_response", a)
        if not isinstance(resp, dict):
            raise _BatchSelectionRejected("non_dict_response", a)
        if resp.get("timeout") is True or resp.get("error"):
            raise _BatchSelectionRejected("response_error_or_timeout", a)

        # Cross-actor, signature, minute, and staleness checks
        if "actor" in resp and resp["actor"] != a:
            raise _BatchSelectionRejected(
                "cross_actor_response", {"slot": a, "declared": resp["actor"]}
            )
        if (
            "batch_signature" in resp
            and resp["batch_signature"] != validation["batch_signature"]
        ):
            raise _BatchSelectionRejected("batch_signature_mismatch", a)
        if "execution" in resp and resp["execution"] != r.execution:
            raise _BatchSelectionRejected("execution_signature_mismatch", a)
        if "minute" in resp and resp["minute"] != validation["minute"]:
            raise _BatchSelectionRejected("response_minute_mismatch", a)
        if (
            expected_base_world_version is not None
            and resp.get("base_world_version") is not None
            and resp["base_world_version"] != expected_base_world_version
        ):
            raise _BatchSelectionRejected("stale_world_version", a)

        # Extract pick via native eden.deepseek.parse if packet, or strict int check if direct dict
        if "packet" in resp:
            try:
                parsed = parse(resp["packet"], count)
            except Exception as exc:
                raise _BatchSelectionRejected(
                    "native_parse_failed", f"{a}:{exc}"
                ) from exc
            pick = parsed["pick"]
        else:
            allowed_meta = {
                "actor",
                "minute",
                "execution",
                "batch_signature",
                "base_world_version",
                "pick",
            }
            extra = set(resp) - allowed_meta
            if extra or "pick" not in resp:
                raise _BatchSelectionRejected(
                    "unexpected_or_missing_pick_keys", sorted(extra)
                )
            pick = resp["pick"]
            if type(pick) is not int or not (1 <= pick <= count):
                raise _BatchSelectionRejected(
                    "invalid_pick_type_or_range",
                    {"actor": a, "type": type(pick).__name__, "value": repr(pick)},
                )

        # Native reverse-mapping and engine ActionOption binding verification
        try:
            orig = r.original(r.execution, pick)
            intent = r.view.decode(c, orig)
            opt = bind(c, intent)
        except Exception as exc:
            raise _BatchSelectionRejected(
                "native_decode_bind_failed", f"{a}:{exc}"
            ) from exc

        dec = pa["decoded"][pick]
        if (
            opt is None
            or opt.option_id != dec["option_id"]
            or opt.choice != dec["choice"]
        ):
            raise _BatchSelectionRejected("decoded_binding_mismatch", a)

        picks[a] = pick
        bound_opts[a] = opt
        orig_payloads[a] = orig

    return picks, bound_opts, orig_payloads


def _classify_non_whisper_outcome(
    day,
    state_2104,
    validation,
    picks,
    batch_obj,
    new_logs,
):
    """Extract sanitized committed 2105 results and detect any native conflict or unexpected private path."""
    s = day.e._state
    if s.current_time != handoff.TARGET_MINUTE:
        raise _ExecutionAnomaly("unexpected_post_minute", s.current_time)

    # Check for ANY unexpected private path created during non-whisper execution
    if any(h.private for h in s.social.chats.values()):
        raise _ExecutionAnomaly("unexpected_private_chat_opened")
    if any(p.activity == "whisper" for p in s.social.pending.values()):
        raise _ExecutionAnomaly("unexpected_whisper_proposal_created")
    for row in new_logs:
        body = strict(row["body"])
        if (
            body.get("private") is True
            or body.get("activity") == "whisper"
            or body.get("view", {}).get("channel") == "whisper"
            or body.get("view", {}).get("activity") == "whisper"
        ):
            raise _ExecutionAnomaly("unexpected_private_log_entry", row["ordinal"])

    # Extract per-actor engine execution details
    new_proposals = []
    opportunity_notes = {}
    for row in new_logs:
        body = strict(row["body"])
        if row["kind"] == "proposal":
            new_proposals.append(
                {
                    "owner": row["owner_id"],
                    "sender": body.get("sender"),
                    "receiver": body.get("receiver"),
                    "activity": body.get("activity"),
                    "room": body.get("room"),
                    "status": body.get("status"),
                    "key": body.get("key"),
                }
            )
        elif row["kind"] == "opportunity":
            opportunity_notes[row["owner_id"]] = {
                "choice": body.get("choice"),
                "selected": body.get("selected"),
                "activity": body.get("activity"),
                "result": body.get("result"),
            }

    # Check business events emitted at 2105
    new_events = [ev for ev in day.events if ev.get("minute") == handoff.TARGET_MINUTE]
    batch_results = dict(getattr(batch_obj, "results", {}))
    batch_actions = dict(getattr(batch_obj, "actions", {}))
    batch_moves = dict(getattr(batch_obj, "moves", {}))

    per_actor = {}
    conflict_reasons = []
    for a in ACTORS_2105:
        dec = validation["per_actor"][a]["decoded"][picks[a]]
        opp_note = opportunity_notes.get(a, {})
        eng_res = opp_note.get("result") or batch_results.get(a) or batch_actions.get(a)
        pos = s.position(a)
        seeking_tgt = s.social.seeking.get(a)
        actor_proposals = [p for p in new_proposals if p["sender"] == a]
        is_conflict = eng_res in (
            "conflict",
            "blocked",
            "invalid",
            "withdrawn",
            "closed",
        ) or (
            isinstance(eng_res, str)
            and eng_res not in ("OK", dec["choice"])
            and not any(p["key"] == eng_res for p in actor_proposals)
        )
        if is_conflict:
            conflict_reasons.append(f"{a}:{eng_res}")

        # Semantic execution label (distinguishing initiate seek vs found, propose vs chat opened)
        if dec["choice"] == "seek":
            effect_kind = (
                "seek_initiated_moving"
                if seeking_tgt == dec["target"] and pos.destination_id == dec["room"]
                else "seek_other_outcome"
            )
        elif dec["choice"] == "knock":
            effect_kind = (
                "knock_proposal_enqueued"
                if any(p["activity"] == "knock" for p in actor_proposals)
                else "knock_not_enqueued"
            )
        elif dec["choice"] in ("talk", "invite"):
            effect_kind = (
                f"{dec['choice']}_proposal_enqueued"
                if any(p["activity"] == dec["activity"] for p in actor_proposals)
                else f"{dec['choice']}_not_enqueued"
            )
        else:
            effect_kind = f"local_{dec['choice']}"

        per_actor[a] = {
            "pick": picks[a],
            "choice": dec["choice"],
            "target": dec["target"],
            "activity": dec["activity"],
            "goal": dec["goal"],
            "target_room": dec["room"],
            "engine_result": eng_res,
            "effect_kind": effect_kind,
            "move_issued": batch_moves.get(a),
            "seeking_target_after": seeking_tgt,
            "position_after": {
                "location_id": pos.location_id,
                "destination_id": pos.destination_id,
                "current_activity": pos.current_activity,
            },
            "proposal_created": bool(actor_proposals),
            "proposal_activity": actor_proposals[0]["activity"]
            if actor_proposals
            else None,
            "proposal_receiver": actor_proposals[0]["receiver"]
            if actor_proposals
            else None,
            "window_2100_after": (s.social.window_state or {})
            .get(a, {})
            .get("2100", "open"),
        }

    # Check mutual simultaneous social interactions (e.g. both knock A03, both talk/invite each other)
    pending_count = len(s.social.pending)
    chats_opened = len(s.social.chats)
    meetings_opened = len(s.social.meetings)
    # Note: both proposals pending simultaneously is legal native behavior (not an error);
    # record explicit native_conflict flag ONLY when engine reported a blocked/conflict/override result
    has_native_conflict = bool(conflict_reasons)

    # Check if both actors knocked A03 simultaneously
    both_knocked_a03 = (
        per_actor["A01"]["choice"] == "knock"
        and per_actor["A01"]["target"] == "A03"
        and per_actor["A02"]["choice"] == "knock"
        and per_actor["A02"]["target"] == "A03"
    )
    a03_pos = s.position("A03")

    return {
        "has_native_conflict": has_native_conflict,
        "conflict_reasons": conflict_reasons,
        "both_knocked_a03": both_knocked_a03,
        "pending_proposals_count_after": pending_count,
        "pending_proposals_summary": [
            {
                "sender": p.sender,
                "receiver": p.receiver,
                "activity": p.activity,
                "room": p.room,
                "deadline": p.deadline,
            }
            for p in sorted(
                s.social.pending.values(),
                key=lambda x: (x.sender, x.receiver, x.activity),
            )
        ],
        "chats_opened_at_2105": chats_opened,
        "meetings_opened_at_2105": meetings_opened,
        "new_business_events_count": len(new_events),
        "a03_position_after": {
            "location_id": a03_pos.location_id,
            "destination_id": a03_pos.destination_id,
            "current_activity": a03_pos.current_activity,
        },
        "point_2105": w3b.point(day),
        "per_actor": per_actor,
    }


def evaluate_joint_selection(
    day,
    reset_2104,
    answers,
    handoff_1301,
    frozen_validation,
    state_2104,
    responses,
    *,
    verify_old_gate=True,
    pre_whisper_fault=None,
    post_whisper_fault=None,
    used_commit_tokens=None,
    commit_token=None,
):
    """Execute the strict 5-step selection, whisper-intent gate, and isolated 2105 execution."""
    if (
        used_commit_tokens is not None
        and commit_token is not None
        and commit_token in used_commit_tokens
    ):
        return {
            "disposition": "rejected",
            "reason": "duplicate_commit_blocked",
            "valid_choices": False,
            "world_adopted": False,
            "executed_in_engine": False,
            "propose_calls": 0,
            "resolve_calls": 0,
            "rollback_verified": True,
        }

    reset_2104()
    answers.clear()
    require(
        day.e._state.current_time == handoff.COMMITTED_BASE_MINUTE
        and w3b.point(day) == state_2104["point"]
    )

    orig_prepare_batch = parallel.Batch.prepare
    orig_invoke = b4d.world.Gateway.invoke_batch
    orig_propose = social.Batch.propose
    orig_resolve = social.Batch.resolve

    batches = {}
    counters = {"propose": 0, "resolve": 0, "invoke": 0}
    last_batch_holder = {"batch": None}
    validated_picks_holder = {"picks": None}

    def cap_prepare(b, a):
        batches[a] = b
        last_batch_holder["batch"] = b
        return orig_prepare_batch(b, a)

    def count_propose(b, *args, **kwargs):
        counters["propose"] += 1
        return orig_propose(b, *args, **kwargs)

    def count_resolve(b, *args, **kwargs):
        counters["resolve"] += 1
        return orig_resolve(b, *args, **kwargs)

    def guarded_invoke(g, s, c, k, r, *args):
        counters["invoke"] += 1
        if counters["invoke"] > 1:
            raise _ExtraBatchAt2105(f"extra_model_batch_at_{s.current_time}")
        require(s.current_time == handoff.TARGET_MINUTE and k == "decide")

        # Step 1 re-check: full 5C scope validator & batch signature match
        live_val = validator.validate_5c_batch(
            day,
            s,
            c,
            r,
            batches,
            anchor_verified=True,
            verify_old_gate=verify_old_gate,
        )
        if live_val["batch_signature"] != frozen_validation["batch_signature"]:
            raise _ExecutionAnomaly("live_batch_signature_drift")

        # Step 2: whole-batch simulated response validation
        picks, bound_opts, orig_payloads = validate_simulated_responses(
            responses,
            frozen_validation,
            c,
            r,
            expected_base_world_version=state_2104["world_version"],
        )
        validated_picks_holder["picks"] = picks

        if pre_whisper_fault is not None:
            raise pre_whisper_fault()

        # Step 3: pre-execution whisper intent gate (STRICTLY BEFORE resolve/propose/commit)
        whisper_actors = [a for a in ACTORS_2105 if bound_opts[a].choice == "whisper"]
        if whisper_actors:
            if post_whisper_fault is not None:
                raise post_whisper_fault()
            halted_non_whisper = [a for a in ACTORS_2105 if a not in whisper_actors]
            selections = {
                a: {
                    "pick": picks[a],
                    "choice": bound_opts[a].choice,
                    "target": frozen_validation["per_actor"][a]["decoded"][picks[a]][
                        "target"
                    ],
                    "option_id": bound_opts[a].option_id,
                }
                for a in ACTORS_2105
            }
            raise _WhisperIntentStop(
                {
                    "whisper_actors": whisper_actors,
                    "halted_non_whisper_actors": halted_non_whisper,
                    "selections": selections,
                }
            )

        # Step 4: neither actor chose whisper -> feed bound native picks and execute to 2105
        for a in ACTORS_2105:
            answers[a] = orig_payloads[a]
        result = orig_invoke(g, s, c, k, r, *args)
        for a in ACTORS_2105:
            chosen = bind(c[a], result[a][0])
            if chosen is None or chosen.option_id != bound_opts[a].option_id:
                raise _ExecutionAnomaly("post_invoke_binding_mismatch", a)
        require(not answers)
        return result

    outcome_record = None
    try:
        with (
            patch.object(parallel.Batch, "prepare", cap_prepare),
            patch.object(social.Batch, "propose", count_propose),
            patch.object(social.Batch, "resolve", count_resolve),
            patch.object(b4d.world.Gateway, "invoke_batch", guarded_invoke),
        ):
            day.execute("advance", target=handoff.TARGET_MINUTE)
    except _WhisperIntentStop as stop:
        reset_2104()
        answers.clear()
        after = handoff.snapshot_world_state(day, handoff_1301)
        rb_ok = (
            after == state_2104
            and counters["propose"] == 0
            and counters["resolve"] == 0
        )
        if not rb_ok:
            outcome_record = {
                "disposition": "anomaly",
                "reason": "whisper_rollback_invariant_failed",
                "valid_choices": True,
                "world_adopted": False,
                "executed_in_engine": False,
                "propose_calls": counters["propose"],
                "resolve_calls": counters["resolve"],
                "rollback_verified": False,
                **stop.payload,
            }
        else:
            outcome_record = {
                "disposition": "private_intent_stop",
                "reason": "whisper_intent_selected",
                "valid_choices": True,
                "world_adopted": False,
                "executed_in_engine": False,
                "propose_calls": counters["propose"],
                "resolve_calls": counters["resolve"],
                "invoke_calls": counters["invoke"],
                "rollback_verified": True,
                "post_rollback_point": after["point"],
                "post_rollback_event_sequence": after["event_sequence"],
                **stop.payload,
            }
    except (_BatchSelectionRejected, validator.Scope5CRejected) as rej:
        reset_2104()
        answers.clear()
        after = handoff.snapshot_world_state(day, handoff_1301)
        outcome_record = {
            "disposition": "rejected",
            "reason": getattr(rej, "code", type(rej).__name__),
            "detail": getattr(rej, "detail", str(rej)),
            "valid_choices": False,
            "world_adopted": False,
            "executed_in_engine": False,
            "propose_calls": counters["propose"],
            "resolve_calls": counters["resolve"],
            "rollback_verified": after == state_2104
            and counters["propose"] == 0
            and counters["resolve"] == 0,
            "post_rollback_point": after["point"],
        }
    except _ExtraBatchAt2105 as exc:
        reset_2104()
        answers.clear()
        after = handoff.snapshot_world_state(day, handoff_1301)
        outcome_record = {
            "disposition": "anomaly",
            "reason": "extra_model_batch_at_2105",
            "detail": str(exc),
            "valid_choices": True,
            "world_adopted": False,
            "executed_in_engine": False,
            "extra_batch_at_2105": True,
            "rollback_verified": after == state_2104,
            "post_rollback_point": after["point"],
        }
    except Exception as exc:  # noqa: BLE001
        reset_2104()
        answers.clear()
        after = handoff.snapshot_world_state(day, handoff_1301)
        outcome_record = {
            "disposition": "anomaly",
            "reason": getattr(exc, "code", type(exc).__name__),
            "detail": getattr(exc, "detail", str(exc)),
            "valid_choices": False,
            "world_adopted": False,
            "executed_in_engine": False,
            "propose_calls": counters["propose"],
            "resolve_calls": counters["resolve"],
            "rollback_verified": after == state_2104,
            "post_rollback_point": after["point"],
        }
    else:
        # Non-whisper batch committed cleanly at 2105 — inspect BEFORE destroying isolated copy
        try:
            s = day.e._state
            new_logs = [
                x
                for x in day.e.store.private_history(s.run_id)
                if x["ordinal"] > state_2104["audit_sequence"]
            ]
            exec_summary = _classify_non_whisper_outcome(
                day,
                state_2104,
                frozen_validation,
                validated_picks_holder["picks"],
                last_batch_holder["batch"],
                new_logs,
            )
            if used_commit_tokens is not None and commit_token is not None:
                used_commit_tokens.add(commit_token)
            outcome_record = {
                "disposition": (
                    "legal_native_conflict"
                    if exec_summary["has_native_conflict"]
                    else "legal_executed"
                ),
                "reason": "non_whisper_batch_committed_2105",
                "valid_choices": True,
                "world_adopted": True,
                "executed_in_engine": True,
                "propose_calls": counters["propose"],
                "resolve_calls": counters["resolve"],
                "invoke_calls": counters["invoke"],
                "extra_batch_at_2105": False,
                "execution": exec_summary,
            }
        except Exception as exc:  # noqa: BLE001
            outcome_record = {
                "disposition": "anomaly",
                "reason": getattr(exc, "code", type(exc).__name__),
                "detail": getattr(exc, "detail", str(exc)),
                "valid_choices": True,
                "world_adopted": False,
                "executed_in_engine": True,
                "propose_calls": counters["propose"],
                "resolve_calls": counters["resolve"],
            }
        finally:
            # Step 5: destroy isolated copy & confirm clean 2104 restoration for next combo
            reset_2104()
            answers.clear()
            require(
                day.e._state.current_time == handoff.COMMITTED_BASE_MINUTE
                and w3b.point(day) == state_2104["point"]
            )
            if outcome_record is not None:
                outcome_record["cleanup_restored_2104"] = True

    return outcome_record


def verify_hook_off_non_whisper_parity(
    day,
    reset_2104,
    answers,
    handoff_1301,
    frozen_validation,
    state_2104,
    sample_pick_pairs,
):
    """Compare selected non-whisper combos WITH observation/counter hooks vs hooks-OFF pure engine."""
    results = []
    for p1, p2 in sample_pick_pairs:
        resps = {
            "A01": make_simulated_response(
                frozen_validation, "A01", p1, state_2104=state_2104
            ),
            "A02": make_simulated_response(
                frozen_validation, "A02", p2, state_2104=state_2104
            ),
        }
        with_hooks = evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            frozen_validation,
            state_2104,
            resps,
        )
        require(with_hooks["world_adopted"] is True)
        expected_pt = with_hooks["execution"]["point_2105"]

        # Now replay with ALL observation hooks OFF (only minimal answer injection in Gateway.invoke_batch)
        reset_2104()
        answers.clear()
        orig_invoke = b4d.world.Gateway.invoke_batch

        def minimal_invoke(g, s, c, k, r, *args, _p1=p1, _p2=p2, _orig=orig_invoke):
            if s.current_time == handoff.TARGET_MINUTE and k == "decide":
                answers["A01"] = r["A01"].original(r["A01"].execution, _p1)
                answers["A02"] = r["A02"].original(r["A02"].execution, _p2)
            return _orig(g, s, c, k, r, *args)

        try:
            with patch.object(b4d.world.Gateway, "invoke_batch", minimal_invoke):
                day.execute("advance", target=handoff.TARGET_MINUTE)
            off_pt = w3b.point(day)
        finally:
            reset_2104()
            answers.clear()

        matched = off_pt == expected_pt
        results.append(
            {
                "picks": {"A01": p1, "A02": p2},
                "choices": {
                    "A01": frozen_validation["per_actor"]["A01"]["decoded"][p1][
                        "choice"
                    ],
                    "A02": frozen_validation["per_actor"]["A02"]["decoded"][p2][
                        "choice"
                    ],
                },
                "with_hooks_point_2105": expected_pt,
                "hook_off_point_2105": off_pt,
                "matched": matched,
            }
        )
    return {
        "checked_count": len(results),
        "all_matched": all(x["matched"] for x in results),
        "cases": results,
    }


def verify_order_and_repeat_invariance(
    day,
    reset_2104,
    answers,
    handoff_1301,
    frozen_validation,
    state_2104,
    sample_pick_pairs,
):
    """Verify identical verdict on reversed arrival order ([A02, A01] vs [A01, A02]) and repeated runs."""
    cases = []
    for p1, p2 in sample_pick_pairs:
        r1 = make_simulated_response(
            frozen_validation, "A01", p1, state_2104=state_2104
        )
        r2 = make_simulated_response(
            frozen_validation, "A02", p2, state_2104=state_2104
        )
        fwd = evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            frozen_validation,
            state_2104,
            [("A01", r1), ("A02", r2)],
        )
        rev = evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            frozen_validation,
            state_2104,
            [("A02", r2), ("A01", r1)],
        )
        rep = evaluate_joint_selection(
            day,
            reset_2104,
            answers,
            handoff_1301,
            frozen_validation,
            state_2104,
            [("A01", deepcopy(r1)), ("A02", deepcopy(r2))],
        )
        matched = digest(fwd) == digest(rev) == digest(rep)
        cases.append(
            {
                "picks": {"A01": p1, "A02": p2},
                "disposition": fwd["disposition"],
                "forward_equals_reversed": digest(fwd) == digest(rev),
                "forward_equals_repeated": digest(fwd) == digest(rep),
                "all_equal": matched,
            }
        )
    return {
        "checked_count": len(cases),
        "all_equal": all(x["all_equal"] for x in cases),
        "cases": cases,
    }
