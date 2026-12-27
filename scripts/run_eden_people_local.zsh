#!/bin/zsh -f
unsetopt XTRACE VERBOSE
set -eu
cd "${0:A:h:h}"
unset PYTHONOPTIMIZE SSLKEYLOGFILE
export PYTHONPATH="$PWD/eden-server/src"
umask 077
exec "$PWD/.venv/bin/python" -B -m eden.p34b2b "$@"
