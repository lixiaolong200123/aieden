"""4D-R acceptance tests: mixed-memory freeze, independent verification, fault injection, version gates."""

import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from eden.config import load as load_config
from eden.decisions import reference
from eden.engine import Engine
from eden.memory import MemoryStore, local
from eden.pilot import Conflict, offline
from eden.projection import digest

from tools.eden_dialogue_trial import (
    __main__ as cli,
)
from tools.eden_dialogue_trial import (
    audit,
    baseline,
    control,
    menu,
)
from tools.eden_dialogue_trial import branch as b


@pytest.fixture(autouse=True)
def isolated():
    with offline():
        yield


def _insert_synthetic_private_log(store, run_id, start_seq, event_seq, entries):
    seq = start_seq
    ids = {}
    with store.connect() as db:
        for tag, owner, minute, kind, body_fn in entries:
            seq += 1
            body = body_fn(ids)
            db.execute(
                "INSERT INTO private_log VALUES(?,?,?,?,?,?,?)",
                (
                    run_id,
                    seq,
                    owner,
                    minute,
                    kind,
                    event_seq,
                    json.dumps(body, ensure_ascii=False),
                ),
            )
            ids[tag] = seq
    return seq, ids


def test_independent_expected_relay_set_from_synthetic_events(tmp_path):
    """Derive expected relay set purely from synthetic event ground truth (no circular self-proof)."""
    cfg = load_config(control.root / "configs")
    cfg.database.path = str(tmp_path / "indep.sqlite3")
    e = Engine(cfg)
    e.execute("create")
    e.execute("social", actors=["A01", "A02", "A03"])
    s = e.state
    s.current_time = 500

    # Synthetic ground truth:
    # 1. pub_direct: A01 -> A02 public say ("SYN_PUB_1") -> ALLOWED
    # 2. priv_direct: A01 -> A02 whisper say ("SYN_PRIV_1") -> REJECTED (private)
    # 3. pub_2hop: A01 -> A03 public say ("SYN_PUB_2"), A03 -> A02 public relay -> ALLOWED
    # 4. priv_2hop [ARTIFICIAL_INJECTION]: A01 -> A03 whisper say ("SYN_PRIV_2"), A03 -> A02 public relay -> REJECTED
    end_seq, ids = _insert_synthetic_private_log(
        e.store,
        s.run_id,
        s.audit_sequence,
        s.event_sequence,
        [
            (
                "u1",
                "A01",
                490,
                "utterance",
                lambda _: {
                    "key": "k1",
                    "private": False,
                    "target": "A02",
                    "turn": 1,
                    "receivers": ["A02"],
                    "form": "say",
                    "content": "SYN_PUB_1",
                    "source": None,
                },
            ),
            (
                "h1",
                "A02",
                490,
                "episode",
                lambda d: {
                    "key": "k1",
                    "source": d["u1"],
                    "view": {
                        "episode": local("A02", "k1"),
                        "minute": 490,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A02", "A01"),
                        "peer_role": "speaker",
                        "knowledge": "direct",
                        "channel": "public",
                        "content": "SYN_PUB_1",
                    },
                },
            ),
            (
                "u2",
                "A01",
                491,
                "utterance",
                lambda _: {
                    "key": "k2",
                    "private": True,
                    "target": "A02",
                    "turn": 1,
                    "receivers": ["A02"],
                    "form": "say",
                    "content": "SYN_PRIV_1",
                    "source": None,
                },
            ),
            (
                "h2",
                "A02",
                491,
                "episode",
                lambda d: {
                    "key": "k2",
                    "source": d["u2"],
                    "view": {
                        "episode": local("A02", "k2"),
                        "minute": 491,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A02", "A01"),
                        "peer_role": "speaker",
                        "knowledge": "direct",
                        "channel": "whisper",
                        "content": "SYN_PRIV_1",
                    },
                },
            ),
            (
                "u3a",
                "A01",
                492,
                "utterance",
                lambda _: {
                    "key": "k3a",
                    "private": False,
                    "target": "A03",
                    "turn": 1,
                    "receivers": ["A03"],
                    "form": "say",
                    "content": "SYN_PUB_2",
                    "source": None,
                },
            ),
            (
                "h3a",
                "A03",
                492,
                "episode",
                lambda d: {
                    "key": "k3a",
                    "source": d["u3a"],
                    "view": {
                        "episode": local("A03", "k3a"),
                        "minute": 492,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A03", "A01"),
                        "peer_role": "speaker",
                        "knowledge": "direct",
                        "channel": "public",
                        "content": "SYN_PUB_2",
                    },
                },
            ),
            (
                "u3b",
                "A03",
                493,
                "utterance",
                lambda d: {
                    "key": "k3b",
                    "private": False,
                    "target": "A02",
                    "turn": 1,
                    "receivers": ["A02"],
                    "form": "relay",
                    "content": "SYN_PUB_2",
                    "source": d["h3a"],
                },
            ),
            (
                "h3b",
                "A02",
                493,
                "episode",
                lambda d: {
                    "key": "k3b",
                    "source": d["u3b"],
                    "view": {
                        "episode": local("A02", "k3b"),
                        "minute": 493,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A02", "A03"),
                        "peer_role": "speaker",
                        "knowledge": "reported",
                        "channel": "public",
                        "content": "SYN_PUB_2",
                    },
                },
            ),
            (
                "u4a",
                "A01",
                494,
                "utterance",
                lambda _: {
                    "key": "k4a",
                    "private": True,
                    "target": "A03",
                    "turn": 1,
                    "receivers": ["A03"],
                    "form": "say",
                    "content": "SYN_PRIV_2",
                    "source": None,
                },
            ),
            (
                "h4a",
                "A03",
                494,
                "episode",
                lambda d: {
                    "key": "k4a",
                    "source": d["u4a"],
                    "view": {
                        "episode": local("A03", "k4a"),
                        "minute": 494,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A03", "A01"),
                        "peer_role": "speaker",
                        "knowledge": "direct",
                        "channel": "whisper",
                        "content": "SYN_PRIV_2",
                    },
                },
            ),
            (
                "u4b",
                "A03",
                495,
                "utterance",
                lambda d: {
                    "key": "k4b",
                    "private": False,
                    "target": "A02",
                    "turn": 1,
                    "receivers": ["A02"],
                    "form": "relay",
                    "content": "SYN_PRIV_2",
                    "source": d["h4a"],
                },
            ),
            (
                "h4b",
                "A02",
                495,
                "episode",
                lambda d: {
                    "key": "k4b",
                    "source": d["u4b"],
                    "view": {
                        "episode": local("A02", "k4b"),
                        "minute": 495,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A02", "A03"),
                        "peer_role": "speaker",
                        "knowledge": "reported",
                        "channel": "public",
                        "content": "SYN_PRIV_2",
                    },
                },
            ),
        ],
    )
    s.audit_sequence = end_seq
    store = MemoryStore(e.store, s)
    draft = NS(s=s, audit=(), memory=store)
    recent = store.recent("A02", 500)
    # Expected set derived purely from the ground-truth table above: ONLY h1 and h3b!
    expected_ordinals = {ids["h1"], ids["h3b"]}
    allowed = menu.relay_sources("A02", recent, 500, draft=draft)
    assert {seq for seq, _ in allowed.values()} == expected_ordinals
    assert {v["content"] for _, v in allowed.values()} == {"SYN_PUB_1", "SYN_PUB_2"}


