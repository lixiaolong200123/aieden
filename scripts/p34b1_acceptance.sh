#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
umask 077
cd "$(dirname "$0")/.."
base=$PWD
out=$(mktemp -d)
echo "P3.4B-1 隔离目录 $out"
git diff --check
git diff --exit-code HEAD -- configs shared eden-client reports/p34a reports/p34a2 reports/p34a3
git ls-files -z -- configs shared eden-client eden-server reports scripts docs pytest.ini README.md | tar -cf - --null -T - | tar -xf - -C "$out"
mkdir -p "$out/eden-server/src/eden/p34b1" "$out/reports/p34b1"
cp eden-server/src/eden/p34b1/*.py "$out/eden-server/src/eden/p34b1/"
cp eden-server/tests/test_p34b1.py "$out/eden-server/tests/"
cp scripts/*p34b1* "$out/scripts/"
cp reports/p34b1/sample.json "$out/reports/p34b1/"
ln -s "$base/.venv" "$out/.venv"
export GIT_DIR="$(git rev-parse --absolute-git-dir)" GIT_WORK_TREE="$out" GIT_OPTIONAL_LOCKS=0
cd "$out"
export PATH="$out/.venv/bin:$PATH" PYTHONPATH="$out/eden-server/src"
bash -n scripts/p34b1_acceptance.sh
zsh -n scripts/run_p34b1_local.zsh
ruff check eden-server scripts
ruff format --check eden-server/src/eden/p34b1 eden-server/tests/test_p34b1.py
# Legacy suite already runs config, baseline pytest and the six long regressions.
if [[ -d ~/.eden-p34a3-v1-A && -d ~/.eden-p34a3-v1-B ]]; then
    PYTEST_ADDOPTS='--ignore=eden-server/tests/test_p34b1.py' bash scripts/p34a3_acceptance.sh
else
    PYTEST_ADDOPTS='--ignore=eden-server/tests/test_p34b1.py' bash scripts/p34a2_acceptance.sh
    echo "私有资料缺失，旧 A/B 和历史分支未验证，禁止付费"
    python -c 'from eden.p34a3.run import dry,public; from eden.p34a3.__main__ import PUBLIC,read,Path; assert public(dry(Path("mock343")))==read(PUBLIC)'
fi
python -m pytest -q eden-server/tests/test_p34b1.py
if [[ -d ~/.eden-p34a3-v1-A && -d ~/.eden-p34a3-v1-B ]]; then
    ./scripts/run_p34b1_local.zsh --diagnose-history
fi
python -m eden.p34b1.validation prepare "$out/days"
python -m eden.p34b1.validation verify "$out/days"
git diff --check
echo "离线验收结束，真实请求 0"
