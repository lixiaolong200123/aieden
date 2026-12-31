"""Standalone 5C scope validator: allows native whisper ONLY as a non-chat intent option at 2105."""

from hashlib import sha256
from types import SimpleNamespace

from eden.decisions import reference
from eden.deepseek import SYSTEM, strict
from eden.memory import MemoryStore, compact
from eden.p34a_route import ACTORS, targets
from eden.p34b2.state import P as INNER_STATE_SPEC
from eden.p34b2b.budget import estimate
from eden.pilot import require
from eden.projection import ITEM, digest
from eden.social import Batch, verify_relay_source

from tools.eden_crossday_verify import actions
from tools.eden_encounter_followup import menu as menu4e
from tools.eden_talk_opportunity.state import mutual

PROTOCOL_5C_VERSION = "p34b2c5c-whisper-intent-v1"

ALLOWED_5C_MINUTE = 2105
ALLOWED_5C_ACTORS = ("A01", "A02")
ALLOWED_5C_ROOM = "LIVING_ROOM"

WHISPER_MINIMAL_WIRE_SCHEMA = {
    "peer": "str (20-char local reference resolving to currently visible face-to-face peer)",
    "activity": "literal 'whisper'",
    "room": "str (current public room == observation.room)",
    "window": "list[int, int] of length 2 equal to [minute + 1, minute + reply_minutes]",
}
WHISPER_ALLOWED_WIRE_KEYS = frozenset(WHISPER_MINIMAL_WIRE_SCHEMA)

ALLOWED_NON_CHAT_USER_DATA_KEYS = frozenset(
    {
        "minute",
        "version",
        "room",
        "attempts",
        "peers",
        "state",
        "remaining",
        "commitments",
        "episodes",
        "truncated",
        "self",
        "reasons",
        "plan",
        "recent",
        "options",
        "inner_state",
        "people",
        "pending_talk",
    }
)

# Independent reference table from Section 3 of 5C task brief (ONLY for post-hoc verification, NEVER generation)
INDEPENDENT_2105_REFERENCE = {
    "A01": {
        "menu_count": 19,
        "wire_bytes": 4718,
        "estimated_cost": 22968,
        "required_targets": {
            "A02": {"talk": 1, "invite": 3, "whisper": 1},
            "A03": {"knock": 1},
        },
    },
    "A02": {
        "menu_count": 20,
        "wire_bytes": 5500,
        "estimated_cost": 26096,
        "required_targets": {
            "A01": {"talk": 1, "invite": 3, "whisper": 1},
            "A03": {"seek": 1, "knock": 1},
        },
        "seek_a03_expected_room": "STUDY",
        "knock_a03_expected_room": "BEDROOM_A03",
        "farewell_age_min": 805,
        "people_field_present": False,
    },
    "batch_estimated_cost": 49064,
}


class Scope5CRejected(ValueError):
    """Fail-closed rejection raised by the standalone 5C scope validator."""

    def __init__(self, code, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}:{detail}" if detail is not None else code)


def _check_old_5b_gate_still_rejects(day, s, a, c, r, batch):
    """Confirm unchanged 5B/4E menu gate still rejects whisper_option_out_of_scope on the exact same input."""
    try:
        menu4e.freeze_request(day, s, a, c, r, batch)
    except menu4e.ScopeTruncated as exc:
        if str(exc) != "whisper_option_out_of_scope":
            raise Scope5CRejected("old_gate_unexpected_scope_reason", str(exc)) from exc
        return True
    except menu4e.MenuRejected as exc:
        raise Scope5CRejected("old_gate_menu_rejected", str(exc)) from exc
    raise Scope5CRejected("old_gate_did_not_reject_whisper")