def test_menu_relay_sources_rejects_corrupt_ledger_entry(tmp_path):
    """[ARTIFICIAL_INJECTION] A forged direct-knowledge heard on a relay utterance fails closed in relay_sources."""
    cfg = load_config(control.root / "configs")
    cfg.database.path = str(tmp_path / "corrupt.sqlite3")
    e = Engine(cfg)
    e.execute("create")
    e.execute("social", actors=["A01", "A02", "A03"])
    s = e.state
    s.current_time = 500
    end_seq, _ = _insert_synthetic_private_log(
        e.store,
        s.run_id,
        s.audit_sequence,
        s.event_sequence,
        [
            (
                "u1",
                "A01",
                490,
                "utterance",
                lambda _: {
                    "key": "k1",
                    "private": True,
                    "target": "A02",
                    "turn": 1,
                    "receivers": ["A02"],
                    "form": "say",
                    "content": "SYN_FORGED",
                    "source": None,
                },
            ),
            (
                "h1_forged",
                "A02",
                490,
                "episode",
                lambda d: {
                    "key": "k1",
                    "source": d["u1"],
                    "view": {
                        "episode": local("A02", "k1"),
                        "minute": 490,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A02", "A01"),
                        "peer_role": "speaker",
                        "knowledge": "direct",
                        "channel": "public",  # contradicts private=True!
                        "content": "SYN_FORGED",
                    },
                },
            ),
        ],
    )
    s.audit_sequence = end_seq
    store = MemoryStore(e.store, s)
    draft = NS(s=s, audit=(), memory=store)
    with pytest.raises(Conflict):
        menu.relay_sources("A02", store.recent("A02", 500), 500, draft=draft)


