#!/usr/bin/env bash
set -euo pipefail
root=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
for script in scripts/*.sh tests/*.sh; do bash -n "$script"; done
echo 'Bash syntax checks passed.'
source scripts/lib.sh
interpreter=$(triad_find_python)
triad_python "$interpreter" -I -B "$(triad_native_path "$root/tests/test_relay_ask.py")"
bash tests/test_scripts.sh
echo 'All tests passed.'
