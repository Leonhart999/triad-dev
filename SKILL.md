---
name: triad-dev
description: "三模型协同开发工作流（Claude 主控/前端 + Gemini 4 Neon 军师/文案顾问 + Codex GPT-6.2 后端/审查）。触发词：/triad-dev、三模型协同、triad-dev。适用于从零开发新项目、新功能或较大架构改造：Claude 与 Gemini 各自独立出方案并对比合并给用户拍板；Claude 出设计稿并交 Gemini 审交互文案；接口定死后派成块后端给 Codex (gpt-6.2-astra) 并由 Claude 读改动验收测试；开合并请求后经 Codex (gpt-6.2-sol) 最多两轮审查、自动检查、合并、发布并核实线上结果。小修小改不使用本流程。"
---

# Triad-Dev：三模型协同开发工作流

把三个模型放到最合适的位置上，形成从需求到上线的完整闭环：
- **用户**：只做两件事——**说出需求**、**拍板**（以及密码/2FA 等必须本人确认的操作）。
- **Claude（主控 & 前端设计 & 验收）**：理解需求、查代码/数据/线上、写主方案、做前端与视觉设计、定接口与验收标准、读 Codex diff、写前端并跑通测试、统筹上线与核实。
  - 若当前会话主模型本身不是 Claude（例如运行在 Gemini 等模型下），或需要单独调用 Claude 出方案/前端设计稿，统一通过中转站脚本 `relay-ask.py --provider claude` 调用 **`claude-opus-5-5`**（不使用 `claude-fable-5-2`）。
- **Gemini 4 Neon（军师 & 文案/交互顾问）**：通过中转站 API 脚本调用 `gemini-4-neon`，只读不改文件，负责独立出备选方案、审查 UI 交互与文案。
- **Codex / GPT（成块后端 & 代码审查）**：通过本机 `codex.exe` 封装脚本调用——`gpt-6.2-astra`（`xhigh`）写接口定死的成块后端/算法/数据处理；`gpt-6.2-sol` 做上限 2 轮的代码审查。

## 内置调度脚本（位于 `~/.claude/skills/triad-dev/scripts/`）

1. **中转站 API 调用（Claude & Gemini）**：
   - 自动读取 `~/.claude/settings.json` 或 `~/.codex/config.toml` 的中转站地址与密钥，可附带 `--workdir` 仓库文件清单与 `--files` 指定文件上下文：
   ```bash
   # Gemini 4 Neon 独立出方案
   bash ~/.claude/skills/triad-dev/scripts/agy-ask.sh "<工作目录>" "<用户原话 + 客观背景>"
   # Gemini 4 Neon 审交互与文案
   bash ~/.claude/skills/triad-dev/scripts/agy-ask.sh --copy --files "src/App.tsx" "<工作目录>" "<页面说明与当前文案>"
   # Claude (claude-opus-5-5) 独立出设计或方案（当主会话非 Claude 时使用）
   bash ~/.claude/skills/triad-dev/scripts/agy-ask.sh --frontend --files "src/App.tsx" "<工作目录>" "<设计需求>"
   ```
2. **Codex 调用（GPT-6.2 Astra / Sol）**：
   ```bash
   # 派后端模块（gpt-6.2-astra, xhigh, workspace-write）
   bash ~/.claude/skills/triad-dev/scripts/codex-worker.sh "<工作目录>" "<派活单>"
   # 同会话追加修改
   bash ~/.claude/skills/triad-dev/scripts/codex-worker.sh --resume "<session_id>" "<工作目录>" "<追加指令>"
   # 代码审查（gpt-6.2-sol, high；敏感资金/权限加 --deep 用 xhigh，read-only）
   bash ~/.claude/skills/triad-dev/scripts/codex-worker.sh --review "<工作目录>" "<审查范围说明>"
   ```

## 安全与工程约束
- **先问清单**（仅以下动作需停下来请示）：删数据、停服、花钱（已有按量额度除外）、对外发消息/公开评论、改产品方向、新建或轮换密钥、修改权限、更换整体视觉主方向。清单之外直接推进。
- **目录与规范**：未指定目录的新原创项目放 `D:\AI\projects\<项目名>`；代码/注释/Commit/PR 用英文，**不添加 AI 联合署名（sole author）**；汇报用简短中文。

