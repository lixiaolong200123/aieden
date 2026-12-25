#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
out=$(mktemp -d)
echo "$out"
bash scripts/p32d1b_acceptance.sh | tee "$out/regression.log"
python - "$out" <<'PY'
import sys
from pathlib import Path
from eden.p33 import dry
s = dry(Path(sys.argv[1]) / "offline")
assert s["real_attempts"] == 0 and s["complete_blocks"] == 10
print("P3.3 离线通过，24 项，10 个完整块，真实派发 0。")
PY
git diff --exit-code -- shared reports/p32d1b
git diff --check
