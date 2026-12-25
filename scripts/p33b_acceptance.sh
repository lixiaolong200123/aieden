#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
out=$(mktemp -d)
echo "$out"
bash scripts/p33_acceptance.sh | tee "$out/regression.log"
git diff --exit-code -- reports/p33 configs shared eden-client
python - "$out" <<'PY'
import sys
from pathlib import Path
from eden.p33b import dry
from eden.memory import compact
out=Path(sys.argv[1])/"offline"
s=dry(out)
assert s["real_attempts"]==s["network_or_key_attempts"]==0
assert s["replayed"]==100 and s["complete_blocks"]==33 and len(s["stimuli"])==10
(out/"acceptance.json").write_text(compact({"manifest":s["manifest"],"offline":"passed"})+"\n")
print("P3.3B 离线验收通过",out,s["manifest"])
PY
