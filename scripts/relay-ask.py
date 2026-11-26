#!/usr/bin/env python3
"""
relay-ask.py: Call Claude or Gemini via the user's configured relay API.

Reads base_url & bearer token dynamically from ~/.claude/settings.json or
~/.codex/config.toml (never hardcoded).

Examples:
  python relay-ask.py --role plan --provider gemini --workdir D:/AI/projects/foo "用户原话..."
  python relay-ask.py --role copy --provider gemini --files src/App.tsx "页面目标与当前文案..."
  python relay-ask.py --role frontend --provider claude --model claude-opus-5-5 --workdir . "设计需求..."
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path


ROLE_PROMPTS = {
    "plan": (
        "你现在担任【独立架构与产品方案军师】。"
        "请完全独立思考并给出你的完整方案（包含架构、模块边界、数据流、技术选型、取舍与风险）。"
        "凡是依赖尚未核实的代码细节或假设之处，必须明确标注「推测」。"
    ),
    "copy": (
        "你现在担任【交互与界面文案顾问】。"
        "请对照这一页给谁用、要帮用户完成什么任务，逐条指出当前交互路径和界面文案哪里生硬、啰嗦或像 AI 腔，"
        "并给出更自然、克制、可直接替换的改写方案。严禁虚构不存在的功能承诺。"
    ),
    "frontend": (
        "你现在担任【前端与视觉主设计师】。"
        "请注重信息层级、留白、质感与克制的交互细节，避免常见 AI 模板味（滥用紫蓝渐变、无意义发光、堆砌解释性文案）。"
        "直接输出清晰的设计规范或可落地的完整前端代码。"
    ),
    "custom": "",
}


def load_relay_credentials() -> tuple[str, str]:
    base_url = ""
    token = ""

    claude_settings = Path.home() / ".claude" / "settings.json"
    if claude_settings.exists():
        try:
            data = json.loads(claude_settings.read_text(encoding="utf-8"))
            env = data.get("env", {})
            base_url = env.get("ANTHROPIC_BASE_URL", "") or base_url
            token = env.get("ANTHROPIC_AUTH_TOKEN", "") or token
        except Exception:
            pass

    codex_cfg = Path.home() / ".codex" / "config.toml"
    if (not base_url or not token) and codex_cfg.exists():
        txt = codex_cfg.read_text(encoding="utf-8", errors="replace")
        m_url = re.search(r'base_url\s*=\s*"([^"]+)"', txt)
        m_tok = re.search(r'experimental_bearer_token\s*=\s*"([^"]+)"', txt)
        if not base_url and m_url:
            base_url = m_url.group(1)
        if not token and m_tok:
            token = m_tok.group(1)

    base_url = base_url.rstrip("/")
    if base_url.endswith("/v1"):
        base_url = base_url[:-3]

    if not base_url or not token:
        raise RuntimeError(
            "Relay base_url or token not found in ~/.claude/settings.json or ~/.codex/config.toml"
        )
    return base_url, token


def collect_context(workdir: str | None, files_arg: str | None, max_file_chars: int = 12000) -> str:
    parts: list[str] = []
    wd = Path(workdir).resolve() if workdir else None

    if wd and wd.exists():
        try:
            res = subprocess.run(
                ["git", "-C", str(wd), "ls-files"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            if res.returncode == 0 and res.stdout.strip():
                file_list = res.stdout.strip().splitlines()[:120]
                parts.append("### 仓库文件列表（节选）\n" + "\n".join(file_list))
            else:
                entries = sorted(p.name for p in wd.iterdir())[:80]
                parts.append("### 工作目录顶层条目\n" + "\n".join(entries))
        except Exception:
            pass

    if files_arg:
        for raw in files_arg.split(","):
            raw = raw.strip()
            if not raw:
                continue
            p = Path(raw)
            if not p.is_absolute() and wd:
                p = wd / p
            if p.exists() and p.is_file():
                content = p.read_text(encoding="utf-8", errors="replace")
                if len(content) > max_file_chars:
                    content = content[:max_file_chars] + "\n... [truncated]"
                parts.append(f"### 文件：{raw}\n```\n{content}\n```")
            else:
                parts.append(f"### 文件：{raw}\n（路径不存在，无法读取）")

    return "\n\n".join(parts)


def call_claude_messages(
    base_url: str, token: str, model: str, system_prompt: str, user_prompt: str, max_tokens: int
) -> str:
    url = f"{base_url}/v1/messages"
    body: dict = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    if system_prompt:
        body["system"] = system_prompt

    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "x-api-key": token,
            "Authorization": f"Bearer {token}",
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    texts = [
        block.get("text", "")
        for block in data.get("content", [])
        if block.get("type") == "text"
    ]
    return "\n".join(t for t in texts if t).strip()


def call_openai_chat(
    base_url: str, token: str, model: str, system_prompt: str, user_prompt: str, max_tokens: int
) -> str:
    url = f"{base_url}/v1/chat/completions"
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_prompt})

    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    choices = data.get("choices", [])
    if not choices:
        return json.dumps(data, ensure_ascii=False)
    return (choices[0].get("message", {}).get("content") or "").strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Call Claude or Gemini via relay API")
    parser.add_argument("--provider", choices=["gemini", "claude"], default="gemini")
    parser.add_argument("--model", default="")
    parser.add_argument("--role", choices=list(ROLE_PROMPTS.keys()), default="plan")
    parser.add_argument("--workdir", default="")
    parser.add_argument("--files", default="", help="Comma-separated file paths for context")
    parser.add_argument("--max-tokens", type=int, default=8192)
    parser.add_argument("prompt", nargs="*", help="Task prompt (or pass via stdin)")
    args = parser.parse_args()

    task_prompt = " ".join(args.prompt).strip()
    if not task_prompt and not sys.stdin.isatty():
        task_prompt = sys.stdin.read().strip()
    if not task_prompt:
        sys.stderr.write("Error: empty prompt\n")
        return 2

    model = args.model
    if not model:
        model = "gemini-4-neon" if args.provider == "gemini" else "claude-opus-5-5"

    base_url, token = load_relay_credentials()
    system_prompt = ROLE_PROMPTS[args.role]
    ctx = collect_context(args.workdir or None, args.files or None)
    user_prompt = f"{ctx}\n\n### 任务\n{task_prompt}".strip() if ctx else task_prompt

    try:
        if args.provider == "claude":
            out = call_claude_messages(base_url, token, model, system_prompt, user_prompt, args.max_tokens)
        else:
            out = call_openai_chat(base_url, token, model, system_prompt, user_prompt, args.max_tokens)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        sys.stderr.write(f"HTTP {e.code} error from {base_url}: {err_body}\n")
        return 1
    except Exception as e:
        sys.stderr.write(f"Request error: {e}\n")
        return 1

    sys.stdout.buffer.write((out + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
