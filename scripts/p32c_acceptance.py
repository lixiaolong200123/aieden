"""Run the formal offline smoke command and six isolated regressions."""

import argparse
import json
import os
import socket
import sqlite3
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


def main(after_trial=None):
    if not __debug__:
        raise RuntimeError("需要启用断言")
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    out = parser.parse_args().output_dir
    out.mkdir(exist_ok=True, parents=True)
    attempts = []

    def deny(*args, **kwargs):
        attempts.append(1)
        raise AssertionError("禁止外连和凭据读取")

    socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = (
        socket.create_connection
    ) = deny
    original = type(os.environ).__getitem__

    def guard(self, key):
        if key == "DEEPSEEK_API_KEY":
            deny()
        return original(self, key)

    type(os.environ).__getitem__ = guard
    import httpx
    from eden.__main__ import main as cli
    from eden.api import app_for
    from eden.config import load
    from eden.core import Conflict
    from eden.engine import Engine
    from eden.gateway import Fixture
    from eden.projection import digest
    from p32ab_acceptance import controls, inspect_run, root, trial

    httpx.AsyncHTTPTransport.handle_async_request = deny
    with TemporaryDirectory() as tmp:
        c = load(root / "configs")
        c.database.path = str(Path(tmp) / "server")
        app_for(c)
    buffer = StringIO()
    with (
        redirect_stdout(buffer),
        patch.object(sys, "argv", ["eden", "deepseek-smoke", "--dry-run"]),
    ):
        cli()
    smoke = json.loads(buffer.getvalue())
    assert smoke["real_requests"] == smoke["real_microyuan"] == 0
    cases = controls()
    from test_p32_gateway import synthetic
    from test_p32c import replay

    cases["paths"] = []
    with TemporaryDirectory() as tmp:
        for pause, restart in [
            (False, False),
            (False, True),
            (True, False),
            (True, True),
        ]:
            c = load(root / "configs")
            c.database.path = str(Path(tmp) / str(len(cases["paths"])))
            c.llm.provider = "fixture"
            c.llm.attempts = 1
            e = Engine(c)
            e.execute("create")
            e.execute("start")
            e.gateway.fixture = synthetic
            try:
                e.execute("life", actors=["A01", "A02"])
            except Conflict:
                assert e.state.current_time == 420
            else:
                raise AssertionError
            if pause:
                e.execute("pause")
                e.execute("resume")
            if restart:
                e = Engine(c, reopen=True)
            c.llm.attempts = e.gateway.policy.attempts = 3
            e.gateway.fixture = synthetic
            e.execute("life", actors=["A01", "A02"])
            r = replay(c, e)
            entry = e.store.query(
                "select count(distinct batch_id) batches,count(*) adopted from adoptions where run_id=?",
                (e.state.run_id,),
            )[0]
            ledger = r.gateway.ledger
            attempts_done = ledger.rows(
                "select logical,context,cost from attempts where mode='fixture' and status='completed' order by logical"
            )
            assert (
                len(attempts_done)
                == entry["adopted"]
                == ledger.report()["replay_hits"]
                == 2
                and entry["batches"] == 1
            )
            cases["paths"].append(
                {
                    **entry,
                    "pause": pause,
                    "restart": restart,
                    "trajectory": digest(attempts_done),
                    "ledger": ledger.report(),
                }
            )
        c.database.path = str(Path(tmp) / "over")
        c.llm.provider = "fixture"
        c.llm.source = None
        c.llm.attempts = 300
        c.llm.max_output = 1
        e = Engine(c)
        e.execute("create")
        e.gateway.fixture = lambda x: Fixture(synthetic(x).data, (80000, 40000))
        e.execute("life", actors=["A01"])
        cases["over"] = e.gateway.ledger.report()
        assert cases["over"]["blocked"] and cases["over"]["warning"]
    runs = []

    def inspect(e, report):
        inspect_run(e, report)
        report["adoptions"] = e.store.query("select count(*) n from adoptions")[0]["n"]
        assert report["adoptions"] == report["calls"]["potential"]["total"]

        if after_trial:
            after_trial(e, report)

    for days in (7, 30):
        a, b, c = [trial(days, seed, inspect) for seed in (1, 1, 2)]
        assert all(a[k] == b[k] for k in a if k != "seconds")
        assert all(a[k] != c[k] for k in ("digest", "business", "episodes"))
        runs.extend([a, b, c])
    assert not attempts
    baseline = root / "reports/p32-baseline/p32ab-results.json"
    if baseline.exists():
        old = json.loads(baseline.read_text())["runs"]
        assert all(
            a[k] == b[k]
            for a, b in zip(old, runs, strict=True)
            for k in ("digest", "business", "episodes")
        )
    results = {
        "python": sys.version,
        "sqlite": sqlite3.sqlite_version,
        "network_or_key_attempts": len(attempts),
        "runs": runs,
        "baseline_compared": baseline.exists(),
    }
    for name, obj in (("smoke", smoke), ("cases", cases), ("results", results)):
        (out / f"{name}.json").write_text(
            json.dumps(obj, ensure_ascii=False, indent=None if name == "results" else 2)
            + "\n"
        )


if __name__ == "__main__":
    main()
