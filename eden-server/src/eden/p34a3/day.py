"""Committed opportunity and proposal funnels; a chat is not an utterance."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import p34a2_route
from ..memory import local
from ..p34a2_report import rate
from ..p34a2_run import ledger, package
from ..p34a_run import run, save
from ..pilot import require
from ..projection import digest
from .route import ExplainedDay


def simulate(*args, **kwargs):
    # The old runner imports Trial lazily for both execution and shadow replay.
    # Confined to the standalone single-threaded CLI, preserving the sealed code.
    with patch.object(p34a2_route, "Trial", ExplainedDay):
        return run(*args, **kwargs)


def analysis(b):
    ev = b["events"]
    rows = [
        x for x in b["record"]["decisions"] if x["adopted"] and x["route"] == "social"
    ]
    faces = [
        x for x in b["nodes"] if x["adopted"] and x["direct"] and x["route"] == "social"
    ]
    active = [x for x in faces if x["choice"] in p34a2_route.FACE]
    talks = [x for x in active if x["choice"] == "talk"]
    invitations = {}
    for e in ev:
        if (
            e["kind"] != "proposal"
            or e["activity"] != "talk"
            or e["status"] != "pending"
        ):
            continue
        key = e["key"]
        sender, receiver = e["sender"], e["receiver"]
        related = [x for x in ev if x.get("key") == key]
        require(
            key not in invitations
            and any(
                x["actor"] == receiver
                and x.get("memory", {}).get("knowledge") == "direct"
                for x in related
            )
        )
        choices = [
            x for x in ev if x["kind"] == "opportunity" and x.get("request") == key
        ]
        status = [x["status"] for x in related if x["kind"] == "proposal"]
        decisions = [
            x
            for x in b["record"]["decisions"]
            if x["adopted"]
            and x["actor"] == sender
            and e["minute"] < x["minute"] < e["deadline"]
            and local(sender, key) in x.get("pending_refs", [])
        ]
        shown = [
            x
            for x in decisions
            if x.get("explained") and b["bills"][x["execution"]]["valid"]
        ]
        opens = [
            x
            for x in related
            if x["kind"] == "conversation" and x["reason"] == "opened"
        ]
        speech = [x for x in related if x["kind"] == "utterance"]
        require(len(opens) <= 1 and len(speech) <= 4 and (not speech or opens))
        accepted = {
            x["minute"]
            for x in choices
            if x["choice"] == "accept" and x["actor"] == receiver
        }
        withdrawn = {
            x["minute"]
            for x in choices
            if x["choice"] == "withdraw" and x["actor"] == sender
        }
        invitations[key] = {
            "sender": sender,
            "receiver": receiver,
            "minute": e["minute"],
            "status": status,
            "decisions": [x["minute"] for x in decisions],
            "eligible": [
                x["minute"] for x in decisions if x.get("eligibility") == "符合"
            ],
            "shown": [x["minute"] for x in shown],
            "withdraw": "withdrawn" in status,
            "accept": bool(accepted),
            "simultaneous": bool(accepted & withdrawn),
            "accepted": "accepted" in status,
            "blocked": any(
                x["kind"] == "execution" and x["status"] == "blocked" for x in related
            ),
            "decline": any(x["choice"] == "decline" for x in choices),
            "declined": "declined" in status,
            "silent": any(x["choice"] == "silent" for x in choices),
            "expired": "expired" in status,
            "chats": [x["key"] for x in opens],
            "speech": [
                {
                    "minute": x["minute"],
                    "speaker": x["actor"],
                    "form": x["form"],
                    "source": {"share": "本人经历", "relay": "听闻转述"}.get(
                        x["form"], "本地模板"
                    ),
                }
                for x in speech
            ],
            "both": {sender, receiver} <= {x["actor"] for x in speech},
            "exits": [x["actor"] for x in related if x["kind"] == "left"],
            "joined": [x["actor"] for x in related if x["kind"] == "joined"],
            "ends": [
                x["reason"]
                for x in related
                if x["kind"] == "conversation" and x["reason"] != "opened"
            ],
        }
    n = {
        k: sum(bool(v[k]) for v in invitations.values())
        for k in (
            "decisions",
            "eligible",
            "shown",
            "withdraw",
            "accept",
            "simultaneous",
            "accepted",
            "blocked",
            "decline",
            "declined",
            "silent",
            "expired",
            "chats",
            "speech",
            "both",
            "exits",
            "ends",
        )
    }
    n.update(
        F=len(faces), face=len(active), talk=len(talks), delivered=len(invitations)
    )
    den = {
        "face": "F",
        "talk": "face",
        "delivered": "talk",
        "decisions": "delivered",
        "eligible": "decisions",
        "shown": "eligible",
        "simultaneous": "accept",
        "accepted": "accept",
        "blocked": "accepted",
        "chats": "accepted",
        "speech": "chats",
        "both": "chats",
        "exits": "chats",
        "ends": "chats",
    }
    return {
        "counts": n,
        "minutes": b["record"]["end"],
        "uncommitted_exposures": sum(
            bool(
                x.get("explained")
                and not x["adopted"]
                and b["bills"].get(x["execution"], {}).get("reason") == "http_200"
            )
            for x in b["record"]["decisions"]
        ),
        "end_reasons": dict(
            Counter(reason for v in invitations.values() for reason in v["ends"])
        ),
        "utterances": sum(len(v["speech"]) for v in invitations.values()),
        "rates": {
            k: rate(v, n[den.get(k, "delivered")]) for k, v in n.items() if k != "F"
        },
        "eligibility": dict(Counter(x["eligibility"] for x in rows)),
        "proposals": invitations,
        "note": "本日未观察到干预生效场景" if not n["shown"] else "仅报告本日观察轨迹",
        "scope": "已提交前缀，按提议计数。发言由编号选择本地文本。",
    }


def day(folder, adapter):
    stage = adapter.stage
    adapter.condition = p34a2_route.GROUPS["G3"]
    data, ev = simulate(
        folder / "world", adapter, checkpoint=folder / "checkpoint.json"
    )
    with stage.write():
        stage.event("run", data["stop"])
    b = package(data, ev, ledger(stage.db), stage.gap)
    b.update(analysis=analysis(b), stop=data["stop"], gap=stage.gap)
    save(folder / "bundle.json", b)
    return b


def replay_day(cp, b):
    require(cp["digest"] == digest(cp["data"]))
    with TemporaryDirectory() as tmp:
        record = b["record"] if b else cp["data"]
        require(record["condition"] == list(p34a2_route.GROUPS["G3"]))
        data, ev = simulate(Path(tmp), record=record, prefix=not b)
        require(
            cp["world"] == data["world"]
            and all(data[k] == v for k, v in cp["data"].items())
        )
        if not b:
            return data, ev
        if b:
            original = package(record, ev, b["bills"], b["gap"])
            require(
                b
                == original
                | {
                    "stop": record["stop"],
                    "gap": b["gap"],
                    "analysis": analysis(original),
                }
            )
