#!/usr/bin/env bash
# Local merge gate: runs every check on a clean tree and prints the SHA they ran on.
# Usage: scripts/verify.sh
#        VERIFY_WORKERS=auto scripts/verify.sh   # one worker per core in the parallel pass
#        VERIFY_SERIAL=1 scripts/verify.sh       # the whole suite in one pass, no pytest-xdist
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [ -n "$(git status --porcelain)" ]; then
  echo "verify: the working tree has uncommitted changes; commit or stash them first" >&2
  exit 1
fi
SHA="$(git rev-parse HEAD)"

step() { printf '\n== %s\n' "$1"; }

# The lock first, before any `uv run`: `uv run` would otherwise rewrite a stale `uv.lock` and
# the check after it would pass (security review 2026-11-27, F-06). From here on every `uv`
# command refuses to change the lock instead of updating it.
step "lockfile: uv.lock matches pyproject.toml"
uv lock --check
export UV_LOCKED=1

step "public repository guard: secrets, runtime data, private details"
uv run python scripts/check_public_safety.py

step "python: version"
uv run python --version

# Two passes cover every test once, as one `pytest` did: first, with pytest-xdist, every test
# that can share the machine; then, one at a time, the ones that cannot (`serial`) and the ones
# that drive Edge, Copilot or Enterprise Architect. VERIFY_WORKERS sets the workers of the
# first pass (a number or `auto`); VERIFY_SERIAL=1 runs the whole suite in one serial pass.
SHARED="not serial and not edge and not copilot and not ea"
if [ "${VERIFY_SERIAL:-0}" = "1" ]; then
  step "tests, one at a time (VERIFY_SERIAL=1)"
  uv run pytest
else
  step "tests, in parallel (${VERIFY_WORKERS:-4} workers): $SHARED"
  uv run pytest -n "${VERIFY_WORKERS:-4}" -m "$SHARED"
  step "tests, one at a time: serial, edge, copilot and ea"
  uv run pytest -m "not ($SHARED)"
fi

step "SEC matrix: rows, states, cited tests and requirements exist"
uv run python scripts/check_sec_matrix.py

step "openspec: specs and changes"
openspec validate --all --strict --no-interactive

step "the checks changed nothing in the tree"
if [ -n "$(git status --porcelain)" ]; then
  git status --porcelain >&2
  echo "verify: the checks changed the working tree (above); nothing may rewrite it" >&2
  exit 1
fi

printf '\nverify: PASS on %s\n' "$SHA"
