"""Exercise the relay CLI against temporary configuration and a mocked transport."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "relay", Path(__file__).resolve().parents[1] / "scripts" / "relay-ask.py"
)
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)

CHAT = {"choices": [{"message": {"content": "answer"}}]}
MESSAGES = {"content": [{"type": "text", "text": "answer"}]}


class RelayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.wd = self.home / "project"
        self.wd.mkdir()
        self.settings = self.home / ".claude" / "settings.json"
        self.config = self.home / "codex" / "config.toml"
        self.settings.parent.mkdir()
        self.config.parent.mkdir()
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP")
               if k in os.environ}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), CODEX_HOME=str(self.config.parent),
                   TRIAD_BASE_URL="https://shared.test", TRIAD_API_KEY="dummy-api-key",
                   GIT_CONFIG_NOSYSTEM="1")
        env_patch = patch.dict(os.environ, env, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        transport = patch("urllib.request.urlopen")
        self.send = transport.start()
        self.addCleanup(transport.stop)

    def call(self, *args, stdin=b"task", response=None):
        self.send.return_value = io.BytesIO(json.dumps(CHAT if response is None else response).encode())
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin))):
            code = relay.main(list(args))
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def body(self):
        return json.loads(self.send.call_args.args[0].data)

    def no_shared_env(self):
        del os.environ["TRIAD_BASE_URL"], os.environ["TRIAD_API_KEY"]

    def test_half_pairs_stop_at_their_source(self):
        for namespace in ("TRIAD_GEMINI", "TRIAD"):
            for one, missing in (("BASE_URL", "API_KEY"), ("API_KEY", "BASE_URL")):
                with self.subTest(namespace=namespace, one=one), patch.dict(os.environ):
                    os.environ[namespace + "_" + one] = "dummy"
                    os.environ.pop(namespace + "_" + missing, None)
                    self.assertEqual(self.call("--dry-run"), 2)
                    self.assertIn(namespace + "_" + missing, self.err)
        self.send.assert_not_called()

    def test_provider_priority_and_overrides(self):
        os.environ.update(TRIAD_GEMINI_BASE_URL="https://specific.test/v1",
                          TRIAD_GEMINI_API_KEY="specific-token", TRIAD_GEMINI_MODEL="from-env",
                          TRIAD_GEMINI_API="messages")
        self.assertEqual(self.call("--model", "chosen", "--timeout", "51", response=MESSAGES), 0)
        self.assertIn("model=chosen api=messages endpoint=https://specific.test/v1/messages source=1", self.err)
        self.assertNotIn("specific-token", self.err)
        self.assertEqual(self.send.call_args.kwargs["timeout"], 51)
        headers = dict(self.send.call_args.args[0].header_items())
        self.assertEqual(headers["X-api-key"], "specific-token")
        self.assertEqual(headers["Authorization"], "Bearer specific-token")
        self.assertEqual(headers["Anthropic-version"], "2023-06-01")
        self.call("--dry-run")
        self.assertIn("model=from-env", self.err)

    def test_claude_sources_must_be_complete(self):
        self.no_shared_env()
        os.environ["ANTHROPIC_BASE_URL"] = "https://env.test"
        self.settings.write_text(json.dumps({"env": {"ANTHROPIC_AUTH_TOKEN": "settings-token"}}))
        self.assertEqual(self.call("--dry-run"), 2)
        self.settings.write_text(json.dumps({"env": {"ANTHROPIC_API_KEY": "settings-token",
                                                    "ANTHROPIC_BASE_URL": "https://settings.test"}}))
        self.assertEqual(self.call("--dry-run"), 0)
        self.assertIn("api=messages endpoint=https://settings.test/v1/messages source=claude-settings", self.err)
        os.environ["ANTHROPIC_AUTH_TOKEN"] = "env-token"
        self.assertEqual(self.call("--dry-run"), 0)
        self.assertIn("endpoint=https://env.test/v1/messages source=claude-env", self.err)

    @unittest.skipIf(relay.tomllib is None, "requires tomllib")
    def test_active_codex_provider(self):
        self.no_shared_env()
        self.settings.write_text("{bad json")
        self.config.write_text('''model_provider = "active"
[model_providers.other]
base_url = "https://ignored.test"
experimental_bearer_token = "ignored"
[model_providers.active]
# base_url = "https://old.test"
base_url = "https://active.test/v1beta/openai/"
env_key = "RELAY_TOKEN"
''')
        self.assertEqual(self.call("--dry-run"), 2)
        os.environ["RELAY_TOKEN"] = "active-key"
        self.assertEqual(self.call("--provider", "claude"), 0)
        self.assertIn("settings.json", self.err)
        self.assertIn("api=chat endpoint=https://active.test/v1beta/openai/chat/completions source=codex-config", self.err)
        self.assertEqual(self.send.call_args.args[0].get_header("Authorization"), "Bearer active-key")
        del os.environ["RELAY_TOKEN"]
        with self.config.open("a") as f:
            f.write('experimental_bearer_token = "literal-token"\n')
        self.assertEqual(self.call("--dry-run"), 0)
        self.config.write_text("bad toml")
        self.assertEqual(self.call("--dry-run"), 2)
        self.assertIn("config.toml", self.err)

    def test_optional_tomllib(self):
        self.no_shared_env()
        with patch.object(relay, "tomllib", None):
            self.assertEqual(self.call("--dry-run"), 2)
            self.assertIn("tomllib", self.err)

    def test_endpoints(self):
        for api, suffix, expected in [
            ("messages", "/v1/", "/v1/messages"), ("messages", "", "/v1/messages"),
            ("chat", "/v2/", "/v2/chat/completions"), ("chat", "/v1", "/v1/chat/completions"),
            ("chat", "", "/v1/chat/completions"), ("chat", "/v1beta/openai/", "/v1beta/openai/chat/completions"),
            ("chat", "/relay/", "/relay/v1/chat/completions"),
        ]:
            with self.subTest(api=api, suffix=suffix):
                os.environ.update(TRIAD_GEMINI_API=api, TRIAD_BASE_URL="https://host.test" + suffix)
                self.assertEqual(self.call("--dry-run"), 0)
                self.assertIn(f"endpoint=https://host.test{expected} source=2", self.err)
        self.send.assert_not_called()

    def test_http(self):
        for host in ("localhost:8000", "127.0.0.1", "[::1]", "localhost.example"):
            os.environ["TRIAD_BASE_URL"] = "http://" + host
            self.assertEqual(self.call("--dry-run"), 2 if host == "localhost.example" else 0)
        os.environ["TRIAD_ALLOW_INSECURE_HTTP"] = "1"
        self.assertEqual(self.call("--dry-run"), 0)

    def with_files(self, files, *extra):
        return self.call("--workdir", str(self.wd), "--files", str(files), *extra)

    def test_file_boundary(self):
        outside = self.home / "other.txt"
        outside.write_text("outside")
        for file in (outside, "../other.txt", "missing"):
            with self.subTest(file=file):
                self.assertEqual(self.with_files(file), 2)
        self.assertEqual(self.call("--workdir", str(self.wd / "absent")), 2)
        self.send.assert_not_called()

    def test_sensitive_files(self):
        for name in (".ENV", ".Env.local", "a.PEM", "a.key", "a.p12", "a.pfx", "id_rsa.pub",
                     "id_ed25519", "id_ecdsa", "myCredential", "Secret-Notes", "settings.json",
                     "SETTINGS.LOCAL.JSON", "config.toml", "auth.json", ".npmrc", ".pypirc",
                     ".netrc", ".aws/config", ".SSH/data", ".git/private"):
            with self.subTest(name=name):
                file = self.wd / name
                file.parent.mkdir(exist_ok=True)
                file.write_text("private fixture")
                self.assertEqual(self.with_files(name), 2)
                self.assertIn("sensitive file", self.err)
                self.assertEqual(self.with_files(name, "--allow-sensitive"), 0)
                self.assertIn("private fixture", self.body()["messages"][-1]["content"])

    def test_binary_and_file_truncation(self):
        (self.wd / "binary").write_bytes(b"a" * 8191 + b"\0binary-data")
        (self.wd / "long").write_text("z" * 12037)
        self.assertEqual(self.with_files("binary,long"), 0)
        prompt = self.body()["messages"][-1]["content"]
        self.assertIn("skipped binary file: binary", prompt)
        self.assertIn("skipped binary file: binary", self.err)
        self.assertNotIn("binary-data", prompt)
        self.assertIn("z" * 12000 + "\n[... truncated: 12000 of 12037 chars]", prompt)
        self.assertIn("files=1", self.err)
        self.assertIn("file=long chars=12000", self.err)

    def test_total_context_cap(self):
        for name in ("first", "second"):
            (self.wd / name).write_text("x" * 600)
        os.environ["TRIAD_MAX_CONTEXT_CHARS"] = "1000"
        self.assertEqual(self.with_files("first,second"), 2)
        self.assertIn("at second", self.err)
        self.send.assert_not_called()

    def test_git_listing_includes_untracked_excludes_ignored(self):
        subprocess.run(["git", "init", "-q"], cwd=self.wd, check=True)
        (self.wd / ".gitignore").write_text("ignored\n")
        (self.wd / "ignored").touch()
        (self.wd / "untracked").touch()
        self.assertEqual(self.call("--workdir", str(self.wd)), 0)
        prompt = self.body()["messages"][-1]["content"]
        self.assertIn("untracked", prompt)
        self.assertNotIn("\nignored", prompt)

    def test_listing_limit(self):
        for i in range(203):
            (self.wd / f"entry-{i:03}").touch()
        self.assertEqual(self.call("--workdir", str(self.wd)), 0)
        prompt = self.body()["messages"][-1]["content"]
        self.assertIn("[... truncated: showing 200 of 203 files]", prompt)
        self.assertIn("entry-199", prompt)
        self.assertNotIn("entry-200", prompt)

    def test_truncation(self):
        for provider, response, expected in [
            ("claude", {"content": [{"type": "text", "text": t} for t in ("one", "two")],
                        "stop_reason": "max_tokens"}, "one\ntwo"),
            ("gemini", {"choices": [{"message": {"content": "partial"}, "finish_reason": "length"}]}, "partial"),
        ]:
            self.assertEqual(self.call("--provider", provider, response=response), 3)
            self.assertEqual(self.out, expected + "\n")
            self.assertIn("relay-ask: output truncated (max_tokens)", self.err)

    def test_bad_replies(self):
        for provider in ("gemini", "claude"):
            for body in ({"error": {"message": "relay broke"}}, {}, {"content": []},
                         {"choices": [{"message": {"content": "   "}}]}):
                with self.subTest(provider=provider, body=body):
                    self.assertEqual(self.call("--provider", provider, response=body), 1)
                    self.assertFalse(self.out)
                    self.assertIn("relay-ask: request failed:", self.err)

    def test_network_failure(self):
        self.send.side_effect = TimeoutError("timed out")
        self.assertEqual(self.call(), 1)
        self.assertIn("timed out", self.err)
        self.send.side_effect = urllib.error.HTTPError(
            "https://shared.test", 400, "Bad Request", {}, io.BytesIO(b"x" * 3000)
        )
        self.assertEqual(self.call(), 1)
        self.assertIn("HTTP 400 from https://shared.test/v1/chat/completions: " + "x" * 2000 + "\n", self.err)

    def test_stdin_and_custom_role(self):
        prompt = "/task: \u6e2c\u8a66 \U0001f331\n"
        for positionals in ([], ["-"]):
            self.assertEqual(self.call("--role", "custom", *positionals, stdin=prompt.encode() + b"\xff"), 0)
            self.assertEqual(self.body()["messages"], [{"role": "user", "content": prompt + "\ufffd"}])
            self.assertEqual(self.send.call_args.kwargs["timeout"], 600)
        self.assertEqual(self.call("--", "--leading", "dash"), 0)
        self.assertEqual(self.body()["messages"][-1]["content"], "--leading dash")


    def test_envrc_refused(self):
        (self.wd / ".envrc").write_text("export KEY=1")
        self.assertEqual(self.call("--workdir", str(self.wd), "--files", ".envrc"), 2)
        self.assertIn("sensitive file refused", self.err)

    def test_loopback_bypasses_proxy(self):
        os.environ.update(TRIAD_BASE_URL="http://127.0.0.1:9", http_proxy="http://proxy.invalid:3128")
        with patch("urllib.request.build_opener") as build:
            build.return_value.open.return_value = io.BytesIO(json.dumps(CHAT).encode())
            self.assertEqual(self.call(), 0)
        handler = build.call_args.args[0]
        self.assertIsInstance(handler, urllib.request.ProxyHandler)
        self.assertEqual(handler.proxies, {})
        self.send.assert_not_called()

    def test_vendor_endpoint_not_used_for_other_provider(self):
        self.no_shared_env()
        os.environ.update(ANTHROPIC_BASE_URL="https://api.anthropic.com", ANTHROPIC_API_KEY="k")
        self.assertEqual(self.call("--provider", "gemini"), 2)
        self.assertIn("cannot serve gemini", self.err)
        self.send.assert_not_called()
        self.assertEqual(self.call("--provider", "claude", response=MESSAGES), 0)
        os.environ["ANTHROPIC_BASE_URL"] = "https://relay.test"
        self.assertEqual(self.call("--provider", "gemini", response=MESSAGES), 0)

    def test_credential_store_dirs_refused(self):
        for rel in (".docker/config.json", ".kube/config", "infra/prod.tfvars"):
            path = self.wd / rel
            path.parent.mkdir(exist_ok=True)
            path.write_text("{}")
            self.assertEqual(self.call("--workdir", str(self.wd), "--files", rel), 2, rel)
            self.assertIn("sensitive file refused", self.err)

    def test_dry_run_does_not_wait_for_terminal(self):
        tty = unittest.mock.MagicMock()
        tty.isatty.return_value = True
        with patch.object(sys, "stdin", tty), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(relay.main(["--dry-run"]), 0)
        tty.buffer.read.assert_not_called()

    def test_truncated_before_text(self):
        reply = {"content": [], "stop_reason": "max_tokens"}
        os.environ["TRIAD_CLAUDE_API"] = "messages"
        self.assertEqual(self.call("--provider", "claude", response=reply), 1)
        self.assertIn("raise --max-tokens", self.err)

    def test_prompt_language(self):
        self.assertEqual(self.call(), 0)
        self.assertIn("Reply in the language", self.body()["messages"][0]["content"])
        self.assertEqual(self.body()["max_tokens"], 16000)
        self.assertEqual(self.call("--lang", "zh"), 0)
        self.assertIn("[unverified]", self.body()["messages"][0]["content"])
        self.assertIn("军师", self.body()["messages"][0]["content"])
        os.environ["TRIAD_PROMPT_LANG"] = "zh"
        self.assertEqual(self.call("--role", "copy"), 0)
        self.assertIn("文案顾问", self.body()["messages"][0]["content"])
        os.environ["TRIAD_PROMPT_LANG"] = "fr"
        self.assertEqual(self.call(), 2)


if __name__ == "__main__":
    unittest.main()
