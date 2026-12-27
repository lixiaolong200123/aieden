#!/bin/zsh -f
unsetopt XTRACE VERBOSE
set -eu
cd "${0:A:h:h}"
export PYTHONPATH="$PWD/eden-server/src"
unset PYTHONOPTIMIZE SSLKEYLOGFILE
umask 077
exec "$PWD/.venv/bin/python" -B -m eden.p34b2a "$@"
