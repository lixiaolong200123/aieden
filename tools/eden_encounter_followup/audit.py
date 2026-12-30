"""Pre-registered metrics, encounter forensics, memory visibility, and opportunity audit."""

from types import SimpleNamespace

from eden.decisions import reference
from eden.deepseek import strict
from eden.memory import MemoryStore
from eden.p34a_route import ACTORS
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import digest
from eden.social import verify_relay_source

from tools.eden_encounter_audit.summary import timeline as build_spans
from tools.eden_talk_opportunity.state import mutual

PAIR = ("A02", "A03")
WINDOW_START = 1302
WINDOW_END = 1860


def _peer_facing_choices(decoded, other):
    """Return choices in a decoded menu that directly face `other`."""
    return [info for info in decoded.values() if info["target"] == other]


def _compute_settled_intervals(day, start=WINDOW_START, end=None):
    """Extract deduplicated settled [start, end) mutual public intervals for A02/A03."""
    s = day.e._state
    stop = s.current_time if end is None else end
    if stop <= start:
        return [], 0
    spans = build_spans(day.minutes, {}, start, stop)[0]
    out = []
    for sp in spans:
        if sp["pair"] == list(PAIR) and not s.rooms[sp["room"]].owner_id:
            out.append(
                {
                    "start": sp["start"],
                    "end": sp["end"],
                    "room": sp["room"],
                    "minutes": sp["end"] - sp["start"],
                }
            )
    # Deduplicate/merge contiguous intervals in same room just in case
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
    total = sum(iv["minutes"] for iv in merged)
    return merged, total


def _in_intervals(minute, room, intervals):
    return any(
        iv["start"] <= minute < iv["end"] and iv["room"] == room for iv in intervals
    )


def _classify_opportunity_reasons(day, minute, actor, peer, obs):
    """Extract factual opportunity/block reasons for actor->peer at `minute`."""
    reasons = []
    # Check native window filter records at this minute
    win_rows = [w for w in day.windows if w["minute"] == minute and w["actor"] == actor]
    for w in win_rows:
        if w["reason"].startswith("spent_"):
            reasons.append(f"native_window:{w['reason']}")
        elif w["reason"] == "empty":
            reasons.append("native_window:empty")
        elif w["reason"] == "offer":
            if peer in w["legal"]["face"]:
                reasons.append("native_window:offer_face")
            elif peer in w["legal"]["remote"]:
                reasons.append("native_window:offer_remote")

    # Check TARGET ledger blocks at this minute
    blk_rows = [
        b
        for b in day.blocks
        if b[0] == minute and b[1] == actor and (b[2] == peer or b[2] is None)
    ]
    for b in blk_rows:
        reasons.append(f"target_ledger:{b[3]}")

    # Check TARGET supplement log
    log_rows = [
        x
        for x in day.log
        if x["t"] == minute and x["a"] == actor and peer in x["targets"]
    ]
    for x in log_rows:
        if peer in x.get("extra", {}):
            reasons.append(f"target_supplement:{x['extra'][peer]}")
        else:
            reasons.append("menu_had_talk")

    # Check arrival_review supplement
    for j in day.journeys:
        if (
            j.get("arrival") == minute
            and j["actor"] == actor
            and peer in j.get("peers", ())
        ):
            if j.get("supplement"):
                reasons.append("arrival_review:supplement_talk")
            elif j.get("original"):
                reasons.append("arrival_review:original_talk")

    # Check arbitration blocks in trace
    if day.g.trace and day.g.trace[-1]["minute"] == minute:
        for blk in day.g.trace[-1].get("blocks", ()):
            reasons.append(f"arbitration_blocked:{blk['key']}")

    if not reasons and obs.get("mutual_a02_a03"):
        reasons.append("no_new_trigger_or_busy")
    return sorted(set(reasons))


