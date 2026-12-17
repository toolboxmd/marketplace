#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Bypass macOS /usr/bin/git xcrun shim overhead when Xcode/CLT git is available.
if command -v xcrun >/dev/null 2>&1; then
  real_git="$(xcrun -f git 2>/dev/null || true)"
  if [[ -n "$real_git" && -x "$real_git" ]]; then
    export PATH="$(dirname "$real_git"):$PATH"
  fi
fi

tests=(
  test_catalog.py
  test_project_record_ingestion.py
  test_toolybara_bootstrap.py
  test_toolybara_promotion.py
  test_toolybara_proof.py
  test_toolybara_modules.py
  test_release_version_commit.py
)

tmpdir="$(mktemp -d "${TMPDIR:-/tmp}/marketplace-tests.XXXXXX")"
trap 'rm -rf "$tmpdir"' EXIT

pids=()
for t in "${tests[@]}"; do
  PYTHONDONTWRITEBYTECODE=1 python3 -B "$here/$t" >"$tmpdir/$t.log" 2>&1 &
  pids+=("$!")
done

failed=0
for i in "${!tests[@]}"; do
  t="${tests[$i]}"
  if wait "${pids[$i]}"; then
    summary="$(grep -E '^Ran [0-9]+ tests? in ' "$tmpdir/$t.log" | tail -n 1 || true)"
    printf 'PASS %s (%s)\n' "$t" "${summary:-ok}"
  else
    status=$?
    failed=1
    printf 'FAIL %s (exit %d)\n' "$t" "$status" >&2
    cat "$tmpdir/$t.log" >&2
  fi
done

exit "$failed"
