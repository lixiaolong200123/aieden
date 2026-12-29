"""Run only from the offline CLI, single threaded. No attestation writer."""

import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.pilot import require

from tools.eden_target_recovery import audit as recovery
from tools.eden_target_recovery import journal as j

from .replay import grid, inputs, prefix, world

ROOT = recovery.control.ROOT
OLD = ROOT / "reports/p34b2c3b-r/summary.json"
PUBLIC = ROOT / "reports/p34b2c4a"
PROOF = recovery.PROOF / "observation.json"


def published():
    prior = json.loads(OLD.read_bytes())
    recovery.public_check(prior)
    require(
        prior["recovery_status"] == "recovered_unsealed"
        and prior["original_seal_status"] == "missing"
        and not prior["original_seal_verified"]
        and not prior["official_replay_passed"]
    )
    return prior


def status():
    return {"cost_microyuan": 0, "outbound": 0}


def history(repeat=False):
    prior = published()
    if recovery.control.fresh() or not PROOF.is_file():
        raise j.Incomplete("local proof unavailable")
    with j.locked() as (_, inventory):
        j.checked(recovery.PROOF, True)
        history_before = recovery.control.originals()
        proof_before = (j.checked(PROOF), PROOF.read_bytes())
    # audit owns its own lock through its worker. Never nest locked().
    public, proof = recovery.audit({})
    recovery.public_check(public)
    require(public == prior and proof["inventory"] == inventory)
    with (
        j.locked() as (folder, again),
        j.readonly([recovery.PROOF]),
        TemporaryDirectory() as tmp,
    ):
        require(again == inventory and proof["source"] == recovery.fingerprint())
        recovery.attest(recovery.PROOF, proof, False)
        log = inputs(folder)
        answers = {}
        with world.runtime():
            day = prefix(Path(tmp) / "world", log, answers)
            data = grid(day, log, answers, repeat)
        require(recovery.fingerprint() == proof["source"])
        require(
            (j.checked(PROOF), PROOF.read_bytes()) == proof_before
            and published() == prior
            and recovery.control.originals() == history_before
        )
    return data


def describe(cells):
    return {
        "total": len(cells),
        "effective": sum(x["effective"] for x in cells),
        "farewells": sum(x["farewell"] for x in cells),
        "by_first_event": dict(
            sorted(Counter(x["block"] or "heard" for x in cells).items())
        ),
        "endings": dict(
            sorted(
                Counter(
                    "/".join(x["end"][1:]) if x["end"] else "open" for x in cells
                ).items()
            )
        ),
        "next_batch": sum(bool(x["next_request"]) for x in cells),
    }


def summary(data):
    rows = data["cells"]
    require(len(rows) == len({tuple(x["picks"]) for x in rows}) == 88)
    (actual,) = [x for x in rows if x["source"] == "observed"]
    return dict(
        stage="P3.4B-2C-4A",
        status="verified_boundary",
        original_seal_status="missing",
        original_seal_verified=False,
        recovery_status="recovered_unsealed",
        official_replay_passed=False,
        **status(),
        observed=actual,
        standard=describe(rows),
        isolated=describe(data["isolated"]),
        project_microyuan=281121,
        remaining_microyuan=718879,
    )


def table(data):
    def symbol(r):
        if r["effective"]:
            return "告" if r["farewell"] else "闻"
        if r["block"] == "pre":
            return "调"
        if r["block"] == "parent":
            return "退"
        return "过"

    cells = {tuple(x["picks"]): x for x in data["cells"]}
    lines = ["|A02 / A03|1|2|3|4|5|6|7|8|", "|---|" + "---|" * 8]
    for n, name, *_ in data["menus"]["A02"]:
        lines.append(
            f"|{n} {name}|"
            + "|".join(
                symbol(cells[n, k]) + ("★" if (n, k) == (11, 5) else "")
                for k in range(1, 9)
            )
            + "|"
        )
    stats = describe(data["cells"])
    trial = data["isolated"][4]
    require(trial["picks"] == [11, 5])
    lines += [
        "",
        f"原规则 {stats['total']} 格，听见 {stats['effective']} 格，下一批 {stats['next_batch']} 格。隔离 11 × 5 听见 {trial['effective']} 次，第 {trial['end'][0]} 分钟由 {trial['end'][1]} 关闭。",
    ]
    return "\n".join(lines)