class Audit:
    """Tracks committed world facts from 1301 through stop/1860."""

    def __init__(self, handoff_meta, *, real=False):
        self.handoff = handoff_meta
        self.real = real
        self.p2_key = handoff_meta["p2_key"]
        self.farewell = handoff_meta["farewell_memories"]
        self.rows = []
        self.committed_sightings = []  # (minute, pair, room, positions_before, basis)
        self.model_decisions = []
        self.local_decisions = []
        self.opportunity_events = []
        self.memory_milestones = {
            "A02": {"first_legal_decision": None, "first_peer_facing_decision": None},
            "A03": {"first_legal_decision": None, "first_peer_facing_decision": None},
        }
        self.a01_p2_private_leak = False
        self.last_positions = dict(handoff_meta["positions_1301"])
        self._last_audit_seq = handoff_meta["audit_cutoff"]

    def commit(self, row, day, packet, obs):
        """Audit one committed minute transaction and return a canonical digest."""
        s = day.e._state
        t = row["minute"]
        require(WINDOW_START <= t <= WINDOW_END)

        # Read committed private_log entries written at minute t after previous audit_seq
        new_logs = [
            (x["ordinal"], x["owner_id"], x["kind"], strict(x["body"]))
            for x in day.e.store.private_history(s.run_id)
            if x["ordinal"] > self._last_audit_seq
        ]
        self._last_audit_seq = s.audit_sequence

        # Verify A01 never receives P2 private source without legitimate reception evidence
        for _seq, owner, kind, body in new_logs:
            if owner == "A01" and kind == "episode":
                if body.get("key") == self.p2_key:
                    self.a01_p2_private_leak = True
                if body.get("view", {}).get("channel") == "whisper":
                    self.a01_p2_private_leak = True

        # Record committed mutual sightings observed during this transaction
        mutual_now = mutual(s, "A02", "A03")
        sightings_t = obs.get("sightings", [])
        saw_a23_in_tx = any(pair == list(PAIR) for _, pair, _ in sightings_t)
        if saw_a23_in_tx or mutual_now:
            room = None
            for _, pair, rm in sightings_t:
                if pair == list(PAIR):
                    room = rm
                    break
            if room is None and mutual_now:
                room = s.position("A02").location_id
            basis = "committed_tx_invoke" if saw_a23_in_tx else "committed_post_state"
            self.committed_sightings.append(
                {
                    "minute": t,
                    "room": room,
                    "basis": basis,
                    "positions_before": dict(self.last_positions),
                    "positions_after": {
                        a: {
                            "location_id": s.position(a).location_id,
                            "destination_id": s.position(a).destination_id,
                            "current_activity": s.position(a).current_activity,
                        }
                        for a in ACTORS
                    },
                }
            )

        # Record local/rule decisions observed in this transaction
        for loc in obs.get("local_decisions", ()):
            self.local_decisions.append(loc)

        # Audit each model decision in this committed batch
        store = MemoryStore(day.e.store, s)
        retrieved_map = obs.get("retrieved", {})
        contexts_info = obs.get("contexts_info", {})
        batch_mem_checks = {}

        for a in sorted(packet):
            req, decoded, relay_bound, mode = packet[a]
            pick = row["choices"][a]
            chosen = decoded[pick]
            payload = strict(req.body["messages"][1]["content"])
            q = estimate(req.body)
            c_info = contexts_info.get(a, {})

            # Verify A01 never sees P2 private source in its outgoing payload
            if a == "A01":
                for ep in payload.get("episodes", ()):
                    if ep.get("channel") == "whisper":
                        self.a01_p2_private_leak = True

            # Verify any relay choice executed by `a` at minute t
            if chosen["choice"] == "relay":
                require(pick in relay_bound)
                actual_utts = [
                    (seq, body)
                    for seq, owner, kind, body in new_logs
                    if owner == a
                    and kind == "utterance"
                    and body.get("form") == "relay"
                ]
                for _seq, u in actual_utts:
                    require(u["source"] == relay_bound[pick][2])
                    chk = verify_relay_source(
                        SimpleNamespace(s=s, audit=(), memory=store),
                        a,
                        u["source"],
                        max_minute=t,
                        strict_past=True,
                    )
                    require(chk.allowed and not chk.corrupt)

            other = "A03" if a == "A02" else "A02" if a == "A03" else None
            facing_other = _peer_facing_choices(decoded, other) if other else []
            other_peers = sorted(
                {
                    info["target"]
                    for info in decoded.values()
                    if info["target"] and info["target"] != other
                }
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
                "content": chosen["content"],
                "wire_bytes": q["wire_bytes"],
                "input_estimate": q["input_estimate"],
                "reserve_microyuan": q["estimated_cost"],
                "effects_added": mode == "public_chat_v1",
                "facing_other": [x["choice"] for x in facing_other],
                "other_peer_targets": other_peers,
                "visible_peers": c_info.get("visible_peers", []),
                "has_talk_other": any(x["choice"] == "talk" for x in facing_other),
                "has_seek_other": any(x["choice"] == "seek" for x in facing_other),
                "has_response_other": any(
                    x["choice"] in ("accept", "decline", "silent", "counter")
                    for x in facing_other
                ),
            }
            self.model_decisions.append(decision_rec)

            # Track 1300 farewell memory visibility independently for A02 and A03
            if a in PAIR:
                fw = self.farewell[a]
                other_ref = reference(a, other)
                raw_entry = store.entry(fw["ordinal"])
                in_recent = any(
                    seq == fw["ordinal"] for seq, _ in store.recent(a, t, limit=8)
                )
                ret_views = retrieved_map.get(a, [])
                retrieved = any(
                    v.get("episode") == fw["episode"]
                    and (
                        (v["minute"] == 1300 and v["kind"] == fw["kind"])
                        or any(
                            len(line) == 4
                            and line[0] == 1300
                            and line[3] == fw["content"]
                            for line in v.get("earlier", ())
                        )
                    )
                    for v in ret_views
                )
                in_episodes = any(
                    e.get("episode") == fw["episode"]
                    and e.get("minute") == 1300
                    and e.get("kind") == fw["kind"]
                    and e.get("knowledge") == fw["knowledge"]
                    and e.get("peer") == fw["peer"]
                    for e in payload.get("episodes", ())
                )
                in_earlier = any(
                    e.get("episode") == fw["episode"]
                    and any(
                        len(line) == 4 and line[0] == 1300 and line[3] == fw["content"]
                        for line in e.get("earlier", ())
                    )
                    for e in payload.get("episodes", ())
                )
                people_list = payload.get("people", [])
                people_entry = next(
                    (x for x in people_list if x.get("peer") == other_ref), None
                )
                m_has_last = bool(
                    people_entry
                    and people_entry.get("last_interaction")
                    and people_entry["last_interaction"].get("kind") == "speech"
                    and people_entry["last_interaction"].get("age_min") == t - 1300
                )
                ledger_rel_t1 = day.book.lookup(a, other_ref, t + 1, "M")
                in_relay = any(z[2] == fw["ordinal"] for z in relay_bound.values())
                mem_record = {
                    "minute": t,
                    "actor": a,
                    "farewell_kind": fw["kind"],
                    "farewell_knowledge": fw["knowledge"],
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
                    "ledger_age_min_at_t_plus_1": (
                        (ledger_rel_t1.get("last_interaction") or {}).get("age_min")
                    ),
                    "in_relay_sources": in_relay,
                    "actually_dispatched": True,
                    "receipt_valid": True,
                    "choice_adopted": True,
                    "world_committed": True,
                    "selected_choice": chosen["choice"],
                    "selected_target": chosen["target"],
                    "real_outbound": self.real,
                }
                batch_mem_checks[a] = mem_record
                if self.memory_milestones[a]["first_legal_decision"] is None:
                    self.memory_milestones[a]["first_legal_decision"] = mem_record
                if (
                    facing_other
                    and self.memory_milestones[a]["first_peer_facing_decision"] is None
                ):
                    self.memory_milestones[a]["first_peer_facing_decision"] = mem_record

        # Opportunity forensics for both A02->A03 and A03->A02 at any interesting minute
        has_win_or_blk = any(w["minute"] == t for w in day.windows) or any(
            b[0] == t for b in day.blocks
        )
        if saw_a23_in_tx or mutual_now or packet or has_win_or_blk:
            for a, peer in (("A02", "A03"), ("A03", "A02")):
                reasons = _classify_opportunity_reasons(
                    day,
                    t,
                    a,
                    peer,
                    {"mutual_a02_a03": saw_a23_in_tx or mutual_now},
                )
                in_batch = a in packet
                has_talk = False
                chose_talk = False
                has_seek = False
                chose_seek = False
                if in_batch:
                    dec = packet[a][1]
                    has_talk = any(
                        x["choice"] == "talk" and x["target"] == peer
                        for x in dec.values()
                    )
                    has_seek = any(
                        x["choice"] == "seek" and x["target"] == peer
                        for x in dec.values()
                    )
                    ch = dec[row["choices"][a]]
                    chose_talk = ch["choice"] == "talk" and ch["target"] == peer
                    chose_seek = ch["choice"] == "seek" and ch["target"] == peer
                if reasons or has_talk or has_seek or saw_a23_in_tx or mutual_now:
                    self.opportunity_events.append(
                        {
                            "minute": t,
                            "direction": f"{a}->{peer}",
                            "mutual_visible": bool(saw_a23_in_tx or mutual_now),
                            "routed_to_model": in_batch,
                            "has_seek_option": has_seek,
                            "chose_seek": chose_seek,
                            "has_talk_option": has_talk,
                            "chose_talk": chose_talk,
                            "reasons": reasons,
                        }
                    )

        row["memory_checks"] = batch_mem_checks
        row["positions_after"] = {
            a: {
                "location_id": s.position(a).location_id,
                "destination_id": s.position(a).destination_id,
                "current_activity": s.position(a).current_activity,
            }
            for a in ACTORS
        }
        row["mutual_a02_a03_after"] = mutual_now
        self.last_positions = row["positions_after"]
        self.rows.append(row)
        return digest([row, new_logs])

    def summarize(self, day, status, trigger=None):
        """Produce full pre-registered 4E summary from committed state and audit logs."""
        s = day.e._state
        end_t = s.current_time
        complete = status == "complete" and end_t == WINDOW_END

        # 1. Primary endpoint: re-encounter (A02/A03 mutual public visibility after 1301)
        intervals, settled_minutes = _compute_settled_intervals(
            day, WINDOW_START, end_t
        )
        instant_encounters = []
        seen_instant = set()
        for sg in self.committed_sightings:
            key = (sg["minute"], sg["room"])
            if (
                not _in_intervals(sg["minute"], sg["room"], intervals)
                and key not in seen_instant
            ):
                seen_instant.add(key)
                instant_encounters.append(
                    {
                        "minute": sg["minute"],
                        "room": sg["room"],
                        "basis": sg["basis"],
                        "positions_before": sg["positions_before"],
                        "positions_after": sg["positions_after"],
                    }
                )

        # Find earliest confirmed re-encounter (either settled interval start or instant sighting)
        candidates = []
        for iv in intervals:
            candidates.append((iv["start"], iv["room"], "sustained", iv))
        for inst in instant_encounters:
            candidates.append((inst["minute"], inst["room"], "instant", inst))
        candidates.sort(key=lambda x: (x[0], 0 if x[2] == "sustained" else 1))

        if candidates:
            first_t, first_room, first_kind, _ = candidates[0]
            matching_sg = next(
                (sg for sg in self.committed_sightings if sg["minute"] == first_t), None
            )
            re_encounter = {
                "achieved": True,
                "first_minute": first_t,
                "elapsed_since_1301": first_t - 1301,
                "room": first_room,
                "first_kind": first_kind,
                "trigger_minute": first_t,
                "observation_basis": (
                    matching_sg["basis"] if matching_sg else "settled_minute_interval"
                ),
                "arrival_process": (
                    {
                        "before": matching_sg["positions_before"],
                        "after": matching_sg["positions_after"],
                    }
                    if matching_sg
                    else None
                ),
                "instant_count": len(instant_encounters),
                "instant_encounters": instant_encounters,
                "sustained_count": len(intervals),
                "sustained_intervals": intervals,
                "settled_minutes": settled_minutes,
            }
        else:
            re_encounter = {
                "achieved": False if complete else None,
                "first_minute": None,
                "elapsed_since_1301": None,
                "room": None,
                "first_kind": None,
                "trigger_minute": None,
                "observation_basis": (
                    "full_window_1302_to_1860_settled"
                    if complete
                    else "truncated_before_1860"
                ),
                "arrival_process": None,
                "instant_count": 0,
                "instant_encounters": [],
                "sustained_count": 0,
                "sustained_intervals": [],
                "settled_minutes": 0,
            }

        # 2. Proposals & conversations strictly AFTER 1301 (new keys only, never P2!)
        priv_after = [
            (r["ordinal"], r["owner_id"], r["minute"], r["kind"], strict(r["body"]))
            for r in day.e.store.private_history(s.run_id)
            if r["minute"] >= WINDOW_START
        ]
        proposals_after = [
            (t, body)
            for _, _, t, kind, body in priv_after
            if kind == "proposal"
            and body.get("status") == "pending"
            and body.get("activity") == "talk"
            and body.get("key") != self.p2_key
        ]

        pair_chains = []
        other_contacts = []
        for prop_t, prop in proposals_after:
            pkey = prop["key"]
            sender, receiver = prop["sender"], prop["receiver"]
            group_logs = [
                (seq, owner, t, kind, body)
                for seq, owner, t, kind, body in priv_after
                if body.get("key") == pkey or body.get("request") == pkey
            ]
            delivered = any(
                owner == receiver
                and kind == "episode"
                and body.get("view", {}).get("kind") == "invitation"
                and body.get("view", {}).get("knowledge") == "direct"
                for _, owner, _, kind, body in group_logs
            )
            resp_menus = [
                d["minute"]
                for d in self.model_decisions
                if d["actor"] == receiver
                and prop_t < d["minute"] < prop["deadline"]
                and d["has_response_other"]
                and sorted((sender, receiver)) == list(PAIR)
            ]
            resp_choices = [
                (t, owner, body.get("view", {}).get("outcome"))
                for _, owner, t, kind, body in group_logs
                if kind == "episode"
                and body.get("view", {}).get("kind") == "response"
                and owner == receiver
            ]
            conv_events = [
                (t, body.get("reason"), body.get("members"))
                for _, _, t, kind, body in group_logs
                if kind == "conversation"
            ]
            opened = any(reason == "opened" for _, reason, _ in conv_events)
            closed = any(reason != "opened" for _, reason, _ in conv_events)
            speeches = [
                (r["minute"], u)
                for r in day.g.trace
                if r["minute"] >= WINDOW_START
                for u in r["speech"]
                if u["key"] == pkey
            ]
            # Strict & ordinary bilateral verification with homologous receivers/listeners/heard
            strict_dirs = set()
            ordinary_dirs = set()
            speech_records = []
            for st_t, u in speeches:
                sp = u["speaker"]
                form = u["form"]
                other_m = [m for m in u["members"] if m != sp]
                audible_peers = []
                for peer_m in other_m:
                    if peer_m in u["receivers"] and peer_m in u["listeners"]:
                        has_heard = any(
                            owner == peer_m
                            and kind == "episode"
                            and body.get("source") == u["id"]
                            and body.get("view", {}).get("kind") == "heard"
                            for _, owner, _, kind, body in group_logs
                        )
                        require(has_heard)
                        audible_peers.append(peer_m)
                if audible_peers:
                    strict_dirs.add(sp)
                    if form in ("say", "share"):
                        ordinary_dirs.add(sp)
                speech_records.append(
                    {
                        "minute": st_t,
                        "speaker": sp,
                        "form": form,
                        "receivers": list(u["receivers"]),
                        "listeners": list(u["listeners"]),
                        "audible_peers": audible_peers,
                    }
                )
            if not opened:
                strict_val = "N/A"
                ordinary_val = "N/A"
            elif not closed:
                strict_val = None
                ordinary_val = None
            else:
                strict_val = strict_dirs == {sender, receiver}
                ordinary_val = ordinary_dirs == {sender, receiver}

            chain_obj = {
                "proposal_key": pkey,
                "minute": prop_t,
                "sender": sender,
                "receiver": receiver,
                "delivered": delivered,
                "response_option_minutes": resp_menus,
                "responses": resp_choices,
                "statuses": [
                    (t, body["status"])
                    for _, _, t, kind, body in group_logs
                    if kind == "proposal"
                ],
                "conversation_opened": opened,
                "conversation_closed": closed,
                "conversation_events": conv_events,
                "speeches": speech_records,
                "strict_bilateral": strict_val,
                "ordinary_bilateral": ordinary_val,
            }
            if sorted((sender, receiver)) == list(PAIR):
                pair_chains.append(chain_obj)
            else:
                other_contacts.append(chain_obj)

        # Primary post-separation conversation is the FIRST opened A02/A03 conversation
        first_new_chat = next(
            (c for c in pair_chains if c["conversation_opened"]), None
        )

        # 3. Secondary endpoints per direction (A02->A03 and A03->A02)
        secondary = {}
        for a, peer in (("A02", "A03"), ("A03", "A02")):
            dir_key = f"{a}->{peer}"
            decs_a = [d for d in self.model_decisions if d["actor"] == a]
            seek_opts = [d for d in decs_a if d["has_seek_other"]]
            seek_chosen = [
                d for d in seek_opts if d["choice"] == "seek" and d["target"] == peer
            ]
            talk_opts = [d for d in decs_a if d["has_talk_other"]]
            talk_chosen = [
                d for d in talk_opts if d["choice"] == "talk" and d["target"] == peer
            ]
            dir_chains = [
                c for c in pair_chains if c["sender"] == a and c["receiver"] == peer
            ]
            secondary[dir_key] = {
                "first_seek_option_minute": seek_opts[0]["minute"]
                if seek_opts
                else None,
                "seek_option_denominator": len(seek_opts),
                "first_seek_chosen_minute": seek_chosen[0]["minute"]
                if seek_chosen
                else None,
                "seek_chosen_count": len(seek_chosen),
                "first_talk_option_minute": talk_opts[0]["minute"]
                if talk_opts
                else None,
                "talk_option_denominator": len(talk_opts),
                "first_talk_chosen_minute": talk_chosen[0]["minute"]
                if talk_chosen
                else None,
                "talk_chosen_count": len(talk_chosen),
                "proposals_sent": len(dir_chains),
                "proposals_delivered": sum(bool(c["delivered"]) for c in dir_chains),
                "receiver_response_option_count": sum(
                    bool(c["response_option_minutes"]) for c in dir_chains
                ),
                "receiver_accepted_count": sum(
                    any(st == "accepted" for _, st in c["statuses"]) for c in dir_chains
                ),
                "receiver_declined_count": sum(
                    any(st == "declined" for _, st in c["statuses"]) for c in dir_chains
                ),
                "proposals_expired_count": sum(
                    any(st == "expired" for _, st in c["statuses"]) for c in dir_chains
                ),
                "new_conversations_opened": sum(
                    bool(c["conversation_opened"]) for c in dir_chains
                ),
                "only_other_peer_option_decisions": sum(
                    bool(d["other_peer_targets"]) and not d["facing_other"]
                    for d in decs_a
                ),
            }

        # 4. Memory visibility summary (independent for A02 and A03; N/A when no opportunity)
        mem_vis = {}
        for a in PAIR:
            ms = self.memory_milestones[a]
            mem_vis[a] = {
                "farewell_memory": {
                    "minute": 1300,
                    "kind": self.farewell[a]["kind"],
                    "knowledge": self.farewell[a]["knowledge"],
                    "role": self.farewell[a]["role"],
                },
                "first_legal_decision": (
                    ms["first_legal_decision"]
                    if ms["first_legal_decision"] is not None
                    else {"status": "N/A", "reason": "no_post_1301_model_decision"}
                ),
                "first_peer_facing_decision": (
                    ms["first_peer_facing_decision"]
                    if ms["first_peer_facing_decision"] is not None
                    else {"status": "N/A", "reason": "no_peer_facing_model_decision"}
                ),
            }

        # 5. Three-question executive summary
        who_met = ["A02", "A03"] if re_encounter["achieved"] else []
        who_got_contact_choice = [
            a
            for a, peer in (("A02", "A03"), ("A03", "A02"))
            if secondary[f"{a}->{peer}"]["talk_option_denominator"] > 0
            or secondary[f"{a}->{peer}"]["seek_option_denominator"] > 0
            or any(
                d["actor"] == a and d["has_response_other"]
                for d in self.model_decisions
            )
        ]
        who_saw_farewell = [
            a
            for a in PAIR
            if self.memory_milestones[a]["first_legal_decision"] is not None
            and (
                self.memory_milestones[a]["first_legal_decision"]["in_final_episodes"]
                or self.memory_milestones[a]["first_legal_decision"]["in_final_earlier"]
            )
        ]

        return {
            "status": status,
            "last_committed_minute": end_t,
            "trigger": trigger,
            "complete_window": complete,
            "observation_incomplete": not complete,
            "re_encounter": re_encounter,
            "memory_visibility": mem_vis,
            "secondary_endpoints": secondary,
            "first_new_conversation": (
                {
                    "proposal_key": first_new_chat["proposal_key"],
                    "opened_minute": first_new_chat["conversation_events"][0][0]
                    if first_new_chat["conversation_events"]
                    else None,
                    "strict_bilateral": first_new_chat["strict_bilateral"],
                    "ordinary_bilateral": first_new_chat["ordinary_bilateral"],
                    "speeches_count": len(first_new_chat["speeches"]),
                    "closed": first_new_chat["conversation_closed"],
                }
                if first_new_chat
                else {
                    "proposal_key": None,
                    "opened_minute": None,
                    "strict_bilateral": "N/A",
                    "ordinary_bilateral": "N/A",
                    "speeches_count": 0,
                    "closed": None,
                }
            ),
            "pair_chains": pair_chains,
            "other_contacts": other_contacts,
            "opportunities": self.opportunity_events,
            "model_decisions": self.model_decisions,
            "local_decisions_count": len(self.local_decisions),
            "actor_model_counts": {
                a: sum(d["actor"] == a for d in self.model_decisions) for a in ACTORS
            },
            "a01_p2_private_leak": self.a01_p2_private_leak,
            "three_questions": {
                "who_had_re_encounter": who_met,
                "who_got_contact_choice": who_got_contact_choice,
                "who_saw_farewell_before_choice": who_saw_farewell,
                "missing_denominators": {
                    f"{a}->{peer}": (
                        "no_talk_option_offered"
                        if secondary[f"{a}->{peer}"]["talk_option_denominator"] == 0
                        else None
                    )
                    for a, peer in (("A02", "A03"), ("A03", "A02"))
                },
            },
            "interpretation_boundary": (
                "Single-trajectory descriptive observation only; no psychological attribution, "
                "no causal claim, no relationship score, no narrative expansion."
            ),
            "timeline": self.rows,
        }
