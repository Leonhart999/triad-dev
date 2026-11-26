#!/usr/bin/env python3
"""Send a task and selected workspace context to a configured relay."""
from __future__ import annotations

import argparse
import fnmatch
import http.client
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

try:
    import tomllib
except ImportError:  # Python 3.8-3.10
    tomllib = None

LANGUAGE = " Reply in the language of the task text."
ROLE_PROMPTS = {
    "plan": (
        "Act as an independent architecture and product planner. Give a complete plan covering "
        "architecture, module boundaries, data flow, technology choices, trade-offs, risks, and cost. "
        "Mark every assumption you have not verified against the provided files with [unverified]."
    ) + LANGUAGE,
    "copy": (
        "Review interaction steps and copy for UIs, CLIs, error messages, and docs. Consider who uses "
        "them and what they need to accomplish. Identify stiff, wordy, or AI-sounding steps and copy, "
        "and propose drop-in rewrites. Do not invent features or promises."
    ) + LANGUAGE,
    "frontend": (
        "Act as the lead frontend and visual designer. Use clear information hierarchy, whitespace, "
        "and restrained interaction details. Avoid gratuitous purple-blue gradients, meaningless glow, "
        "and piles of explanatory copy. Deliver a concrete design spec or complete runnable frontend code."
    ) + LANGUAGE,
    "custom": "",
}
# Chinese variants, selected with --lang zh or TRIAD_PROMPT_LANG=zh.
ROLE_PROMPTS_ZH = {
    "plan": (
        "你现在担任独立的架构与产品方案军师。请完全独立思考，给出完整方案，包括架构、模块边界、"
        "数据流、技术选型、取舍、风险与成本。凡是没有对照所给文件核实过的假设，一律标注 [unverified]。"
    ),
    "copy": (
        "你现在担任交互与文案顾问，审查对象包括界面、命令行、报错信息和文档。请对照使用者是谁、"
        "要完成什么任务，逐条指出生硬、啰嗦或像 AI 腔的交互步骤和文案，并给出可直接替换的改写。"
        "不要虚构不存在的功能或承诺。"
    ),
    "frontend": (
        "你现在担任前端与视觉主设计师。注重信息层级、留白和克制的交互细节，避免常见的 AI 模板味"
        "（滥用紫蓝渐变、无意义的发光、堆砌解释性文案）。直接输出明确的设计规范或可运行的完整前端代码。"
    ),
    "custom": "",
}
MODELS = {"gemini": "gemini-4-neon", "claude": "claude-opus-5-5"}
SENSITIVE = (
    ".env*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
    "id_ecdsa*", "*credential*", "*secret*", "settings.json", "settings.local.json",
    "config.toml", "auth.json", ".npmrc", ".pypirc", ".netrc", ".htpasswd", "kubeconfig*",
    "*.tfvars", "*.tfstate",
)
# Directories whose contents are refused as a whole (credential stores).
SENSITIVE_DIRS = {".git", ".ssh", ".aws", ".docker", ".kube", ".gnupg", "gcloud"}
# Official endpoints that only serve their own vendor's models. A fallback source that
# points at one of them is skipped for the other provider instead of receiving its prompt.
VENDOR_HOSTS = {"anthropic.com": "claude", "openai.com": None, "chatgpt.com": None}


def serves(provider, base):
    host = (urlsplit(base).hostname or "").lower()
    for domain, vendor in VENDOR_HOSTS.items():
        if host == domain or host.endswith("." + domain):
            return vendor == provider
    return True


def note(message):
    print(message, file=sys.stderr)


def config_table(parent, field):
    if not isinstance(parent, dict) or not isinstance(parent.get(field, {}), dict):
        raise ValueError("expected a configuration table")
    return parent.get(field, {})


def anthropic_pair(env):
    return env.get("ANTHROPIC_BASE_URL"), env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY")


