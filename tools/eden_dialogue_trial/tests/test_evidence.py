from copy import deepcopy

import pytest
from eden.pilot import Conflict

from tools.eden_dialogue_trial import audit, menu


def packet():
    a, b = "A02", "A03"
    key = "published"
    h = {
        "key": key,
        "members": [a, b],
        "speaker": a,
        "receivers": [b],
        "listeners": [b],
        "form": "say",
        "id": 11,
    }
    u = {
        "key": key,
        "target": b,
        "private": False,
        "turn": 1,
        "receivers": [b],
        "form": "say",
        "content": "question",
    }
    records = {}
    for x, y, kind, role in [(a, b, "speech", "speaker"), (b, a, "heard", "listener")]:
        records[x] = {
            "source": 11,
            "key": key,
            "view": {
                "minute": 1,
                "episode": audit.local(x, key),
                "peer": audit.reference(x, y),
                "role": role,
                "kind": kind,
                "channel": "public",
                "knowledge": "direct",
                "content": "question",
            },
        }
    return [h, a, u, records, key, 1, 1]


@pytest.mark.parametrize(
    "part,value",
    [
        ("key", "other"),
        ("members", ["A02", "A03", "A01"]),
        ("listeners", []),
        ("receivers", []),
        ("form", "exit"),
        ("id", 12),
        ("speaker", "A01"),
    ],
)
def test_contradiction(part, value):
    data = packet()
    assert audit.direction(*data) == "A02"
    data[0][part] = value
    with pytest.raises(Conflict):
        audit.direction(*data)


@pytest.mark.parametrize(
    "field,other",
    [
        ("minute", 0),
        ("role", "bystander"),
        ("channel", "whisper"),
        ("peer", "foreign"),
        ("kind", "response"),
        ("knowledge", "reported"),
        ("content", "reply"),
    ],
)
def test_bad_view(field, other):
    data = packet()
    data[3]["A03"]["view"][field] = other
    with pytest.raises(Conflict):
        audit.direction(*data)


def test_bystander():
    d = packet()
    d[2]["receivers"] = d[0]["receivers"] = ["A03", "A01"]
    d[3]["A01"] = v = deepcopy(d[3]["A03"])
    v["view"].update(
        episode=audit.local("A01", d[4]),
        peer=audit.reference("A01", "A02"),
        role="bystander",
    )
    assert audit.direction(*d) == "A02"
    d[0]["listeners"].append("A01")
    with pytest.raises(Conflict):
        audit.direction(*d)


def test_old_renderer_cooldown():
    import dataclasses

    from eden.models import Item

    item = Item(
        goal="read", room="GARDEN", earliest=1300, latest=1400, duration=10, main=True
    )
    own = menu.p.Own(1300, "GARDEN", "read", 8, (item,), {}, 15)
    later = dataclasses.replace(own, cooldown={"GARDEN": 1335})
    assert menu.p.explain(own, "wait") != menu.p.explain(later, "wait")
    assert (
        menu.p.explain(own, "stay")
        == menu.render({1: ("stay", {"peer": "local", "request": "room"})}, own, True)[
            "1"
        ]
    )


@pytest.mark.parametrize("choice", ["wrong", "stay", "pass", "exit"])
def test_endpoint_excludes_attempts(choice):
    lines = [{"selected": {"A02": choice}}, {"form": "say", "sent": "A03"}]
    assert audit.endpoint(lines, "complete", {"say"}) is False


def test_private_view_is_never_accepted_as_public():
    from unittest.mock import patch

    from tools.eden_dialogue_trial import privacy

    assert not privacy.whisper_in_public()
    privacy.clear()
    with (
        patch.object(privacy, "whisper_in_public", return_value=True),
        pytest.raises(Conflict),
    ):
        privacy.clear()
    with (
        patch.object(
            privacy,
            "probe",
            return_value={"direct_whisper_to_public_rejected": False},
        ),
        pytest.raises(Conflict),
    ):
        privacy.clear()


@pytest.mark.parametrize("fin", ["natural", "limit"])
def test_synthetic_after_override(fin):
    from types import SimpleNamespace as NS
    from unittest.mock import patch

    from eden.p34b1.parallel import Batch

    h = NS(private=False, members=["A02", "A03"], finish=fin)
    reasons = []

    def end(chat, reason):
        reasons.append((reason, chat.finish))

    batch = object.__new__(Batch)
    batch.moves = {}
    batch.actions = {}
    batch.d = NS()
    batch.z = NS(chats={"fixture": h})
    batch.end_chat = end
    with patch.object(Batch.__base__, "after", return_value=None):
        Batch.after(batch, {"A02": "BUSY"}, {})
    assert reasons == [("schedule", fin)]


@pytest.mark.parametrize("invalid", ["future", "role", "unknown"])
def test_cross_channel(invalid):
    from tools.eden_dialogue_trial.privacy import whisper_in_public

    assert not whisper_in_public()
    if invalid == "unknown":
        with pytest.raises(Conflict):
            menu.rows({"invite": [[1, {}]]})
        return
    with pytest.raises((Conflict, KeyError)):
        menu.relay_sources(
            "A03",
            [
                (
                    1,
                    {
                        "kind": "heard",
                        "channel": "public",
                        "minute": 5 if invalid == "future" else 4,
                        "role": "speaker" if invalid == "role" else "listener",
                        "peer": "wrong",
                    },
                )
            ],
            5,
        )


def test_beijing_day_change():
    from unittest.mock import patch

    from tools.eden_dialogue_trial import control as c

    with (
        patch.object(c.prior, "today", return_value="2099-04-01"),
        patch.object(c, "review", return_value={"approved": True}),
        patch.object(c.privacy, "clear"),
        patch.object(c, "release", return_value="locked"),
        patch.object(c, "pin") as p,
    ):
        p.read_bytes.return_value = b'{"approved":true}'
        m = c.manifest()
        with patch.object(c.prior, "today", return_value="2099-04-02"):
            assert m != c.manifest()


def test_whole_label_projection():
    x = menu.rows({"stay": [[2, {}]], "exit": [[1, {}]]})
    assert x[1][0] == "exit" and x[2][0] == "stay"
    for options in (
        {"stay": [[1, {}], [3, {}]]},
        {"stay": [[1, {}]], "exit": [[1, {}]]},
    ):
        with pytest.raises(Conflict):
            menu.rows(options)


def test_missing_v1_effect_label_rejected():
    from eden.memory import compact

    base = {"options": {"stay": [[1, {}]], "exit": [[2, {}]]}}
    orig = {"messages": [{}, {"content": compact(base)}]}
    cand = {
        "messages": [
            {},
            {"content": compact(base | {"effects": {"1": "stay only"}})},
        ]
    }
    with pytest.raises((Conflict, menu.p.Unsupported)):
        menu.p.validate(orig, cand, {1: "stay only", 2: "exit only"})


def test_httpx_timeout_is_classified():
    import httpx

    assert isinstance(httpx.ReadTimeout("t"), httpx.TimeoutException)
    assert isinstance(httpx.ConnectTimeout("t"), httpx.TimeoutException)
