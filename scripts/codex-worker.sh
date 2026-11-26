#!/usr/bin/env bash
set -euo pipefail
script_dir=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/lib.sh"

usage() {
  cat <<'USAGE'
Usage: codex-worker.sh [opts] <workdir> [task]
       codex-worker.sh --resume <session_id> [opts] <workdir> [task]
       codex-worker.sh --review [--base B | --commit SHA | --uncommitted] [--deep] [opts] <workdir> [instructions]
Options: --model M  --effort E  --log-dir DIR  -o FILE  --allow-non-git  --dry-run
USAGE
}

review=false
deep=false
dry_run=false
allow_non_git=false
scope=''
resume=''
model=''
effort=''
output=''
log_dir=''
scope_args=()
while (($#)); do
  case $1 in
    --resume) triad_require_value "$@"; resume=$2; shift ;;
    --review) review=true ;;
    --deep) deep=true ;;
    --base|--commit|--uncommitted)
      [[ -z $scope ]] || triad_error 'choose only one of --base, --commit, or --uncommitted'
      scope=$1; scope_args=("$scope")
      if [[ $scope != --uncommitted ]]; then
        triad_require_value "$@"; scope_args+=("$2"); shift
      fi ;;
    --model) triad_require_value "$@"; model=$2; shift ;;
    --effort) triad_require_value "$@"; effort=$2; shift ;;
    --log-dir) triad_require_value "$@"; log_dir=$2; shift ;;
    -o|--output-last-message) triad_require_value "$@"; output=$2; shift ;;
    --allow-non-git) allow_non_git=true ;;
    --dry-run) dry_run=true ;;
    -h|--help) usage; exit 0 ;;
    --) shift; break ;;
    -*) triad_error "unknown option: $1" ;;
    *) break ;;
  esac
  shift
