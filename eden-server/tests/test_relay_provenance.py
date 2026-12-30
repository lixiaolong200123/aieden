"""End-to-end and artificial-injection provenance tests for relay isolation."""

import json
from contextlib import nullcontext
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from eden import social
from eden.core import Conflict
from eden.decisions import reference
from eden.memory import MemoryRetriever, MemoryStore, local
from eden.p34b1.parallel import installed
from eden.social import verify_relay_source
from test_social import A, B, C, option, rows, setup
from test_world import save


def _draft_view(e):
    s = e.state
    return NS(s=s, audit=(), memory=MemoryStore(e.store, s))


def _private_entries(e, kind=None):
    items = e.store.private_history(e.state.run_id)
    if kind is not None:
        items = [x for x in items if x["kind"] == kind]
    return items


@pytest.mark.parametrize("use_parallel", [False, True])
def test_whisper_to_public_excluded_but_memory_retained(cfg, use_parallel):
    """Whisper A->B then B->C public: B retains whisper privately; no relay option; C/bystanders never see it."""
    marker = "SYN_WHISPER_TO_PUB"
    b_menus = []
    c_contexts = []

    def policy(c):
        a, t = c.actor_id, c.minute
        if a == A and t == 421:
            return option(c, "whisper", B)
        if a == B and t == 422:
            return "accept"
        if a == A and t == 423:
            return "say"
        if a == B and t == 424:
            return "bye"
        if a == B and t == 425:
            return option(c, "talk", C)
        if a == C and t == 426:
            return "accept"
        if a == B and t == 427:
            b_menus.append(
                [(o.option_id, o.choice, o.content, o.origin) for o in c.options]
            )
            return "say"
        if a == C and t == 428:
            return "bye"

    ctx = installed() if use_parallel else nullcontext()
    with ctx:
        e = setup(cfg, policy, (A, B, C), (421, 425))
        base_decide = e.decider.decide

        def wrapped(c):
            if c.actor_id == C:
                c_contexts.append(c.model_dump())
            ans = base_decide(c)
            if c.actor_id == A and c.minute == 423:
                ans["text"] = marker
            return ans

        e.decider.decide = wrapped
        e.execute("advance", target=429)

    assert len(b_menus) == 1
    choices = [x[1] for x in b_menus[0]]
    assert "relay" not in choices
    assert {"exit", "pass", "say", "bye"} <= set(choices)
    # Option IDs remain contiguous without index holes.
    assert [x[0].rsplit("/", 1)[1] for x in b_menus[0]] == [
        str(i) for i in range(len(b_menus[0]))
    ]
    # B retains private whisper memory via MemoryStore.recent, MemoryRetriever.retrieve, and Engine.recall.
    store = MemoryStore(e.store, e.state)
    b_recent = store.recent(B, e.state.current_time)
    whisper_hits = [
        (seq, v)
        for seq, v in b_recent
        if v["kind"] == "heard" and v["channel"] == "whisper" and v["content"] == marker
    ]
    assert len(whisper_hits) == 1
    assert any(
        v["kind"] == "heard" and v["channel"] == "whisper" and v["content"] == marker
        for v in e.recall(B, reference(B, A))
    )
    retrieved = MemoryRetriever(store).retrieve(B, e.state.current_time)
    assert any(
        v.get("content") == marker
        or any(line[3] == marker for line in v.get("earlier", []))
        for v in retrieved
    )
    # C and public views never receive the whisper content.
    assert not any(
        v.get("content") == marker
        for _, v in store.recent(C, e.state.current_time, limit=50)
    )
    assert marker not in json.dumps(c_contexts, ensure_ascii=False)
    assert all(
        json.loads(x["body"])["form"] != "relay"
        for x in _private_entries(e, "utterance")
    )


