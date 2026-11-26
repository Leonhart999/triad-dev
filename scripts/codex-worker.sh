#!/usr/bin/env bash
# codex-worker: Controlled wrapper around `codex.exe exec` for triad-dev skill.
# Disallows unrestricted bypass flags; defaults to workspace-write + GPT-6.2 Astra xhigh.
#
# Usage:
#   codex-worker <workdir> "<task>"
#   codex-worker --resume <session_id> <workdir> "<followup>"
#   codex-worker --review <workdir> "<target_or_instruction>"   # uses gpt-6.2-sol (high)
#   codex-worker --review --deep <workdir> "<target>"           # uses gpt-6.2-sol (xhigh)

set -euo pipefail

MODEL="gpt-6.2-astra"
EFFORT="xhigh"
SANDBOX="workspace-write"
RESUME_ID=""
MODE="worker"
OUT_FILE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --resume)
      RESUME_ID="${2:?missing session_id}"
      shift 2
      ;;
    --review)
      MODE="review"
      MODEL="gpt-6.2-sol"
      EFFORT="high"
      SANDBOX="read-only"
      shift
      ;;
    --deep)
      EFFORT="xhigh"
      shift
      ;;
    --model)
      MODEL="${2:?missing model}"
      shift 2
      ;;
    --effort)
      EFFORT="${2:?missing effort}"
      shift 2
      ;;
    -o|--output-last-message)
      OUT_FILE="${2:?missing output file}"
      shift 2
      ;;
    -h|--help)
      sed -n '2,10p' "$0"
      exit 0
      ;;
    *)
      break
      ;;
  esac
done

WORKDIR="${1:?Usage: codex-worker [--resume <id> | --review] <workdir> <task>}"
shift || true
TASK="${*:-}"
if [ -z "$TASK" ] && [ ! -t 0 ]; then
  TASK="$(cat)"
fi
if [ -z "$TASK" ]; then
  echo "Error: missing task prompt" >&2
  exit 2
fi

resolve_codex_bin() {
  local found=""
  found="$(command -v codex 2>/dev/null || true)"
  if [ -n "$found" ] && [ -x "$found" ]; then
    echo "$found"
    return 0
  fi

  # Resolve via WindowsApps execution aliases (no directory listing on WindowsApps needed)
  local alias_exe target pkg_dir
  for alias_exe in \
    "${LOCALAPPDATA:-}/Microsoft/WindowsApps/chatgpt-desktop.exe" \
    "${LOCALAPPDATA:-}/Microsoft/WindowsApps/codex-core-command-runner.exe" \
    "${LOCALAPPDATA:-}/Microsoft/WindowsApps/OpenAI.Codex_2p2nqsd0c76g0/chatgpt-desktop.exe"; do
    if [ -L "$alias_exe" ] || [ -e "$alias_exe" ]; then
      target="$(readlink -f "$alias_exe" 2>/dev/null || readlink "$alias_exe" 2>/dev/null || true)"
      target="${target//$'\r'/}"
      if [ -n "$target" ]; then
        pkg_dir="${target%%/app/*}"
        if [ -x "${pkg_dir}/app/resources/codex.exe" ]; then
          echo "${pkg_dir}/app/resources/codex.exe"
          return 0
        fi
      fi
    fi
  done

  # Fallback: query AppxPackage install location via PowerShell (handles version upgrades)
  if command -v powershell.exe >/dev/null 2>&1; then
    local win_loc unix_loc
    win_loc="$(powershell.exe -NoProfile -Command "(Get-AppxPackage -Name 'OpenAI.Codex' | Sort-Object Version -Descending | Select-Object -First 1).InstallLocation" 2>/dev/null | tr -d '\r' || true)"
    if [ -n "$win_loc" ]; then
      unix_loc="$(cygpath -u "$win_loc" 2>/dev/null || true)"
      if [ -n "$unix_loc" ] && [ -x "${unix_loc}/app/resources/codex.exe" ]; then
        echo "${unix_loc}/app/resources/codex.exe"
        return 0
      fi
    fi
  fi

  # Last resort: glob in case WindowsApps directory is readable
  shopt -s nullglob
  local candidates=(/c/Program\ Files/WindowsApps/OpenAI.Codex_*/app/resources/codex.exe)
  shopt -u nullglob
  if [ ${#candidates[@]} -gt 0 ]; then
    local last="${candidates[${#candidates[@]}-1]}"
    if [ -x "$last" ]; then
      echo "$last"
      return 0
    fi
  fi

  return 1
}

CODEX_BIN="$(resolve_codex_bin || true)"

if [ -z "$CODEX_BIN" ]; then
  echo "Error: codex.exe not found" >&2
  exit 1
fi

EXTRA_ARGS=()
if [ -n "$OUT_FILE" ]; then
  EXTRA_ARGS+=(-o "$OUT_FILE")
fi

if [ "$MODE" = "review" ]; then
  REVIEW_PROMPT=$'请对当前工作区改动执行严格但务实的代码审查，只报告有真实复现路径的问题。\n输出按两级分类：\n1. [阻断级 Blocker]：会导致算错数/丢数据/越权/发错外部消息/发布事故，且能写清具体触发输入或状态路径的问题。\n2. [建议级 Suggestion]：边界情况、代码结构或可维护性建议（不阻断上线）。\n如果无阻断级问题，请明确写出：VERDICT: PASS。\n\n审查范围与补充要求：\n'"${TASK}"

  exec "$CODEX_BIN" exec \
    -C "$WORKDIR" \
    -m "$MODEL" \
    -c "model_reasoning_effort=\"${EFFORT}\"" \
    -s read-only \
    --skip-git-repo-check \
    "${EXTRA_ARGS[@]}" \
    "$REVIEW_PROMPT"
fi

if [ -n "$RESUME_ID" ]; then
  exec "$CODEX_BIN" exec resume \
    "$RESUME_ID" \
    -m "$MODEL" \
    -c "model_reasoning_effort=\"${EFFORT}\"" \
    "${EXTRA_ARGS[@]}" \
    "$TASK"
fi

exec "$CODEX_BIN" exec \
  -C "$WORKDIR" \
  -m "$MODEL" \
  -c "model_reasoning_effort=\"${EFFORT}\"" \
  -s "$SANDBOX" \
  --skip-git-repo-check \
  "${EXTRA_ARGS[@]}" \
  "$TASK"
