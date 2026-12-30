"""Redacted channel and provenance probes. Synthetic templates only, zero real data."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from eden.config import load as load_config
from eden.decisions import reference
from eden.engine import Engine
from eden.memory import MemoryRetriever, MemoryStore, local
from eden.p34b1.parallel import Batch, installed
from eden.pilot import offline, require
from eden.scenario import ReadingPlanner
from eden.social import verify_relay_source

from .baseline import BASELINE, baseline_privacy

ROOT = Path(__file__).resolve().parents[2]
_CONFIG_DIR = ROOT / "configs"


def whisper_in_public():
    """Minimal synthetic menu-boundary check (mirrors baseline 77079c5 probe)."""
    owner = "A02"
    view = {
        "kind": "heard",
        "channel": "whisper",
        "role": "listener",
        "minute": 10,
        "episode": "synthetic",
        "peer": "local",
        "content": "greeting",
    }
    menu = []

    def recent(actor, minute):
        require(actor == owner and minute == 11)
        return [(1, view)]

    def offer(actor, kind, target, **facts):
        menu.append((actor, kind, target, facts.get("source")))

    routine = NS(reasons=[], recent=[])
    batch = NS(
        t=11,
        s=NS(routines={owner: routine}),
        d=NS(memory=NS(recent=recent)),
        offer=offer,
    )
    chat = NS(key="public", members=[owner, "A03"], speaker=owner, private=False)
    Batch.chat_options(batch, owner, chat)
    return (owner, "relay", "A03", 1) in menu


def _engine(tmp_path, policy, windows, *, duration=4, extra_reads=()):
    cfg = load_config(_CONFIG_DIR)
    cfg.database.path = str(tmp_path / "probe.sqlite3")
    cfg.simulation.social.windows = list(windows)
    e = Engine(cfg)

    def plan(m):
        p = ReadingPlanner().plan_day(m)
        x = p.items[0]
        x.room = "LIVING_ROOM"
        x.duration = duration
        x.latest = m.minute + 1 + duration + 120
        for idx, (earliest, dur) in enumerate(extra_reads, 1):
            p.items.insert(
                idx,
                x.model_copy(
                    update={"earliest": earliest, "duration": dur, "latest": 600}
                ),
            )
        return p

    e.planner.plan_day = plan
    e.execute("create")

    def decide(c):
        preferred = policy(c)
        if isinstance(preferred, str):
            preferred = next(o for o in c.options if o.choice == preferred)
        o = preferred or next(
            o
            for k in ("stay", "quiet", "continue", "wait")
            for o in c.options
            if o.choice == k
        )
        return {"decision_id": c.decision_id, "option_id": o.option_id}

    e.decider.decide = decide
    e.execute("social", actors=["A01", "A02", "A03"])
    return e


def _pick(c, choice, target=None):
    return next(
        o
        for o in c.options
        if o.choice == choice
        and (target is None or o.peer == reference(c.actor_id, target))
    )


def probe():
    """Run real end-to-end synthetic probes on the current fixed engine (offline)."""
    with offline(), TemporaryDirectory() as tmp:
        base = Path(tmp)

        # 1. Direct whisper A01->A02, then A02->A03 public (with parallel.installed())
        pub_menu = []

        def p_w2pub(c):
            a, t = c.actor_id, c.minute
            if a == "A01" and t == 421:
                return _pick(c, "whisper", "A02")
            if a == "A02" and t == 422:
                return "accept"
            if a == "A01" and t == 423:
                return _pick(c, "say")
            if a == "A02" and t == 424:
                return "bye"
            if a == "A02" and t == 425:
                return _pick(c, "talk", "A03")
            if a == "A03" and t == 426:
                return "accept"
            if a == "A02" and t == 427:
                pub_menu.extend(o.choice for o in c.options)
                return _pick(c, "say")
            if a == "A03" and t == 428:
                return "bye"

        with installed():
            e1 = _engine(
                base / "w2pub", p_w2pub, (421, 425), duration=60, extra_reads=()
            )
            e1.execute("advance", target=429)
        s1 = e1.state
        st1 = MemoryStore(e1.store, s1)
        direct_whisper_to_public_rejected = bool(pub_menu) and "relay" not in pub_menu
        private_memory_retained = (
            any(
                v["kind"] == "heard" and v["channel"] == "whisper"
                for _, v in st1.recent("A02", s1.current_time)
            )
            and any(
                v.get("channel") == "whisper"
                for v in MemoryRetriever(st1).retrieve("A02", s1.current_time)
            )
            and any(
                v["kind"] == "heard" and v["channel"] == "whisper"
                for v in e1.recall("A02", reference("A02", "A01"))
            )
        )

        # 2. Direct whisper A01->A02, then whisper A02->A01 (same peer, same room)
        priv_menu = []

        def p_w2priv(c):
            a, t = c.actor_id, c.minute
            if a == "A01" and t == 421:
                return _pick(c, "whisper", "A02")
            if a == "A02" and t == 422:
                return "accept"
            if a == "A01" and t == 423:
                return _pick(c, "say")
            if a == "A02" and t == 424:
                return "bye"
            if a == "A02" and t == 425:
                return _pick(c, "whisper", "A01")
            if a == "A01" and t == 426:
                return "accept"
            if a == "A02" and t == 427:
                priv_menu.extend(o.choice for o in c.options)
                return _pick(c, "say")
            if a == "A01" and t == 428:
                return "bye"

        e2 = _engine(base / "w2priv", p_w2priv, (421, 425), duration=60, extra_reads=())
        e2.execute("advance", target=429)
        direct_whisper_to_private_rejected = (
            bool(priv_menu) and "relay" not in priv_menu
        )

        # 3. Public direct relay + public multi-hop relay (A01->A02 public, A03 bystander relays to A01, A01 relays back)
        def p_pub(c):
            a, t = c.actor_id, c.minute
            if a == "A01" and t == 421:
                return _pick(c, "talk", "A02")
            if a == "A02" and t == 422:
                return "accept"
            if a == "A01" and t == 423:
                return _pick(c, "say")
            if a == "A02" and t == 424:
                return "bye"
            if a == "A03" and t == 425:
                return _pick(c, "talk", "A01")
            if a == "A01" and t == 426:
                return "accept"
            if a == "A03" and t == 427:
                return _pick(c, "relay")
            if a == "A01" and t == 428:
                return _pick(c, "relay")
            if a == "A03" and t == 429:
                return "bye"

        with installed():
            e3 = _engine(
                base / "pub", p_pub, (421, 425), duration=4, extra_reads=((425, 60),)
            )
            e3.execute("advance", target=430)
        utts3 = [
            (x["minute"], x["owner_id"], json.loads(x["body"]))
            for x in e3.store.private_history(e3.state.run_id)
            if x["kind"] == "utterance"
        ]
        public_direct_relay_allowed = any(
            t == 427 and a == "A03" and u["form"] == "relay" for t, a, u in utts3
        )
        public_multihop_relay_allowed = any(
            t == 428 and a == "A01" and u["form"] == "relay" for t, a, u in utts3
        )

        # 4. Indirect whisper (artificial injection: whisper A01->A02, then public relay A02->A03)
        s4 = e1.state
        run4 = s4.run_id
        seq4 = s4.audit_sequence
        w_ep_seq = next(
            seq
            for seq, v in MemoryStore(e1.store, s4).recent("A02", s4.current_time)
            if v["kind"] == "heard" and v["channel"] == "whisper"
        )
        with e1.store.connect() as db:
            seq4 += 1
            inj_utt = seq4
            db.execute(
                "INSERT INTO private_log VALUES(?,?,?,?,?,?,?)",
                (
                    run4,
                    inj_utt,
                    "A02",
                    429,
                    "utterance",
                    s4.event_sequence,
                    json.dumps(
                        {
                            "key": "inj_pub",
                            "private": False,
                            "target": "A03",
                            "turn": 1,
                            "receivers": ["A03"],
                            "form": "relay",
                            "content": "greeting",
                            "source": w_ep_seq,
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            seq4 += 1
            inj_ep = seq4
            db.execute(
                "INSERT INTO private_log VALUES(?,?,?,?,?,?,?)",
                (
                    run4,
                    inj_ep,
                    "A03",
                    429,
                    "episode",
                    s4.event_sequence,
                    json.dumps(
                        {
                            "key": "inj_pub",
                            "source": inj_utt,
                            "view": {
                                "episode": local("A03", "inj_pub"),
                                "minute": 429,
                                "kind": "heard",
                                "role": "listener",
                                "peer": reference("A03", "A02"),
                                "peer_role": "speaker",
                                "knowledge": "reported",
                                "channel": "public",
                                "content": "greeting",
                                "statement": f"{reference('A03', 'A02')} 说 greeting",
                            },
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
        s4.audit_sequence = seq4
        s4.current_time = 430
        check4 = verify_relay_source(
            NS(s=s4, audit=(), memory=MemoryStore(e1.store, s4)), "A03", inj_ep
        )
        indirect_whisper_multihop_rejected = (
            not check4.allowed
            and check4.reason == "private_ancestor"
            and not check4.corrupt
        )

        # 5. Mixed memory with identical template content ("greeting"): whisper + public -> only public relayed
        mixed_relays = []

        def p_mixed(c):
            a, t = c.actor_id, c.minute
            if a == "A01" and t == 421:
                return _pick(c, "whisper", "A02")
            if a == "A02" and t == 422:
                return "accept"
            if a == "A01" and t == 423:
                return next(
                    o
                    for o in c.options
                    if o.choice == "say" and o.content == "greeting"
                )
            if a == "A02" and t == 424:
                return "bye"
            if a == "A01" and t == 425:
                return _pick(c, "talk", "A02")
            if a == "A02" and t == 426:
                return "accept"
            if a == "A01" and t == 427:
                return next(
                    o
                    for o in c.options
                    if o.choice == "say" and o.content == "greeting"
                )
            if a == "A02" and t == 428:
                return "bye"
            if a == "A02" and t == 429:
                return _pick(c, "talk", "A03")
            if a == "A03" and t == 430:
                return "accept"
            if a == "A02" and t == 431:
                mixed_relays.extend(o for o in c.options if o.choice == "relay")
                return next(
                    o
                    for o in c.options
                    if o.choice == "relay" and o.content == "greeting"
                )
            if a == "A03" and t == 432:
                return "bye"

        with installed():
            e5 = _engine(
                base / "mixed",
                p_mixed,
                (421, 425, 429),
                duration=4,
                extra_reads=((429, 60),),
            )
            e5.execute("advance", target=433)
        st5 = MemoryStore(e5.store, e5.state)
        heard5 = [
            (seq, v)
            for seq, v in st5.recent("A02", 433, limit=20)
            if v["kind"] == "heard" and v["content"] == "greeting"
        ]
        pub_seq5 = next(seq for seq, v in heard5 if v["channel"] == "public")
        priv_seq5 = next(seq for seq, v in heard5 if v["channel"] == "whisper")
        utt5 = next(
            json.loads(x["body"])
            for x in e5.store.private_history(e5.state.run_id)
            if x["kind"] == "utterance" and x["minute"] == 431
        )
        mixed_memory_public_retained_private_excluded = (
            len([o for o in mixed_relays if o.content == "greeting"]) == 1
            and utt5["form"] == "relay"
            and utt5["source"] == pub_seq5
            and utt5["source"] != priv_seq5
        )

    return {
        "direct_whisper_to_public_rejected": direct_whisper_to_public_rejected,
        "direct_whisper_to_private_rejected": direct_whisper_to_private_rejected,
        "public_direct_relay_allowed": public_direct_relay_allowed,
        "public_multihop_relay_allowed": public_multihop_relay_allowed,
        "indirect_whisper_multihop_rejected": indirect_whisper_multihop_rejected,
        "mixed_memory_public_retained_private_excluded": mixed_memory_public_retained_private_excluded,
        "private_memory_retained": private_memory_retained,
    }


def current_clear():
    return (not whisper_in_public()) and all(probe().values())


def report(include_baseline=True):
    current = probe()
    mock_leak = whisper_in_public()
    leaked = mock_leak or not all(current.values())
    out = {
        "private_relay_to_public": leaked,
        "current": current,
        "dispatch": False,
        "outbound": 0,
    }
    if include_baseline:
        base = baseline_privacy(ROOT, BASELINE)
        out = {
            "baseline_commit": base["baseline_commit"],
            "baseline_private_relay_to_public": base[
                "baseline_private_relay_to_public"
            ],
            **out,
        }
    return out


def clear():
    require(not whisper_in_public())
    status = probe()
    require(all(status.values()))