---

## 阶段 1：主控摸底与双方案对比（等用户拍板）

1. **主控摸底**：读代码、查数据、查线上状态，澄清边界，确定项目路径。
2. **各出一份独立方案**（互不剧透，防止锚定）：
   - 主控写一份方案（架构、模块划分、接口契约、数据流、风险与成本）；若当前会话模型不是 Claude，额外通过 `agy-ask.sh --claude` 让 `claude-opus-5-5` 出一份 Claude 方案。
   - **同时**调用 `agy-ask.sh "<工作目录>" "<用户原话 + 客观项目背景>"` 让 `gemini-4-neon` 独立出一份方案（严禁把主控草稿传给 Gemini）。
3. **逐条对比、合成一份**：
   - 核实 Gemini 标为「推测」的内容与代码细节，去伪存真。
   - 向用户呈现合并后的方案，必须标清三部分：
     - **双方共识**
     - **采纳了 Gemini 的点（及理由）**
     - **未采纳的点（及理由）**；如有路线分歧，并列交给用户定夺。
4. **停在这里等用户拍板**，未拍板前不写业务代码。

---

## 阶段 2：出设计稿与 Gemini 审交互和文案

*（纯后端/CLI 无界面任务可简述跳过，进入阶段 3。）*

1. **出设计稿**：由 Claude（当前主控或 `agy-ask.sh --frontend`，固定走 `claude-opus-5-5`）产出布局、视觉样式、动效与首版前端文案。
2. **Gemini 审交互和文案**：
   ```bash
   bash ~/.claude/skills/triad-dev/scripts/agy-ask.sh --copy --files "<相关页面文件>" "<工作目录>" \
     "这页给谁用：<用户>；要让人做成什么：<任务>；当前交互与文案如下：<内容>"
   ```
3. **取舍、改稿**：对照真实功能逐条核实 Gemini 建议，剔除瞎编或不准确承诺，落地优化稿。

---

## 阶段 3：定接口派活 Codex 后端 + 读改动、自己跑测试

1. **划分派活边界**：
   - **主控自己写**：全部前端实现、与页面来回对接口的粘合逻辑、几十行内的小修改、修审查发现。
   - **派给 Codex (`gpt-6.2-astra`)**：接口已定死、与前端解耦的成块后端/算法/数据处理/性能优化模块。
2. **下发派活单**：写死工作目录、输入输出契约（Schema/路由/类型）、禁止触碰的文件范围、验收标准与测试命令。
3. **读改动、自己跑测试**：
   - Codex 返回后，主控必须逐条 `git diff` / `Read` 读懂改动。
   - 由主控完成前端实现、安装依赖、前后端联调并亲自跑通测试与构建。
   - 用 `Grep` 复查所有同类入口、深浅色/移动端样式、配置与文档，确保改全。

---

## 阶段 4：开合并请求以后，一路自动到上线

1. **开合并请求 / 准备提交**（若无远端仓库则在本地分支对主分支 diff 执行同流程；提交与 PR 不带 AI 联合署名）。
2. **Codex 审查（`gpt-6.2-sol`，最多 2 轮）**：
   - 执行 `codex-worker.sh --review`（资金、登录鉴权、对外发消息加 `--deep`）。
   - **两级过滤**：仅**阻断级（Blocker：算错数、丢数据、越权、发错外部消息、发布事故且能说出触发路径）**必须修；其余记为建议不阻断。
   - **防复发**：凡被审查退回或用户纠正的问题，必须在同一轮修复中写成类型检查或守卫测试。
   - **上限 2 轮**：第 2 轮复审后若仍有阻断项或判断分歧，停下来交由用户拍板。
3. **自动检查**：跑通项目类型检查、单测、Lint 与构建。
4. **合并、发布与核实线上**：
   - 未命中“先问清单”且已获发布授权时，直接合并并执行发布/重启。
   - 按真实用户路径实测页面/接口返回值与运行状态，确认无误后用简短中文向用户汇报：**做成了什么、用户能看到什么变化、核实结果**。
