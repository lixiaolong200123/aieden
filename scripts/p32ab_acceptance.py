"""Six isolated trials and measured, redacted controls. No model transport."""

import argparse
import json
import socket
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.config import load
from eden.projection import digest
from eden.social_metrics import describe
from social_acceptance import root, trial


def inspect_run(e, report):
    s = e.state
    logs = e.store.query(
        "SELECT owner_id,kind,body FROM private_log WHERE run_id=? AND kind IN ('input_size','episode') ORDER BY ordinal",
        (s.run_id,),
    )
    episodes = []
    inputs = []
    expected = {}
    for row in logs:
        v = json.loads(row["body"])
        if row["kind"] == "input_size":
            inputs.append(v)
            continue
        a = row["owner_id"]
        episodes.append([a, v])
        x = v["view"]
        if (
            x["kind"] == "shared_activity"
            and x["knowledge"] == "experience"
            and x.get("outcome") == "completed"
        ):
            expected[a, x["peer"]] = x
    hits = sum(
        e.recall(a, b, query="latest_shared_activity") == [v]
        for (a, b), v in expected.items()
    )
    assert hits == len(expected)
    ledger = e.gateway.ledger
    assert ledger.rows("PRAGMA integrity_check") == [{"integrity_check": "ok"}]
    assert not ledger.rows("PRAGMA foreign_key_check")
    events = e.store.history(s.run_id, limit=-1)
    assert [x.sequence_number for x in events] == list(range(1, s.event_sequence + 1))
    report["business"] = digest(
        [x.model_dump() for x in events if x.category == "business"]
    )
    report["episodes"] = digest(episodes)
    report["episode_count"] = len(episodes)
    report["recall"] = {"hits": hits, "eligible": len(expected)}
    report["billing"] = ledger.report()
    report["paired"] = {}
    assert len(inputs) == report["calls"]["potential"]["total"]
    assert (
        len(inputs)
        == ledger.rows("SELECT count(*) n FROM attempts WHERE status='completed'")[0][
            "n"
        ]
    )
    assert max(v["memory_chars"] for v in inputs) <= 1200
    assert (
        report["calls"]["maintenance"]["total"]
        == report["calls"]["passive"]["total"]
        == 0
    )
    for kind in ("plan", "decide", "all"):
        part = [x for x in inputs if kind == "all" or x["request"] == kind]
        metrics = {
            k: describe([x[k] for x in part])
            for k in (
                "before_chars",
                "after_chars",
                "before_bytes",
                "after_bytes",
                "chars",
                "bytes",
                "options",
            )
        }
        metrics.update(
            count=len(part),
            truncated=sum(x["truncated"] for x in part),
            reduction=1
            - metrics["after_chars"]["total"] / metrics["before_chars"]["total"],
        )
        report["paired"][kind] = metrics
    largest = {}
    for row in ledger.rows("SELECT request FROM attempts ORDER BY request"):
        text = row["request"]
        body = json.loads(text)["data"]
        assert (
            "BEDROOM_" not in text and "actor_id" not in text and "run_id" not in text
        )
        kind = "decide" if "options" in body else "plan"
        if len(text) > largest.get(kind, {}).get("chars", 0):
            largest[kind] = {
                "chars": len(text),
                "values": {
                    k: len(json.dumps(v, ensure_ascii=False, separators=(",", ":")))
                    for k, v in body.items()
                },
            }
    report["largest"] = largest
    del report["run_id"]


def controls():
    sys.path.insert(0, str(root / "eden-server/tests"))
    from eden.ledger import RATE
    from test_p32 import crowded_input, parallel
    from test_p32_gateway import race, triplet, unknown
    from test_social import A, C

    with TemporaryDirectory() as tmp:

        def cfg(name):
            c = load(root / "configs")
            c.database.path = str(Path(tmp) / name)
            return c

        count, view = crowded_input(cfg("dense"))
        return {
            "parallel": {
                "identical": parallel(cfg("identical"), A),
                "changed_sender": parallel(cfg("changed"), C),
            },
            "dense": {
                "turns": count,
                "peer": "甲",
                **{
                    k: view[k] for k in ("start", "end", "outcome", "activity", "place")
                },
            },
            "rate": RATE,
            "race": race(cfg("race")),
            "timeout": unknown(cfg("timeout")),
            "modes": triplet(cfg("three")),
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    out = parser.parse_args().output_dir
    out.mkdir(parents=True, exist_ok=True)
    attempts = []

    def deny(*args, **kwargs):
        attempts.append(1)
        raise AssertionError("offline only")

    socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = (
        socket.create_connection
    ) = deny
    cases = controls()
    runs = []
    for days in (7, 30):
        a, b, c = [trial(days, seed, inspect_run) for seed in (1, 1, 2)]
        assert all(a[k] == b[k] for k in a if k != "seconds")
        assert all(a[k] != c[k] for k in ("digest", "business", "episodes"))
        runs.extend([a, b, c])
    assert not attempts
    results = {
        "python": sys.version,
        "sqlite": sqlite3.sqlite_version,
        "network_attempts": len(attempts),
        "runs": runs,
    }
    for name, value in (("cases", cases), ("results", results)):
        (out / f"p32ab-{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2 if name == "cases" else None)
            + "\n",
            encoding="utf8",
        )


if __name__ == "__main__":
    main()
