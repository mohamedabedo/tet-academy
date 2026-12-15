#!/usr/bin/env bash
# Fails if any guard test file differs from its pinned checksum.
# Guard tests are never edited to make them pass. Re-pinning is a deliberate,
# reviewed act: scripts/check_guards.sh --pin, with the reason in DECISIONS.md.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "${1:-}" == "--pin" ]]; then
  sha256sum tests/guards/*.py > tests/guards/GUARDS.sha256
  echo "pinned:"; cat tests/guards/GUARDS.sha256; exit 0
fi
sha256sum --check --strict tests/guards/GUARDS.sha256