def test_release_path_whitelist_and_old_review_rejection():
    """Version gate allows only 4D-R scoped paths, protects 4D/4C artifacts, and rejects old review digest."""
    assert control._allowed_path("eden-server/src/eden/social.py")
    assert control._allowed_path("eden-server/src/eden/memory.py")
    assert control._allowed_path("eden-server/tests/test_relay_provenance.py")
    assert control._allowed_path("tools/eden_dialogue_trial/menu.py")
    assert control._allowed_path("reports/p34b2c4d-r/design.json")
    assert control._allowed_path("docs/P3_4B2C4D_R_VALIDATION.md")

    # Immutable prior artifacts and unrelated production files MUST be rejected.
    for forbidden in (
        "docs/P3_4B2C4D_PROTOCOL.md",
        "docs/P3_4B2C4D_VALIDATION.md",
        "reports/p34b2c4d/design.json",
        "reports/p34b2c4c/live_summary.json",
        "tools/eden_effects_trial/control.py",
        "tools/eden_action_effects/history.py",
        "eden-server/src/eden/world.py",
        "eden-server/src/eden/life.py",
        "eden-server/src/eden/p34b1/parallel.py",
    ):
        assert not control._allowed_path(forbidden)

    # Same one-shot consumption directory preserved (cannot bypass 4D consumption by renaming directory).
    assert control.directory().name == ".aieden-dialogue-4d-v1"

    # Old 4D review digest is explicitly rejected by active() and manifest().
    assert not control.active(
        control.directory(), {"review": baseline.OLD_REVIEW}, "secret"
    )
    with (
        patch.object(control, "review", return_value={"stub": 1}),
        patch.object(control, "digest", return_value=baseline.OLD_REVIEW),
        patch.object(control.privacy, "clear"),
        pytest.raises(Conflict),
    ):
        control.manifest()


def test_preflight_compare_separates_technical_and_authorization(tmp_path):
    """compare() distinguishes technical_checks_passed=True from authorized=False, eligible=False, dispatch=False."""
    fake_design = {
        "stage": "P3.4B-2C-4D-R",
        "privacy": {"private_relay_to_public": False, "paid": False},
    }
    fake_pin = tmp_path / "design.json"
    fake_pin.write_text(json.dumps(fake_design))
    with (
        patch.object(control, "review", return_value=fake_design),
        patch.object(control, "pin", fake_pin),
        patch.object(control, "release", return_value="fakehead"),
        patch.object(control.disk, "fresh", return_value=True),
    ):
        res = cli.compare()
    assert res["status"] == "verified"
    assert res["stage"] == "P3.4B-2C-4D-R"
    assert res["private_relay_to_public"] is False
    assert res["technical_checks_passed"] is True
    assert res["authorized"] is False
    assert res["eligible"] is False
    assert res["dispatch"] is False
    assert res["blocker"] == "owner_authorization"
    assert res["outbound"] == 0
    assert res["review"] == digest(fake_design)