def _verify_wire_envelope(r):
    """Check strict wire structure without altering a single byte of r.body."""
    body = r.body
    if not isinstance(body, dict):
        raise Scope5CRejected("invalid_body_type")
    expected_top = {
        "model",
        "thinking",
        "response_format",
        "stream",
        "max_tokens",
        "messages",
    }
    if set(body) != expected_top:
        raise Scope5CRejected("unexpected_body_keys", sorted(set(body) ^ expected_top))
    msgs = body["messages"]
    if not isinstance(msgs, list) or len(msgs) != 2:
        raise Scope5CRejected("invalid_messages_structure")
    if msgs[0].get("role") != "system" or msgs[0].get("content") != SYSTEM:
        raise Scope5CRejected("system_prompt_mismatch")
    if msgs[1].get("role") != "user" or not isinstance(msgs[1].get("content"), str):
        raise Scope5CRejected("invalid_user_message")
    try:
        data = strict(msgs[1]["content"])
    except Exception as exc:
        raise Scope5CRejected("invalid_user_json_or_duplicate_keys", str(exc)) from exc
    if msgs[1]["content"] != compact(data):
        raise Scope5CRejected("non_canonical_user_json")
    unknown_keys = set(data) - ALLOWED_NON_CHAT_USER_DATA_KEYS
    if unknown_keys:
        raise Scope5CRejected("unknown_payload_keys", sorted(unknown_keys))
    if "effects" in data:
        raise Scope5CRejected("unexpected_effects_in_non_chat")
    if "earlier" in data:
        raise Scope5CRejected("unexpected_earlier_in_non_chat")
    if "inner_state" in data:
        ist = data["inner_state"]
        expected_ist_keys = {"量表", *INNER_STATE_SPEC["labels"]}
        if (
            not isinstance(ist, dict)
            or set(ist) != expected_ist_keys
            or ist.get("量表") != INNER_STATE_SPEC["scale"]
            or any(
                type(ist[lbl]) is not int or not (0 <= ist[lbl] <= 100)
                for lbl in INNER_STATE_SPEC["labels"]
            )
        ):
            raise Scope5CRejected("invalid_inner_state_schema")
    return data


def _verify_bijective_menu_mapping(c, r, data):
    """Decode options via pure menu4e.decode_options and verify full bijective pick <-> index binding."""
    try:
        decoded, by_pick, data_dec = menu4e.decode_options(c, r)
    except Exception as exc:
        raise Scope5CRejected("decode_options_failed", str(exc)) from exc
    if data_dec != data:
        raise Scope5CRejected("decoded_data_mismatch")
    n_opts = len(c.options)
    if len(decoded) != n_opts or len(by_pick) != n_opts:
        raise Scope5CRejected("option_count_mismatch")
    if sorted(decoded) != list(range(1, n_opts + 1)):
        raise Scope5CRejected("non_contiguous_display_picks")
    picks_map = r.shuffle.get("picks")
    inverse_map = r.shuffle.get("inverse")
    if not (
        isinstance(picks_map, list)
        and isinstance(inverse_map, list)
        and len(picks_map) == n_opts
        and len(inverse_map) == n_opts
        and sorted(picks_map) == list(range(1, n_opts + 1))
        and sorted(inverse_map) == list(range(1, n_opts + 1))
    ):
        raise Scope5CRejected("corrupt_shuffle_bijection")

    binding_rows = []
    seen_orig_indices = set()
    seen_option_ids = set()
    for pick in range(1, n_opts + 1):
        orig = r.original(r.execution, pick)
        idx = orig["pick"] - 1
        if idx in seen_orig_indices or not (0 <= idx < n_opts):
            raise Scope5CRejected("duplicate_or_oob_original_index", pick)
        seen_orig_indices.add(idx)
        opt = c.options[idx]
        if opt.option_id in seen_option_ids:
            raise Scope5CRejected("duplicate_option_id", opt.option_id)
        seen_option_ids.add(opt.option_id)
        if picks_map[idx] != pick or inverse_map[pick - 1] != idx + 1:
            raise Scope5CRejected("bijection_inverse_mismatch", pick)
        if opt.valid_at != c.minute:
            raise Scope5CRejected("stale_option_valid_at", opt.option_id)
        kind, fields = by_pick[pick]
        info = decoded[pick]
        if kind != opt.choice or info["option_id"] != opt.option_id:
            raise Scope5CRejected("option_choice_or_id_mismatch", pick)
        if opt.item is not None:
            expected_item = [getattr(opt.item, k) for k in ITEM.split(",")]
            if expected_item[1] == r.view.home:
                expected_item[1] = "home"
            if fields.get("item") != expected_item:
                raise Scope5CRejected("item_fields_mismatch", pick)
        binding_rows.append(
            {
                "display_pick": pick,
                "original_index": idx,
                "original_1based": idx + 1,
                "display_differs_from_index": pick != idx,
                "option_id": opt.option_id,
                "choice": opt.choice,
                "target": info["target"],
                "peer_ref": info["peer_ref"],
                "room": info["room"],
                "goal": info["goal"],
                "activity": info["activity"],
                "wire_field_keys": sorted(fields),
            }
        )
    return decoded, by_pick, binding_rows


