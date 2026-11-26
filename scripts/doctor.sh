#!/usr/bin/env bash
set -euo pipefail
script_dir=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/lib.sh"

ping=false
case "$#:${1-}" in
  0:) ;;
  1:--ping) ping=true ;;
  1:-h|1:--help) echo 'Usage: doctor.sh [--ping]'; exit 0 ;;
  *) triad_error 'usage: doctor.sh [--ping]' ;;
esac
failures=0
report() {
  local status=$1 detail=$2
  detail=${detail//$'\r'/}
  printf '%s %s\n' "$status" "${detail//$'\n'/ | }"
  if [[ $status == FAIL ]]; then failures=1; fi
}

if ((BASH_VERSINFO[0] < 4)); then
  report warn "bash $BASH_VERSION (older than 4)"
else
  report ok "bash $BASH_VERSION"
fi
if interpreter=$(triad_find_python 2>&1); then
  report ok "python: $interpreter (3.8+)"
else
  report FAIL "$interpreter"
  interpreter=''
fi
if version=$(git --version 2>&1); then report ok "$version"; else report FAIL "git: $version"; fi
if ! codex=$(triad_find_codex 2>&1); then
  report FAIL "$codex"
elif version=$("$codex" --version 2>&1); then
  report ok "codex: $version"
else
  report FAIL "codex: $codex --version failed: $version"
fi
relay=$(triad_native_path "$script_dir/relay-ask.py")
for provider in claude gemini; do
  if [[ -z $interpreter ]]; then
    report FAIL "relay $provider: requires Python"
    continue
  fi
  if detail=$(triad_python "$interpreter" -I "$relay" --dry-run --provider "$provider" </dev/null 2>&1); then
    report ok "$detail"
  else
    report FAIL "$detail"
    continue
  fi
  if $ping; then
    if detail=$(triad_python "$interpreter" -I "$relay" --provider "$provider" --role custom --max-tokens 2048 'Reply with OK' 2>&1); then
      report ok "ping $provider"
    else
      report FAIL "ping $provider: $detail"
    fi
  fi
done
exit "$failures"