@pytest.fixture
def live_prefix():
    with offline():
        try:
            with b.h.audit.j.locked() as (folder, _):
                log = b.prefix_only(folder)
        except (b.h.audit.j.Incomplete, FileNotFoundError):
            pytest.skip("private historical prefix absent")
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp, b.world.runtime():
            answers = {}
            day = b.h.replay.prefix(Path(tmp) / "p4dr", log, answers)
            with b.h.replay.snapshot(day) as reset:
                yield day, reset, answers


def test_4d_mixed_memory_freezes_and_relays_public_only(live_prefix):
    """[ARTIFICIAL_INJECTION] With both whisper and public heard of identical text 'greeting', 4D freezes & binds public only."""
    day, reset, answers = live_prefix
    reset()
    s = day.e._state
    # Inject one authentic whisper heard for A02 at minute 1295 with text "greeting".
    end_seq, ids = _insert_synthetic_private_log(
        day.e.store,
        s.run_id,
        s.audit_sequence,
        s.event_sequence,
        [
            (
                "w_u",
                "A01",
                1295,
                "utterance",
                lambda _: {
                    "key": "syn_w_1295",
                    "private": True,
                    "target": "A02",
                    "turn": 1,
                    "receivers": ["A02"],
                    "form": "say",
                    "content": "greeting",
                    "source": None,
                },
            ),
            (
                "w_h",
                "A02",
                1295,
                "episode",
                lambda d: {
                    "key": "syn_w_1295",
                    "source": d["w_u"],
                    "view": {
                        "episode": local("A02", "syn_w_1295"),
                        "minute": 1295,
                        "kind": "heard",
                        "role": "listener",
                        "peer": reference("A02", "A01"),
                        "peer_role": "speaker",
                        "knowledge": "direct",
                        "channel": "whisper",
                        "content": "greeting",
                        "statement": f"{reference('A02', 'A01')} 说 greeting",
                    },
                },
            ),
        ],
    )
    s.audit_sequence = end_seq
    with day.e.store.connect() as db:
        db.execute(
            "UPDATE simulation_metadata SET state=? WHERE run_id=?",
            (s.model_dump_json(), s.run_id),
        )

    captured_links = {}

    def choose(t, packet):
        if t == 1300:
            # A03 says greeting publicly; A02 stays.
            return {
                "A02": next(i for i, v in packet["A02"][1].items() if v[0] == "stay"),
                "A03": next(
                    i
                    for i, v in packet["A03"][1].items()
                    if v[:2] == ["say", "greeting"]
                ),
            }
        if t == 1301:
            # A02 now has BOTH whisper(1295, "greeting") AND public(1300, "greeting")!
            # Exactly ONE relay option must exist, bound to minute 1300 (NOT 1295 whisper)!
            relays = [
                (i, packet["A02"][2][i])
                for i, v in packet["A02"][1].items()
                if v[0] == "relay"
            ]
            assert len(relays) == 1
            pick_n, bound_info = relays[0]
            assert bound_info[0] == 1300 and bound_info[2] != ids["w_h"]
            captured_links[1301] = bound_info
            return {
                "A02": pick_n,
                "A03": next(i for i, v in packet["A03"][1].items() if v[0] == "stay"),
            }
        return {
            a: next(i for i, v in m.items() if v[0] in ("stay", "bye"))
            for a, (_, m, _) in packet.items()
        }

    # Skip first-batch exact byte check since we injected a synthetic memory before 1300 (so A02 episodes changed).
    orig_freeze = menu.freeze

    def allow_injected_first(day_, s_, a_, c_, r_, batch_, first_):
        return orig_freeze(day_, s_, a_, c_, r_, batch_, False)

    with patch.object(menu, "freeze", allow_injected_first):
        _lines, status = b.run(day, lambda: None, answers, choose, audit.Audit().commit)

    assert status == "complete"
    assert 1301 in captured_links
    # Verify minute 1301 relay utterance used the 1300 public source, not the 1295 whisper!
    utt_1301 = next(
        json.loads(x["body"])
        for x in day.e.store.private_history(day.e._state.run_id)
        if x["kind"] == "utterance" and x["minute"] == 1301
    )
    assert utt_1301["form"] == "relay"
    assert utt_1301["source"] == captured_links[1301][2] != ids["w_h"]


