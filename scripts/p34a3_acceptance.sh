#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
umask 077
cd "$(dirname "$0")/.."
base=$PWD
out=$(mktemp -d)
echo "隔离目录 $out"
git diff --check
git diff --exit-code HEAD -- configs shared eden-client reports/p34a reports/p34a2
# Only project source and public regression evidence enter the temporary tree.
git ls-files -z -- configs shared eden-client eden-server reports scripts docs pytest.ini README.md | tar -cf - --null -T - | tar -xf - -C "$out"
mkdir -p "$out/eden-server/src/eden/p34a3" "$out/reports/p34a3"
cp eden-server/src/eden/p34a3/*.py "$out/eden-server/src/eden/p34a3/"
cp eden-server/tests/test_p34a3.py "$out/eden-server/tests/"
cp scripts/*p34a3* "$out/scripts/"
cp reports/p34a3/sample.json "$out/reports/p34a3/"
ln -s "$base/.venv" "$out/.venv"
export GIT_DIR="$(git rev-parse --absolute-git-dir)" GIT_WORK_TREE="$out" GIT_OPTIONAL_LOCKS=0
cd "$out"
export PATH="$out/.venv/bin:$PATH" PYTHONPATH="$out/eden-server/src"
bash -n scripts/p34a3_acceptance.sh
zsh -n scripts/run_p34a3_local.zsh
bash scripts/p34a2_acceptance.sh
./scripts/run_p34a3_local.zsh --replay
python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from eden import pilot_local
from eden.p33br_audit import Prefix
from eden.p34a3.history import Snapshot,evidence
from eden.p34a3.__main__ import validate
from eden.p34a3.run import dry
from eden.pilot import offline
with offline(), TemporaryDirectory() as tmp:
    if not pilot_local.directory().with_name(".eden-p34a2-v1").exists():
        print("历史私有证据缺失，历史未验证，付费阻断")
    else:
        h,b=evidence(Prefix(pilot_local.directory()))
        x=Snapshot(Path(tmp)/"origin",b)
        assert len(validate(x))==36
        result=dry(Path(tmp)/"mock",x)
        assert result["A"]["cost"]["attempts"]==8 and result["B"]["analysis"]["minutes"]==1860
        print("历史真实四组、36 组合及双实验内存模拟通过，历史估算微元",h["project"],"新增真实请求 0")
PY
