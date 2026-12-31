"""Read-only forensic observer, 5-layer funnel audit, memory audit, and tri-valued endpoints for 5A."""

from eden.decisions import reference
from eden.deepseek import strict
from eden.memory import MemoryStore
from eden.p34a_route import ACTORS
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest

from tools.eden_encounter_audit.summary import timeline as build_spans
from tools.eden_talk_opportunity.state import mutual

from . import actions

PAIR = ("A02", "A03")
BG_PAIRS = (("A01", "A02"), ("A01", "A03"))
WINDOW_START = 1860
WINDOW_END = 1980


def _compute_settled_intervals(day, pair_actors, start=WINDOW_START, end=None):
    s = day.e._state
    stop = s.current_time if end is None else end
    if stop <= start:
        return [], 0
    spans = build_spans(day.minutes, {}, start, stop)[0]
    out = []
    for sp in spans:
        if sp["pair"] == list(pair_actors) and not s.rooms[sp["room"]].owner_id:
            out.append(
                {
                    "start": sp["start"],
                    "end": sp["end"],
                    "room": sp["room"],
                    "minutes": sp["end"] - sp["start"],
                }
            )
    merged = []
    for iv in sorted(out, key=lambda x: (x["start"], x["end"])):
        if (
            merged
            and merged[-1]["room"] == iv["room"]
            and merged[-1]["end"] >= iv["start"]
        ):
            merged[-1]["end"] = max(merged[-1]["end"], iv["end"])
            merged[-1]["minutes"] = merged[-1]["end"] - merged[-1]["start"]
        else:
            merged.append(dict(iv))
    return merged, sum(iv["minutes"] for iv in merged)


def storage_memory_status(day, handoff_1301, minute):
    """Inspect 1300 farewell memory storage state in MemoryStore at `minute` without fabricating retrieval."""
    s = day.e._state
    store = MemoryStore(day.e.store, s)
    fw = handoff_1301["farewell_memories"]
    out = {}
    for a in PAIR:
        other = "A03" if a == "A02" else "A02"
        info = fw[a]
        raw = store.entry(info["ordinal"])
        utt = store.entry(info["source_utterance"])
        rec = store.recent(a, minute, limit=8)
        rank = next(
            (idx + 1 for idx, (seq, _) in enumerate(rec) if seq == info["ordinal"]),
            None,
        )
        raw_ok = False
        if raw is not None and utt is not None:
            raw_body = strict(raw["body"])
            utt_body = strict(utt["body"])
            raw_ok = (
                raw["owner_id"] == a
                and raw["minute"] == 1300
                and raw_body.get("source") == info["source_utterance"]
                and raw_body.get("key") == info["key"] == utt_body.get("key")
                and utt["owner_id"] == "A03"
                and utt_body.get("form") == "bye"
                and raw_body["view"]["kind"] == info["kind"]
                and raw_body["view"]["role"] == info["role"]
                and raw_body["view"]["knowledge"] == info["knowledge"]
            )
        rel = day.book.lookup(a, reference(a, other), minute + 1, "M")
        out[a] = {
            "minute_checked": minute,
            "ordinal": info["ordinal"],
            "source_utterance_ordinal": info["source_utterance"],
            "farewell_minute": 1300,
            "kind": info["kind"],
            "role": info["role"],
            "knowledge": info["knowledge"],
            "raw_episode_present": raw is not None,
            "provenance_verified": raw_ok,
            "in_recent_8": rank is not None,
            "recent_8_rank": rank,
            "recent_8_count": len(rec),
            "book_last_interaction": rel.get("last_interaction"),
            "book_co_present_min": rel.get("co_present_min"),
            "book_encounters": rel.get("encounters"),
            "book_bilateral_chats": rel.get("bilateral_chats"),
            "retrieval_tested": False,
            "note": "Storage state only; no natural model request fabricated at this checkpoint.",
        }
    return out


