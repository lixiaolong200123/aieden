#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE PYTEST_ADDOPTS
umask 077
cd "$(dirname "$0")/.."
base=$PWD
git diff --check
git diff --exit-code HEAD -- configs shared eden-client reports/p34b1
# B-1 creates its own isolated worktrees and runs the old suite + long regressions.
bash scripts/p34b1_acceptance.sh
out=$(mktemp -d)
echo "P3.4B-2 隔离目录 $out"
git ls-files -z -- configs shared eden-server reports scripts docs pytest.ini README.md | tar -cf - --null -T - | tar -xf - -C "$out"
pkg=eden-server/src/eden/p34b2
testfile=eden-server/tests/test_p34b2.py
mkdir -p "$out/$pkg" "$out/reports/p34b2"
cp "$pkg"/*.py "$pkg"/parameters.json "$out/$pkg/"
cp "$testfile" "$out/eden-server/tests/"
cp scripts/*p34b2* "$out/scripts/"
cp reports/p34b2/sample.json "$out/reports/p34b2/"
ln -s "$base/.venv" "$out/.venv"
cd "$out"
export PATH="$out/.venv/bin:$PATH" PYTHONPATH="$out/eden-server/src"
bash -n scripts/p34b2_acceptance.sh
zsh -n scripts/run_p34b2_local.zsh
ruff check eden-server scripts
ruff format --check "$pkg" "$testfile"
python -m eden validate
python -m json.tool "$pkg/parameters.json" >/dev/null
if ! git -C "$base" ls-files --error-unmatch "$testfile" >/dev/null 2>&1; then
    python -m pytest -q "$testfile"
else
    echo "新增测试已随旧链 pytest 自动发现，不重复计数"
fi
python -m eden.p34b2.validation prepare "$out/days"
python -m eden.p34b2.validation verify "$out/days"
if [[ -d ~/.eden-p34b1-v1 ]]; then
    ./scripts/run_p34b2_local.zsh --diagnose-history
else
    echo "缺少历史资料，历史未验，禁止付费"
fi
for file in "$pkg"/*.py "$pkg"/parameters.json "$testfile" scripts/*p34b2* reports/p34b2/sample.json; do
    cmp "$file" "$base/$file"
    if grep -nE 'sk-[[:alnum:]_-]{16,}|Bearer [[:alnum:]]{8,}|/[U]sers/|[[:blank:]]+$' "$file" >/dev/null; then
        echo "请检查敏感内容或行尾空白 $file"; exit 1
    fi
done
git -C "$base" diff --check
echo "P3.4B-2 离线验收结束，新增真实请求 0"
