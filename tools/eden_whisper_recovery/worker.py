"""Only run in a disposable, tracked-only checkout."""

import json
import sys
from pathlib import Path

from scope import PROOF, ROOT, barrier, version


class Results:
    def __init__(self):
        self.rows = {}

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or not report.passed:
            state = report.outcome
            if report.failed:
                trace = str(report.longrepr)
                if (
                    "blocked_at_history_598" in trace
                    or 'inv_before_4dr == pin_4dr["evidence"]' in trace
                ):
                    state = "blocked_pin"
                else:
                    frames = [
                        f"{Path(x.reprfileloc.path).name}:{x.reprfileloc.lineno}"
                        for x in report.longrepr.reprtraceback.reprentries
                        if hasattr(x, "reprfileloc")
                    ]
                    print(report.nodeid, frames, file=sys.stderr)
                    if "test_people.py" in report.nodeid:
                        state = "failed:" + ",".join(frames)
            self.rows[report.nodeid] = state


def tests(paths):
    import pytest

    results = Results()
    code = pytest.main(
        ["-p", "no:cacheprovider", "--disable-warnings", "--tb=long", "-q", *paths],
        plugins=[results],
    )
    if code not in (0, 1):
        raise RuntimeError("pytest")
    print(json.dumps(results.rows, sort_keys=True))


if __name__ == "__main__":
    stage, action, *extra = sys.argv[1:]
    sys.addaudithook(barrier)
    version(stage)
    from tools.eden_chat_boundary_audit import audit

    audit.PROOF = ROOT / PROOF
    if action in ("core", "people"):
        if action == "people":
            paths = ["eden-server/tests/test_people.py"]
        else:
            paths = [
                "eden-server/tests/test_" + n + ".py"
                for n in [
                    "world",
                    "social",
                    "social_consistency",
                    "social_privacy",
                    "relay_provenance",
                    "boundaries",
                    "life",
                    "life_wire",
                    "pressure",
                    "p34a3",
                    "p34b1",
                    "p34b2",
                    "p34b2a",
                ]
            ]
            paths += [
                "tools/eden_talk_opportunity/tests",
                "tools/eden_effects_trial/tests",
                "tools/eden_encounter_followup/tests/test_menu_and_privacy.py",
            ]
        tests(paths)
    else:
        from bridge import run

        run(stage, action, extra)
    version(stage)
