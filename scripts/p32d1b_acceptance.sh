#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE SSLKEYLOGFILE
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
out=$(mktemp -d)
base=$(mktemp -d)
echo "$out"
mkdir "$out/dry-run"
git archive d189cd3 eden-server/src/eden configs | tar -x -C "$base"
PYTHONPATH="$base/eden-server/src" python scripts/p32d1b_repro.py > "$out/before.json"
python scripts/p32d1b_repro.py > "$out/after.json"
ruff check eden-server scripts | tee "$out/ruff.txt"
python -m eden validate | tee "$out/validate.txt"
python -m eden deepseek-smoke --dry-run > "$out/smoke.json"
python -m eden deepseek-pilot --dry-run > "$out/dry-run/report.json"
python -m pytest -q | tee "$out/pytest.txt"
python scripts/p32d0_acceptance.py --output-dir "$out/final"
python scripts/p32d1b_check.py "$out"
git diff --exit-code -- shared reports/p32d0 reports/p32c reports/p32d1a
git diff --check