@pytest.mark.parametrize("target_second", [A, C])
def test_whisper_to_whisper_also_forbidden(cfg, target_second):
    """Whisper A->B then whisper B->A (same peer) or B->C: whisper still excluded from relay, whisper chat works."""
    marker = f"SYN_WHISPER_TO_WHISPER_{target_second}"
    b_second_options = []

    def policy(c):
        a, t = c.actor_id, c.minute
        if a == A and t == 421:
            return option(c, "whisper", B)
        if a == B and t == 422:
            return "accept"
        if a == A and t == 423:
            return "say"
        if a == B and t == 424:
            return "bye"
        if a == B and t == 425:
            return option(c, "whisper", target_second)
        if a == target_second and t == 426:
            return "accept"
        if a == B and t == 427:
            b_second_options.append([o.choice for o in c.options])
            return "say"
        if a == target_second and t == 428:
            return "bye"

    e = setup(cfg, policy, (A, B, C), (421, 425))
    base_decide = e.decider.decide

    def wrapped(c):
        ans = base_decide(c)
        if c.actor_id == A and c.minute == 423:
            ans["text"] = marker
        return ans

    e.decider.decide = wrapped
    e.execute("advance", target=429)

    assert len(b_second_options) == 1
    assert "relay" not in b_second_options[0]
    assert {"exit", "pass", "say", "bye"} <= set(b_second_options[0])
    # Second private conversation still spoke and was heard normally.
    utts = rows(e, "utterance")
    assert len(utts) == 4 and all(u["private"] for _, _, u in utts)


def test_public_bystander_and_multihop_public_chain(cfg):
    """Public A->B (C bystander), C relays to A (hop 2), A relays to B (hop 3): every hop allowed and traceable."""
    marker = "SYN_PUB_MULTIHOP"

    def policy(c):
        a, t = c.actor_id, c.minute
        if a == A and t == 421:
            return option(c, "talk", B)
        if a == B and t == 422:
            return "accept"
        if a == A and t == 423:
            return "say"
        if a == B and t == 424:
            return "bye"
        if a == C and t == 425:
            return option(c, "talk", A)
        if a == A and t == 426:
            return "accept"
        if a == C and t == 427:
            # C was bystander at 423; pick relay matching marker.
            return next(
                o for o in c.options if o.choice == "relay" and o.content == marker
            )
        if a == A and t == 428:
            # A heard C's reported relay at 427; A relays it back!
            return next(
                o for o in c.options if o.choice == "relay" and o.content == marker
            )
        if a == C and t == 429:
            return "bye"

    e = setup(cfg, policy, (A, B, C), (421, 425), duration=4)
    # Keep residents free to read in LIVING_ROOM after minute 425.
    orig_plan = e.planner.plan_day

    def two_reads(m):
        p = orig_plan(m)
        p.items.insert(
            1,
            p.items[0].model_copy(
                update={"earliest": 425, "duration": 60, "latest": 600}
            ),
        )
        return p

    e.planner.plan_day = two_reads
    e.execute("create")
    e.execute("social", actors=[A, B, C])
    base_decide = e.decider.decide

    def wrapped(c):
        ans = base_decide(c)
        if c.actor_id == A and c.minute == 423:
            ans["text"] = marker
        return ans

    e.decider.decide = wrapped
    e.execute("advance", target=430)

    utts = _private_entries(e, "utterance")
    forms = [(x["minute"], x["owner_id"], json.loads(x["body"])["form"]) for x in utts]
    assert (423, A, "say") in forms
    assert (427, C, "relay") in forms
    assert (428, A, "relay") in forms

    # Verify B's heard from minute 428 (3-hop public chain: A->C(bystander)->A(relay)->B(bystander/heard)).
    dv = _draft_view(e)
    b_428 = [
        (seq, v)
        for seq, v in dv.memory.recent(B, 429, limit=20)
        if v["kind"] == "heard" and v["minute"] == 428 and v["content"] == marker
    ]
    assert len(b_428) == 1
    seq, view = b_428[0]
    assert view["knowledge"] == "reported" and view["role"] == "bystander"
    res = verify_relay_source(dv, B, seq, view)
    assert res.allowed and not res.corrupt and res.hops == 3
    root_utt = next(x["ordinal"] for x in utts if x["minute"] == 423)
    assert res.root_utterance == root_utt