def _verify_whisper_intent_options(
    s, a, c, decoded, by_pick, visible_peers, reply_minutes, batch=None
):
    """Enforce exact minimal schema, target visibility, cooldown, and cardinality for whisper intent."""
    whisper_picks = [n for n in sorted(decoded) if decoded[n]["choice"] == "whisper"]
    if not whisper_picks:
        raise Scope5CRejected("missing_expected_whisper_option", a)

    seen_whisper_targets = set()
    whisper_records = []
    cur_room = c.observation.room
    if s.rooms[cur_room].owner_id is not None:
        raise Scope5CRejected("whisper_in_private_room", cur_room)

    for pick in whisper_picks:
        kind, fields = by_pick[pick]
        if kind != "whisper":
            raise Scope5CRejected("whisper_kind_mismatch", pick)
        if set(fields) != WHISPER_ALLOWED_WIRE_KEYS:
            raise Scope5CRejected(
                "whisper_wire_keys_exceed_minimal_schema",
                {
                    "pick": pick,
                    "actual": sorted(fields),
                    "allowed": sorted(WHISPER_ALLOWED_WIRE_KEYS),
                },
            )
        # Strict primitive types: no nested dicts, no content, no request, no bool masquerading as int
        peer_ref = fields["peer"]
        activity = fields["activity"]
        room = fields["room"]
        window = fields["window"]
        if type(peer_ref) is not str or not peer_ref:
            raise Scope5CRejected("whisper_invalid_peer_type", pick)
        if activity != "whisper":
            raise Scope5CRejected("whisper_invalid_activity", activity)
        if (
            type(room) is not str
            or room != cur_room
            or room != s.position(a).location_id
        ):
            raise Scope5CRejected("whisper_room_mismatch", room)
        if (
            type(window) is not list
            or len(window) != 2
            or type(window[0]) is not int
            or type(window[1]) is not int
            or window != [c.minute + 1, c.minute + reply_minutes]
            or window[0] >= window[1]
        ):
            raise Scope5CRejected("whisper_invalid_window", window)

        info = decoded[pick]
        target = info["target"]
        if target is None or target == a or target not in visible_peers:
            raise Scope5CRejected("whisper_target_not_visible_peer", target)
        if not mutual(s, a, target):
            raise Scope5CRejected("whisper_target_not_mutually_visible", target)
        if target in seen_whisper_targets:
            raise Scope5CRejected("duplicate_whisper_option_for_target", target)
        seen_whisper_targets.add(target)

        # Verify cooldown is NOT active (if cooldown were active, whisper shouldn't be generated)
        if Batch.cool(a, target, "whisper") in s.social.cooldown:
            raise Scope5CRejected("whisper_offered_under_active_cooldown", target)

        # Verify engine ActionOption carries zero private payload / request / content / origin
        opt = next(o for o in c.options if o.option_id == info["option_id"])
        if not (
            opt.choice == "whisper"
            and opt.peer == peer_ref
            and opt.activity == "whisper"
            and opt.room == cur_room
            and opt.window == window
            and opt.content is None
            and opt.request is None
            and opt.origin is None
            and opt.proposal_version is None
            and opt.deadline is None
            and opt.item is None
            and opt.attempt is False
            and opt.listen is False
            and opt.recall is None
            and opt.recall_query is None
            and opt.leave_after is None
            and opt.valid_at == c.minute
        ):
            raise Scope5CRejected(
                "whisper_action_option_unapproved_fields", opt.option_id
            )

        if batch is not None:
            bound_tgt = batch.bindings.get(opt.option_id)
            if bound_tgt != target:
                raise Scope5CRejected(
                    "whisper_batch_binding_mismatch",
                    {"option_id": opt.option_id, "bound": bound_tgt, "decoded": target},
                )
            if opt.option_id in batch.requests or opt.option_id in batch.sources:
                raise Scope5CRejected("whisper_has_unexpected_request_or_source")

        whisper_records.append(
            {
                "pick": pick,
                "option_id": opt.option_id,
                "target": target,
                "peer_ref": peer_ref,
                "room": room,
                "window": list(window),
                "wire_field_keys": sorted(fields),
            }
        )
    return whisper_records


