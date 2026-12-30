"""Redacted channel regression. The mock stops at the original menu boundary."""

from types import SimpleNamespace as NS

from eden.p34b1.parallel import Batch
from eden.pilot import require


def whisper_in_public():
    # Only engine templates, no messages or private data.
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


def clear():
    require(not whisper_in_public())
