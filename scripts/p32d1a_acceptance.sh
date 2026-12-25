#!/bin/bash
set -euo pipefail
unset DEEPSEEK_API_KEY PYTHONOPTIMIZE
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
out=$(mktemp -d)
echo "$out"
baseline=$(mktemp -d)
git archive fba8002 eden-server/src/eden configs | tar -x -C "$baseline"
PYTHONPATH="$baseline/eden-server/src" python scripts/p32d1a_repro.py > "$out/before_world.json"
python scripts/p32d1a_repro.py > "$out/after.json"
ruff check eden-server scripts | tee "$out/ruff.txt"
python -m eden validate | tee "$out/validate.txt"
python -m eden deepseek-smoke --dry-run > "$out/smoke.json"
python -m pytest -q | tee "$out/pytest.txt"
python scripts/p32d0_acceptance.py --output-dir "$out/final"
python scripts/p32d1a_readiness.py "$out" > "$out/readiness.json"
git diff --exit-code -- shared reports/p32d0 reports/p32c
git diff --check