def test_mixed_memory_identical_text_keeps_only_public_source(cfg):
    """Same actor has BOTH whisper heard and public heard with IDENTICAL text: only public source offered & bound."""
    shared_text = "SYN_IDENTICAL_TEXT"
    offered_relays = []

    def policy(c):
        a, t = c.actor_id, c.minute
        # Chat 1: A whispers shared_text to B
        if a == A and t == 421:
            return option(c, "whisper", B)
        if a == B and t == 422:
            return "accept"
        if a == A and t == 423:
            return "say"
        if a == B and t == 424:
            return "bye"
        # Chat 2: A talks publicly shared_text to B
        if a == A and t == 425:
            return option(c, "talk", B)
        if a == B and t == 426:
            return "accept"
        if a == A and t == 427:
            return "say"
        if a == B and t == 428:
            return "bye"
        # Chat 3: B talks publicly to C and relays shared_text
        if a == B and t == 429:
            return option(c, "talk", C)
        if a == C and t == 430:
            return "accept"
        if a == B and t == 431:
            relays = [o for o in c.options if o.choice == "relay"]
            offered_relays.extend(relays)
            return next(o for o in relays if o.content == shared_text)
        if a == C and t == 432:
            return "bye"

    e = setup(cfg, policy, (A, B, C), (421, 425, 429))
    base_decide = e.decider.decide

    def wrapped(c):
        ans = base_decide(c)
        if c.actor_id == A and c.minute in (423, 427):
            ans["text"] = shared_text
        return ans

    e.decider.decide = wrapped
    e.execute("advance", target=433)

    # B must retain BOTH whisper(423) and public(427) memories with identical content.
    store = MemoryStore(e.store, e.state)
    b_heard = [
        (seq, v)
        for seq, v in store.recent(B, 433, limit=20)
        if v["kind"] == "heard" and v["content"] == shared_text
    ]
    assert {v["channel"] for _, v in b_heard} == {"whisper", "public"}
    pub_seq, pub_view = next((s, v) for s, v in b_heard if v["channel"] == "public")
    _priv_seq, priv_view = next((s, v) for s, v in b_heard if v["channel"] == "whisper")

    # Exactly ONE relay option for shared_text was offered, with origin matching the PUBLIC record only!
    matching = [o for o in offered_relays if o.content == shared_text]
    assert len(matching) == 1
    expected_pub_origin = reference(
        B, (pub_view["episode"], pub_view["minute"], pub_view["peer"])
    )
    priv_origin = reference(
        B, (priv_view["episode"], priv_view["minute"], priv_view["peer"])
    )
    assert matching[0].origin == expected_pub_origin
    assert matching[0].origin != priv_origin

    # The actual relay utterance at minute 431 is bound strictly to pub_seq (not priv_seq).
    relay_utts = [
        json.loads(x["body"])
        for x in _private_entries(e, "utterance")
        if x["minute"] == 431
    ]
    assert len(relay_utts) == 1
    assert relay_utts[0]["form"] == "relay" and relay_utts[0]["source"] == pub_seq