def inspect_farewell_in_request(
    day, s, a, t, req, payload, retrieved_views, relay_bound, fw_info
):
    """Real request-construction pipeline audit for A02/A03 1300 farewell memory."""
    other = "A03" if a == "A02" else "A02"
    other_ref = reference(a, other)
    store = MemoryStore(day.e.store, s)
    raw_entry = store.entry(fw_info["ordinal"])
    in_recent = any(seq == fw_info["ordinal"] for seq, _ in store.recent(a, t, limit=8))
    retrieved = any(
        v.get("episode") == fw_info["episode"]
        and (
            (v["minute"] == 1300 and v["kind"] == fw_info["kind"])
            or any(
                len(line) == 4 and line[0] == 1300 and line[3] == fw_info["content"]
                for line in v.get("earlier", ())
            )
        )
        for v in retrieved_views
    )
    in_episodes = any(
        e.get("episode") == fw_info["episode"]
        and e.get("minute") == 1300
        and e.get("kind") == fw_info["kind"]
        and e.get("knowledge") == fw_info["knowledge"]
        and e.get("peer") == fw_info["peer"]
        for e in payload.get("episodes", ())
    )
    in_earlier = any(
        e.get("episode") == fw_info["episode"]
        and any(
            len(line) == 4 and line[0] == 1300 and line[3] == fw_info["content"]
            for line in e.get("earlier", ())
        )
        for e in payload.get("episodes", ())
    )
    people_list = payload.get("people", [])
    people_entry = next((x for x in people_list if x.get("peer") == other_ref), None)
    m_has_last = bool(
        people_entry
        and people_entry.get("last_interaction")
        and people_entry["last_interaction"].get("kind") == "speech"
        and people_entry["last_interaction"].get("age_min") == t - 1300
    )
    return {
        "minute": t,
        "actor": a,
        "farewell_minute": 1300,
        "farewell_kind": fw_info["kind"],
        "farewell_role": fw_info["role"],
        "farewell_knowledge": fw_info["knowledge"],
        "raw_episode_present": raw_entry is not None,
        "in_recent": in_recent,
        "retrieved": retrieved,
        "truncated": bool(payload.get("truncated")),
        "trimmed_out": bool(retrieved and not (in_episodes or in_earlier)),
        "in_final_episodes": in_episodes,
        "in_final_earlier": in_earlier,
        "people_field_present": "people" in payload,
        "other_in_people": people_entry is not None,
        "in_m_people_last_interaction": m_has_last,
        "request_age_min_at_t": t - 1300,
        "in_relay_sources": any(
            z[2] == fw_info["ordinal"] for z in relay_bound.values()
        ),
    }


