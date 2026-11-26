#!/usr/bin/env bash
# Shared discovery and argument handling for Git Bash and Unix shells.

export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
# Keep cd in command substitutions silent and relative to the caller.
unset CDPATH

triad_error() {
  printf 'Error: %s\n' "$*" >&2
  exit 2
}

triad_require_value() {
  case ${2-} in ''|-*) triad_error "missing value for $1" ;; esac
}

# A recognised option in the task position means the caller put it after <workdir>;
# running anyway would silently drop it (e.g. a review running as a writable worker).
triad_reject_flag_task() {
  local task=$1 flag
  shift
  for flag in "$@"; do
    if [[ $task == "$flag" ]]; then
      triad_error "options must come before <workdir> (got '$task' as the task); to send it as task text, pipe it via stdin"
    fi
  done
}

# Make relative PATH entries (including an empty one, meaning ".") absolute against the
# caller's directory, so that changing into a checkout cannot pick up its executables.
triad_anchor_path() {
  local entry anchored=''
  while IFS= read -r -d : entry; do
    case $entry in
      /*|[a-zA-Z]:[\\/]*) ;;
      '') entry=$PWD ;;
      *) entry=$PWD/$entry ;;
    esac
    anchored=${anchored:+$anchored:}$entry
  done <<EOF
$PATH:
EOF
  PATH=$anchored
}

triad_native_path() {
  if command -v cygpath >/dev/null 2>&1; then
    cygpath -m -- "$1"
  else
    printf '%s\n' "$1"
  fi
}

triad_python() {
  local interpreter=$1
  shift
  if [[ $interpreter == 'py -3' ]]; then
    py -3 "$@"
  else
    "$interpreter" "$@"
  fi
}

triad_find_python() {
  local probe='import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)'
  local candidate
  local candidates=(python3 python 'py -3')
  if [[ ${TRIAD_PYTHON+x} ]]; then candidates=("$TRIAD_PYTHON"); fi
  for candidate in "${candidates[@]}"; do
    if triad_python "$candidate" -c "$probe" >/dev/null 2>&1; then
      printf '%s\n' "$candidate"
      return
    fi
  done
  echo 'Python 3.8 or newer is required; install it or set TRIAD_PYTHON' >&2
  return 1
}

triad_find_codex() {
  local candidate alias_exe target location
  if [[ -n ${CODEX_BIN:-} && -f $CODEX_BIN && -x $CODEX_BIN ]]; then
    # Resolve a relative override before the worker changes directory.
    case $CODEX_BIN in
      /*|[a-zA-Z]:*) printf '%s\n' "$CODEX_BIN" ;;
      *) printf '%s/%s\n' "$PWD" "$CODEX_BIN" ;;
    esac
    return
  fi
  if candidate=$(command -v codex); then
    # A relative PATH entry would resolve differently after the worker changes directory.
    case $candidate in
      /*|[a-zA-Z]:*) printf '%s\n' "$candidate" ;;
      *) printf '%s/%s\n' "$PWD" "$candidate" ;;
    esac
    return
  fi
  if [[ -n ${LOCALAPPDATA:-} ]]; then
    for alias_exe in "$LOCALAPPDATA/Microsoft/WindowsApps/"{chatgpt-desktop.exe,codex-core-command-runner.exe,OpenAI.Codex_2p2nqsd0c76g0/chatgpt-desktop.exe}; do
      [[ -e $alias_exe || -L $alias_exe ]] || continue
      target=$(readlink -f "$alias_exe" 2>/dev/null || readlink "$alias_exe" 2>/dev/null) || continue
      target=${target%$'\r'}
      candidate=${target%%/app/*}/app/resources/codex.exe
      if [[ -x $candidate ]]; then printf '%s\n' "$candidate"; return; fi
    done
  fi
  if command -v powershell.exe >/dev/null && command -v cygpath >/dev/null; then
    location=$(powershell.exe -NoProfile -Command "(Get-AppxPackage -Name 'OpenAI.Codex' | Sort-Object Version -Descending | Select-Object -First 1).InstallLocation" 2>/dev/null) || location=''
    if [[ -n $location ]]; then
      candidate=$(cygpath -u "${location%$'\r'}")/app/resources/codex.exe
      if [[ -x $candidate ]]; then printf '%s\n' "$candidate"; return; fi
    fi
  fi
  for candidate in /c/Program\ Files/WindowsApps/OpenAI.Codex_*/app/resources/codex.exe \
      /opt/homebrew/bin/codex /usr/local/bin/codex "${HOME}/.local/bin/codex" "${HOME}/.npm-global/bin/codex"; do
    if [[ -x $candidate ]]; then printf '%s\n' "$candidate"; return; fi
  done
  echo 'codex CLI not found; install it or set CODEX_BIN' >&2
  return 1
}
