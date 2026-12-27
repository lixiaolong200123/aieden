#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE PYTEST_ADDOPTS
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/eden-server/src"
zsh -n scripts/run_eden_people_local.zsh
ruff check eden-server scripts
ruff format --check eden-server/src/eden/p34b2b eden-server/tests/test_people.py
python -m pytest -q eden-server/tests/test_people.py
python -m eden.p34b2b.history
./scripts/run_eden_people_local.zsh --dry-run
git diff --check
