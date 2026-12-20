#!/bin/sh
# x86_64 Linux extras bootstrap: reuse the pinned minimal venv, add free OSS
# extras (LanceDB memory, CEL, MCP, FastAPI), install the local adapter
# package editable, then run the separate adapter and extras suites.
#
# The 40-test offline workflow suite is still run by scripts/bootstrap.sh
# first; counts are reported separately (40 offline + adapter + extras).
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VENV=${VENV_DIR:-"$HERE/.venv"}

"$HERE/scripts/bootstrap.sh"

"$VENV/bin/pip" install -q --no-cache-dir --prefer-binary \
  -r "$HERE/requirements-extras.txt"
"$VENV/bin/pip" install -q --no-cache-dir --no-deps -e "$HERE"

if [ -x "$VENV/bin/coverage" ]; then
  set +e
  "$VENV/bin/coverage" run --source="$HERE/vektorflow_crewai" -m pytest -q \
    "$HERE/harness/test_adapter.py" \
    "$HERE/harness/test_extras.py" \
    -p no:cacheprovider "$@"
  rc=$?
  set -e
  "$VENV/bin/coverage" report -m || true
  exit "$rc"
fi

exec "$VENV/bin/python" -m pytest -q \
  "$HERE/harness/test_adapter.py" \
  "$HERE/harness/test_extras.py" \
  -p no:cacheprovider "$@"
