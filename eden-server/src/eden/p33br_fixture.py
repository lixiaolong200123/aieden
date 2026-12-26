"""No private ledger or credential access. Reproduce the original schemas."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from . import p33, p33_budget, p33_run, pilot, pilot_report
from .memory import compact
from .p33b import EVIDENCE
from .p33b_budget import Batch, Scope, history
from .p33b_report import save
from .p33b_run import fixture, run
from .p33b_scene import OLD
from .p33br_audit import DB, Prefix, rebuild
from .p33br_budget import Recovery, evidence, exclusive, reconcile, terms
from .pilot import require


def synthetic(folder):
    first = folder / "pilot"
    first.mkdir()
    p = pilot.Pilot(folder / "pilot-world")
    p.execute(first / DB, "fixture-credential", httpx.MockTransport(pilot.synthetic))
    with p.stage.write() as db:
        db.execute("CREATE TABLE outcome(result TEXT)")
        db.execute("INSERT INTO outcome VALUES(?)", (compact(pilot_report.report(p)),))
    first.with_suffix(".initialized").write_text(p.stage.scope)
    p.stage.db.close()
    for source, name in ((OLD, ".eden-p33-v1"), (EVIDENCE, ".eden-p33b-v1")):
        root = folder / name
        root.mkdir()
        m = p33.read(source / "manifest.json")
        p33.freeze(root, m, p33.read(source / "pair_checks.json"))
        if source == OLD:
            s = p33_budget.Batch(
                root / DB,
                p33_budget.Scope(True),
                m,
                p33_budget.legacy(first, True),
                lambda: True,
            )
            _, stop = p33_run.run(
                s,
                folder / "second",
                "fixture-credential",
                httpx.MockTransport(pilot.synthetic),
            )
        else:
            s = Batch(root / DB, Scope(True), m, history(first, True), lambda: True)
            seen = []

            def handler(req, seen=seen):
                seen.append(sha256(req.content).hexdigest())
                if len(seen) == 48:
                    raise TimeoutError
                return pilot.synthetic(req)

            rows, stop = run(
                s, folder / "third", "fixture-credential", httpx.MockTransport(handler)
            )
            require(len(seen) == 48)
            save(root, rows, s, stop)
        root.with_suffix(".initialized").write_text(s.scope)
        with s.write():
            s.event("batch", stop)
        s.db.close()
    return Prefix(first, True)


def dry(out):
    from .p33br_report import export, merge

    with pilot.offline() as blocked, TemporaryDirectory() as tmp:
        folder = Path(tmp)
        a = synthetic(folder)
        rebuild(folder / "plan", a.m, a.checks)
        before = merge(a)[1]
        require(
            before["attempts"] == 48
            and before["replayed"] == 47
            and before["bill"]["faults"]
        )
        bill = reconcile(a, evidence(a, "未扣费", "offline-zero", 0))
        seen = []
        transport = fixture("经历")

        async def handler(req):
            seen.append(sha256(req.content).hexdigest())
            require(
                req.extensions["timeout"]
                == {"connect": 4, "pool": 60, "write": 60, "read": 60}
            )
            return await transport.handle_async_request(req)

        with exclusive(a) as lock:
            stage = Recovery(a, terms(a, bill["records"]), lock)
            _, stop = run(
                stage,
                folder / "fourth",
                "fixture-credential",
                httpx.MockTransport(handler),
            )
            require(
                stage.report()["blocked"] and len(seen) == 52 and stop == "清单结束"
            )
            with stage.write():
                stage.event("batch", stop)
            stage.db.close()
        require(seen == [c["quote"]["sha256"] for c in a.cases[48:]] and a.unchanged())
        rows, s = merge(a)
        require(
            s["pairs"] == [12, 11, 11]
            and s["groups"]
            == {
                "E5": [20, 20, 10],
                "E7": [36, 35, 11],
                "E6": [24, 24, 6],
                "E8": [20, 20, 5],
            }
        )
        s.update(
            network_or_key_attempts=len(blocked),
            wire_matches=len(seen),
            original_unchanged=True,
        )
        export(out, rows, s)
        return s
