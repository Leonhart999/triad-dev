# triad-dev

[English](README.md) | 简体中文

一个 [Claude Code](https://docs.claude.com/en/docs/claude-code) skill，让三个模型分工协作完成开发：

- **Claude** 主控：摸底代码，写主方案，写前端，读每一处改动，自己跑测试。
- **Gemini** 当军师：独立出第二份方案，审查交互和文案，只读不改。
- **Codex** 写接口定死的成块后端，并审查合并请求，最多两轮。

你说出需求，再拍板定下合并后的方案。"先问清单"里的事 agent 也会停下来问你，例如：没有你的授权时合并发布、换整体视觉方向、改接口约定、两轮审查后仍有阻断项。适合新项目、新功能和较大的改造，小修小改不必走这套流程。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/flow.zh-CN.dark.svg">
  <img src="docs/flow.zh-CN.light.svg" width="880" alt="桑基图：一个功能共 18 步。按角色：Claude 12 步，Gemini 2 步，Codex 2 步，你 2 步。按阶段：方案 6 步，设计与文案 3 步，接口与后端 3 步，合并到上线 6 步。">
</picture>

<details>
<summary>同样的数字，表格版</summary>

| 阶段 | 步数 | Claude | Gemini | Codex | 你 |
|---|---|---|---|---|---|
| 方案 | 6 | 3 | 1 | | 2 |
| 设计与文案 | 3 | 2 | 1 | | |
| 接口与后端 | 3 | 2 | | 1 | |
| 合并到上线 | 6 | 5 | | 1 | |
| **合计** | **18** | **12** | **2** | **2** | **2** |

下面流程图里的每个方框算一步，归它所在的那一列。
</details>

```mermaid
flowchart TD
  U1([你：说出需求]) --> S[Claude：查代码、数据、线上状态]
  S --> P1[Claude：出一份方案]
  S --> P2[Gemini：独立出一份方案]
  P1 --> M[Claude：逐条对比、合成一份<br/>标清采纳了谁的、没采纳的为什么]
  P2 --> M
  M --> U2([你：拍板])
  U2 --> D[Claude：出设计稿]
  D --> C[Gemini：审交互和文案]
  C --> R[Claude：取舍、改稿]
  R --> I[Claude：定接口和验收标准]
  I -- 派活单 --> X[Codex：写成块的后端]
  X -- 回执 --> T[Claude：读改动、写前端、自己跑测试]
  T --> PR[开合并请求] --> RV[Codex 审查，最多 2 轮] --> CK[自动检查] --> MG[合并] --> RL[发布] --> V[核实线上]
```

完整流程见 [SKILL.md](SKILL.md)，包括哪些操作要先问你，以及某个模型不可用时怎么降级。

## 依赖

- Claude Code，或其他能加载 `SKILL.md` 格式 skill 的 agent
- bash 3.2 及以上（Windows 用 Git Bash）和 git
- Python 3.8 及以上；要用 Codex `config.toml` 兜底读配置，需要 3.11 及以上（依赖 `tomllib`）
- 已登录的 [Codex CLI](https://github.com/openai/codex)
- 一个能调用 Gemini 的接口；主会话不是 Claude 时，还要一个能调用 Claude 的接口。官方 API 或兼容 OpenAI/Anthropic 格式的中转站都可以。

## 安装

```bash
# 用户级
git clone https://github.com/Leonhart999/triad-dev ~/.claude/skills/triad-dev
# 或项目级
git clone https://github.com/Leonhart999/triad-dev .claude/skills/triad-dev

# 项目级安装时把 ~/.claude/... 换成 .claude/...
bash ~/.claude/skills/triad-dev/scripts/doctor.sh          # 检查工具和配置
bash ~/.claude/skills/triad-dev/scripts/doctor.sh --ping   # 配好下面的接口和模型后，再给每个模型发一条最小请求
```

之后在会话里输入 `/triad-dev`，或者描述需求时说明要走三模型协同。

## 配置

`ask.sh` 为每个供应商（`<P>` 为 `CLAUDE` 或 `GEMINI`）按下表顺序查找**地址和密钥**，取第一个两项都齐全的来源，不会混用不同来源的地址和密钥。第 1、2 行如果只设置了其中一个变量，会直接报错并指出缺的是哪个，不会跳到下一行。第 3、4 行的接口如果服务不了该供应商的模型，就跳过：官方的 `api.anthropic.com` 不会用来调 Gemini，官方 OpenAI 接口两个都不用。中转站和其他地址照常使用。

| 顺序 | 来源 | 默认请求格式 |
|---|---|---|
| 1 | `TRIAD_<P>_BASE_URL` + `TRIAD_<P>_API_KEY` | claude 用 `messages`，gemini 用 `chat` |
| 2 | `TRIAD_BASE_URL` + `TRIAD_API_KEY`（两个模型共用一个中转站） | 同上 |
| 3 | `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`/`ANTHROPIC_API_KEY`，来自环境变量或 `~/.claude/settings.json` 的 `env` | `messages` |
| 4 | `~/.codex/config.toml` 里当前启用的 provider（`base_url` + `experimental_bearer_token` 或 `env_key`） | `chat` |

可覆盖的变量：

| 变量 | 含义 | 默认值 |
|---|---|---|
| `TRIAD_<P>_MODEL` | 模型 ID | claude 为 `claude-opus-5-5`，gemini 为 `gemini-4-neon` |
| `TRIAD_<P>_API` | `messages`（Anthropic `/v1/messages`）或 `chat`（OpenAI `/v1/chat/completions`） | 见上表 |
| `TRIAD_CODEX_WORKER_MODEL` / `TRIAD_CODEX_WORKER_EFFORT` | Codex 写代码用的模型和推理强度 | `gpt-6.2-astra` / `xhigh` |
| `TRIAD_CODEX_REVIEW_MODEL` / `TRIAD_CODEX_REVIEW_DEEP_EFFORT` | Codex 审查用的模型和 `--deep` 强度 | `gpt-6.2-sol` / `xhigh`（普通审查为 `high`） |
| `TRIAD_PROMPT_LANG` | 内置角色提示词的语言，`en` 或 `zh`（等同 `--lang`）。不论选哪种，回答都跟随任务文本的语言。 | `en` |
| `TRIAD_MAX_CONTEXT_CHARS` | 发给 Gemini/Claude 的文件上下文总字符上限 | `80000` |
| `TRIAD_LOG_DIR` | Codex 事件日志和最终回复的存放目录（每次运行一个私有子目录） | `$TMPDIR/triad-dev-<uid>` |
| `CODEX_BIN`、`TRIAD_PYTHON` | 手动指定可执行文件 | 自动查找 |
| `TRIAD_ALLOW_INSECURE_HTTP=1` | 允许用明文 `http://` 连接非本机地址 | 关闭 |

默认模型 ID 是作者自己用的。你的供应商如果用别的名字，请设置上面的变量。写进 `~/.claude/settings.json` 的 `env` 里的变量，Claude Code 会话都能读到，但普通终端读不到；要在终端里跑 `doctor.sh`，还得在 shell 里 export 一遍。

示例：

```bash
# 用 Google AI Studio 的 OpenAI 兼容接口调用 Gemini
export TRIAD_GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
export TRIAD_GEMINI_API_KEY=...
export TRIAD_GEMINI_MODEL=<你的密钥能用的 Gemini 模型 ID>

# 两个模型共用一个同时支持两种格式的中转站
export TRIAD_BASE_URL=https://relay.example.com
export TRIAD_API_KEY=...
```

## 外发数据与费用

- **发给 Gemini/Claude 接口的：** 任务文本、仓库文件列表（最多 200 条），以及用 `--files` 指定的文件。`--files` 只接受工作目录内的路径，并默认拒绝看起来像密钥的文件（`.env*`、私钥、`*credential*`、`settings.json`、`config.toml`、`*.tfvars`、`.git`/`.ssh`/`.aws`/`.docker`/`.kube`/`.gnupg` 下的任何文件），除非加 `--allow-sensitive`。每个发送的文件都会在 stderr 列出。
- **发给 Codex 的：** Codex CLI 在该工作目录下正常运行时会发送的内容。

费用方面，做一个功能通常包括两次出方案、一次文案审查、一次或多次高强度的 Codex 开发和最多两次 Codex 审查，明显比单模型会话贵。

## 脚本

| 脚本 | 用途 |
|---|---|
| `scripts/ask.sh` | 调用 Gemini（默认）或 Claude（`--claude`）。角色：`--plan`（默认）、`--copy`、`--frontend`（自动改用 Claude），或用 `--role custom` 不带系统提示词。任务通过 stdin 传入，或作为一个带引号的参数传入。 |
| `scripts/relay-ask.py` | `ask.sh` 背后的 HTTP 客户端。`--dry-run` 只显示接口地址、模型和文件，不发请求。 |
| `scripts/codex-worker.sh` | 三种模式：Codex 开发（`workspace-write`）；`--resume <session_id>` 在同一会话里追加修改；`--review [--base B\|--commit SHA\|--uncommitted] [--deep]` 做只读审查。会打印 `base_commit`、`session_id` 和最终回复文件路径。 |
| `scripts/doctor.sh` | 启动前自检。加 `--ping` 会给每个模型发一条最小请求。 |

`ask.sh`/`relay-ask.py` 的退出码：`0` 正常，`1` 请求或模型出错，`2` 用法或配置错误，`3` 回答被截断。`codex-worker.sh` 用法错误时返回 `2`，其余情况原样返回 Codex 的退出码。`doctor.sh` 有任何一项检查失败时返回 `1`。

## 测试

```bash
bash tests/run.sh
```

测试用桩程序和模拟的 HTTP 响应，不联网，也不调用真实的 Codex。

## 许可证

[MIT](LICENSE)
