import pytest
from eden.pilot import Conflict

from tools.eden_target_live import control, runner
from tools.eden_target_recovery.journal import locked


def test_original_failure():
    if control.fresh():
        pytest.skip("private evidence absent")
    with locked(), pytest.raises(Conflict) as error:
        runner.replay()
    (frame,) = [f for f in error.traceback if f.name == "analyze"]
    assert frame.lineno + 1 in (116, 117, 118)
    scope = frame.frame.f_locals
    assert scope["end"] == 1860
    assert all(
        (scope["a"], ident, m, k) in scope["episodes"]
        for ident, m, k in scope["row"]["episodes"]
    )
    assert [(v[1], v[2]) for v in scope["row"]["episodes"] if v[1] >= scope["t"]] == [
        (1298, "search")
    ]
    assert scope["a"] == "A03" and scope["t"] == 1298


def test_independent_processes_and_public_output():
    import json
    import os
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    from tools.eden_target_recovery.journal import inventory

    if control.fresh():
        pytest.skip("private evidence absent")
    folder = control.directory()
    before = inventory(folder)
    public = Path("reports/p34b2c3b-r/summary.json").read_bytes()
    for _ in range(2):
        output = subprocess.check_output(
            [sys.executable, "-B", "-m", "tools.eden_target_recovery", "--audit", "B"],
            env={
                "PATH": os.defpath,
                "HOME": str(Path.home()),
                "PYTHONPATH": "eden-server/src",
                "TMPDIR": tempfile.gettempdir(),
            },
        )
        assert output == public
        assert inventory(folder) == before
    report = json.loads(public)
    assert report["recovery_status"] == "recovered_unsealed"
    assert report["same_minute"][0]["target"] == "A01"
