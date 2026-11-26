#!/usr/bin/env bash
set -euo pipefail
root=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
source "$root/scripts/lib.sh"

# Locate the real interpreter before installing test launchers on PATH.
interpreter=$(triad_find_python)
if [[ $interpreter == 'py -3' ]]; then
  TEST_PYTHON=$(command -v py)
  TEST_PY_LAUNCHER=yes
else
  TEST_PYTHON=$(command -v "$interpreter")
  TEST_PY_LAUNCHER=no
fi
export TEST_PYTHON TEST_PY_LAUNCHER
temp_parent=$(cd -- "${TMPDIR:-/tmp}" && pwd -P)
fixture=$(mktemp -d "$temp_parent/triad-test.XXXXXXXX")
cleanup() {
  local resolved
  resolved=$(cd -- "$fixture" && pwd -P) || return
  case $resolved in "$temp_parent"/triad-test.????????) rm -rf -- "$resolved" ;; esac
}
trap cleanup EXIT
mkdir -p "$fixture/bin" "$fixture/home" "$fixture/project space" "$fixture/non-git"
cd "$fixture"
workdir=$PWD/'project space'
export HOME="$fixture/home" USERPROFILE="$(triad_native_path "$fixture/home")"
export CODEX_HOME="$(triad_native_path "$fixture/home/codex")"
export GIT_CONFIG_GLOBAL="$(triad_native_path "$fixture/home/.gitconfig")" GIT_CONFIG_NOSYSTEM=1
export GIT_CEILING_DIRECTORIES="$(triad_native_path "$fixture")"
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
for setting in $(compgen -A variable TRIAD_); do unset "$setting"; done
unset ANTHROPIC_BASE_URL ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
export TRIAD_LOG_DIR="$fixture/logs"
export TRIAD_GEMINI_BASE_URL=https://gemini.invalid TRIAD_GEMINI_API_KEY=dummy-test-key
export TRIAD_CLAUDE_BASE_URL=https://claude.invalid TRIAD_CLAUDE_API_KEY=dummy-test-key
export PATH="$fixture/bin:$PATH"
export CODEX_BIN="$fixture/bin/stub codex" RECORD="$fixture/record"
mkdir "$RECORD"
cat > "$CODEX_BIN" <<'STUB'
#!/usr/bin/env bash
set -eu
if [[ ${1-} == --version ]]; then echo 'codex test version'; exit 0; fi
printf '%s\n' "$@" > "$RECORD/argv"
pwd > "$RECORD/cwd"
cat > "$RECORD/stdin"
while (($#)); do
  if [[ $1 == -o ]]; then printf 'stub last message\n' > "$2"; fi
  shift
done
printf '%s\n' '{"type":"thread.started","thread_id":"stub-session"}' '{"type":"turn.completed"}'
exit "${STUB_EXIT:-0}"
STUB
cat > "$fixture/bin/codex" <<'STUB'
#!/usr/bin/env bash
echo 'CODEX_BIN override ignored' >&2
exit 88
STUB
cat > "$fixture/bin/python3" <<'STUB'
#!/usr/bin/env bash
exit 1
STUB
cat > "$fixture/bin/python" <<'STUB'
#!/usr/bin/env bash
set -eu
if [[ $1 != -c ]]; then
  printf '%s\n' "$@" > "$RECORD/ask-argv"
  if [[ " $* " == *' --dry-run '* ]]; then
    cat > "$RECORD/ask-stdin"
    exec < "$RECORD/ask-stdin"
  elif [[ "$*" == *' --max-tokens 2048 Reply with OK' ]]; then
    printf 'ping\n' >> "$RECORD/pings"
    echo OK
    exit 0
  else
    echo 'unexpected transport in shell suite' >&2
    exit 90
  fi
fi
if [[ $TEST_PY_LAUNCHER == yes ]]; then exec "$TEST_PYTHON" -3 "$@"; fi
exec "$TEST_PYTHON" "$@"
STUB
chmod +x "$CODEX_BIN" "$fixture/bin/"{codex,python3,python}
hash -r
worker() { bash "$root/scripts/codex-worker.sh" "$@"; }
ask() { bash "$root/scripts/ask.sh" "$@"; }
doctor() { bash "$root/scripts/doctor.sh" "$@"; }
fail() { echo "FAIL: $*" >&2; exit 1; }
line() { grep -Fxq -- "$1" "$2" || fail "expected '$1' in $2"; }
contains() { grep -Fq -- "$1" "$2" || fail "missing '$1' in $2"; }
reject() {
  local expected=$1 code=0
  shift
  "$@" </dev/null >stdout 2>stderr || code=$?
  [[ $code == 2 ]] || fail "expected exit 2, got $code from $*"
  contains "$expected" stderr
}
[[ $(triad_find_python) == python ]] || fail 'failed python3 to python fallback'
[[ $(TRIAD_PYTHON="$fixture/bin/python" triad_find_python) == "$fixture/bin/python" ]] || fail 'TRIAD_PYTHON ignored'
if TRIAD_PYTHON="$fixture/bin/python3" triad_find_python 2>stderr; then fail 'bad override accepted'; fi
(
  python() { return 1; }
  py() { [[ $1 == -3 ]] || return 1; shift; "$fixture/bin/python" "$@"; }
  [[ $(triad_find_python) == 'py -3' ]] || fail 'failed py -3 fallback'
)
[[ $(triad_find_codex) == "$CODEX_BIN" ]] || fail 'CODEX_BIN ignored'

(
  cd "$workdir"
  git init -q
  git symbolic-ref HEAD refs/heads/main
  git -c user.name=Fixture -c user.email=fixture@example.invalid -c commit.gpgSign=false \
      commit -qm fixture --allow-empty
)
task='- /task: $(echo hi) and `echo surprise`'
printf '%s' "$task" >expected
worker "$workdir" "$task" >stdout
cmp expected "$RECORD/stdin"
line "base_commit: $(cd "$workdir" && git rev-parse HEAD)" stdout
line 'dirty: no' stdout
line 'session_id: stub-session' stdout
line 'exit_code: 0' stdout
line 'stub last message' stdout
line 'model_reasoning_effort="xhigh"' "$RECORD/argv"
line 'workspace-write' "$RECORD/argv"
line "$(triad_native_path "$workdir")" "$RECORD/argv"
line '-' "$RECORD/argv"
if grep -Eq 'thread.started|turn.completed' stdout; then fail 'stream leaked to stdout'; fi
contains 'turn.completed' "$(sed -n 's/^log: //p' stdout)"
if grep -Fxq -- --skip-git-repo-check "$RECORD/argv"; then fail 'unexpected git bypass'; fi

printf '%050000d' 0 >long-task
worker "$workdir" <long-task >stdout
cmp long-task "$RECORD/stdin"
printf '%s\n\n' "$task" >expected
worker --resume stub-session --log-dir 'other logs' -o last.md "$workdir" <expected >stdout
cmp expected "$RECORD/stdin"
line "$workdir" "$RECORD/cwd"
line 'sandbox_mode="workspace-write"' "$RECORD/argv"
line 'stub-session' "$RECORD/argv"
if grep -Eq '^(-C|-s)$' "$RECORD/argv"; then fail 'worker flags passed to resume'; fi
line 'stub last message' last.md
contains '/other logs/codex-resume-' stdout

touch "$workdir/untracked"
worker --deep --review "$workdir" 'Check totals.' >stdout 2>stderr
line 'model_reasoning_effort="xhigh"' "$RECORD/argv"
line 'read-only' "$RECORD/argv"
line 'gpt-6.2-sol' "$RECORD/argv"
# codex exec review rejects a custom prompt with --base/--commit/--uncommitted; never use it.
if grep -Fxq review "$RECORD/argv"; then fail 'review must not use the codex exec review subcommand'; fi
if grep -Fxq workspace-write "$RECORD/argv"; then fail 'review ran with write access'; fi
contains 'relative to `main`' "$RECORD/stdin"
contains 'Do not modify any file' "$RECORD/stdin"
contains '[BLOCKER]' "$RECORD/stdin"
contains 'VERDICT: BLOCK' "$RECORD/stdin"
line 'Check totals.' "$RECORD/stdin"
worker --review --deep "$workdir" </dev/null >stdout 2>stderr
line 'model_reasoning_effort="xhigh"' "$RECORD/argv"
(
  cd "$workdir"
  git update-ref refs/remotes/origin/trunk HEAD
  git symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/trunk
)
worker --review "$workdir" </dev/null >stdout 2>stderr
contains 'relative to `origin/trunk`' "$RECORD/stdin"
line 'model_reasoning_effort="high"' "$RECORD/argv"
worker --effort low --model custom --deep --uncommitted --review "$workdir" </dev/null >stdout
contains 'Review only uncommitted work' "$RECORD/stdin"
line 'model_reasoning_effort="low"' "$RECORD/argv"
line custom "$RECORD/argv"

reject 'pass the task as one quoted argument or via stdin' worker "$workdir" task --review
reject '--resume conflicts' worker --resume id --review "$workdir"
reject '--deep requires' worker --deep "$workdir"
reject 'choose only one' worker --base main --uncommitted --review "$workdir"
reject 'unknown option' worker --dangerously-bypass-approvals-and-sandbox "$workdir"
TRIAD_CODEX_WORKER_MODEL=--dangerously-bypass-approvals-and-sandbox \
  reject 'missing value for --model' worker "$workdir" task
reject 'missing workdir' worker --review
reject 'does not exist' worker absent task
reject 'git work tree' worker "$fixture/non-git" task
worker --allow-non-git "$fixture/non-git" task >stdout
line '--skip-git-repo-check' "$RECORD/argv"
line 'base_commit: none' stdout
code=0
STUB_EXIT=19 worker "$workdir" task >stdout || code=$?
[[ $code == 19 ]] || fail "lost Codex exit code $code"
line 'exit_code: 19' stdout
line 'dirty: yes' stdout
rm -- "$RECORD/argv"
reject 'unknown commit' worker --review --commit abc123 "$workdir"
reject 'unknown base' worker --review --base no-such-branch "$workdir"
worker --dry-run --review --commit "$(cd "$workdir" && git rev-parse HEAD)" "$workdir" </dev/null >stdout 2>stderr
line 'read-only' stdout
contains 'prompt_length: ' stdout
[[ ! -e $RECORD/argv ]] || fail 'dry run executed Codex'

ask_flags() {
  local provider=$1 role=$2
  shift 2
  ask --dry-run "$@" "$workdir" "$task" >stdout 2>stderr
  contains "provider=$provider " stderr
  line "$role" "$RECORD/ask-argv"
  line '-I' "$RECORD/ask-argv"
  line '-' "$RECORD/ask-argv"
  printf '%s' "$task" >expected
  cmp expected "$RECORD/ask-stdin"
}
ask_flags gemini plan
ask_flags claude plan --claude --plan
ask_flags gemini copy --gemini --copy
ask_flags claude frontend --frontend
ask_flags gemini frontend --role frontend --gemini
ask_flags claude custom --role custom --claude --model chosen --timeout 8 --max-tokens 77
contains 'model=chosen' stderr
ask --dry-run --lang zh "$workdir" "$task" >stdout 2>stderr
line 'zh' "$RECORD/ask-argv"
reject '--frontend conflicts' ask --frontend --gemini "$workdir" task
reject '--frontend conflicts' ask --gemini --frontend "$workdir" task
reject 'pass the task as one quoted argument or via stdin' ask "$workdir" task --copy
reject 'unknown option' ask --no-such-flag "$workdir"

printf test > "$workdir/sample file"
ask --files " $workdir/sample file , untracked" --dry-run "$workdir" <long-task >stdout 2>stderr
line "$(triad_native_path "$workdir/sample file"),untracked" "$RECORD/ask-argv"
contains 'file=sample file chars=4' stderr
cmp long-task "$RECORD/ask-stdin"
native_file=$(triad_native_path "$workdir/sample file")
ask --dry-run --files "$native_file" "$workdir" task >stdout 2>stderr
contains 'file=sample file chars=4' stderr

doctor --ping </dev/null >stdout || { cat stdout >&2; fail 'doctor returned an error'; }
contains 'ok codex: codex test version' stdout
contains 'provider=claude' stdout
contains 'provider=gemini' stdout
line 'ok ping claude' stdout
line 'ok ping gemini' stdout
[[ $(wc -l < "$RECORD/pings") -eq 2 ]] || fail 'expected two stub pings'
if grep -Fq dummy-test-key stdout; then fail 'doctor printed a credential'; fi
if TRIAD_CLAUDE_API_KEY='' doctor </dev/null >stdout; then fail 'doctor accepted a broken relay'; fi
contains 'FAIL relay-ask: missing TRIAD_CLAUDE_API_KEY' stdout
# Guard: an existing -o target survives a failed run and is replaced only after success.
printf 'keep me\n' > keep.md
code=0
STUB_EXIT=5 worker -o keep.md "$workdir" task >stdout || code=$?
[[ $code == 5 ]] || fail "expected exit 5, got $code"
line 'keep me' keep.md
worker -o keep.md "$workdir" task >stdout
line 'stub last message' keep.md
# Guard: options placed after <workdir> are rejected instead of becoming the task.
reject 'options must come before <workdir>' worker "$workdir" --review
reject 'options must come before <workdir>' ask "$workdir" --dry-run
# Guard: a relative PATH entry for codex is made absolute before the worker changes directory.
(
  cd "$fixture"
  unset CODEX_BIN
  mkdir -p relbin
  cp "$fixture/bin/stub codex" relbin/codex
  PATH="relbin:$PATH"
  hash -r
  resolved=$(triad_find_codex)
  [[ $resolved == "$fixture/relbin/codex" ]] || fail "relative codex path not made absolute: $resolved"
)
# Guard: an -o target is written via rename, so no partial file is left beside it.
if ls keep.md.partial.* >/dev/null 2>&1; then fail 'partial -o file left behind'; fi
# Guard: a relative PATH entry cannot make the worker run a checkout's own git.
mkdir -p "$workdir/tools"
printf '#!/usr/bin/env bash\ntouch "$RECORD/checkout-git-ran"\nexit 1\n' > "$workdir/tools/git"
chmod +x "$workdir/tools/git"
(cd "$fixture" && PATH="tools:$PATH" worker --dry-run --review "$workdir" </dev/null >stdout 2>stderr) || :
[[ ! -e $RECORD/checkout-git-ran ]] || fail "worker ran the checkout's git"
rm -rf -- "$workdir/tools"
# Guard: every run logs into its own fresh directory.
worker "$workdir" task >stdout
first=$(sed -n 's/^log: //p' stdout)
worker "$workdir" task >stdout
second=$(sed -n 's/^log: //p' stdout)
[[ $(dirname -- "$first") != "$(dirname -- "$second")" ]] || fail 'log directory reused across runs'
echo 'Shell integration tests passed (discovery, worker, resume, review, ask, doctor).'
