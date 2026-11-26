---
name: triad-dev
description: "Three-model development workflow: Claude leads and builds the frontend, Gemini gives an independent second plan and reviews UI copy, Codex writes contract-bound backend chunks and reviews the PR. Use for new projects, new features or larger architecture changes, not for small fixes. Triggers: /triad-dev, triad-dev, 三模型协同, three-model workflow."
---

# Triad-Dev

Three models, each in the seat it is best at, from request to verified release.

| Who | Role |
|---|---|
| User | States the request and makes the calls at the decision points. Also does anything only they can do (passwords, 2FA). |
| Claude (lead, the host session) | Understands the request; reads code, data and live state; writes the main plan; designs and builds the frontend; fixes interfaces and acceptance criteria; reads every Codex diff; runs the tests; drives release and verification. |
| Gemini (advisor, via `ask.sh`) | Read-only. Writes an independent second plan and reviews interaction and copy. |
| Codex (via `codex-worker.sh`) | Worker model: builds contract-bound backend, algorithm and data-processing chunks. Review model: reviews the PR, at most 2 rounds. |

If the host session is not Claude, call Claude for plans with `ask.sh --claude` and for design drafts with `ask.sh --frontend`.

## Helper scripts

The scripts live in `scripts/` next to this file. Below, `<skill-dir>` means the directory that contains this SKILL.md. Run `bash <skill-dir>/scripts/doctor.sh` once per machine. It checks python, git, the codex CLI and the relay configuration. `README.md` documents configuration (endpoints, keys, model names).

Rules for calling them:
- **Pass long text on stdin with a quoted heredoc** (`<<'EOF'`). Never paste a plan or a dispatch sheet into a double-quoted argument: bash would run backticks and `$(...)` inside it.
- **Run Codex calls in the background.** A worker run at high effort takes well over the Bash tool's 120 s default. `codex-worker.sh` prints the path of a `last_message` file; read the result there and keep the raw event log out of the conversation.
- **`ask.sh` prints the answer on stdout.** A call can take several minutes, so give it a 600 s timeout or run it in the background and read its output when it finishes.
- **Exit codes.** `ask.sh`: `0` ok, `1` request/model error, `2` usage or config error, `3` answer truncated. `codex-worker.sh`: `2` usage error, otherwise Codex's own exit code (also shown as `exit_code:`). Never treat an empty or failed answer as "no objections".
- **Options go before `<workdir>`.** Both scripts reject a known option in the task position. To send text that looks like an option, pipe it via stdin.

```bash
# Gemini: independent plan (default role)
bash <skill-dir>/scripts/ask.sh "<workdir>" <<'EOF'
<the user's words verbatim + objective facts>
EOF

# Gemini: interaction and copy review, with page files as context
bash <skill-dir>/scripts/ask.sh --copy --files "src/App.tsx,src/pages/Login.tsx" "<workdir>" <<'EOF'
Who uses this page: ... What they need to get done: ... Current copy: ...
EOF

# Claude via relay, only when the host is not Claude (--claude: plan, --frontend: design draft)
bash <skill-dir>/scripts/ask.sh --frontend --files "src/App.tsx" "<workdir>" <<'EOF'
<design brief>
EOF

# Codex: backend chunk / follow-up in the same session / PR review
bash <skill-dir>/scripts/codex-worker.sh "<workdir>" <<'EOF'
<dispatch sheet>
EOF
bash <skill-dir>/scripts/codex-worker.sh --resume "<session_id>" "<workdir>" <<'EOF'
<follow-up>
EOF
bash <skill-dir>/scripts/codex-worker.sh --review --base main "<workdir>" <<'EOF'
<review focus, optional>
EOF
```

`--files` only accepts files inside the workdir and refuses secret-looking files (`.env`, keys, credential files). Do not override that with `--allow-sensitive` unless the user asks.

## Ask first

Stop and ask the user before any of these. Proceed without asking on everything else.
- Deleting data, stopping services, spending money beyond quota the user already pays for.
- Sending anything outward: messages, public comments, creating a public repository or changing its visibility. Opening the PR in stage 4 is part of the flow and needs no extra ask.
- Pushing or merging to the default branch, force-pushing or rewriting history, irreversible schema migrations, production deploys. The only exception is when release authorization exists (see stage 4).
- Changing product direction or the overall visual direction.
- Creating or rotating keys, changing permissions.

Follow the user's own instructions (CLAUDE.md, memory) for project location, commit attribution and report language. When they say nothing, ask where a new project should go and report in the user's language.

---

## Stage 1: Survey, two independent plans, user decides

1. **Survey.** Read code, data and live state; clarify boundaries; settle the project path.
2. **Two independent plans.** Anchoring is the thing to avoid, in both directions.
   - Start the Gemini call first, in the background. Its brief contains only the user's words verbatim and objective facts: stack, paths, existing interfaces, hard constraints. Leave out your own proposal, preferred libraries and draft text. Attach existing files with `--files` if useful, but never your own plan.
   - Write your own plan (architecture, modules, interface contracts, data flow, risks, cost) and finish it **before** you open Gemini's answer.
