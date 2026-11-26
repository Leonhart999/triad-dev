#!/usr/bin/env bash
set -euo pipefail
script_dir=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/lib.sh"

usage() {
  cat <<'USAGE'
Usage: ask.sh [--gemini|--claude] [--plan|--copy|--frontend|--role R]
              [--model M] [--lang en|zh] [--files a,b] [--max-tokens N] [--timeout S]
              [--allow-sensitive] [--dry-run] <workdir> [task]
Pass the task as one quoted argument or via stdin.
USAGE
}

provider=gemini
role=plan
frontend=false
gemini=false
options=()
while (($#)); do
  case $1 in
    --gemini) provider=gemini; gemini=true ;;
    --claude) provider=claude ;;
    --plan|--copy) role=${1#--} ;;
    --frontend) frontend=true; role=frontend; provider=claude ;;
    --role) triad_require_value "$@"; role=$2; shift ;;
    --model|--timeout|--max-tokens|--lang)
      triad_require_value "$@"; options+=("$1" "$2"); shift ;;
    --files)
      triad_require_value "$@"
      remaining=$2
      converted=''
      while :; do
        entry=${remaining%%,*}
        # Strip delimiter whitespace before deciding whether this is an absolute path.
        entry=${entry#"${entry%%[![:space:]]*}"}
        entry=${entry%"${entry##*[![:space:]]}"}
        [[ -n $entry ]] || triad_error "empty path in --files"
        case $entry in /*|[a-zA-Z]:[\\/]*|\\\\*) entry=$(triad_native_path "$entry") ;; esac
        converted=${converted:+$converted,}$entry
        [[ $remaining == *,* ]] || break
        remaining=${remaining#*,}
      done
      options+=(--files "$converted")
      shift ;;
    --allow-sensitive|--dry-run) options+=("$1") ;;
    -h|--help) usage; exit 0 ;;
    --) shift; break ;;
    -*) triad_error "unknown option: $1" ;;
    *) break ;;
  esac
  shift
done
if $frontend && $gemini; then
  triad_error "--frontend conflicts with --gemini; use --role frontend --gemini"
fi
(($#)) || triad_error 'missing workdir'
(($# <= 2)) || triad_error 'pass the task as one quoted argument or via stdin'
if (($# == 2)); then
  triad_reject_flag_task "$2" --gemini --claude --plan --copy --frontend --role --model --lang --files     --max-tokens --timeout --allow-sensitive --dry-run -h --help
fi
workdir=$(triad_native_path "$1")
shift
python_cmd=$(triad_find_python)
args=(-I "$(triad_native_path "$script_dir/relay-ask.py")" --provider "$provider" --role "$role"
      --workdir "$workdir" ${options[@]+"${options[@]}"} -)
if (($#)); then
  printf '%s' "$1" | triad_python "$python_cmd" "${args[@]}"
else
  triad_python "$python_cmd" "${args[@]}"
fi
