#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
out=$(mktemp -d)
echo "$out"
initial=$(python -c 'from eden.p33br_budget import code; print(code())')
bash scripts/p33b_acceptance.sh | tee "$out/regression.log"
git diff --exit-code -- reports/p33b
python - "$out" "$initial" <<'PY'
import sys
from pathlib import Path
from eden.memory import compact
from eden.p33br_audit import PLAN
from eden.p33br_budget import code
from eden.p33br_fixture import dry
out=Path(sys.argv[1])/"offline"
s=dry(out)
assert code()==sys.argv[2]
assert s["real_attempts"]==s["network_or_key_attempts"]==0
assert (s["attempts"],s["replayed"],s["complete_blocks"],s["wire_matches"])==(100,99,32,52)
(out/"acceptance.json").write_text(compact({"source":"模拟","code":code(),"plan":PLAN,"offline":"passed"})+"\n")
print("模拟验收通过",out,s["groups"],s["pairs"])
PY