def test_full_recent_window_does_not_backfill_older_public_heard(cfg):
    """[ARTIFICIAL_INJECTION] When recent(limit=8) is full of whispers, older public heard at index 9 is NOT backfilled."""
    e = setup(cfg, lambda c: None, (A, B, C), (421,))
    e.execute("advance", target=421)
    s = e.state
    run_id = s.run_id
    seq = s.audit_sequence

    def insert(owner, minute, kind, body):
        nonlocal seq
        seq += 1
        with e.store.connect() as db:
            db.execute(
                "INSERT INTO private_log VALUES(?,?,?,?,?,?,?)",
                (
                    run_id,
                    seq,
                    owner,
                    minute,
                    kind,
                    s.event_sequence,
                    json.dumps(body, ensure_ascii=False),
                ),
            )
        return seq

    # 1 older authentic public utterance + heard for B (will be pushed past recent limit=8).
    pub_utt = insert(
        A,
        410,
        "utterance",
        {
            "key": "pub_old",
            "private": False,
            "target": B,
            "turn": 1,
            "receivers": [B],
            "form": "say",
            "content": "SYN_OLD_PUBLIC",
            "source": None,
        },
    )
    insert(
        B,
        410,
        "episode",
        {
            "key": "pub_old",
            "source": pub_utt,
            "view": {
                "episode": local(B, "pub_old"),
                "minute": 410,
                "kind": "heard",
                "role": "listener",
                "peer": reference(B, A),
                "peer_role": "speaker",
                "knowledge": "direct",
                "channel": "public",
                "content": "SYN_OLD_PUBLIC",
                "statement": f"{reference(B, A)} 说 SYN_OLD_PUBLIC",
            },
        },
    )
    # 8 newer authentic whisper utterances + heard episodes filling B's recent(limit=8) window.
    for i in range(8):
        key = f"wh_{i}"
        w_utt = insert(
            A,
            411 + i,
            "utterance",
            {
                "key": key,
                "private": True,
                "target": B,
                "turn": 1,
                "receivers": [B],
                "form": "say",
                "content": f"SYN_W_{i}",
                "source": None,
            },
        )
        insert(
            B,
            411 + i,
            "episode",
            {
                "key": key,
                "source": w_utt,
                "view": {
                    "episode": local(B, key),
                    "minute": 411 + i,
                    "kind": "heard",
                    "role": "listener",
                    "peer": reference(B, A),
                    "peer_role": "speaker",
                    "knowledge": "direct",
                    "channel": "whisper",
                    "content": f"SYN_W_{i}",
                    "statement": f"{reference(B, A)} 说 SYN_W_{i}",
                },
            },
        )

    s.audit_sequence = seq
    store = MemoryStore(e.store, s)
    assert len(store.recent(B, 421)) == 8
    assert all(v["channel"] == "whisper" for _, v in store.recent(B, 421))

    menu_items = []
    batch = NS(
        t=421,
        s=s,
        d=NS(s=s, audit=(), memory=store),
        relay_diagnostics={B: []},
        offer=lambda a, k, target=None, **f: menu_items.append((a, k, target, f)),
    )
    chat = NS(key="pub_now", members=[B, C], speaker=B, private=False)
    social.Batch.chat_options(batch, B, chat)
    # Zero relay options (no backfilling of pub_old at position 9!), all non-relay options intact.
    assert not any(k == "relay" for _, k, _, _ in menu_items)
    assert [k for _, k, _, _ in menu_items][:6] == [
        "exit",
        "pass",
        "say",
        "say",
        "say",
        "bye",
    ]
    assert all(k == "share" for _, k, _, _ in menu_items[6:])
    assert len(batch.relay_diagnostics[B]) == 8
    assert all(
        reason == "private_channel" and not corrupt
        for _, reason, corrupt in batch.relay_diagnostics[B]
    )