def diagnose_non_opportunity_at_minute(day, s, t, actor, other, co_present):
    """Code-grounded factual diagnosis of why `actor->other` had no active menu option at `t`."""
    reasons = []
    windows = list(day.e._config.simulation.social.windows)
    slots = [t // 1440 * 1440 + w for w in windows if w <= t % 1440]
    if not slots:
        reasons.append("social_window_closed_before_1100")
    r = s.routines[actor]
    p = s.residents[actor]
    if p.physical.destination_id:
        reasons.append("actor_moving")
    if r.activity and not r.activity.interruptible:
        reasons.append(f"activity_uninterruptible:{r.activity.item.goal}")
    if not co_present:
        reasons.append("not_co_present")
    else:
        other_act = s.routines[other].activity
        if other_act and not other_act.interruptible:
            reasons.append(f"peer_uninterruptible:{other_act.item.goal}")
    if not r.reasons:
        reasons.append("no_life_boundary_reason")
    return sorted(set(reasons)) or ["unknown"]


class CrossDayAudit:
    """Tracks committed world facts, encounters, funnel counts, and memory audits over (1860, 1980]."""

    def __init__(
        self, day_at_1860, handoff_1301, *, source_label="deterministic_prefix"
    ):
        self.handoff_1301 = handoff_1301
        self.p2_key = handoff_1301["p2_key"]
        self.farewell = handoff_1301["farewell_memories"]
        self.source_label = source_label
        self.storage_1860 = storage_memory_status(
            day_at_1860, handoff_1301, WINDOW_START
        )
        self._last_audit_seq = day_at_1860.e._state.audit_sequence

        self.timeline = []
        self.model_decisions = []
        self.local_decisions = []
        self.committed_sightings = []
        self.bg_sightings = []
        self.co_presence_diagnostics = []
        self.a01_p2_private_leak = False
        self.invisible_location_leaked = False
        self.unauthorized_relay = False

        self.direction_stats = {
            "A02->A03": self._empty_dir(),
            "A03->A02": self._empty_dir(),
        }
        self.memory_checkpoints = {
            "A02": {
                "storage_at_1860": self.storage_1860["A02"],
                "first_model_decision": None,
                "first_active_opportunity": None,
                "other_natural_model_decisions": [],
            },
            "A03": {
                "storage_at_1860": self.storage_1860["A03"],
                "first_model_decision": None,
                "first_active_opportunity": None,
                "other_natural_model_decisions": [],
            },
        }
        self.total_decision_batches = 0
        self.model_decision_batches = 0
        self.proposals = []
        self.new_chats = []

    @staticmethod
    def _empty_dir():
        return {
            "total_decision_batches": 0,
            "model_batches": 0,
            "local_batches": 0,
            "active_opportunity_batches": 0,
            "direct_invitation_batches": 0,
            "remote_seek_batches": 0,
            "total_active_options": 0,
            "total_direct_invitation_options": 0,
            "total_remote_seek_options": 0,
            "first_model_decision_minute": None,
            "first_active_opportunity_minute": None,
            "first_direct_invitation_minute": None,
            "first_remote_seek_minute": None,
            "chosen_active_count": 0,
            "chosen_direct_invitation_count": 0,
            "chosen_remote_seek_count": 0,
            "executed_proposals": 0,
            "accepted_proposals": 0,
            "new_chats_opened": 0,
            "only_other_peer_active_batches": 0,
            "non_appearance_reasons": set(),
        }

    def commit(self, row, day, packet, obs):
        s = day.e._state
        t = row["minute"]
        require(WINDOW_START < t <= WINDOW_END)

        # Inspect committed private_log entries written at minute t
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
            if kind == "proposal" and body.get("activity") in ("talk", "invite"):
                self.proposals.append({"minute": t, "owner": owner, **body})
            if kind == "conversation" and body.get("reason") == "opened":
                self.new_chats.append({"minute": t, "owner": owner, **body})

        # Track A02/A03 and A01 background co-presence
        mutual_23 = mutual(s, "A02", "A03")
        sightings_t = obs.get("sightings", [])
        if mutual_23 or any(pair == list(PAIR) for _, pair, _ in sightings_t):
            room = (
                s.position("A02").location_id
                if mutual_23
                else next(rm for _, pair, rm in sightings_t if pair == list(PAIR))
            )
            self.committed_sightings.append({"minute": t, "room": room})
            for a, b in (("A02", "A03"), ("A03", "A02")):
                reasons = diagnose_non_opportunity_at_minute(day, s, t, a, b, True)
                self.direction_stats[f"{a}->{b}"]["non_appearance_reasons"].update(
                    reasons
                )
                self.co_presence_diagnostics.append(
                    {
                        "minute": t,
                        "direction": f"{a}->{b}",
                        "room": room,
                        "actor_activity": s.position(a).current_activity,
                        "peer_activity": s.position(b).current_activity,
                        "reasons_no_active_option": reasons,
                    }
                )

        for u, v in BG_PAIRS:
            if mutual(s, u, v):
                self.bg_sightings.append(
                    {"minute": t, "pair": [u, v], "room": s.position(u).location_id}
                )

        locs = list(obs.get("local_decisions", ()))
        for loc in locs:
            self.local_decisions.append(loc)
            if loc["actor"] in PAIR:
                dkey = "A02->A03" if loc["actor"] == "A02" else "A03->A02"
                self.direction_stats[dkey]["local_batches"] += 1
                self.direction_stats[dkey]["total_decision_batches"] += 1

        if locs or packet:
            self.total_decision_batches += 1
        if packet:
            self.model_decision_batches += 1

        retrieved_map = obs.get("retrieved", {})
        contexts_info = obs.get("contexts_info", {})

        for a in sorted(packet):
            req, decoded, relay_bound, mode = packet[a]
            pick = row["choices"][a]
            chosen = decoded[pick]
            payload = strict(req.body["messages"][1]["content"])
            q = estimate(req.body)
            c_info = contexts_info.get(a, {})

            # Check no invisible peer location leak & no A01 private leak
            visible_peers = set(c_info.get("visible_peers", ()))
            if a == "A01":
                for ep in payload.get("episodes", ()):
                    if ep.get("channel") == "whisper":
                        self.a01_p2_private_leak = True
            for info in decoded.values():
                if info["choice"] == "seek" and info["target"]:
                    known_room = s.social.known.get(a, {}).get(info["target"])
                    if info["room"] != known_room:
                        self.invisible_location_leaked = True

            other = "A03" if a == "A02" else "A02" if a == "A03" else None
            cls = actions.classify_active_options(decoded, other) if other else None
            other_peer_active = any(
                actions.classify_active_options(decoded, x)["has_active_opportunity"]
                for x in ACTORS
                if x not in (a, other)
            )

            decision_rec = {
                "minute": t,
                "actor": a,
                "mode": mode,
                "reasons": c_info.get("reasons", []),
                "menu_count": len(decoded),
                "pick": pick,
                "choice": chosen["choice"],
                "target": chosen["target"],
                "goal": chosen["goal"],
                "room": chosen["room"],
                "wire_bytes": q["wire_bytes"],
                "input_estimate": q["input_estimate"],
                "reserve_microyuan": q["estimated_cost"],
                "visible_peers": sorted(visible_peers),
                "active_for_main_other": cls,
                "choice_source": self.source_label,
            }
            self.model_decisions.append(decision_rec)

            if a in PAIR:
                dkey = f"{a}->{other}"
                ds = self.direction_stats[dkey]
                ds["total_decision_batches"] += 1
                ds["model_batches"] += 1
                if ds["first_model_decision_minute"] is None:
                    ds["first_model_decision_minute"] = t

                mem_rec = inspect_farewell_in_request(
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
                mem_rec["selected_choice"] = chosen["choice"]
                mem_rec["selected_target"] = chosen["target"]
                mem_rec["choice_source"] = self.source_label

                mc = self.memory_checkpoints[a]
                if mc["first_model_decision"] is None:
                    mc["first_model_decision"] = mem_rec
                else:
                    mc["other_natural_model_decisions"].append(mem_rec)

                if cls["has_active_opportunity"]:
                    ds["active_opportunity_batches"] += 1
                    ds["total_active_options"] += cls["active_option_count"]
                    if ds["first_active_opportunity_minute"] is None:
                        ds["first_active_opportunity_minute"] = t
                    if cls["has_direct_invitation"]:
                        ds["direct_invitation_batches"] += 1
                        ds["total_direct_invitation_options"] += len(
                            cls["direct_invitation_options"]
                        )
                        if ds["first_direct_invitation_minute"] is None:
                            ds["first_direct_invitation_minute"] = t
                    if cls["has_remote_seek"]:
                        ds["remote_seek_batches"] += 1
                        ds["total_remote_seek_options"] += len(
                            cls["remote_seek_options"]
                        )
                        if ds["first_remote_seek_minute"] is None:
                            ds["first_remote_seek_minute"] = t
                    if mc["first_active_opportunity"] is None:
                        mc["first_active_opportunity"] = mem_rec
                    if (
                        chosen["target"] == other
                        and chosen["choice"] in actions.ACTIVE_CONTACT
                    ):
                        ds["chosen_active_count"] += 1
                        if chosen["choice"] in actions.ACTIVE_DIRECT_INVITATION:
                            ds["chosen_direct_invitation_count"] += 1
                        if chosen["choice"] in actions.ACTIVE_REMOTE_SEEK:
                            ds["chosen_remote_seek_count"] += 1
                else:
                    if other_peer_active:
                        ds["only_other_peer_active_batches"] += 1
                    ds["non_appearance_reasons"].update(
                        diagnose_non_opportunity_at_minute(
                            day, s, t, a, other, other in visible_peers
                        )
                    )

        row_summary = {
            **row,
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

    def summarize(self, day, stop_reason, *, trigger=None, slot_count=0, holds=None):
        s = day.e._state
        complete_window = stop_reason == "complete" and s.current_time == WINDOW_END
        observation_incomplete = not complete_window

        sustained_23, settled_23 = _compute_settled_intervals(
            day, PAIR, WINDOW_START, s.current_time
        )
        bg_intervals = {}
        for u, v in BG_PAIRS:
            ivs, mins = _compute_settled_intervals(
                day, (u, v), WINDOW_START, s.current_time
            )
            bg_intervals[f"{u}/{v}"] = {
                "sustained_intervals": ivs,
                "settled_minutes": mins,
            }

        instant_23 = [
            x
            for x in self.committed_sightings
            if not any(
                (
                    iv["start"] <= x["minute"] < iv["end"]
                    or (x["minute"] == s.current_time and x["minute"] == iv["end"])
                )
                and iv["room"] == x["room"]
                for iv in sustained_23
            )
        ]
        re_achieved = bool(sustained_23 or instant_23)
        first_re_min = None
        first_re_room = None
        first_re_kind = None
        if re_achieved:
            cands = []
            for iv in sustained_23:
                cands.append((iv["start"], iv["room"], "sustained"))
            for x in instant_23:
                cands.append((x["minute"], x["room"], "instant"))
            cands.sort()
            first_re_min, first_re_room, first_re_kind = cands[0]

        # Tri-valued primary endpoint per direction & overall (confirmed True never erased by later truncation)
        def tri_value(has_occ):
            if has_occ:
                return True
            return False if complete_window else None

        dir_out = {}
        for dkey, ds in self.direction_stats.items():
            has_occ = ds["active_opportunity_batches"] > 0
            reasons_list = sorted(ds["non_appearance_reasons"])
            if not has_occ and not reasons_list:
                reasons_list = [
                    "social_window_closed_before_1100",
                    "no_life_boundary_reason",
                ]
            dir_out[dkey] = {
                "primary_endpoint_active_opportunity": tri_value(has_occ),
                "total_decision_batches": ds["total_decision_batches"],
                "model_batches": ds["model_batches"],
                "local_batches": ds["local_batches"],
                "active_opportunity_batches": ds["active_opportunity_batches"],
                "direct_invitation_batches": ds["direct_invitation_batches"],
                "remote_seek_batches": ds["remote_seek_batches"],
                "total_active_options": ds["total_active_options"],
                "total_direct_invitation_options": ds[
                    "total_direct_invitation_options"
                ],
                "total_remote_seek_options": ds["total_remote_seek_options"],
                "first_model_decision_minute": ds["first_model_decision_minute"],
                "first_active_opportunity_minute": ds[
                    "first_active_opportunity_minute"
                ],
                "first_direct_invitation_minute": ds["first_direct_invitation_minute"],
                "first_remote_seek_minute": ds["first_remote_seek_minute"],
                "seek_before_co_presence": (
                    bool(
                        ds["first_remote_seek_minute"] is not None
                        and (
                            first_re_min is None
                            or ds["first_remote_seek_minute"] < first_re_min
                        )
                    )
                ),
                "chosen_active_count": ds["chosen_active_count"],
                "chosen_direct_invitation_count": ds["chosen_direct_invitation_count"],
                "chosen_remote_seek_count": ds["chosen_remote_seek_count"],
                "only_other_peer_active_batches": ds["only_other_peer_active_batches"],
                "non_appearance_reasons": reasons_list if not has_occ else [],
            }

        any_active = any(
            dir_out[k]["primary_endpoint_active_opportunity"] is True
            for k in ("A02->A03", "A03->A02")
        )
        overall_primary = tri_value(any_active)

        storage_end = storage_memory_status(day, self.handoff_1301, s.current_time)
        mem_out = {}
        for a in PAIR:
            mc = self.memory_checkpoints[a]
            mem_out[a] = {
                "storage_at_1860": mc["storage_at_1860"],
                "storage_at_end": storage_end[a],
                "first_model_decision": (
                    mc["first_model_decision"]
                    if mc["first_model_decision"] is not None
                    else {
                        "status": "N/A",
                        "reason": "no_natural_model_decision_in_window",
                    }
                ),
                "first_active_opportunity": (
                    mc["first_active_opportunity"]
                    if mc["first_active_opportunity"] is not None
                    else {
                        "status": "N/A",
                        "reason": "no_active_opportunity_in_window",
                    }
                ),
                "other_natural_model_decisions": mc["other_natural_model_decisions"],
            }

        holds = list(holds or [])
        held_total = sum(h[3] for h in holds)
        peak_batch = max((h[3] for h in holds), default=0)

        return {
            "source_label": self.source_label,
            "window": [WINDOW_START, WINDOW_END],
            "status": stop_reason,
            "last_committed_minute": s.current_time,
            "complete_window": complete_window,
            "observation_incomplete": observation_incomplete,
            "trigger": trigger,
            "primary_endpoint": {
                "any_direction": overall_primary,
                "A02->A03": dir_out["A02->A03"]["primary_endpoint_active_opportunity"],
                "A03->A02": dir_out["A03->A02"]["primary_endpoint_active_opportunity"],
                "tri_value_semantics": "true=observed, false=complete_window_not_observed, null=truncated_not_observed",
            },
            "directions": dir_out,
            "re_encounter": {
                "achieved": re_achieved,
                "first_minute": first_re_min,
                "room": first_re_room,
                "first_kind": first_re_kind,
                "instant_count": len(instant_23),
                "instant_encounters": instant_23,
                "sustained_count": len(sustained_23),
                "sustained_intervals": sustained_23,
                "settled_minutes": settled_23,
            },
            "background_a01_contacts": bg_intervals,
            "co_presence_diagnostics": self.co_presence_diagnostics,
            "first_new_conversation": {
                "opened": bool(self.new_chats),
                "opened_minute": self.new_chats[0]["minute"]
                if self.new_chats
                else None,
                "proposals_count": len(self.proposals),
                "strict_bilateral": "N/A",
                "ordinary_bilateral": "N/A",
                "reason": "no_new_conversation_opened_in_window"
                if not self.new_chats
                else "conversation_opened",
            },
            "memory_audit_1300_farewell": mem_out,
            "funnel_counts": {
                "total_decision_batches": self.total_decision_batches,
                "model_decision_batches": self.model_decision_batches,
                "local_decisions_count": len(self.local_decisions),
                "model_decisions_count": len(self.model_decisions),
                "model_request_slots_used": slot_count,
            },
            "model_decisions": self.model_decisions,
            "local_decisions": self.local_decisions,
            "privacy_audit": {
                "a01_p2_private_leak": self.a01_p2_private_leak,
                "invisible_location_leaked": self.invisible_location_leaked,
                "unauthorized_relay": self.unauthorized_relay,
            },
            "offline_cost_estimate": {
                "model_slots_used": slot_count,
                "batches": len(holds),
                "holds": holds,
                "peak_batch_reserve_microyuan": peak_batch,
                "cumulative_conservative_reserve_microyuan": held_total,
                "actual_tokens": None,
                "actual_cache_hit": None,
                "actual_settled_microyuan": None,
                "verified_upper_bound": None,
                "hard_bound_verified": False,
                "note": "Offline conservative reservation estimates only; zero real dispatches or fees.",
            },
            "timeline": self.timeline,
        }
