"""Evidence-driven forensic observer for 5B (1980, 2220]: carry-in co-presence, 8-layer diagnostics, memory, cost."""

from eden.deepseek import strict
from eden.p34a_route import ACTORS
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest

from tools.eden_crossday_verify import actions
from tools.eden_crossday_verify import audit as audit5a
from tools.eden_encounter_audit.summary import timeline as build_spans
from tools.eden_talk_opportunity.state import mutual

PAIR = ("A02", "A03")
ALL_PAIRS = (("A02", "A03"), ("A01", "A02"), ("A01", "A03"))
WINDOW_START = 1980
WINDOW_OPEN_MINUTE = 2100
WINDOW_END = 2220

BLOCKING_LAYERS = (
    "no_scheduled_event",
    "no_trigger_condition",
    "empty_candidates",
    "window_spent",
    "candidate_filtered",
    "local_decision_only",
    "request_rejected",
    "complete_legal_model_menu",
    "unknown",
)


def sub_interval_for(minute):
    if WINDOW_START < minute < WINDOW_OPEN_MINUTE:
        return "pre_window_1981_2099"
    if minute == WINDOW_OPEN_MINUTE:
        return "window_open_2100"
    if WINDOW_OPEN_MINUTE < minute < WINDOW_END:
        return "post_window_2101_2219"
    return "settlement_2220"


def _compute_carry_in_intervals(day, pair_actors, carry_in_room, start, end):
    """Half-open [start, end) intervals with carry_in and right_censored markers."""
    s = day.e._state
    if end <= start:
        return [], 0
    spans = build_spans(day.minutes, {}, start, end)[0]
    raw = []
    for sp in spans:
        if sp["pair"] == list(pair_actors) and not s.rooms[sp["room"]].owner_id:
            raw.append(
                {
                    "start": sp["start"],
                    "end": sp["end"],
                    "room": sp["room"],
                    "minutes": sp["end"] - sp["start"],
                }
            )
    merged = []
    for iv in sorted(raw, key=lambda x: (x["start"], x["end"])):
        if (
            merged
            and merged[-1]["room"] == iv["room"]
            and merged[-1]["end"] >= iv["start"]
        ):
            merged[-1]["end"] = max(merged[-1]["end"], iv["end"])
            merged[-1]["minutes"] = merged[-1]["end"] - merged[-1]["start"]
        else:
            merged.append(dict(iv))

    still_mutual = mutual(s, pair_actors[0], pair_actors[1])
    cur_room = s.position(pair_actors[0]).location_id if still_mutual else None
    out = []
    for iv in merged:
        is_carry = bool(
            carry_in_room is not None
            and iv["start"] == start
            and iv["room"] == carry_in_room
        )
        is_rc = bool(still_mutual and iv["end"] == end and iv["room"] == cur_room)
        out.append(
            {
                **iv,
                "carry_in": is_carry,
                "counts_as_new_encounter": not is_carry,
                "right_censored": is_rc,
            }
        )
    return out, sum(iv["minutes"] for iv in out)


def compute_future_cost_quantities(
    batch_ledger, first_target_batch_idx, *, trajectory_id, depends_on_prior_choices
):
    """Compute exact future cost quantities for first target opportunity at 1-based batch k.

    - Quantity 1 (see target menu locally): sum over i < k (0 if k == 1).
    - Quantity 2 (obtain model choice & commit atomically): sum over i <= k (all actors in batch k).
    """
    if first_target_batch_idx is None:
        return {
            "status": "undetermined",
            "trajectory_id": trajectory_id,
            "first_target_batch_index_k": None,
            "to_see_target_menu": {
                "batches": None,
                "requests": None,
                "cumulative_conservative_reserve_microyuan": None,
            },
            "to_obtain_choice_and_commit": {
                "batches": None,
                "requests": None,
                "per_batch_reserves_microyuan": [],
                "max_single_batch_reserve_microyuan": None,
                "cumulative_conservative_reserve_microyuan": None,
                "includes_all_batch_actors": None,
            },
            "depends_on_prior_choices": depends_on_prior_choices,
            "is_guaranteed_minimum": False,
        }

    k = first_target_batch_idx
    require(1 <= k <= len(batch_ledger))
    prior_batches = batch_ledger[: k - 1]
    upto_k = batch_ledger[:k]
    per_batch_reserves = [b["batch_reserve_microyuan"] for b in upto_k]
    return {
        "status": "computed_conditional_on_covered_trajectory",
        "trajectory_id": trajectory_id,
        "first_target_batch_index_k": k,
        "first_target_batch_minute": upto_k[-1]["minute"],
        "first_target_batch_actors": upto_k[-1]["actors"],
        "to_see_target_menu": {
            "batches": len(prior_batches),
            "requests": sum(len(b["actors"]) for b in prior_batches),
            "cumulative_conservative_reserve_microyuan": sum(
                b["batch_reserve_microyuan"] for b in prior_batches
            ),
        },
        "to_obtain_choice_and_commit": {
            "batches": len(upto_k),
            "requests": sum(len(b["actors"]) for b in upto_k),
            "per_batch_reserves_microyuan": per_batch_reserves,
            "max_single_batch_reserve_microyuan": max(per_batch_reserves),
            "cumulative_conservative_reserve_microyuan": sum(per_batch_reserves),
            "includes_all_batch_actors": True,
        },
        "depends_on_prior_choices": depends_on_prior_choices,
        "is_guaranteed_minimum": not depends_on_prior_choices,
        "note": (
            "Deterministic first-batch opportunity (no prior model choice dependency)."
            if not depends_on_prior_choices
            else "Conditional on covered trajectory prior offline choices; NOT a guaranteed minimum cost."
        ),
    }