def credentials(provider):
    env = os.environ
    prefix = "TRIAD_" + provider.upper()
    default_api = "messages" if provider == "claude" else "chat"
    for namespace, source in ((prefix, "1"), ("TRIAD", "2")):
        base_var, key_var = namespace + "_BASE_URL", namespace + "_API_KEY"
        if base_var in env or key_var in env:
            for name in (base_var, key_var):
                if not env.get(name):
                    raise ValueError(f"missing {name}")
            return env[base_var], env[key_var], default_api, source

    def usable(base, source):
        if serves(provider, base):
            return True
        note(f"relay-ask: skipping {source} for {provider}: {urlsplit(base).hostname} "
             f"cannot serve {provider} models; set {prefix}_BASE_URL and {prefix}_API_KEY")
        return False

    base, key = anthropic_pair(env)
    if base and key and usable(base, "claude-env"):
        return base, key, "messages", "claude-env"

    # Git Bash callers may override HOME independently of Windows USERPROFILE.
    home = Path(os.environ.get("HOME") or Path.home())
    settings = home / ".claude" / "settings.json"
    try:
        config = json.loads(settings.read_text(encoding="utf-8"))
        base, key = anthropic_pair(config_table(config, "env"))
        if all(isinstance(v, str) and v for v in (base, key)) and usable(base, "claude-settings"):
            return base, key, "messages", "claude-settings"
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        note(f"relay-ask: cannot read {settings} ({type(exc).__name__})")

    path = Path(env.get("CODEX_HOME") or home / ".codex") / "config.toml"
    if tomllib is None:
        note("relay-ask: skipping Codex configuration (tomllib requires Python 3.11+)")
    else:
        try:
            with path.open("rb") as stream:
                config = tomllib.load(stream)
            providers = config_table(config, "model_providers")
            active = config_table(providers, config.get("model_provider"))
            base = active.get("base_url")
            key = active.get("experimental_bearer_token") or env.get(active.get("env_key", ""))
            if all(isinstance(v, str) and v for v in (base, key)) and usable(base, "codex-config"):
                return base, key, "chat", "codex-config"
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError) as exc:
            note(f"relay-ask: cannot read {path} ({type(exc).__name__})")
    raise ValueError(
        f"no complete relay configuration: set {prefix}_BASE_URL and {prefix}_API_KEY, "
        "TRIAD_BASE_URL and TRIAD_API_KEY, or ANTHROPIC_BASE_URL and "
        "ANTHROPIC_AUTH_TOKEN or ANTHROPIC_API_KEY; also checked Claude and Codex configuration"
    )


def endpoint(base, api):
    url = urlsplit(base)
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
        raise ValueError("expected an HTTP(S) relay URL with a host and no embedded credentials")
    if (url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1")
            and os.environ.get("TRIAD_ALLOW_INSECURE_HTTP") != "1"):
        raise ValueError("insecure HTTP relay refused; use HTTPS or set TRIAD_ALLOW_INSECURE_HTTP=1")
    path = url.path.rstrip("/")
    if api == "messages":
        path += "/messages" if path.endswith("/v1") else "/v1/messages"
    elif api == "chat":
        versioned = re.search(r"/v\d+[a-z0-9]*(/openai)?$", path)
        path += "/chat/completions" if versioned else "/v1/chat/completions"
    else:
        raise ValueError("API format must be messages or chat")
    display = urlunsplit((url.scheme, url.netloc, path, "", ""))
    return urlunsplit((url.scheme, url.netloc, path, url.query, "")), display


def is_loopback(url):
    return urlsplit(url).hostname in ("localhost", "127.0.0.1", "::1")


def send(request, timeout):
    if is_loopback(request.full_url):
        # Never route a loopback request (and its key) through an http_proxy from the environment.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


def directory_listing(root):
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            capture_output=True, check=False,
        )
    except FileNotFoundError:
        result = None
    if result is not None and result.returncode == 0:
        names = [os.fsdecode(name) for name in result.stdout.split(b"\0") if name]
    else:
        names = sorted(p.name for p in root.iterdir())
    lines = [name.replace("\r", r"\r").replace("\n", r"\n") for name in names[:200]]
    if len(names) > 200:
        lines.append(f"[... truncated: showing 200 of {len(names)} files]")
    return "### Workspace files\n" + "\n".join(lines)


def sensitive(path):
    return (any(part.lower() in SENSITIVE_DIRS for part in path.parts)
            or any(fnmatch.fnmatchcase(path.name.lower(), pattern) for pattern in SENSITIVE))


def read_excerpt(path):
    # Count decoded characters without holding a large attachment in memory.
    with path.open("rb") as stream:
        if b"\0" in stream.read(8192):
            return None, 0
        stream.seek(0)
        with io.TextIOWrapper(stream, encoding="utf-8", errors="replace") as reader:
            excerpt = reader.read(12000)
            size = len(excerpt)
            for chunk in iter(lambda: reader.read(65536), ""):
                size += len(chunk)
    return excerpt, size


def collect_context(workdir, files, allow_sensitive):
    root = Path(workdir or ".").resolve()
    if not root.is_dir():
        raise ValueError(f"workdir does not exist or is not a directory: {root}")
    limit = int(os.environ.get("TRIAD_MAX_CONTEXT_CHARS", "80000"))
    parts = []
    total = 0
    count = 0

    def append(text, label):
        nonlocal total
        total += len(text) + (2 if parts else 0)
        if total > limit:
            raise ValueError(f"context exceeds {limit} chars at {label}")
        parts.append(text)

    if workdir:
        append(directory_listing(root), "workspace file list")
    for raw in files.split(",") if files else ():
        requested = root / raw.strip()
        path = requested.resolve()
        try:
            relative = path.relative_to(root)
        except ValueError:
            raise ValueError(f"file outside workdir: {raw}") from None
        if not allow_sensitive and (sensitive(requested) or sensitive(path)):
            raise ValueError(f"sensitive file refused: {raw} (use --allow-sensitive to include it)")
        if not path.is_file():
            raise ValueError(f"missing file or not a regular file: {raw}")
        excerpt, size = read_excerpt(path)
        if excerpt is None:
            message = f"skipped binary file: {relative}"
            append(message, relative)
            note(f"relay-ask: {message}")
            continue
        sent = len(excerpt)
        if size > sent:
            excerpt += f"\n[... truncated: {sent} of {size} chars]"
        append(f"### File: {relative}\n{excerpt}", relative)
        note(f"relay-ask: file={relative} chars={sent}")
        count += 1
    return "\n\n".join(parts), count


