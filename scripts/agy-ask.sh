#!/usr/bin/env bash
# agy-ask.sh: Thin wrapper over relay-ask.py for Gemini 4 Neon (via relay API).
# Usage:
#   agy-ask.sh <workdir> "<task>"
#   agy-ask.sh --copy <workdir> "<task>"
#   agy-ask.sh --files "a.ts,b.ts" <workdir> "<task>"
#   agy-ask.sh --claude <workdir> "<task>"   # call claude-opus-5-5 via relay API

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROVIDER="gemini"
ROLE="plan"
MODEL=""
FILES=""

while [ $# -gt 0 ]; do
  case "$1" in
    --copy)
      ROLE="copy"
      shift
      ;;
    --frontend)
      ROLE="frontend"
      PROVIDER="claude"
      shift
      ;;
    --claude)
      PROVIDER="claude"
      shift
      ;;
    --gemini)
      PROVIDER="gemini"
      shift
      ;;
    --model)
      MODEL="${2:?missing model}"
      shift 2
      ;;
    --files)
      FILES="${2:?missing files}"
      shift 2
      ;;
    -h|--help)
      sed -n '2,8p' "$0"
      exit 0
      ;;
    *)
      break
      ;;
  esac
done

WORKDIR="${1:?Usage: agy-ask.sh [--copy|--claude|--files f1,f2] <workdir> <task>}"
shift || true
TASK="${*:-}"

PY_ARGS=(--provider "$PROVIDER" --role "$ROLE" --workdir "$WORKDIR")
if [ -n "$MODEL" ]; then
  PY_ARGS+=(--model "$MODEL")
fi
if [ -n "$FILES" ]; then
  PY_ARGS+=(--files "$FILES")
fi

export PYTHONIOENCODING=utf-8

if [ -n "$TASK" ]; then
  exec python "$SCRIPT_DIR/relay-ask.py" "${PY_ARGS[@]}" "$TASK"
else
  exec python "$SCRIPT_DIR/relay-ask.py" "${PY_ARGS[@]}"
fi