def derive_post_1100_bottleneck(summary):
    """Derive post-11:00 blocking layer strictly from actual observed evaluation evidence."""
    post_ep = summary["primary_endpoint"]["post_window_2100_2219"]["any_pair"]
    if post_ep is True:
        return {
            "status": "opportunity_observed",
            "earliest_blocking_layer": None,
            "post_1100_evaluation_count": len(
                summary["window_2100_analysis"]["post_1100_evaluations"]
            ),
            "evidence_basis": "observed_legal_active_contact_menu_in_post_window",
        }
    if post_ep is None:
        return {
            "status": "truncated_before_observation_complete",
            "earliest_blocking_layer": (
                summary["trigger"].get("reason")
                if isinstance(summary.get("trigger"), dict)
                and summary["trigger"].get("reason")
                else "truncated"
            ),
            "post_1100_evaluation_count": len(
                summary["window_2100_analysis"]["post_1100_evaluations"]
            ),
            "evidence_basis": "observation_incomplete_or_truncated",
        }

    # post_ep is False: inspect actual recorded evaluations in 2100..2219
    wa = summary["window_2100_analysis"]
    post_evals = wa["post_1100_evaluations"]
    if not wa["minute_2100_had_scheduled_event"] and not post_evals:
        return {
            "status": "no_opportunity_observed",
            "earliest_blocking_layer": "no_scheduled_event",
            "post_1100_evaluation_count": 0,
            "evidence_basis": "no_native_scheduled_event_or_evaluation_in_2100_to_2219",
        }

    pair_evals = [e for e in post_evals if e["actor"] in PAIR]
    if not pair_evals:
        return {
            "status": "no_opportunity_observed",
            "earliest_blocking_layer": "no_scheduled_event"
            if not post_evals
            else "unknown",
            "post_1100_evaluation_count": len(post_evals),
            "evidence_basis": "no_a02_or_a03_evaluation_recorded_in_2100_to_2219",
        }

    layers_seen = sorted({e["observed_layer"] for e in pair_evals})
    earliest = pair_evals[0]["observed_layer"]
    return {
        "status": "no_opportunity_observed",
        "earliest_blocking_layer": earliest
        if earliest in BLOCKING_LAYERS
        else "unknown",
        "observed_layers_post_1100": layers_seen,
        "first_pair_evaluation_minute": pair_evals[0]["minute"],
        "post_1100_evaluation_count": len(post_evals),
        "evidence_basis": "derived_directly_from_recorded_post_1100_evaluations",
    }


def derive_engineering_status(gates: dict):
    """Compute engineering status strictly from verification gates; never unconditional PASS."""
    failed = [k for k, v in gates.items() if v is not True]
    return {
        "engineering_status": "PASS" if not failed else "BLOCKED",
        "all_gates_passed": not failed,
        "failed_gates": failed,
        "gates": dict(gates),
    }


