#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE PYTEST_ADDOPTS
umask 077
cd "$(dirname "$0")/.."
base=$PWD
old=fee0a9b0d8d666f1a7fb336892f1e81637ffa4e7
out=$(mktemp -d)
echo "隔离目录 $out"
git diff --check
git diff --exit-code "$old" -- configs shared eden-client reports/p34b2
# A private index also isolates the legacy *p34b2* scripts glob after a future commit.
(
 export GIT_DIR="$(git rev-parse --absolute-git-dir)" GIT_INDEX_FILE="$out/legacy.index" GIT_WORK_TREE="$out/old" GIT_OPTIONAL_LOCKS=0
 mkdir "$out/old"
 cd "$out/old"
 git read-tree "$old"
 git checkout-index --all
 ln -s "$base/.venv" .venv
 bash scripts/p34b2_acceptance.sh
)
pkg=eden-server/src/eden/p34b2a
testfile=eden-server/tests/test_p34b2a.py
cp -R "$out/old" "$out/new"
files=("$pkg"/*.py "$pkg/parameters.json" "$testfile" scripts/*p34b2a* reports/p34b2a/sample.json)
for file in "${files[@]}"; do
 mkdir -p "$out/new/$(dirname "$file")"
 cp "$file" "$out/new/$file"
done
cd "$out/new"
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
bash -n scripts/p34b2a_acceptance.sh
zsh -n scripts/run_p34b2a_local.zsh
ruff check eden-server scripts
ruff format --check "$pkg" "$testfile"
python -m eden validate
python -m json.tool "$pkg/parameters.json" >/dev/null
python -m pytest -q "$testfile"
python -m eden.p34b2a.validation prepare "$out/days"
python -m eden.p34b2a.validation verify "$out/days"
if [[ -d ~/.eden-p34b2-v1-B && -d ~/.eden-p34b2-v1-A ]]; then
 ./scripts/run_p34b2a_local.zsh --diagnose-history
else
 echo "历史未核实，禁止付费"
fi
for file in "${files[@]}"; do
 cmp "$file" "$base/$file"
 if grep -nE 'sk-[[:alnum:]_-]{16,}|Bearer [[:alnum:]]{8,}|/[U]sers/|[[:blank:]]+$' "$file" >/dev/null; then
    echo "请检查敏感内容或行尾空白 $file"; exit 1
 fi
done
git -C "$base" diff --check
echo "P3.4B-2A 离线验收结束，新增真实请求 0"