def _verify_payload_provenance_and_privacy(day, s, a, c, data, decoded, visible_peers):
    """Deep audit of episodes, commitments, recent, people, and non-whisper options."""
    store = MemoryStore(day.e.store, s)
    committed_draft = SimpleNamespace(s=s, audit=(), memory=store)
    all_actor_episodes = []
    for row in day.e.store.private_history(s.run_id):
        if row["owner_id"] == a and row["kind"] == "episode":
            body = strict(row["body"])
            all_actor_episodes.append((row["ordinal"], row["minute"], body))

    # 1. Episodes: strict past, no private channel, no private ancestor relay, committed provenance
    episodes = data.get("episodes", [])
    if not isinstance(episodes, list):
        raise Scope5CRejected("invalid_episodes_type")
    episodes_audit = []
    for ep in episodes:
        if not isinstance(ep, dict):
            raise Scope5CRejected("invalid_episode_entry")
        if ep.get("channel") == "whisper" or ep.get("private") is True:
            raise Scope5CRejected("private_episode_in_payload", ep.get("episode"))
        ep_min = ep.get("minute")
        if type(ep_min) is not int or ep_min >= c.minute:
            raise Scope5CRejected("episode_not_strictly_past", ep_min)
        if "earlier" in ep:
            for line in ep["earlier"]:
                if not isinstance(line, list) or len(line) != 4:
                    raise Scope5CRejected("malformed_earlier_line")
                if type(line[0]) is not int or line[0] >= c.minute:
                    raise Scope5CRejected("earlier_line_not_strictly_past", line[0])

        # Match to committed store record for actor `a`
        matches = [
            (seq, m, body)
            for seq, m, body in all_actor_episodes
            if m == ep_min and body.get("view") == ep
        ]
        if not matches:
            # Handle earlier-enriched views: match base fields against committed episode
            ep_base = {k: v for k, v in ep.items() if k != "earlier"}
            matches = [
                (seq, m, body)
                for seq, m, body in all_actor_episodes
                if m == ep_min and body.get("view") == ep_base
            ]
        if not matches:
            raise Scope5CRejected(
                "episode_missing_committed_provenance",
                {"minute": ep_min, "kind": ep.get("kind")},
            )
        seq, _m, body = matches[-1]
        kind = ep.get("kind")
        if kind == "heard":
            chk = verify_relay_source(
                committed_draft,
                a,
                seq,
                body["view"],
                max_minute=c.minute,
                strict_past=True,
                expected_origin=reference(
                    a,
                    (
                        body["view"]["episode"],
                        body["view"]["minute"],
                        body["view"]["peer"],
                    ),
                ),
            )
            if not chk.allowed or chk.corrupt:
                raise Scope5CRejected("heard_episode_provenance_rejected", chk.reason)
        elif kind == "speech":
            utt_seq = body.get("source")
            utt_row = store.entry(utt_seq) if type(utt_seq) is int else None
            if utt_row is None or utt_row["kind"] != "utterance":
                raise Scope5CRejected("speech_episode_missing_utterance", seq)
            utt_body = strict(utt_row["body"])
            if utt_body.get("private") is not False:
                raise Scope5CRejected("private_speech_episode_in_payload", seq)
        else:
            if body.get("view", {}).get("activity") == "whisper":
                raise Scope5CRejected("whisper_activity_episode_in_payload", seq)

        episodes_audit.append(
            {
                "ordinal": seq,
                "minute": ep_min,
                "kind": kind,
                "channel": ep.get("channel"),
                "knowledge": ep.get("knowledge"),
                "strictly_past": True,
                "provenance_verified": True,
            }
        )

    # 2. Commitments & recent facts: no whisper / private entries, no future timestamps
    commitments = data.get("commitments", [])
    if not isinstance(commitments, list):
        raise Scope5CRejected("invalid_commitments_type")
    for cm in commitments:
        if not isinstance(cm, dict) or cm.get("activity") == "whisper":
            raise Scope5CRejected("private_commitment_in_payload")

    recent = data.get("recent", [])
    if not isinstance(recent, list):
        raise Scope5CRejected("invalid_recent_type")
    for rec in recent:
        if (
            not isinstance(rec, list)
            or len(rec) != 3
            or type(rec[0]) is not int
            or rec[0] > c.minute
            or rec[1] == "whisper"
            or rec[2] == "whisper"
        ):
            raise Scope5CRejected("invalid_or_private_recent_fact")

    # 3. Peers field matches visible peers only (no invisible resident leakage)
    payload_peers = data.get("peers", [])
    refs = targets(c)
    if sorted(refs[p["ref"]] for p in payload_peers) != sorted(visible_peers):
        raise Scope5CRejected("payload_peers_mismatch_visible")

    # 4. M `people` field check
    seek_knock_peers = []
    for n in sorted(decoded):
        info = decoded[n]
        if (
            info["choice"] in ("seek", "knock")
            and info["peer_ref"]
            and info["peer_ref"] not in seek_knock_peers
        ):
            seek_knock_peers.append(info["peer_ref"])
    if "people" in data:
        if c.reasons != ["schedule_review"]:
            raise Scope5CRejected("unexpected_people_field_outside_schedule_review")
        people_refs = [x["peer"] for x in data["people"]]
        if people_refs != seek_knock_peers:
            raise Scope5CRejected("people_refs_mismatch_seek_knock")

    # 5. All non-whisper options must be in unchanged menu4e.SUPPORTED_NON_CHAT and obey visibility/location rules
    for n in sorted(decoded):
        info = decoded[n]
        ch = info["choice"]
        if ch == "whisper":
            continue
        if ch not in menu4e.SUPPORTED_NON_CHAT:
            raise Scope5CRejected("unsupported_non_chat_option", ch)
        if ch in ("talk", "invite"):
            if info["target"] not in visible_peers or not mutual(s, a, info["target"]):
                raise Scope5CRejected("face_option_target_not_visible", info["target"])
        elif ch == "seek":
            known_room = s.social.known.get(a, {}).get(info["target"])
            if (
                info["target"] in visible_peers
                or info["room"] != known_room
                or not info["room"]
                or s.rooms[info["room"]].owner_id is not None
            ):
                raise Scope5CRejected(
                    "seek_location_leak_or_invalid_known_room",
                    {
                        "target": info["target"],
                        "room": info["room"],
                        "known": known_room,
                    },
                )
        elif ch == "knock":
            owner_room = next(
                (k for k, rm in s.rooms.items() if rm.owner_id == info["target"]),
                None,
            )
            if (
                info["target"] in visible_peers
                or c.observation.room != "LIVING_ROOM"
                or info["room"] != owner_room
            ):
                raise Scope5CRejected("knock_invalid_door_or_room", info["room"])

    # 6. Ensure raw resident IDs ("A01", "A02", "A03") do NOT leak unaliased into user message
    user_text = data and compact(data)
    for rid in ACTORS:
        if f'"{rid}"' in user_text:
            raise Scope5CRejected("raw_resident_id_leaked_in_payload", rid)

    return {
        "episodes_checked": len(episodes_audit),
        "episodes": episodes_audit,
        "commitments_checked": len(commitments),
        "recent_checked": len(recent),
        "people_field_present": "people" in data,
        "earlier_field_present": "earlier" in data,
        "effects_field_present": "effects" in data,
        "private_episode_found": False,
        "invisible_location_leaked": False,
    }