class WindowAudit:
    """Read-only forensic auditor for 5B (1980, 2220] with evidence-driven 8-layer tracking."""

    def __init__(
        self,
        day_at_1980,
        handoff_1301,
        *,
        trajectory_id="baseline",
        source_label="offline_deterministic_policy:first_legal_display_pick",
        depends_on_prior_choices=False,
    ):
        self.handoff_1301 = handoff_1301
        self.p2_key = handoff_1301["p2_key"]
        self.farewell = handoff_1301["farewell_memories"]
        self.trajectory_id = trajectory_id
        self.source_label = source_label
        self.depends_on_prior_choices = depends_on_prior_choices

        s0 = day_at_1980.e._state
        self._last_audit_seq = s0.audit_sequence
        self.storage_1980 = audit5a.storage_memory_status(
            day_at_1980, handoff_1301, WINDOW_START
        )
        self.storage_2100 = None

        # Detect carry-in co-presence rooms already active at t = 1980
        self.carry_in_rooms = {}
        for u, v in ALL_PAIRS:
            self.carry_in_rooms[(u, v)] = (
                s0.position(u).location_id if mutual(s0, u, v) else None
            )

        self.timeline = []
        self.evaluations = []
        self.minute_2100_had_scheduled_event = None
        self.minute_2100_checkpoint = None
        self.key_minute_checkpoints = {}

        self.model_decisions = []
        self.local_decisions = []
        self.batch_ledger = []
        self.candidate_menus_unexecuted = []
        self.committed_sightings = []
        self.proposals = []
        self.accepted_proposals = []
        self.new_chats = []
        self.speeches = []

        self.a01_p2_private_leak = False
        self.invisible_location_leaked = False
        self.unauthorized_relay = False

        # Opportunity tracking (pre-11:00 strictly separated from post-11:00!)
        self.opportunities_pre_1100 = []
        self.opportunities_post_1100 = []
        self.first_model_batch_in_window = None
        self.first_post_1100_model_batch = None
        self.first_any_three_opportunity_post_1100 = None
        self.first_any_three_opportunity_any = None
        self.first_target_pair_opportunity_post_1100 = None
        self.first_target_pair_batch_index = None  # 1-based index into batch_ledger

        self.dir_counts = {
            "A02->A03": self._empty_dir(),
            "A03->A02": self._empty_dir(),
        }
        self.memory_checkpoints = {
            a: {
                "storage_at_1980": self.storage_1980[a],
                "first_model_batch": None,
                "first_post_1100_model_batch": None,
                "first_target_opportunity": None,
                "subsequent_model_decisions": [],
            }
            for a in PAIR
        }
        self.max_minute_reached = WINDOW_START

    @staticmethod
    def _empty_dir():
        return {
            "pre_window_1981_2099": {
                "active_batches": 0,
                "direct_options": 0,
                "remote_options": 0,
                "first_minute": None,
            },
            "window_open_2100": {
                "active_batches": 0,
                "direct_options": 0,
                "remote_options": 0,
                "first_minute": None,
            },
            "post_window_2101_2219": {
                "active_batches": 0,
                "direct_options": 0,
                "remote_options": 0,
                "first_minute": None,
            },
            "model_batches_total": 0,
            "model_batches_post_1100": 0,
            "local_batches_total": 0,
            "chosen_active_post_1100": 0,
            "first_active_post_1100": None,
        }

    def record_key_checkpoint(self, day, minute, *, had_scheduled_event):
        """Record read-only state checkpoint at 2099, 2100, 2101, 2220 without altering scheduling."""
        s = day.e._state
        if minute == WINDOW_OPEN_MINUTE:
            self.minute_2100_had_scheduled_event = bool(had_scheduled_event)
            self.storage_2100 = audit5a.storage_memory_status(
                day, self.handoff_1301, WINDOW_OPEN_MINUTE
            )
        ckpt = {
            "minute": minute,
            "had_scheduled_event": bool(had_scheduled_event),
            "positions": {
                a: {
                    "location_id": s.position(a).location_id,
                    "destination_id": s.position(a).destination_id,
                    "current_activity": s.position(a).current_activity,
                    "available_at": s.residents[a].runtime.available_at,
                }
                for a in ACTORS
            },
            "mutual_a02_a03": mutual(s, "A02", "A03"),
            "mutual_a01_a02": mutual(s, "A01", "A02"),
            "mutual_a01_a03": mutual(s, "A01", "A03"),
            "open_social_slots_if_evaluated": [
                minute // 1440 * 1440 + w
                for w in day.e._config.simulation.social.windows
                if w <= minute % 1440
            ],
            "window_state": {
                a: dict((s.social.window_state or {}).get(a, {})) for a in ACTORS
            },
            "next_pending_event_minute": min(
                (q.scheduled_minute for q in s.pending_events), default=None
            ),
        }
        self.key_minute_checkpoints[str(minute)] = ckpt
        if minute == WINDOW_OPEN_MINUTE:
            self.minute_2100_checkpoint = ckpt

    def record_rejected_batch(
        self, minute, reason, detail, evals_list, raw_actors_info
    ):
        """Record a pre-dispatch rejected batch (e.g. scope_truncated) strictly as unexecuted evidence."""
        for ev in evals_list:
            self.evaluations.append(ev)
        self.candidate_menus_unexecuted.append(
            {
                "minute": minute,
                "sub_interval": sub_interval_for(minute),
                "stop_reason": reason,
                "detail": detail,
                "executed": False,
                "legal_final_menu": False,
                "actors": sorted(raw_actors_info),
                "actors_detail": raw_actors_info,
            }
        )

    def record_unexecuted_candidate(self, minute, reason, packet):
        """Record a constructed-but-unexecuted model menu separately when stopped pre-dispatch."""
        self.candidate_menus_unexecuted.append(
            {
                "minute": minute,
                "stop_reason": reason,
                "executed": False,
                "actors": sorted(packet),
                "quotes": {a: estimate(packet[a][0].body) for a in sorted(packet)},
                "active_options": {
                    a: {
                        b: actions.classify_active_options(packet[a][1], b)
                        for b in ACTORS
                        if b != a
                    }
                    for a in sorted(packet)
                },
            }
        )

    def commit(self, row, day, packet, obs):
        s = day.e._state
        t = row["minute"]
        require(WINDOW_START < t <= WINDOW_END)
        self.max_minute_reached = max(self.max_minute_reached, t)
        sub = sub_interval_for(t)

        # Record any native engine evaluations captured during this committed minute
        for ev in obs.get("evaluations", ()):
            self.evaluations.append(ev)

        # Audit private_log deltas
        new_logs = [
            (x["ordinal"], x["owner_id"], x["kind"], strict(x["body"]))
            for x in day.e.store.private_history(s.run_id)
            if x["ordinal"] > self._last_audit_seq
        ]
        self._last_audit_seq = s.audit_sequence
        for _seq, owner, kind, body in new_logs:
            if (
                owner == "A01"
                and kind == "episode"
                and (
                    body.get("key") == self.p2_key
                    or body.get("view", {}).get("channel") == "whisper"
                )
            ):
                self.a01_p2_private_leak = True
            if kind == "proposal":
                rec = {
                    "minute": t,
                    "owner": owner,
                    "activity": body.get("activity"),
                    "sender": body.get("sender"),
                    "receiver": body.get("receiver"),
                    "status": body.get("status"),
                    "key": body.get("key"),
                }
                if body.get("status") == "pending":
                    self.proposals.append(rec)
                elif body.get("status") == "accepted":
                    self.accepted_proposals.append(rec)
            if kind == "conversation" and body.get("reason") == "opened":
                self.new_chats.append(
                    {
                        "minute": t,
                        "key": body.get("key"),
                        "room": body.get("room"),
                        "members": list(body.get("members", ())),
                        "private": bool(body.get("private")),
                    }
                )
            if kind == "utterance":
                self.speeches.append(
                    {
                        "minute": t,
                        "speaker": owner,
                        "target": body.get("target"),
                        "form": body.get("form"),
                        "private": bool(body.get("private")),
                        "key": body.get("key"),
                    }
                )

        # Track A02/A03 sightings
        mutual_23 = mutual(s, "A02", "A03")
        sightings_t = obs.get("sightings", [])
        if mutual_23 or any(pair == list(PAIR) for _, pair, _ in sightings_t):
            room = (
                s.position("A02").location_id
                if mutual_23
                else next(rm for _, pair, rm in sightings_t if pair == list(PAIR))
            )
            self.committed_sightings.append({"minute": t, "room": room})

        # Track local decisions separately (never counted as model calls)
        for loc in obs.get("local_decisions", ()):
            self.local_decisions.append(loc)
            if loc["actor"] in PAIR:
                dkey = "A02->A03" if loc["actor"] == "A02" else "A03->A02"
                self.dir_counts[dkey]["local_batches_total"] += 1

        # Audit model batch if present
        if packet:
            batch_idx = len(self.batch_ledger) + 1
            batch_actors = sorted(packet)
            batch_quotes = {a: estimate(packet[a][0].body) for a in batch_actors}
            batch_reserve = sum(q["estimated_cost"] for q in batch_quotes.values())
            batch_entry = {
                "batch_index": batch_idx,
                "minute": t,
                "sub_interval": sub,
                "actors": batch_actors,
                "batch_reserve_microyuan": batch_reserve,
                "quotes": batch_quotes,
                "choices": dict(row["choices"]),
                "selected": dict(row["selected"]),
                "targets": dict(row["targets"]),
            }
            self.batch_ledger.append(batch_entry)
            if self.first_model_batch_in_window is None:
                self.first_model_batch_in_window = batch_entry
            if t >= WINDOW_OPEN_MINUTE and self.first_post_1100_model_batch is None:
                self.first_post_1100_model_batch = batch_entry

            retrieved_map = obs.get("retrieved", {})
            contexts_info = obs.get("contexts_info", {})
            batch_pair_hits_post = []
            batch_three_hits_post = []
            batch_three_hits_any = []

            for a in batch_actors:
                req, decoded, relay_bound, mode = packet[a]
                pick = row["choices"][a]
                chosen = decoded[pick]
                payload = strict(req.body["messages"][1]["content"])
                q = batch_quotes[a]
                c_info = contexts_info.get(a, {})
                visible_peers = sorted(set(c_info.get("visible_peers", ())))

                if a == "A01":
                    for ep in payload.get("episodes", ()):
                        if ep.get("channel") == "whisper":
                            self.a01_p2_private_leak = True
                for info in decoded.values():
                    if info["choice"] == "seek" and info["target"]:
                        known_room = s.social.known.get(a, {}).get(info["target"])
                        if info["room"] != known_room:
                            self.invisible_location_leaked = True

                # Check active contact options toward EVERY peer in ACTORS
                per_peer_cls = {
                    b: actions.classify_active_options(decoded, b)
                    for b in ACTORS
                    if b != a
                }
                dec_rec = {
                    "batch_index": batch_idx,
                    "minute": t,
                    "sub_interval": sub,
                    "actor": a,
                    "room": s.position(a).location_id,
                    "mode": mode,
                    "reasons": c_info.get("reasons", []),
                    "menu_count": len(decoded),
                    "pick": pick,
                    "choice": chosen["choice"],
                    "target": chosen["target"],
                    "goal": chosen["goal"],
                    "dest_room": chosen["room"],
                    "wire_bytes": q["wire_bytes"],
                    "input_estimate": q["input_estimate"],
                    "reserve_microyuan": q["estimated_cost"],
                    "visible_peers": visible_peers,
                    "active_options_by_peer": per_peer_cls,
                    "choice_source": self.source_label,
                }
                self.model_decisions.append(dec_rec)

                # Record active opportunities for any actor -> any target
                for b in sorted(per_peer_cls):
                    cls = per_peer_cls[b]
                    if not cls["has_active_opportunity"]:
                        continue
                    opp = {
                        "batch_index": batch_idx,
                        "minute": t,
                        "sub_interval": sub,
                        "actor": a,
                        "target": b,
                        "direction": f"{a}->{b}",
                        "room": s.position(a).location_id,
                        "reasons": c_info.get("reasons", []),
                        "batch_actors": batch_actors,
                        "direct_invitation_count": len(
                            cls["direct_invitation_options"]
                        ),
                        "remote_seek_count": len(cls["remote_seek_options"]),
                        "active_option_count": cls["active_option_count"],
                        "direct_choices": [
                            x["choice"] for x in cls["direct_invitation_options"]
                        ],
                        "remote_choices": [
                            x["choice"] for x in cls["remote_seek_options"]
                        ],
                        "simulated_pick": pick,
                        "simulated_choice": chosen["choice"],
                        "simulated_target": chosen["target"],
                        "choice_source": self.source_label,
                    }
                    batch_three_hits_any.append(opp)
                    if t < WINDOW_OPEN_MINUTE:
                        self.opportunities_pre_1100.append(opp)
                    else:
                        self.opportunities_post_1100.append(opp)
                        batch_three_hits_post.append(opp)
                        if a in PAIR and b in PAIR:
                            batch_pair_hits_post.append(opp)

                # Pair-specific stats & 1300 farewell memory audit
                if a in PAIR:
                    other = "A03" if a == "A02" else "A02"
                    dkey = f"{a}->{other}"
                    dc = self.dir_counts[dkey]
                    dc["model_batches_total"] += 1
                    if t >= WINDOW_OPEN_MINUTE:
                        dc["model_batches_post_1100"] += 1

                    cls_other = per_peer_cls[other]
                    mem_rec = audit5a.inspect_farewell_in_request(
                        day,
                        s,
                        a,
                        t,
                        req,
                        payload,
                        retrieved_map.get(a, []),
                        relay_bound,
                        self.farewell[a],
                    )
                    mem_rec["batch_index"] = batch_idx
                    mem_rec["sub_interval"] = sub
                    mem_rec["selected_choice"] = chosen["choice"]
                    mem_rec["selected_target"] = chosen["target"]
                    mem_rec["choice_source"] = self.source_label

                    mc = self.memory_checkpoints[a]
                    if mc["first_model_batch"] is None:
                        mc["first_model_batch"] = mem_rec
                    else:
                        mc["subsequent_model_decisions"].append(mem_rec)
                    if (
                        t >= WINDOW_OPEN_MINUTE
                        and mc["first_post_1100_model_batch"] is None
                    ):
                        mc["first_post_1100_model_batch"] = mem_rec

                    if cls_other["has_active_opportunity"]:
                        if sub in dc:
                            dc[sub]["active_batches"] += 1
                            dc[sub]["direct_options"] += len(
                                cls_other["direct_invitation_options"]
                            )
                            dc[sub]["remote_options"] += len(
                                cls_other["remote_seek_options"]
                            )
                            if dc[sub]["first_minute"] is None:
                                dc[sub]["first_minute"] = t
                        if t >= WINDOW_OPEN_MINUTE:
                            if dc["first_active_post_1100"] is None:
                                dc["first_active_post_1100"] = t
                            if mc["first_target_opportunity"] is None:
                                mc["first_target_opportunity"] = mem_rec
                            if (
                                chosen["target"] == other
                                and chosen["choice"] in actions.ACTIVE_CONTACT
                            ):
                                dc["chosen_active_post_1100"] += 1

            # Tie-preserving first-opportunity summaries
            if batch_three_hits_any and self.first_any_three_opportunity_any is None:
                self.first_any_three_opportunity_any = {
                    "minute": t,
                    "batch_index": batch_idx,
                    "sub_interval": sub,
                    "simultaneous": len({x["actor"] for x in batch_three_hits_any}) > 1,
                    "actors": sorted({x["actor"] for x in batch_three_hits_any}),
                    "opportunities": batch_three_hits_any,
                }
            if (
                batch_three_hits_post
                and self.first_any_three_opportunity_post_1100 is None
            ):
                self.first_any_three_opportunity_post_1100 = {
                    "minute": t,
                    "batch_index": batch_idx,
                    "sub_interval": sub,
                    "simultaneous": len({x["actor"] for x in batch_three_hits_post})
                    > 1,
                    "actors": sorted({x["actor"] for x in batch_three_hits_post}),
                    "opportunities": batch_three_hits_post,
                }
            if (
                batch_pair_hits_post
                and self.first_target_pair_opportunity_post_1100 is None
            ):
                actors_hit = sorted({x["actor"] for x in batch_pair_hits_post})
                who = "simultaneous" if len(actors_hit) > 1 else actors_hit[0]
                self.first_target_pair_opportunity_post_1100 = {
                    "minute": t,
                    "batch_index": batch_idx,
                    "sub_interval": sub,
                    "who_first": who,
                    "actors": actors_hit,
                    "opportunities": batch_pair_hits_post,
                }
                self.first_target_pair_batch_index = batch_idx

        row_summary = {
            **row,
            "sub_interval": sub,
            "positions_after": {
                a: {
                    "location_id": s.position(a).location_id,
                    "destination_id": s.position(a).destination_id,
                    "current_activity": s.position(a).current_activity,
                }
                for a in ACTORS
            },
            "mutual_a02_a03_after": mutual_23,
            "mutual_a01_a02_after": mutual(s, "A01", "A02"),
            "mutual_a01_a03_after": mutual(s, "A01", "A03"),
        }
        self.timeline.append(row_summary)
        return digest(row_summary)

    def summarize(self, day, stop_reason, *, trigger=None, slot_count=0):
        s = day.e._state
        end_t = s.current_time
        complete_window = stop_reason == "complete" and end_t == WINDOW_END
        observation_incomplete = not complete_window

        # Sub-interval coverage checks (unentered sub-intervals MUST be null, NEVER false!)
        pre_complete = end_t >= WINDOW_OPEN_MINUTE or (
            complete_window and end_t >= 2099
        )
        open_complete = end_t > WINDOW_OPEN_MINUTE or (
            complete_window and end_t >= WINDOW_OPEN_MINUTE
        )
        post_complete = complete_window
        post_incl_complete = complete_window

        def tri(has_hit, interval_complete):
            if has_hit:
                return True
            return False if interval_complete else None

        a23 = self.dir_counts["A02->A03"]
        a32 = self.dir_counts["A03->A02"]

        pre_23 = a23["pre_window_1981_2099"]["active_batches"] > 0
        pre_32 = a32["pre_window_1981_2099"]["active_batches"] > 0
        open_23 = a23["window_open_2100"]["active_batches"] > 0
        open_32 = a32["window_open_2100"]["active_batches"] > 0
        post_23 = a23["post_window_2101_2219"]["active_batches"] > 0
        post_32 = a32["post_window_2101_2219"]["active_batches"] > 0
        pincl_23 = open_23 or post_23
        pincl_32 = open_32 or post_32
        pincl_three = bool(self.opportunities_post_1100)
        pre_three = bool(self.opportunities_pre_1100)

        primary_endpoint = {
            "pre_window_1981_2099": {
                "entered": end_t > WINDOW_START,
                "complete": pre_complete,
                "A02->A03": tri(pre_23, pre_complete),
                "A03->A02": tri(pre_32, pre_complete),
                "any_pair": tri(pre_23 or pre_32, pre_complete),
                "any_three": tri(pre_three, pre_complete),
            },
            "window_open_2100": {
                "entered": end_t >= WINDOW_OPEN_MINUTE,
                "complete": open_complete,
                "A02->A03": tri(open_23, open_complete),
                "A03->A02": tri(open_32, open_complete),
                "any_pair": tri(open_23 or open_32, open_complete),
                "any_three": tri(
                    any(
                        x["minute"] == WINDOW_OPEN_MINUTE
                        for x in self.opportunities_post_1100
                    ),
                    open_complete,
                ),
            },
            "post_window_2101_2219": {
                "entered": end_t > WINDOW_OPEN_MINUTE,
                "complete": post_complete,
                "A02->A03": tri(post_23, post_complete),
                "A03->A02": tri(post_32, post_complete),
                "any_pair": tri(post_23 or post_32, post_complete),
                "any_three": tri(
                    any(
                        x["minute"] > WINDOW_OPEN_MINUTE
                        for x in self.opportunities_post_1100
                    ),
                    post_complete,
                ),
            },
            "post_window_2100_2219": {
                "entered": end_t >= WINDOW_OPEN_MINUTE,
                "complete": post_incl_complete,
                "A02->A03": tri(pincl_23, post_incl_complete),
                "A03->A02": tri(pincl_32, post_incl_complete),
                "any_pair": tri(pincl_23 or pincl_32, post_incl_complete),
                "any_three": tri(pincl_three, post_incl_complete),
            },
            "who_first_pair_post_1100": (
                self.first_target_pair_opportunity_post_1100["who_first"]
                if self.first_target_pair_opportunity_post_1100
                else None
            ),
            "tri_value_semantics": "true=observed, false=complete_interval_not_observed, null=unentered_or_truncated_not_observed",
        }

        # Carry-in and right-censored co-presence spans
        co_presence = {}
        for u, v in ALL_PAIRS:
            ivs, mins = _compute_carry_in_intervals(
                day, (u, v), self.carry_in_rooms[(u, v)], WINDOW_START, end_t
            )
            co_presence[f"{u}/{v}"] = {
                "carry_in_room_at_1980": self.carry_in_rooms[(u, v)],
                "sustained_intervals": ivs,
                "new_encounters_count": sum(
                    1 for iv in ivs if iv["counts_as_new_encounter"]
                ),
                "incremental_settled_minutes": mins,
            }

        sustained_23 = co_presence["A02/A03"]["sustained_intervals"]
        instant_23 = [
            x
            for x in self.committed_sightings
            if not any(
                (
                    iv["start"] <= x["minute"] < iv["end"]
                    or (x["minute"] == end_t and x["minute"] == iv["end"])
                )
                and iv["room"] == x["room"]
                for iv in sustained_23
            )
        ]

        # Window 2100 analysis
        post_evals = [e for e in self.evaluations if e["minute"] >= WINDOW_OPEN_MINUTE]
        first_eval_post = post_evals[0]["minute"] if post_evals else None
        delay_post = (
            first_eval_post - WINDOW_OPEN_MINUTE
            if first_eval_post is not None
            else None
        )

        storage_end = audit5a.storage_memory_status(day, self.handoff_1301, end_t)
        mem_out = {}
        for a in PAIR:
            mc = self.memory_checkpoints[a]
            mem_out[a] = {
                "storage_at_1980": mc["storage_at_1980"],
                "storage_at_2100": (
                    self.storage_2100[a]
                    if self.storage_2100 is not None
                    else {"status": "N/A", "reason": "minute_2100_not_reached"}
                ),
                "storage_at_end": storage_end[a],
                "first_model_batch": (
                    mc["first_model_batch"]
                    if mc["first_model_batch"] is not None
                    else {"status": "N/A", "reason": "no_natural_model_batch_for_actor"}
                ),
                "first_post_1100_model_batch": (
                    mc["first_post_1100_model_batch"]
                    if mc["first_post_1100_model_batch"] is not None
                    else {
                        "status": "N/A",
                        "reason": "no_post_1100_model_batch_for_actor",
                    }
                ),
                "first_target_opportunity": (
                    mc["first_target_opportunity"]
                    if mc["first_target_opportunity"] is not None
                    else {
                        "status": "N/A",
                        "reason": "no_post_1100_target_opportunity_for_actor",
                    }
                ),
                "subsequent_model_decisions": mc["subsequent_model_decisions"],
            }

        future_cost = compute_future_cost_quantities(
            self.batch_ledger,
            self.first_target_pair_batch_index,
            trajectory_id=self.trajectory_id,
            depends_on_prior_choices=self.depends_on_prior_choices,
        )

        holds = [
            [
                b["minute"],
                b["actors"],
                [b["quotes"][a]["wire_bytes"] for a in b["actors"]],
                b["batch_reserve_microyuan"],
            ]
            for b in self.batch_ledger
        ]
        summary = {
            "trajectory_id": self.trajectory_id,
            "source_label": self.source_label,
            "depends_on_prior_choices": self.depends_on_prior_choices,
            "window": [WINDOW_START, WINDOW_END],
            "status": stop_reason,
            "last_committed_minute": end_t,
            "complete_window": complete_window,
            "observation_incomplete": observation_incomplete,
            "trigger": trigger,
            "primary_endpoint": primary_endpoint,
            "directions": self.dir_counts,
            "first_model_batch_in_window": self.first_model_batch_in_window,
            "first_post_1100_model_batch": self.first_post_1100_model_batch,
            "first_any_three_opportunity_any": self.first_any_three_opportunity_any,
            "first_any_three_opportunity_post_1100": self.first_any_three_opportunity_post_1100,
            "first_target_pair_opportunity_post_1100": self.first_target_pair_opportunity_post_1100,
            "opportunities_pre_1100": self.opportunities_pre_1100,
            "opportunities_post_1100": self.opportunities_post_1100,
            "co_presence": co_presence,
            "re_encounter_a02_a03": {
                "carry_in_room_at_1980": self.carry_in_rooms[PAIR],
                "sustained_intervals": sustained_23,
                "instant_encounters": instant_23,
                "instant_count": len(instant_23),
                "new_encounters_count": co_presence["A02/A03"]["new_encounters_count"],
                "incremental_settled_minutes": co_presence["A02/A03"][
                    "incremental_settled_minutes"
                ],
            },
            "window_2100_analysis": {
                "minute_2100_had_scheduled_event": self.minute_2100_had_scheduled_event,
                "minute_2100_checkpoint": self.minute_2100_checkpoint,
                "key_minute_checkpoints": self.key_minute_checkpoints,
                "first_natural_evaluation_at_or_after_2100": first_eval_post,
                "delay_after_2100_minutes": delay_post,
                "pre_1100_evaluations": [
                    e for e in self.evaluations if e["minute"] < WINDOW_OPEN_MINUTE
                ],
                "post_1100_evaluations": post_evals,
            },
            "social_executions": {
                "proposals_sent": self.proposals,
                "proposals_accepted": self.accepted_proposals,
                "new_chats_opened": self.new_chats,
                "speeches": self.speeches,
                "strict_bilateral": "N/A" if not self.new_chats else None,
                "ordinary_bilateral": "N/A" if not self.new_chats else None,
            },
            "memory_audit_1300_farewell": mem_out,
            "funnel_counts": {
                "model_batches": len(self.batch_ledger),
                "model_request_slots_used": slot_count,
                "model_decisions_count": len(self.model_decisions),
                "local_decisions_count": len(self.local_decisions),
                "unexecuted_candidate_menus_count": len(
                    self.candidate_menus_unexecuted
                ),
            },
            "batch_ledger": self.batch_ledger,
            "model_decisions": self.model_decisions,
            "local_decisions": self.local_decisions,
            "candidate_menus_unexecuted": self.candidate_menus_unexecuted,
            "privacy_audit": {
                "a01_p2_private_leak": self.a01_p2_private_leak,
                "invisible_location_leaked": self.invisible_location_leaked,
                "unauthorized_relay": self.unauthorized_relay,
            },
            "offline_cost_estimate": {
                "model_slots_used": slot_count,
                "batches": len(holds),
                "holds": holds,
                "peak_batch_reserve_microyuan": max((h[3] for h in holds), default=0),
                "cumulative_conservative_reserve_microyuan": sum(h[3] for h in holds),
                "actual_tokens": None,
                "actual_cache_hit": None,
                "actual_settled_microyuan": None,
                "verified_upper_bound": None,
                "hard_bound_verified": False,
            },
            "future_cost_for_first_target_opportunity": future_cost,
            "timeline": self.timeline,
        }
        summary["bottleneck_diagnosis"] = derive_post_1100_bottleneck(summary)
        return summary