@pytest.mark.parametrize(
    "fault", ["inject_private_menu", "swap_source_post_freeze", "stale_pick"]
)
def test_4d_fault_injection_blocks_at_freeze_or_bind(live_prefix, fault):
    """[ARTIFICIAL_INJECTION] Injected private option / post-freeze source swap / stale pick blocked with 0 illicit commit."""
    day, reset, answers = live_prefix

    if fault == "inject_private_menu":
        # Force a private relay back into chat_options -> blocked at FREEZE (menu_rejected), 0 outbound on turn 1301.
        orig_chat_options = b.parallel.Batch.chat_options

        def inject_private(batch, a, chat):
            orig_chat_options(batch, a, chat)
            if batch.t == 1301 and a == "A02":
                batch.offer(
                    a,
                    "relay",
                    "A03",
                    request=chat.key,
                    content="SYN_INJECTED_PRIVATE",
                    origin=reference(a, ("syn_priv", 1295, reference(a, "A01"))),
                    source=999999,
                )

        calls = []

        def pick(t, packet):
            calls.append(t)
            return {
                "A02": next(i for i, v in packet["A02"][1].items() if v[0] == "stay"),
                "A03": next(
                    i
                    for i, v in packet["A03"][1].items()
                    if v[:2] == ["say", "greeting"]
                ),
            }

        with patch.object(b.parallel.Batch, "chat_options", inject_private):
            lines, status = b.run(day, reset, answers, pick, audit.Audit().commit)
        assert status == "menu_rejected" and calls == [1300] and len(lines) == 1
        return

    if fault == "stale_pick":
        # Supply out-of-range / stale display number at 1301 -> blocked before invoke!
        def stale(t, packet):
            if t == 1300:
                return {
                    "A02": next(
                        i for i, v in packet["A02"][1].items() if v[0] == "stay"
                    ),
                    "A03": next(
                        i
                        for i, v in packet["A03"][1].items()
                        if v[:2] == ["say", "greeting"]
                    ),
                }
            return {"A02": 999, "A03": 1}

        with pytest.raises(Conflict):
            b.run(day, reset, answers, stale, audit.Audit().commit)
        # Minute 1301 must NOT have committed!
        assert day.e._state.current_time == 1300
        return

    if fault == "swap_source_post_freeze":
        # Swap batch.sources[oid] right before speak on minute 1301 -> blocked before utterance/commit!
        orig_speak = b.parallel.Batch.speak

        def swap(batch, h, a, o):
            if o.choice == "relay":
                batch.sources[o.option_id] = 1  # wrong/non-heard ordinal
            return orig_speak(batch, h, a, o)

        def pick_relay(t, packet):
            if t == 1300:
                return {
                    "A02": next(
                        i for i, v in packet["A02"][1].items() if v[0] == "stay"
                    ),
                    "A03": next(
                        i
                        for i, v in packet["A03"][1].items()
                        if v[:2] == ["say", "greeting"]
                    ),
                }
            return {
                "A02": next(i for i, v in packet["A02"][1].items() if v[0] == "relay"),
                "A03": next(i for i, v in packet["A03"][1].items() if v[0] == "stay"),
            }

        with patch.object(b.parallel.Batch, "speak", swap), pytest.raises(Conflict):
            b.run(day, reset, answers, pick_relay, audit.Audit().commit)
        # Minute 1301 must NOT have committed any utterance or state!
        assert day.e._state.current_time == 1300
        utts = [
            x
            for x in day.e.store.private_history(day.e._state.run_id)
            if x["kind"] == "utterance" and x["minute"] == 1301
        ]
        assert not utts
