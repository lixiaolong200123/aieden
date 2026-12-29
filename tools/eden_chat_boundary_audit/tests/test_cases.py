import json

import pytest
from eden.p34b1.parallel import Batch

from tools.eden_chat_boundary_audit import audit, observe, synthetic
from tools.eden_chat_boundary_audit.__main__ import cli


@pytest.fixture(scope="module")
def cases():
    return {r["case"]: r for r in synthetic.check() if r["isolated"]}


@pytest.mark.parametrize(
    "case,reason",
    [
        ("exit", "exit"),
        ("invalid", "technical"),
        ("sleep", "unavailable"),
        ("moving", "unavailable"),
        ("due", "schedule"),
        ("day_end", "day_end"),
    ],
)
def test_stops_before_speech(cases, case, reason):
    assert cases[case]["end"] == [reason]
    assert not cases[case]["heard"]


@pytest.mark.parametrize("case", ["conflict", "move", "active", "system", "both"])
def test_after_is_retained(cases, case):
    assert cases[case]["end"] == ["schedule"]
    assert cases[case]["heard"] == [synthetic.B, synthetic.C]


@pytest.mark.parametrize(
    "case", ["three", "eat", "rest", "third_exit", "public", "private", "reverse"]
)
def test_roles(cases, case):
    r = cases[case]
    assert not r["end"] and r["turns"] == 1
    assert r["speaker"] == (synthetic.A if case == "reverse" else synthetic.B)
    assert len(r["heard"]) == (1 if case == "private" else 2)


def test_cap(cases):
    assert cases["last"]["finish"] == "limit"
    assert cases["last_bye"]["finish"] == "natural"
    assert cases["both"]["finish"] == "natural"


def test_cleanup():
    original = Batch.resolve_chats
    with pytest.raises(RuntimeError), observe.observe({}, True):
        raise RuntimeError
    assert Batch.resolve_chats is original


def test_incomplete(monkeypatch, capsys):
    def missing():
        raise FileNotFoundError

    monkeypatch.setattr("tools.eden_chat_boundary_audit.__main__.history", missing)
    with pytest.raises(SystemExit) as error:
        cli(["--history"])
    assert (
        error.value.code == 2
        and json.loads(capsys.readouterr().out)["status"] == "incomplete"
    )


def test_closed_cli():
    with pytest.raises(SystemExit):
        cli(["--matrix", "--history"])


def test_history():
    if audit.recovery.control.fresh() or not audit.PROOF.exists():
        pytest.skip("private evidence absent")
    data = audit.history(repeat=True)
    assert data == json.loads((audit.PUBLIC / "matrix.json").read_bytes())
    report = audit.summary(data)
    assert report == json.loads((audit.PUBLIC / "summary.json").read_bytes())
    assert (
        report["standard"]["effective"] == 6 and report["standard"]["next_batch"] == 6
    )
    cells = {tuple(x["picks"]): x for x in data["cells"]}
    assert cells[11, 5]["end"] == [1300, "pre", "schedule"]
    assert cells[2, 5]["end"] == [1300, "parent", "exit"]
    assert cells[6, 5]["end"] == [1301, "boundary", "natural"]
    assert cells[6, 8]["block"] == "pass" and cells[6, 8]["rotation"] == "A02"
    for x in data["cells"]:
        i, k = x["picks"]
        assert x["effective"] == int(i == 6 and k <= 6)
        assert x["variables"] == int(i != 11) + int(k != 5)
        assert x["alive"] == (i == 6 and k != 7)
        assert not x["claims"] and not x["holds"]["A02"]
        assert x["life"][0][-1] == 1365 and x["life"][1][-1] == 1360
        if k in (1, 3):
            assert x["own_source"][1] == (1300 if k == 1 else 1298)
    for x in data["isolated"][:8]:
        assert x["life"][0] == cells[11, 5]["life"][0]
        assert x["effective"] == int(x["picks"][1] <= 6)
        assert not x["alive"] and not x["next_request"]
    assert data["isolated"][4]["at_end"][:2] == [1, "natural"]
    assert (
        audit.table(data)
        in (audit.ROOT / "docs/P3_4B2C4A_CHAT_BOUNDARY_REPORT.md").read_text()
    )
