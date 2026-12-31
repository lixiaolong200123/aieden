"""Code-grounded action taxonomy, active contact bindings, and exclusion rules for 5A."""

from eden.p34a2_route import FACE, REMOTE
from eden.p34a_route import LOCAL, SOCIAL
from eden.pilot import require
from eden.social import CONTACT, RESPONSES

# Direct face-to-face active contact initiation (requires peer binding, public scope only).
ACTIVE_DIRECT_INVITATION = frozenset({"talk", "invite"})
# Remote active seeking / door-knock initiation (requires peer binding).
ACTIVE_REMOTE_SEEK = frozenset({"seek", "knock"})
# All allowed active contact initiation choices in 5A primary endpoint.
ACTIVE_CONTACT = ACTIVE_DIRECT_INVITATION | ACTIVE_REMOTE_SEEK
# Private/out-of-scope contact option (triggers scope_truncated before any dispatch).
PRIVATE_CONTACT_EXCLUDED = frozenset({"whisper"})
# Joining an already-open public chat (tracked separately; not fresh active initiation).
JOIN_EXISTING_CHAT = frozenset({"join"})

# Explicitly excluded from active contact initiation:
EXCLUDED_ORDINARY_LOCAL = frozenset(LOCAL)
EXCLUDED_PASSIVE_RESPONSES = frozenset(RESPONSES) | frozenset(
    {"allow", "enter", "revoke", "leave", "visit_stay", "withdraw"}
)
EXCLUDED_IN_CHAT_ACTIONS = frozenset(
    {"say", "bye", "pass", "share", "relay", "stay", "exit"}
)
EXCLUDED_APPOINTMENT_EXEC = frozenset({"go", "cancel", "skip", "defer"})


def verify_taxonomy():
    """Verify 5A action taxonomy covers 100% of engine LOCAL | SOCIAL choices with no overlap."""
    require(CONTACT == (ACTIVE_CONTACT | PRIVATE_CONTACT_EXCLUDED | JOIN_EXISTING_CHAT))
    require(
        FACE
        == (ACTIVE_DIRECT_INVITATION | PRIVATE_CONTACT_EXCLUDED | JOIN_EXISTING_CHAT)
    )
    require(REMOTE == ACTIVE_REMOTE_SEEK)
    all_social_classified = (
        ACTIVE_CONTACT
        | PRIVATE_CONTACT_EXCLUDED
        | JOIN_EXISTING_CHAT
        | EXCLUDED_PASSIVE_RESPONSES
        | EXCLUDED_IN_CHAT_ACTIONS
        | EXCLUDED_APPOINTMENT_EXEC
    )
    require(all_social_classified == SOCIAL)
    require(not (ACTIVE_CONTACT & EXCLUDED_ORDINARY_LOCAL))
    require(not (ACTIVE_CONTACT & EXCLUDED_PASSIVE_RESPONSES))
    require(not (ACTIVE_CONTACT & EXCLUDED_IN_CHAT_ACTIONS))
    require(not (ACTIVE_CONTACT & EXCLUDED_APPOINTMENT_EXEC))
    return {
        "source_symbols": {
            "eden.social.CONTACT": sorted(CONTACT),
            "eden.social.RESPONSES": sorted(RESPONSES),
            "eden.p34a_route.LOCAL": sorted(LOCAL),
            "eden.p34a_route.SOCIAL": sorted(SOCIAL),
            "eden.p34a2_route.FACE": sorted(FACE),
            "eden.p34a2_route.REMOTE": sorted(REMOTE),
        },
        "primary_endpoint_active_contact": {
            "direct_invitation": sorted(ACTIVE_DIRECT_INVITATION),
            "remote_seek": sorted(ACTIVE_REMOTE_SEEK),
            "all": sorted(ACTIVE_CONTACT),
            "requires_peer_binding": True,
            "requires_final_audited_model_menu": True,
        },
        "tracked_separately_not_active_initiation": {
            "join_existing_public_chat": sorted(JOIN_EXISTING_CHAT),
            "private_out_of_scope_blocked": sorted(PRIVATE_CONTACT_EXCLUDED),
        },
        "excluded_non_active": {
            "ordinary_local": sorted(EXCLUDED_ORDINARY_LOCAL),
            "passive_responses_and_visits": sorted(EXCLUDED_PASSIVE_RESPONSES),
            "in_chat_turns": sorted(EXCLUDED_IN_CHAT_ACTIONS),
            "appointment_execution": sorted(EXCLUDED_APPOINTMENT_EXEC),
            "non_menu_facts": [
                "ordinary_movement_without_seek",
                "room_co_presence_alone",
                "peer_mention_in_episodes_or_people",
                "local_or_rule_routed_decision",
            ],
        },
    }


def classify_active_options(decoded_menu, target_actor):
    """Return active contact options in a decoded final model menu bound to `target_actor`."""
    direct = []
    remote = []
    join_opts = []
    passive = []
    for n in sorted(decoded_menu):
        info = decoded_menu[n]
        if info.get("target") != target_actor:
            continue
        ch = info["choice"]
        if ch in ACTIVE_DIRECT_INVITATION:
            direct.append(
                {
                    "pick": n,
                    "choice": ch,
                    "room": info.get("room"),
                    "activity": info.get("activity"),
                }
            )
        elif ch in ACTIVE_REMOTE_SEEK:
            remote.append(
                {
                    "pick": n,
                    "choice": ch,
                    "room": info.get("room"),
                    "activity": info.get("activity"),
                }
            )
        elif ch in JOIN_EXISTING_CHAT:
            join_opts.append({"pick": n, "choice": ch, "request": info.get("request")})
        elif ch in EXCLUDED_PASSIVE_RESPONSES:
            passive.append({"pick": n, "choice": ch})
    return {
        "direct_invitation_options": direct,
        "remote_seek_options": remote,
        "active_option_count": len(direct) + len(remote),
        "has_direct_invitation": bool(direct),
        "has_remote_seek": bool(remote),
        "has_active_opportunity": bool(direct or remote),
        "join_options": join_opts,
        "passive_response_options": passive,
    }
