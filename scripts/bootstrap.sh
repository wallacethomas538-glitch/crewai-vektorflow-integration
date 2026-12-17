#!/bin/sh
# Fetch crewAI at the pinned commit (no fork), build a minimal venv and run
# the 40 workflow integration tests against the loopback provider clones.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CREWAI_COMMIT=bb07bbc1418718aea632550b16b7ec3194f1f46e
CREWAI_REPO=https://github.com/crewAIInc/crewAI.git
SRC_DIR=${CREWAI_DIR:-"$HOME/.cache/crewai-src"}
VENV=${VENV_DIR:-"$HERE/.venv"}
PY=${PYTHON:-python3}

if [ ! -d "$SRC_DIR/.git" ]; then
  mkdir -p "$SRC_DIR"
  git -C "$SRC_DIR" init -q
  git -C "$SRC_DIR" remote add origin "$CREWAI_REPO"
fi
# Partial + sparse checkout: only the `lib` tree is fetched/checked out,
# avoiding the large docs directory of the upstream repo.
git -C "$SRC_DIR" sparse-checkout init --cone
git -C "$SRC_DIR" sparse-checkout set lib
if ! git -C "$SRC_DIR" cat-file -e "$CREWAI_COMMIT^{commit}" 2>/dev/null; then
  git -C "$SRC_DIR" fetch --depth 1 --filter=blob:none origin "$CREWAI_COMMIT"
fi
git -C "$SRC_DIR" checkout -q --detach "$CREWAI_COMMIT"

if [ ! -x "$VENV/bin/python" ]; then
  "$PY" -m venv "$VENV"
fi
"$VENV/bin/pip" install -q --no-cache-dir --prefer-binary -r "$HERE/requirements-min.txt"
"$VENV/bin/pip" install -q --no-cache-dir --no-deps \
  -e "$SRC_DIR/lib/crewai-core" -e "$SRC_DIR/lib/cli" -e "$SRC_DIR/lib/crewai"

exec "$VENV/bin/python" -m pytest -q "$HERE/harness/test_workflows.py" -p no:cacheprovider "$@"