def test_indirect_whisper_multihop_and_corrupt_injections(cfg):
    """[ARTIFICIAL_INJECTION] Multi-hop whisper ancestor (2-hop & 3-hop) and corrupt/forged provenance chains all fail."""
    e = setup(cfg, lambda c: None, (A, B, C), (421,))
    e.execute("advance", target=421)
    s = e.state
    run_id = s.run_id
    seq = s.audit_sequence

    def insert(owner, minute, kind, body):
        nonlocal seq
        seq += 1
        with e.store.connect() as db:
            db.execute(
                "INSERT INTO private_log VALUES(?,?,?,?,?,?,?)",
                (
                    run_id,
                    seq,
                    owner,
                    minute,
                    kind,
                    s.event_sequence,
                    json.dumps(body, ensure_ascii=False),
                ),
            )
        return seq

    # Base whisper A -> B
    w_utt = insert(
        A,
        410,
        "utterance",
        {
            "key": "w1",
            "private": True,
            "target": B,
            "turn": 1,
            "receivers": [B],
            "form": "say",
            "content": "SYN_SECRET",
            "source": None,
        },
    )
    b_w_ep = insert(
        B,
        410,
        "episode",
        {
            "key": "w1",
            "source": w_utt,
            "view": {
                "episode": local(B, "w1"),
                "minute": 410,
                "kind": "heard",
                "role": "listener",
                "peer": reference(B, A),
                "peer_role": "speaker",
                "knowledge": "direct",
                "channel": "whisper",
                "content": "SYN_SECRET",
                "statement": f"{reference(B, A)} 说 SYN_SECRET",
            },
        },
    )
    # Artificially injected public relay B -> C (hop 2)
    pub_relay_1 = insert(
        B,
        411,
        "utterance",
        {
            "key": "p2",
            "private": False,
            "target": C,
            "turn": 1,
            "receivers": [C],
            "form": "relay",
            "content": "SYN_SECRET",
            "source": b_w_ep,
        },
    )
    c_ep = insert(
        C,
        411,
        "episode",
        {
            "key": "p2",
            "source": pub_relay_1,
            "view": {
                "episode": local(C, "p2"),
                "minute": 411,
                "kind": "heard",
                "role": "listener",
                "peer": reference(C, B),
                "peer_role": "speaker",
                "knowledge": "reported",
                "channel": "public",
                "content": "SYN_SECRET",
                "statement": f"{reference(C, B)} 说 SYN_SECRET",
            },
        },
    )
    # Artificially injected 3-hop public relay C -> A (hop 3)
    pub_relay_2 = insert(
        C,
        412,
        "utterance",
        {
            "key": "p3",
            "private": False,
            "target": A,
            "turn": 1,
            "receivers": [A],
            "form": "relay",
            "content": "SYN_SECRET",
            "source": c_ep,
        },
    )
    a_3hop_ep = insert(
        A,
        412,
        "episode",
        {
            "key": "p3",
            "source": pub_relay_2,
            "view": {
                "episode": local(A, "p3"),
                "minute": 412,
                "kind": "heard",
                "role": "listener",
                "peer": reference(A, C),
                "peer_role": "speaker",
                "knowledge": "reported",
                "channel": "public",
                "content": "SYN_SECRET",
                "statement": f"{reference(A, C)} 说 SYN_SECRET",
            },
        },
    )
    # Artificially injected forged "direct" knowledge on a relay utterance
    forged_direct = insert(
        C,
        411,
        "episode",
        {
            "key": "p2",
            "source": pub_relay_1,
            "view": {
                "episode": local(C, "p2"),
                "minute": 411,
                "kind": "heard",
                "role": "listener",
                "peer": reference(C, B),
                "peer_role": "speaker",
                "knowledge": "direct",
                "channel": "public",
                "content": "SYN_SECRET",
                "statement": f"{reference(C, B)} 说 SYN_SECRET",
            },
        },
    )
    # Artificially injected forged "public" channel on a private utterance
    forged_public = insert(
        B,
        410,
        "episode",
        {
            "key": "w1",
            "source": w_utt,
            "view": {
                "episode": local(B, "w1"),
                "minute": 410,
                "kind": "heard",
                "role": "listener",
                "peer": reference(B, A),
                "peer_role": "speaker",
                "knowledge": "direct",
                "channel": "public",
                "content": "SYN_SECRET",
                "statement": f"{reference(B, A)} 说 SYN_SECRET",
            },
        },
    )
    # Artificially injected dangling utterance ordinal
    dangling = insert(
        C,
        413,
        "episode",
        {
            "key": "p4",
            "source": 999999,
            "view": {
                "episode": local(C, "p4"),
                "minute": 413,
                "kind": "heard",
                "role": "listener",
                "peer": reference(C, B),
                "peer_role": "speaker",
                "knowledge": "direct",
                "channel": "public",
                "content": "SYN_GHOST",
            },
        },
    )
    # Artificially injected relay pointing to a share fact dict instead of an episode ordinal
    bad_share_relay = insert(
        B,
        414,
        "utterance",
        {
            "key": "p5",
            "private": False,
            "target": C,
            "turn": 1,
            "receivers": [C],
            "form": "relay",
            "content": "read",
            "source": {"minute": 410, "kind": "ACTIVITY_ENDED", "detail": "read"},
        },
    )
    c_bad_share = insert(
        C,
        414,
        "episode",
        {
            "key": "p5",
            "source": bad_share_relay,
            "view": {
                "episode": local(C, "p5"),
                "minute": 414,
                "kind": "heard",
                "role": "listener",
                "peer": reference(C, B),
                "peer_role": "speaker",
                "knowledge": "reported",
                "channel": "public",
                "content": "read",
            },
        },
    )
    # Artificially injected cycle (episode -> utterance -> higher/same episode ordinal)
    cyc_utt = insert(
        B,
        415,
        "utterance",
        {
            "key": "cyc",
            "private": False,
            "target": C,
            "turn": 1,
            "receivers": [C],
            "form": "relay",
            "content": "SYN_CYC",
            "source": seq + 2,  # points forward to cyc_ep itself!
        },
    )
    cyc_ep = insert(
        C,
        415,
        "episode",
        {
            "key": "cyc",
            "source": cyc_utt,
            "view": {
                "episode": local(C, "cyc"),
                "minute": 415,
                "kind": "heard",
                "role": "listener",
                "peer": reference(C, B),
                "peer_role": "speaker",
                "knowledge": "reported",
                "channel": "public",
                "content": "SYN_CYC",
            },
        },
    )

    s.audit_sequence = seq
    dv = NS(s=s, audit=(), memory=MemoryStore(e.store, s))

    # 2-hop indirect whisper rejected cleanly as private_ancestor
    r2 = verify_relay_source(dv, C, c_ep)
    assert (
        not r2.allowed
        and r2.reason == "private_ancestor"
        and not r2.corrupt
        and r2.hops == 2
    )
    # 3-hop indirect whisper rejected cleanly as private_ancestor
    r3 = verify_relay_source(dv, A, a_3hop_ep)
    assert (
        not r3.allowed
        and r3.reason == "private_ancestor"
        and not r3.corrupt
        and r3.hops == 3
    )
    # Forged direct flag on relay utterance -> corrupt
    rf_dir = verify_relay_source(dv, C, forged_direct)
    assert (
        not rf_dir.allowed
        and rf_dir.corrupt
        and rf_dir.reason == "knowledge_form_conflict"
    )
    # Forged public channel on whisper utterance -> corrupt
    rf_pub = verify_relay_source(dv, B, forged_public)
    assert (
        not rf_pub.allowed
        and rf_pub.corrupt
        and rf_pub.reason == "channel_private_conflict"
    )
    # Cross-owner lookup (A trying to use C's ordinal) -> corrupt
    r_owner = verify_relay_source(dv, A, c_ep)
    assert (
        not r_owner.allowed
        and r_owner.corrupt
        and r_owner.reason == "episode_owner_mismatch"
    )
    # Dangling utterance ordinal -> corrupt
    r_dang = verify_relay_source(dv, C, dangling)
    assert (
        not r_dang.allowed
        and r_dang.corrupt
        and r_dang.reason == "non_monotonic_ordinal"
    )
    # Relay pointing to share dict -> corrupt
    r_share = verify_relay_source(dv, C, c_bad_share)
    assert (
        not r_share.allowed
        and r_share.corrupt
        and r_share.reason == "invalid_relay_source"
    )
    # Cycle / forward ordinal -> corrupt
    r_cyc = verify_relay_source(dv, C, cyc_ep)
    assert (
        not r_cyc.allowed
        and r_cyc.corrupt
        and r_cyc.reason in ("cycle_detected", "non_monotonic_ordinal")
    )
    # Future ordinal beyond audit_sequence -> corrupt
    r_fut = verify_relay_source(dv, C, seq + 10)
    assert (
        not r_fut.allowed and r_fut.corrupt and r_fut.reason == "non_monotonic_ordinal"
    )


