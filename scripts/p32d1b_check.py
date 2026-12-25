"""Compare all six D-1A trajectories, ignoring only timing measurements."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.pilot_report import markdown
from p32d1b_repro import reproduce


def read(path):
    return json.loads(path.read_text())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def check(out):
    old = Path(__file__).resolve().parents[1] / "reports/p32d1a/final"
    new = out / "final"
    for name in ("cases.json", "smoke.json"):
        assert read(old / name) == read(new / name)
    smoke = read(out / "smoke.json")
    assert smoke == read(new / "smoke.json") and smoke["adopted"] == 5
    assert read(new / "results.json")["network_or_key_attempts"] == 0
    runs = read(new / "comparison.json")["runs"]
    for a, b in zip(read(old / "comparison.json")["runs"], runs, strict=True):
        for k in ("seconds", "baseline_seconds", "replay_seconds"):
            del a[k], b[k]
        assert a == b and b["digest"] == b["replay_digest"] and b["sqlite"] == "ok"
        assert not b["foreign_key_errors"] and b["replay_hits"] == b["adoptions"]
    assert len(runs) == 6 and sum(r["replay_hits"] for r in runs) == 10085
    baseline = read(out / "before.json")
    after = read(out / "after.json")
    with TemporaryDirectory() as tmp:
        late = reproduce(Path(tmp), after_sent=True)
    for r, n, v, cost in [(baseline, 2, 1, 240), (after, 1, 0, 0), (late, 2, 0, 240)]:
        assert r["transports"] == ["one", "two"][:n]
        assert (
            r["second_adopted"] == r["second_valid"] == v and r["second_cost"] == cost
        )
        assert r["restart"]["used"] == 66040 + cost and r["restart"][
            "block_reasons"
        ] == ["input_bound"]
    assert after["second_status"] == "unsent" and after["reason"] == "input_bound"
    save(out / "after_sent.json", late)
    dry = read(out / "dry-run/report.json")
    assert dry["transport_entries"] == ["T1", "T2"] and dry["real_attempts"] == 0
    assert dry["adoptions"] == 1 and dry["replay"]["network_or_key_attempts"] == 0
    (out / "dry-run/report.md").write_text(markdown(dry))
    save(
        out / "comparison_d1a.json",
        {
            "baseline": "d189cd3",
            "runs": runs,
            "pilot_mode": dry["mode"],
            "replays": sum(r["replay_hits"] for r in runs),
            "smoke_hits": sum(c["replay"] for c in smoke["cases"]),
        },
    )
    print(
        "通过：冻结前后、派发后冻结、模拟双请求、五笔、六轮与 D-1A 一致，10085 条回放。"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError
    check(Path(sys.argv[1]))
