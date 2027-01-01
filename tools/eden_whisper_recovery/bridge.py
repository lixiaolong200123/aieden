"""Explicit, process-local dependencies for the pinned read-only replay entry points."""

import json
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import evidence
from eden.pilot import offline
from scope import PACKAGES, PROOF, ROOT, barrier, check, isolated, version

from tools.eden_chat_boundary_audit import audit
from tools.eden_encounter_followup import control, history

PIN_LINE = 'require(inv_before_4dr == pin_4dr["evidence"])'


def isolated_4er(root):
    check(root == history.ROOT, "root")
    result = json.loads(isolated("E", "seal"))
    check(
        all(
            result[k] == v
            for k, v in {
                "status": "complete",
                "real": True,
                "sealed": True,
                "no_resume": True,
                "last_committed_minute": 1860,
                "commits": 18,
                "valid": 1,
            }.items()
        ),
        "seal",
    )
    return result


class ReplayProcesses:
    """Scope the legacy -c runners to the same proof path, including grandchildren."""

    def __init__(self, stage, new):
        self.stage = stage
        self.new = new

    def run(self, cmd, **kwargs):
        check(cmd[0] == sys.executable and cmd[-2] == "-c", "child")
        start = f"import sys; sys.path.insert(0,{str(Path(__file__).parent)!r}); from bridge import child; child({self.stage!r},{self.new!r});\n"
        kwargs.pop("check", None)
        proc = subprocess.run([*cmd[:-1], start + cmd[-1]], check=False, **kwargs)
        if proc.returncode:
            if not self.new and PIN_LINE in proc.stderr:
                raise RuntimeError("blocked_at_history_598")
            print(
                [s.strip() for s in proc.stderr.splitlines() if 'File "' in s][-6:],
                file=sys.stderr,
            )
            raise RuntimeError("replay child failed")
        return proc


def child(stage, new):
    sys.addaudithook(barrier)
    version(stage)
    audit.PROOF = ROOT / PROOF
    if new:
        history.verify_host_evidence_under_lock = evidence.verify
        if stage == "C":
            from compare import binding, compare_cells

            from tools.eden_whisper_scope import report

            original = report.run_historical_2105_verification

            def checked_replay(*, run_isolated_checkout):
                obs = original(run_isolated_checkout=run_isolated_checkout)
                binding(
                    obs["handoff"]["point_2104"], obs["validation"]["batch_signature"]
                )
                compare_cells(obs["matrix"])
                return obs

            report.run_historical_2105_verification = checked_replay


@contextmanager
def dependencies(stage, new):
    with ExitStack() as stack:
        if new:
            stack.enter_context(
                patch.object(
                    history, "verify_host_evidence_under_lock", evidence.verify
                )
            )
        if stage != "E":
            from tools.eden_crossday_verify import history as a

            runner = import_module(
                "tools." + PACKAGES[stage] + (".report" if stage == "C" else ".runner")
            )
            stack.enter_context(
                patch.object(runner, "subprocess", ReplayProcesses(stage, new))
            )
            if new:
                stack.enter_context(
                    patch.object(a, "verify_4er_isolated_checkout", isolated_4er)
                )
        yield


def run(stage, action, extra):
    from worker import tests

    with dependencies(stage, action != "old"):
        if action in {"old", "new"}:
            tests(["tools/" + PACKAGES[stage] + "/tests"])
        elif action == "seal":
            with offline():
                print(json.dumps(control.verify()))
        elif action == "matrix":
            from tools.eden_whisper_scope import report

            result = report.generate_all(out_dir=Path(extra[0]))
            check(result["engineering_status"] == "PASS", "matrix_gates")
            print(json.dumps(result))