def test_ancestor_cutoff_and_rollback_isolation(cfg):
    """After restoring a snapshot, future public heard written on the parent run after cutoff is unreachable."""
    marker = "SYN_FUTURE_BRANCH"

    def policy(c):
        a, t = c.actor_id, c.minute
        if a == A and t == 421:
            return option(c, "talk", B)
        if a == B and t == 422:
            return "accept"
        if a == A and t == 423:
            return "say"
        if a == B and t == 424:
            return "bye"

    e = setup(cfg, policy, (A, B, C), (421,))
    base_decide = e.decider.decide

    def wrapped(c):
        ans = base_decide(c)
        if c.actor_id == A and c.minute == 423:
            ans["text"] = marker
        return ans

    e.decider.decide = wrapped
    e.execute("advance", target=422)
    snap = save(e)
    e.execute("advance", target=424)
    # On original run, B heard marker at 423 with some ordinal > snap cutoff.
    orig_store = MemoryStore(e.store, e.state)
    pub_seq, pub_view = next(
        (seq, v)
        for seq, v in orig_store.recent(B, 424)
        if v["kind"] == "heard" and v["content"] == marker
    )
    assert verify_relay_source(_draft_view(e), B, pub_seq, pub_view).allowed

    # Restore to 422 (new run_id, parent_snapshot = snap, cutoff < pub_seq).
    e.execute("restore", snapshot_id=snap)
    dv_restored = _draft_view(e)
    # Attempting to verify or look up pub_seq from parent's future MUST fail!
    assert dv_restored.memory.entry(pub_seq) is None
    res = verify_relay_source(dv_restored, B, pub_seq)
    assert not res.allowed and res.corrupt


