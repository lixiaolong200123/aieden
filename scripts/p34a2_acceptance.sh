#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
out=$(mktemp -d)
echo "$out"
ruff check eden-server scripts
python -m eden validate
python -m pytest -q
python scripts/p32d0_acceptance.py --output-dir "$out/legacy"
python - "$out" <<'PY'
from pathlib import Path
import sys
from eden.p34a2 import PUBLIC, STRATEGIES, acceptance, dry, offline, read, p34a
out=Path(sys.argv[1])
runs=read(out/"legacy/comparison.json")["runs"]
assert len(runs)==6 and sum(r["replay_hits"] for r in runs)==10085
assert all(r["replay_hits"]==r["adoptions"] and r["digest"]==r["replay_digest"] and r["sqlite"]=="ok" and not r["foreign_key_errors"] for r in runs)
with offline():
    assert p34a.dry(out/"old")["end"]==1860
    assert p34a.replay(p34a.PUBLIC)["end"]==1860
    assert acceptance()==read(PUBLIC/"acceptance.json")
    for strategy in STRATEGIES:
        result=dry(out/strategy,strategy)
        assert result==read(PUBLIC/strategy/"summary.json")
        assert result["comparison"]["end"]==1860
        for g,v in result["groups"].items():
            assert v["total"]["mirrors"]==v["total"]["nodes"]
            for name in ("checkpoint.json","bundle.json"):
                assert read(out/strategy/g/name)==read(PUBLIC/strategy/g/name)
print("六轮 10085 条采纳、旧对照与四组双策略预演通过")
PY
for strategy in continue first; do
    for group in G0 G1 G2 G3; do
        python - "$out/$strategy/$group" <<'PY'
import sys
from pathlib import Path
from eden.p34a2_run import replay
folder=Path(sys.argv[1])
assert replay(folder)["record"]["end"]==1860
print(folder.parent.name,folder.name,"新进程回放通过，真实请求 0")
PY
    done
done
git diff --check
git diff --exit-code -- configs shared eden-client reports/p34a
