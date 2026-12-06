#!/usr/bin/env bash
# Reproducible test entry point for ANY copy of this tree, whatever its
# directory name. The suite must run from the tree root: the tests resolve
# the packages relative to their own file (tests/.. = the repo root), and
# several tests bind a loopback HTTP server on 127.0.0.1:0 - run this in an
# environment that permits loopback sockets.
#
#   bash run-tests.sh            # full suite
#   bash run-tests.sh tests.test_public_wallet_wiring   # one module
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
if [ "$#" -gt 0 ]; then
  exec python3 -m unittest "$@"
fi
# Two-stage gate: the core suite first, then the indexer v2 API tests
# (maza_indexer/tests) so the standard entry point covers both roots
# (judge polish, adoption round 06fffc2). A failing stage aborts (set -e);
# the exit code is the LAST stage's.
python3 -m unittest discover -s tests
exec python3 -m unittest discover -s maza_indexer/tests -t .