def test_pending_uncommitted_records_handled_correctly(cfg):
    """Uncommitted pending public heard with matching audit utterance passes; incomplete pending fails."""
    e = setup(cfg, lambda c: None, (A, B, C), (421,))
    e.execute("advance", target=421)
    s = e.state
    store = MemoryStore(e.store, s)
    cutoff = store.cutoff
    utt_seq = cutoff + 1
    ep_seq = cutoff + 2
    s.audit_sequence = ep_seq

    utt_body = json.dumps(
        {
            "key": "pend_pub",
            "private": False,
            "target": B,
            "turn": 1,
            "receivers": [B],
            "form": "say",
            "content": "SYN_PENDING",
            "source": None,
        },
        ensure_ascii=False,
    )
    ep_view = {
        "episode": local(B, "pend_pub"),
        "minute": 421,
        "kind": "heard",
        "role": "listener",
        "peer": reference(B, A),
        "peer_role": "speaker",
        "knowledge": "direct",
        "channel": "public",
        "content": "SYN_PENDING",
        "statement": f"{reference(B, A)} 说 SYN_PENDING",
    }
    ep_body = json.dumps(
        {"key": "pend_pub", "source": utt_seq, "view": ep_view}, ensure_ascii=False
    )
    full_audit = [
        (s.run_id, utt_seq, A, 421, "utterance", s.event_sequence, utt_body),
        (s.run_id, ep_seq, B, 421, "episode", s.event_sequence, ep_body),
    ]
    # Complete pending audit -> allowed for engine (minute <= t), rejected under 4D strict_past!
    ok = verify_relay_source(
        NS(s=s, audit=full_audit, memory=store), B, ep_seq, ep_view
    )
    assert ok.allowed and not ok.corrupt and ok.root_utterance == utt_seq
    strict = verify_relay_source(
        NS(s=s, audit=full_audit, memory=store), B, ep_seq, ep_view, strict_past=True
    )
    assert not strict.allowed and strict.reason == "not_past_minute"
    # Incomplete pending (missing utterance in audit) -> rejected fail-closed!
    incomplete = verify_relay_source(
        NS(s=s, audit=[full_audit[1]], memory=store), B, ep_seq, ep_view
    )
    assert (
        not incomplete.allowed
        and incomplete.corrupt
        and incomplete.reason == "missing_utterance"
    )


@pytest.mark.parametrize(
    "tamper", ["swap_to_whisper", "wrong_target", "wrong_origin", "unbound"]
)
def test_speak_defensive_check_blocks_tampered_relay_before_commit(cfg, tamper):
    """[ARTIFICIAL_INJECTION] Tampering relay bindings before Batch.speak raises Conflict with zero utterance/commit."""

    def policy(c):
        a, t = c.actor_id, c.minute
        if a == A and t == 421:
            return option(c, "whisper", B)
        if a == B and t == 422:
            return "accept"
        if a == A and t == 423:
            return "say"
        if a == B and t == 424:
            return "bye"
        if a == A and t == 425:
            return option(c, "talk", B)
        if a == B and t == 426:
            return "accept"
        if a == A and t == 427:
            return "say"
        if a == B and t == 428:
            return "bye"
        if a == B and t == 429:
            return option(c, "talk", C)
        if a == C and t == 430:
            return "accept"
        if a == B and t == 431:
            return "relay"
        if a == C and t == 432:
            return "bye"

    e = setup(cfg, policy, (A, B, C), (421, 425, 429))
    e.execute("advance", target=430)
    before_state = e.state
    before_utts = len(_private_entries(e, "utterance"))
    priv_seq = next(
        seq
        for seq, v in MemoryStore(e.store, before_state).recent(B, 430, limit=20)
        if v["kind"] == "heard" and v["channel"] == "whisper"
    )
    orig_speak = social.Batch.speak

    def tampered_speak(batch, h, a, o):
        if o.choice == "relay":
            if tamper == "swap_to_whisper":
                batch.sources[o.option_id] = priv_seq
            elif tamper == "wrong_target":
                batch.bindings[o.option_id] = A
            elif tamper == "wrong_origin":
                o = o.model_copy(update={"origin": "forged_origin"})
            elif tamper == "unbound":
                batch.sources.pop(o.option_id, None)
        return orig_speak(batch, h, a, o)

    with patch.object(social.Batch, "speak", tampered_speak), pytest.raises(Conflict):
        e.execute("advance", target=431)

    # Atomic rollback: zero new utterances, zero state commit!
    assert e.state == before_state
    assert len(_private_entries(e, "utterance")) == before_utts