def make_request(url, api, key, model, role, prompt, max_tokens, lang="en"):
    messages = [{"role": "user", "content": prompt}]
    body = {"model": model, "messages": messages, "max_tokens": max_tokens}
    system = (ROLE_PROMPTS_ZH if lang == "zh" else ROLE_PROMPTS)[role]
    if system:
        if api == "messages":
            body["system"] = system
        else:
            messages.insert(0, {"role": "system", "content": system})
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    # Do not forward credentials if the endpoint redirects the request.
    request.add_unredirected_header("Authorization", f"Bearer {key}")
    if api == "messages":
        request.add_unredirected_header("x-api-key", key)
        request.add_header("anthropic-version", "2023-06-01")
    return request


def response_text(data, api):
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    if "error" in data:
        error = data["error"]
        summary = error.get("message", "unspecified error") if isinstance(error, dict) else error
        raise ValueError(f"relay returned an error: {str(summary)[:300]}")
    if api == "messages":
        blocks = data.get("content") or []
        text = "\n".join(b["text"] for b in blocks if isinstance(b, dict)
                         and b.get("type") == "text" and isinstance(b.get("text"), str))
        truncated = data.get("stop_reason") == "max_tokens"
    else:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("relay returned no choices")
        choice = choices[0]
        text = (choice.get("message") or {}).get("content")
        truncated = choice.get("finish_reason") == "length"
    if not isinstance(text, str) or not text.strip():
        if truncated:
            # Reasoning models can spend the whole budget before emitting any text.
            raise ValueError("token limit reached before any text; raise --max-tokens")
        raise ValueError("relay returned no text")
    return text, truncated


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--provider", choices=MODELS, default="gemini")
    parser.add_argument("--model")
    parser.add_argument("--role", choices=ROLE_PROMPTS, default="plan")
    parser.add_argument("--workdir")
    parser.add_argument("--files", default="")
    parser.add_argument("--lang", choices=("en", "zh"), default=None,
                        help="role prompt language (default: TRIAD_PROMPT_LANG or en)")
    parser.add_argument("--max-tokens", type=int, default=16000)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--allow-sensitive", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("prompt", nargs="*")
    args = parser.parse_args(argv)
    if min(args.timeout, args.max_tokens) <= 0:
        parser.error("--timeout and --max-tokens must be positive")
    if args.prompt and args.prompt != ["-"]:
        task = " ".join(args.prompt)
    elif args.dry_run and sys.stdin.isatty():
        task = ""  # a dry run without a task must not wait for terminal input
    else:
        task = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    if not task.strip() and not args.dry_run:
        note("relay-ask: empty prompt")
        return 2
    lang = args.lang or os.environ.get("TRIAD_PROMPT_LANG", "en")
    if lang not in ("en", "zh"):
        note("relay-ask: TRIAD_PROMPT_LANG must be en or zh")
        return 2
    prefix = "TRIAD_" + args.provider.upper()
    model = args.model or os.environ.get(prefix + "_MODEL") or MODELS[args.provider]
    try:
        base, key, default_api, source = credentials(args.provider)
        api = os.environ.get(prefix + "_API", default_api)
        url, display = endpoint(base, api)
        context, count = collect_context(args.workdir, args.files, args.allow_sensitive)
    except (OSError, ValueError, RuntimeError) as exc:
        note(f"relay-ask: {exc}")
        return 2
    note(f"relay-ask: provider={args.provider} model={model} api={api} endpoint={display} "
         f"source={source} files={count} context_chars={len(context)}")
    if args.dry_run:
        return 0

    prompt = f"{context}\n\n### Task\n{task}" if context else task
    try:
        request = make_request(url, api, key, model, args.role, prompt, args.max_tokens, lang)
        with send(request, args.timeout) as response:
            text, truncated = response_text(json.load(response), api)
    except urllib.error.HTTPError as exc:
        with exc:
            body = exc.read(8000).decode("utf-8", errors="replace")
        note(f"HTTP {exc.code} from {display}: {body.replace(key, '[redacted]')[:2000]}")
        return 1
    except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException) as exc:
        note("relay-ask: request failed: " + str(exc).replace(key, "[redacted]"))
        return 1
    print(text)
    if truncated:
        note("relay-ask: output truncated (max_tokens)")
        return 3
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
