"""Private pipe worker. No file export, transport or credential reader."""

import json
import os
import sys

from eden.memory import compact
from eden.pilot import require
from eden.projection import digest

from tools.eden_target_live import control

from .journal import MANIFEST, scan
from .visibility import replay

if __name__ == "__main__":
    os.umask(0o077)
    with control.isolated():
        m, rows, expected = json.load(sys.stdin)
        require(
            digest(m) == MANIFEST
            and digest([control.SOURCE, expected]) == control.DESIGN
        )
        scan(m, [(i, *row) for i, row in enumerate(rows, 1)])
        print(compact(replay(m, list(map(tuple, rows)), expected, True)))