def validate_5c_batch(
    day,
    s,
    contexts,
    requests,
    batches=None,
    *,
    anchor_verified=True,
    expected_raw_wire_bytes=None,
    verify_old_gate=True,
):
    """Validate an entire 2105 two-actor non-chat batch under 5C's narrow whisper-intent exception.

    Returns a read-only audit & binding dict WITHOUT mutating `requests` or any model-visible byte.
    """
    if not anchor_verified:
        raise Scope5CRejected("historical_anchor_not_verified")
    if s.current_time != ALLOWED_5C_MINUTE:
        raise Scope5CRejected("minute_out_of_5c_scope", s.current_time)
    if s.social.chats:
        raise Scope5CRejected("active_chat_out_of_5c_scope", sorted(s.social.chats))

    paid_actors = sorted(a for a, r in requests.items() if r.body is not None)
    if tuple(paid_actors) != ALLOWED_5C_ACTORS:
        raise Scope5CRejected("actors_out_of_5c_scope", paid_actors)
    if sorted(contexts) != list(ALLOWED_5C_ACTORS):
        # All contexts in this 2105 batch should match the two active actors
        raise Scope5CRejected("context_actors_mismatch", sorted(contexts))
    if not mutual(s, "A01", "A02"):
        raise Scope5CRejected("a01_a02_not_mutually_visible")
    if (
        s.position("A01").location_id != ALLOWED_5C_ROOM
        or s.position("A02").location_id != ALLOWED_5C_ROOM
    ):
        raise Scope5CRejected(
            "room_out_of_5c_scope",
            {a: s.position(a).location_id for a in ALLOWED_5C_ACTORS},
        )
    if mutual(s, "A01", "A03") or mutual(s, "A02", "A03"):
        raise Scope5CRejected("a03_unexpectedly_visible")

    reply_minutes = day.e._config.simulation.social.reply_minutes
    per_actor = {}
    batch_wire_sha256 = {}
    batch_quotes = {}

    for a in ALLOWED_5C_ACTORS:
        c = contexts[a]
        r = requests[a]
        b = (batches or {}).get(a)
        if c.actor_id != a or c.minute != s.current_time or r.body is None:
            raise Scope5CRejected("actor_context_or_request_mismatch", a)
        if c.observation.room != ALLOWED_5C_ROOM:
            raise Scope5CRejected("observation_room_mismatch", a)

        if verify_old_gate:
            _check_old_5b_gate_still_rejects(day, s, a, c, r, b)

        wire_bytes = compact(r.body).encode("utf-8")
        wire_sha = sha256(wire_bytes).hexdigest()
        zero_byte_diff = None
        if expected_raw_wire_bytes is not None:
            if a not in expected_raw_wire_bytes:
                raise Scope5CRejected("missing_expected_raw_bytes", a)
            if wire_bytes != expected_raw_wire_bytes[a]:
                raise Scope5CRejected("request_body_modified_bytes_differ", a)
            zero_byte_diff = True

        data = _verify_wire_envelope(r)
        decoded, by_pick, binding_rows = _verify_bijective_menu_mapping(c, r, data)

        refs = targets(c)
        visible_peers = sorted(refs[p.ref] for p in c.observation.peers)
        expected_other = "A02" if a == "A01" else "A01"
        if visible_peers != [expected_other]:
            raise Scope5CRejected("visible_peers_mismatch", {a: visible_peers})

        whisper_records = _verify_whisper_intent_options(
            s, a, c, decoded, by_pick, visible_peers, reply_minutes, batch=b
        )
        if len(whisper_records) != 1 or whisper_records[0]["target"] != expected_other:
            raise Scope5CRejected("unexpected_whisper_cardinality_or_target", a)

        provenance = _verify_payload_provenance_and_privacy(
            day, s, a, c, data, decoded, visible_peers
        )

        q = estimate(r.body)
        require(q["estimated_cost"] == 4 * len(wire_bytes) + 4096)
        batch_wire_sha256[a] = wire_sha
        batch_quotes[a] = q

        active_by_peer = {
            peer: actions.classify_active_options(decoded, peer)
            for peer in ACTORS
            if peer != a
        }

        per_actor[a] = {
            "actor": a,
            "minute": c.minute,
            "room": c.observation.room,
            "reasons": list(c.reasons),
            "visible_peers": visible_peers,
            "logical": r.logical,
            "context": r.context,
            "execution": r.execution,
            "wire_sha256": wire_sha,
            "wire_bytes": len(wire_bytes),
            "quote": q,
            "zero_byte_diff_vs_old_raw": zero_byte_diff,
            "old_5b_gate_still_rejects": verify_old_gate,
            "menu_count": len(decoded),
            "decoded": decoded,
            "binding_rows": binding_rows,
            "whisper_options": whisper_records,
            "active_options_by_peer": active_by_peer,
            "provenance_audit": provenance,
            "option_kinds": sorted(data["options"]),
        }

    batch_signature = digest(
        [
            PROTOCOL_5C_VERSION,
            ALLOWED_5C_MINUTE,
            [
                [
                    a,
                    per_actor[a]["logical"],
                    per_actor[a]["context"],
                    per_actor[a]["execution"],
                    per_actor[a]["wire_sha256"],
                    per_actor[a]["menu_count"],
                ]
                for a in ALLOWED_5C_ACTORS
            ],
        ]
    )

    return {
        "protocol_version": PROTOCOL_5C_VERSION,
        "scope_allowed": True,
        "minute": ALLOWED_5C_MINUTE,
        "actors": list(ALLOWED_5C_ACTORS),
        "room": ALLOWED_5C_ROOM,
        "batch_signature": batch_signature,
        "wire_sha256": batch_wire_sha256,
        "quotes": batch_quotes,
        "batch_estimated_cost_microyuan": sum(
            q["estimated_cost"] for q in batch_quotes.values()
        ),
        "whisper_minimal_schema": dict(WHISPER_MINIMAL_WIRE_SCHEMA),
        "per_actor": per_actor,
    }


