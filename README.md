# triad-dev

English | [简体中文](README.zh-CN.md)

A [Claude Code](https://docs.claude.com/en/docs/claude-code) skill that runs a three-model development workflow:

- **Claude** leads. It surveys the code, writes the main plan, builds the frontend, reads every diff and runs the tests.
- **Gemini** gives an independent second plan and reviews interaction and copy. It is read-only.
- **Codex** builds contract-bound backend chunks and reviews the pull request, at most two rounds.

You state the request and approve the merged plan. The agent also stops to ask before anything on the ask-first list, such as merging and releasing without your go-ahead, a new visual direction, a contract change or review blockers left after two rounds. The skill is meant for new projects, new features and larger refactors, not one-line fixes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/flow.dark.svg">
  <img src="docs/flow.light.svg" width="880" alt="Sankey diagram of the 18 steps in one feature. By role: Claude 12, Gemini 2, Codex 2, you 2. By stage: plan 6, design and copy 3, interfaces and backend 3, PR to live 6.">
</picture>

<details>
<summary>Same numbers as a table</summary>

| Stage | Steps | Claude | Gemini | Codex | You |
|---|---|---|---|---|---|
| Plan | 6 | 3 | 1 | | 2 |
| Design & copy | 3 | 2 | 1 | | |
| Interfaces & backend | 3 | 2 | | 1 | |
| PR to live | 6 | 5 | | 1 | |
| **Total** | **18** | **12** | **2** | **2** | **2** |

Each box in the workflow diagram below counts as one step, owned by the lane it sits in.
</details>

```mermaid
flowchart TD
  U1([You: state the request]) --> S[Claude: survey code, data, live state]
  S --> P1[Claude: own plan]
  S --> P2[Gemini: independent plan]
  P1 --> M[Claude: compare and merge,<br/>marking what was taken and why]
  P2 --> M
  M --> U2([You: decide])
  U2 --> D[Claude: design draft]
  D --> C[Gemini: review interaction and copy]
  C --> R[Claude: revise]
  R --> I[Claude: fix interfaces and acceptance criteria]
  I -- dispatch sheet --> X[Codex: backend chunk]
  X -- result --> T[Claude: read diff, build frontend, run tests]
  T --> PR[Open PR] --> RV[Codex review, max 2 rounds] --> CK[Automatic checks] --> MG[Merge] --> RL[Release] --> V[Verify live]
```

The full procedure, including the ask-first list and the fallbacks for when a model is unavailable, is in [SKILL.md](SKILL.md).

## Requirements

- Claude Code (or another agent host that loads `SKILL.md` skills)
- bash 3.2+ (Git Bash on Windows), git
- Python 3.8+ (3.11+ if you want the Codex `config.toml` fallback, which needs `tomllib`)
- [Codex CLI](https://github.com/openai/codex), logged in
- An HTTP endpoint for Gemini, and one for Claude if your host is not Claude. They can be official APIs or one OpenAI/Anthropic-compatible relay.

## Install

```bash
# user-level skill
git clone https://github.com/Leonhart999/triad-dev ~/.claude/skills/triad-dev
# or project-level
git clone https://github.com/Leonhart999/triad-dev .claude/skills/triad-dev

# use .claude/... instead of ~/.claude/... for a project-level install
bash ~/.claude/skills/triad-dev/scripts/doctor.sh          # checks tools and config
bash ~/.claude/skills/triad-dev/scripts/doctor.sh --ping   # after configuring endpoints and models (below)
```

Then start a session and type `/triad-dev`, or describe a feature and say you want the three-model workflow.

## Configuration

`ask.sh` resolves a **base URL + key pair** for each provider (`<P>` is `CLAUDE` or `GEMINI`) from the first source that has both values. It never pairs a URL from one source with a key from another. If only one variable of a pair in rows 1–2 is set, it stops with an error naming the missing one instead of falling through to the next row. Rows 3–4 are skipped for a provider whose models the endpoint cannot serve: an official `api.anthropic.com` is never used for Gemini, and an official OpenAI endpoint for neither. Relays and other hosts are used as found.

| Order | Source | API format default |
|---|---|---|
| 1 | `TRIAD_<P>_BASE_URL` + `TRIAD_<P>_API_KEY` | claude: `messages`, gemini: `chat` |
| 2 | `TRIAD_BASE_URL` + `TRIAD_API_KEY` (one relay for both) | same as above |
| 3 | `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`/`ANTHROPIC_API_KEY`, from the environment or the `env` block of `~/.claude/settings.json` | `messages` |
| 4 | Active provider in `~/.codex/config.toml` (`base_url` + `experimental_bearer_token` or `env_key`) | `chat` |

Overrides:

| Variable | Meaning | Default |
|---|---|---|
| `TRIAD_<P>_MODEL` | model id | claude `claude-opus-5-5`, gemini `gemini-4-neon` |
| `TRIAD_<P>_API` | `messages` (Anthropic `/v1/messages`) or `chat` (OpenAI `/v1/chat/completions`) | see table above |
| `TRIAD_CODEX_WORKER_MODEL` / `TRIAD_CODEX_WORKER_EFFORT` | Codex worker | `gpt-6.2-astra` / `xhigh` |
| `TRIAD_CODEX_REVIEW_MODEL` / `TRIAD_CODEX_REVIEW_DEEP_EFFORT` | Codex reviewer | `gpt-6.2-sol` / `xhigh` (normal reviews use `high`) |
| `TRIAD_PROMPT_LANG` | language of the built-in role prompts, `en` or `zh` (same as `--lang`). Answers follow the language of the task either way. | `en` |
| `TRIAD_MAX_CONTEXT_CHARS` | cap on file context sent to Gemini/Claude | `80000` |
| `TRIAD_LOG_DIR` | where Codex event logs and last messages go (one private subdirectory per run) | `$TMPDIR/triad-dev-<uid>` |
| `CODEX_BIN`, `TRIAD_PYTHON` | explicit binaries | auto-detected |
| `TRIAD_ALLOW_INSECURE_HTTP=1` | allow plain `http://` to non-local hosts | off |

The default model ids are the ones the author uses. If your provider names them differently, set the variables above. Variables in the `env` block of `~/.claude/settings.json` reach every Claude Code session, but not a plain terminal. Export them in your shell as well if you run `doctor.sh` there.

Examples:

```bash
# Google AI Studio's OpenAI-compatible endpoint for Gemini
export TRIAD_GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
export TRIAD_GEMINI_API_KEY=...
export TRIAD_GEMINI_MODEL=<a Gemini model id your key can use>

# One relay that serves both formats
export TRIAD_BASE_URL=https://relay.example.com
export TRIAD_API_KEY=...
```

## What leaves your machine, and cost

- **To the Gemini/Claude endpoint:** the task text, the repository file list (up to 200 paths), and the files you pass with `--files`. `--files` only accepts paths inside the workdir and refuses secret-looking files (`.env*`, keys, `*credential*`, `settings.json`, `config.toml`, `*.tfvars`, anything under `.git`, `.ssh`, `.aws`, `.docker`, `.kube`, `.gnupg`) unless `--allow-sensitive` is given. Every file sent is listed on stderr.
- **To Codex:** whatever the Codex CLI normally sends for a run in that workdir.

Cost: one feature typically means two plan calls, one copy review, one or more Codex worker runs at high effort and up to two Codex reviews. That is noticeably more than a single-model session.

## Scripts

| Script | Purpose |
|---|---|
| `scripts/ask.sh` | Ask Gemini (default) or Claude (`--claude`). Roles: `--plan` (default), `--copy`, `--frontend` (implies Claude), or `--role custom` for no system prompt. The task goes on stdin or as one quoted argument. |
| `scripts/relay-ask.py` | The HTTP client behind `ask.sh`. `--dry-run` shows the endpoint, model and files without sending anything. |
| `scripts/codex-worker.sh` | Codex worker (`workspace-write`), `--resume <session_id>` for follow-ups, `--review [--base B\|--commit SHA\|--uncommitted] [--deep]` for read-only review. It prints `base_commit`, `session_id` and the path of the last message. |
| `scripts/doctor.sh` | Preflight checks. Add `--ping` to send a tiny request to each model. |

Exit codes of `ask.sh`/`relay-ask.py`: `0` ok, `1` request/model error, `2` usage or config error, `3` answer truncated. `codex-worker.sh` exits `2` on usage errors and otherwise passes through Codex's own exit code. `doctor.sh` exits `1` if any check fails.

## Tests

```bash
bash tests/run.sh
```

The tests use stubs and mocked HTTP. They make no network calls and never run the real Codex binary.

## License

[MIT](LICENSE)
