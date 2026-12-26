#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
initial=$(python -c 'from eden.p34a import manifest,digest; print(digest(manifest()))')
bash scripts/p33br_acceptance.sh
git diff --exit-code -- reports/p33br
python - <<'PY'
from eden.p34a import PUBLIC,dry
print(dry(PUBLIC)["people"])
PY
python - "$initial" <<'PY'
import sys
from eden.p34a import PUBLIC,acceptance,replay
from eden.p34a_run import save
s=replay(PUBLIC)
assert s["end"]==1860 and not s["real_attempts"] and len(s["edges"])==6
assert sys.argv[1]==acceptance()["terms"]
save(PUBLIC/"acceptance.json",acceptance())
print("P3.4A 全新进程离线验收通过")
PY