def check_independent_2105_anchors(validation, a02_farewell_audit):
    """Independently compare observed 2105 menus/bytes/reserves/farewell against Section 3 table."""
    checks = {}
    for a in ALLOWED_5C_ACTORS:
        ref = INDEPENDENT_2105_REFERENCE[a]
        pa = validation["per_actor"][a]
        dec = pa["decoded"]
        target_counts = {}
        for tgt, req_map in ref["required_targets"].items():
            obs_map = {}
            for ch in req_map:
                obs_map[ch] = sum(
                    1 for d in dec.values() if d["choice"] == ch and d["target"] == tgt
                )
            target_counts[tgt] = {
                "observed": obs_map,
                "expected": dict(req_map),
                "matched": obs_map == req_map,
            }
        checks[a] = {
            "menu_count_observed": pa["menu_count"],
            "menu_count_expected": ref["menu_count"],
            "menu_count_match": pa["menu_count"] == ref["menu_count"],
            "wire_bytes_observed": pa["wire_bytes"],
            "wire_bytes_expected": ref["wire_bytes"],
            "wire_bytes_match": pa["wire_bytes"] == ref["wire_bytes"],
            "estimated_cost_observed": pa["quote"]["estimated_cost"],
            "estimated_cost_expected": ref["estimated_cost"],
            "estimated_cost_match": pa["quote"]["estimated_cost"]
            == ref["estimated_cost"],
            "zero_byte_diff": pa["zero_byte_diff_vs_old_raw"] is True,
            "whisper_count_is_1": len(pa["whisper_options"]) == 1,
            "whisper_target_is_visible_other": (
                len(pa["whisper_options"]) == 1
                and pa["whisper_options"][0]["target"]
                == ("A02" if a == "A01" else "A01")
            ),
            "target_counts": target_counts,
        }
        if a == "A02":
            seek_a03 = [
                d
                for d in dec.values()
                if d["choice"] == "seek" and d["target"] == "A03"
            ]
            knock_a03 = [
                d
                for d in dec.values()
                if d["choice"] == "knock" and d["target"] == "A03"
            ]
            checks[a]["seek_a03_room"] = seek_a03[0]["room"] if seek_a03 else None
            checks[a]["seek_a03_room_match"] = (
                len(seek_a03) == 1
                and seek_a03[0]["room"] == ref["seek_a03_expected_room"]
            )
            checks[a]["knock_a03_room"] = knock_a03[0]["room"] if knock_a03 else None
            checks[a]["knock_a03_room_match"] = (
                len(knock_a03) == 1
                and knock_a03[0]["room"] == ref["knock_a03_expected_room"]
            )
            checks[a]["farewell_1300_in_episodes"] = bool(
                a02_farewell_audit and a02_farewell_audit.get("in_final_episodes")
            )
            checks[a]["farewell_age_min_observed"] = (
                a02_farewell_audit.get("request_age_min_at_t")
                if a02_farewell_audit
                else None
            )
            checks[a]["farewell_age_805_match"] = (
                a02_farewell_audit is not None
                and a02_farewell_audit.get("request_age_min_at_t")
                == ref["farewell_age_min"]
            )
            checks[a]["people_field_absent_match"] = (
                pa["provenance_audit"]["people_field_present"]
                is ref["people_field_present"]
            )

    batch_cost_match = (
        validation["batch_estimated_cost_microyuan"]
        == INDEPENDENT_2105_REFERENCE["batch_estimated_cost"]
    )
    all_matched = (
        batch_cost_match
        and all(
            checks[a]["menu_count_match"]
            and checks[a]["wire_bytes_match"]
            and checks[a]["estimated_cost_match"]
            and checks[a]["zero_byte_diff"]
            and checks[a]["whisper_count_is_1"]
            and checks[a]["whisper_target_is_visible_other"]
            and all(tc["matched"] for tc in checks[a]["target_counts"].values())
            for a in ALLOWED_5C_ACTORS
        )
        and checks["A02"]["seek_a03_room_match"]
        and checks["A02"]["knock_a03_room_match"]
        and checks["A02"]["farewell_1300_in_episodes"]
        and checks["A02"]["farewell_age_805_match"]
        and checks["A02"]["people_field_absent_match"]
    )
    return {
        "all_anchors_matched": all_matched,
        "batch_estimated_cost_observed": validation["batch_estimated_cost_microyuan"],
        "batch_estimated_cost_expected": INDEPENDENT_2105_REFERENCE[
            "batch_estimated_cost"
        ],
        "batch_estimated_cost_match": batch_cost_match,
        "per_actor": checks,
        "note": "Independent comparison only; reference numbers are never hardcoded into generation logic. Talk and whisper have independent cooldown checks in eden.social.Batch.contacts.",
    }