3. **Compare and merge.** Check every item Gemini marked `[unverified]` against the code. Present one merged plan in three parts:
   - **Agreed by both**
   - **Taken from Gemini**, with the reason for each
   - **Not taken**, with the reason for each. Put real route disagreements side by side for the user to choose.
4. **Stop and wait for the user's decision.** No feature code before that.

## Stage 2: Design draft, Gemini reviews interaction and copy

Skip this stage for work with no UI. Keep it for CLIs whose commands and error messages users read; the `--copy` role covers those too.

1. **Draft.** Layout, visual style, motion and first-pass copy, written by Claude (the host, or `ask.sh --frontend`).
2. **Copy review.** Send Gemini the relevant files and say who uses the page and what they need to get done.
3. **Revise.** Check each suggestion against the real features. Drop invented features and promises you cannot keep, then apply the rest.
4. If the draft sets a new overall visual direction, show it to the user and wait. That is on the ask-first list. Work inside an existing design system goes on without stopping.

## Stage 3: Fix interfaces, dispatch the backend to Codex, read the diff and test

1. **Split by file ownership**, not by the labels "frontend" and "backend". Full-stack frameworks mix both in one folder.
   - Claude writes all frontend code, the glue code that talks to the interfaces, small changes of a few dozen lines, and review fixes.
   - Codex gets backend, algorithm, data-processing or performance chunks whose interfaces are fixed and that are decoupled from the frontend.
2. **Dispatch sheet.** It states the workdir, the input/output contract (schema, routes, types), the files Codex owns and the files it must not touch, the acceptance criteria and the test command. It also tells Codex what to do if the contract cannot be met: **stop and report the problem with a proposed change**, instead of bending the implementation or departing from the contract. A contract change that alters the approved plan goes back to the user.
3. **Read the diff and test it yourself.**
   - Before dispatching, commit your own work or note which files are already uncommitted, so your changes are not mixed with Codex's. `codex-worker.sh` prints `base_commit` before it runs. Afterwards, read `git status` (Codex may create untracked files) and `git diff <base_commit>` line by line, and confirm that no forbidden file changed.
   - Build the frontend, install dependencies, wire the two halves together and run the tests and the build yourself.
   - Grep for every sibling entry point, light/dark and mobile styles, config and docs, so nothing is left half-changed.
   - If Codex's chunk fails acceptance, send at most 2 follow-ups with `--resume`. After that, fix it yourself or report.

## Stage 4: After the PR is open, straight through to release

Order: **open PR → Codex review (max 2 rounds) → automatic checks → merge → release → verify live.**

1. **Open the PR** from a feature branch. Create the branch before coding starts. With no remote, run the same flow on a local branch against the default branch.
2. **Codex review**, at most 2 rounds.
   - `codex-worker.sh --review --base <default branch>`. Add `--deep` for money, login/auth and anything that sends outward messages.
   - Only `[BLOCKER]` items must be fixed: wrong numbers, data loss, privilege escalation, wrong outward messages, release incidents, each with a concrete trigger path. `[SUGGESTION]` items are recorded and do not block. The review ends with `VERDICT: PASS` or `VERDICT: BLOCK`.
   - **Prevent recurrence.** Every logic, data or contract blocker the review raises, and every testable mistake the user corrects, gets a type check or a guard test in the same fix.
   - Round 2 reviews the whole diff again, fixes included. If you disagree with a blocker, say why in your report instead of silently skipping it.
   - If round 2 still says `BLOCK`, or the disagreement stands, stop and let the user decide. Apply their decision and go on to step 3 without a third review round.
3. **Automatic checks.** Type check, unit tests, lint and build all pass.
4. **Merge, release, verify live.**
   - Merge and release or restart without asking only if release authorization exists: the user said in this task that you may merge and release, or the project's own instructions define releasing as automatic. Otherwise stop after step 3 and ask. Release authorization covers only merging to the default branch and releasing or restarting. Everything else on the ask-first list still needs asking.
   - Exercise the real user path on the live result: pages, API responses, process state. Then report briefly: what was built, what the user will see change, and how you verified it.

---

## When a model is unavailable

- **`ask.sh` fails (exit 1/2).** Retry once, then run `doctor.sh`. If it still fails, continue with the remaining models. Say so plainly where Gemini's part would have been, for example: "Gemini unavailable: <error>; this plan has no second opinion." Never make up a second plan.
- **`ask.sh` truncated (exit 3).** Raise `--max-tokens`, or save the partial answer to a temporary file inside the workdir, attach it with `--files` and ask for a continuation. Delete the temporary file afterwards so it is not committed.
- **Codex missing or failing.** Write the backend yourself and review your own diff with extra care. Say in the report that no independent review happened.