done
if $review && [[ -n $resume ]]; then triad_error '--resume conflicts with --review'; fi
if $deep && ! $review; then triad_error '--deep requires --review'; fi
if [[ -n $scope ]] && ! $review; then triad_error 'review scope requires --review'; fi
(($#)) || triad_error 'missing workdir'
(($# <= 2)) || triad_error 'pass the task as one quoted argument or via stdin'
[[ -d $1 ]] || triad_error "workdir does not exist or is not a directory: $1"
if (($# == 2)); then
  triad_reject_flag_task "$2" --resume --review --deep --base --commit --uncommitted --model --effort \
    --log-dir -o --output-last-message --allow-non-git --dry-run -h --help
fi

# Interpret caller-supplied paths before changing directory for Codex.
triad_anchor_path
codex=$(triad_find_codex)
# The default log directory is per user, so another account cannot pre-create it.
log_dir=${log_dir:-${TRIAD_LOG_DIR:-${TMPDIR:-/tmp}/triad-dev-$(id -u 2>/dev/null || echo user)}}
case $log_dir in /*|[a-zA-Z]:[\\/]*) ;; *) log_dir=$PWD/$log_dir ;; esac
case $output in ''|/*|[a-zA-Z]:[\\/]*) ;; *) output=$PWD/$output ;; esac
cd -- "$1"
shift
task=''
if (($#)); then
  task=$1
elif [[ ! -t 0 ]]; then
  # Reading to EOF preserves trailing newlines in a multiline task.
  IFS= read -r -d '' task || :
fi
if ! $review && [[ -z $task ]]; then triad_error 'missing task prompt'; fi

dirty=no
base_commit=none
if [[ $(git rev-parse --is-inside-work-tree 2>/dev/null) == true ]]; then
  base_commit=$(git rev-parse --verify HEAD 2>/dev/null || echo none)
  status=$(git status --porcelain)
  if [[ -n $status ]]; then dirty=yes; fi
elif ! $allow_non_git; then
  triad_error 'workdir must be inside a git work tree (or pass --allow-non-git)'
fi

if $review; then
  mode=review
  model=${model:-${TRIAD_CODEX_REVIEW_MODEL:-gpt-6.2-sol}}
  if $deep; then effort=${effort:-${TRIAD_CODEX_REVIEW_DEEP_EFFORT:-xhigh}}; fi
  effort=${effort:-high}
  [[ $base_commit != none ]] || triad_error '--review needs a git repository with at least one commit'
  if [[ -z $scope ]]; then
    # Compare against the remote default branch (e.g. origin/main) when one is known.
    if branch=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null); then
      :
    elif git show-ref --verify --quiet refs/heads/main; then
      branch=main
    else
      branch=master
    fi
    triad_require_value --base "$branch"
    scope=--base
    scope_args=(--base "$branch")
  fi
  # `codex exec review` refuses a custom prompt together with --base/--commit/--uncommitted
  # (codex-cli 0.171), so the scope is spelled out in the prompt of a read-only `codex exec`.
  case $scope in
    --base)
      ref=${scope_args[1]}
      git rev-parse --verify --quiet "$ref^{commit}" >/dev/null || triad_error "unknown base: $ref"
      merge_base=$(git merge-base "$ref" HEAD) || triad_error "no merge base between $ref and HEAD"
      scope_text="Review every change on the current branch relative to \`$ref\` (merge base $merge_base): committed changes (\`git diff $merge_base HEAD\`), staged changes (\`git diff --cached\`), unstaged changes (\`git diff\`) and untracked files (\`git ls-files --others --exclude-standard\`)." ;;
    --commit)
      ref=${scope_args[1]}
      git rev-parse --verify --quiet "$ref^{commit}" >/dev/null || triad_error "unknown commit: $ref"
      scope_text="Review only the changes introduced by commit \`$ref\` (\`git show $ref\`)." ;;
    --uncommitted)
      scope_text='Review only uncommitted work: staged changes (`git diff --cached`), unstaged changes (`git diff`) and untracked files (`git ls-files --others --exclude-standard`).' ;;
  esac
  review_prompt="You are reviewing code. Do not modify any file. $scope_text
Give a strict but pragmatic review. Report only issues with a concrete trigger path.
[BLOCKER] covers wrong numbers, data loss, privilege escalation, wrong external messages, or a release incident. Give the exact triggering input or state for each blocker.
[SUGGESTION] covers non-blocking improvements. Suggestions never block release.
End with exactly one verdict line: VERDICT: PASS if there are no blockers, or VERDICT: BLOCK if there are blockers."
  task=$review_prompt${task:+$'\n\nAdditional instructions:\n'$task}
  args=(exec -C "$(triad_native_path "$PWD")" -m "$model" -c "model_reasoning_effort=\"$effort\"" -s read-only)
else
  model=${model:-${TRIAD_CODEX_WORKER_MODEL:-gpt-6.2-astra}}
  effort=${effort:-${TRIAD_CODEX_WORKER_EFFORT:-xhigh}}
  if [[ -n $resume ]]; then
    mode=resume
    args=(exec resume "$resume" -m "$model" -c "model_reasoning_effort=\"$effort\"" -c 'sandbox_mode="workspace-write"')
  else
    mode=worker
    args=(exec -C "$(triad_native_path "$PWD")" -m "$model" -c "model_reasoning_effort=\"$effort\"" -s workspace-write)
  fi
fi
# Environment defaults must obey the same argument boundary as explicit options.
triad_require_value --model "$model"
if $allow_non_git; then args+=(--skip-git-repo-check); fi
run_name=codex-$mode-$(date +%Y%m%d-%H%M%S)-XXXXXX
if $dry_run; then
  run_dir=$log_dir/$run_name
else
  umask 077
  mkdir -p -- "$log_dir"
  [[ -O $log_dir ]] || triad_error "log directory is owned by another user: $log_dir"
  # A fresh private directory per run: no predictable file name to pre-plant as a symlink.
  run_dir=$(mktemp -d "$log_dir/$run_name")
  if [[ -n $output ]]; then mkdir -p -- "$(dirname -- "$output")"; fi
fi
log=$run_dir/events.jsonl
# Codex always writes to a fresh file; an explicit -o target is replaced only after a
# successful run, so a failed or aborted run never clobbers or stale-reports it.
answer=$run_dir/last.md
args+=(--json -o "$(triad_native_path "$answer")" -)
if $dry_run; then
  printf '%s\n' "$codex" "${args[@]}"
  printf 'prompt_length: %d\n' "${#task}"
  exit 0
fi

if ! $review; then printf 'base_commit: %s\ndirty: %s\n' "$base_commit" "$dirty"; fi
set +e
printf '%s' "$task" | "$codex" "${args[@]}" > "$log"
code=${PIPESTATUS[1]}
set -e
last=$answer
if [[ -n $output && $code == 0 && -s $answer ]]; then
  # Copy beside the target, then rename, so a failed copy never leaves a half-written target.
  partial=$output.partial.$$
  if cp -- "$answer" "$partial" && mv -f -- "$partial" "$output"; then
    last=$output
  else
    rm -f -- "$partial"
    echo "Could not write $output; the answer is in $(triad_native_path "$answer")" >&2
  fi
fi
session_id=$(grep -m 1 -E '"type"[[:space:]]*:[[:space:]]*"thread\.started"' "$log" |
  sed -nE 's/.*"thread_id"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/p' || :)
printf 'session_id: %s\nlog: %s\nlast_message: %s\nexit_code: %s\n----- last message -----\n' \
  "${session_id:-unknown}" "$(triad_native_path "$log")" "$(triad_native_path "$last")" "$code"
if [[ -f $answer ]]; then cat -- "$answer"; fi
exit "$code"
