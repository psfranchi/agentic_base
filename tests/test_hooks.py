"""Hook scripts: per-client input/output contracts (run via subprocess, JSON on stdin)."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent / ".agents" / "hooks"
AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"  # split so this file is not itself flagged


def run_hook(script: str, client: str, payload: dict | str) -> tuple[int, dict | None]:
    proc = subprocess.run(
        [sys.executable, str(HOOKS / script), "--client", client],
        input=payload if isinstance(payload, str) else json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=30,
    )
    out = proc.stdout.strip()
    return proc.returncode, (json.loads(out) if out else None)


def bash_payload(client: str, command: str) -> dict:
    if client == "cursor":
        return {"command": command}
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}


def decision(client: str, out: dict | None) -> str:
    """Normalise a PreToolUse response to allow|deny|ask."""
    if client == "cursor":
        return out["permission"]
    if out is None:
        return "allow"
    return out["hookSpecificOutput"]["permissionDecision"]


class GitGuardTest(unittest.TestCase):
    CASES = [
        ("git push origin main", "deny"),
        ("git push --force", "deny"),
        ("cd x && git push", "deny"),
        ("git reset --hard HEAD~1", "deny"),
        ("git clean -fd", "deny"),
        ("git rebase -i HEAD~3", "deny"),
        ("git commit --amend --no-edit", "ask"),
        ("git rebase main", "ask"),
        ("git status", "allow"),
        ("git commit -m 'msg'", "allow"),
    ]

    def test_all_clients(self) -> None:
        for client in ("cursor", "claude", "codex"):
            for command, expected in self.CASES:
                with self.subTest(client=client, command=command):
                    if client == "codex" and expected == "ask":
                        expected = "deny"  # Codex 0.172 has no "ask"
                    rc, out = run_hook("block-dangerous-git.py", client, bash_payload(client, command))
                    self.assertEqual(rc, 0)
                    self.assertEqual(decision(client, out), expected)

    def test_claude_shapes(self) -> None:
        _, out = run_hook("block-dangerous-git.py", "claude", bash_payload("claude", "git push"))
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "PreToolUse")
        self.assertTrue(hso["permissionDecisionReason"])
        _, out = run_hook("block-dangerous-git.py", "claude", bash_payload("claude", "git commit --amend"))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_codex_ask_degrades_with_reason(self) -> None:
        _, out = run_hook("block-dangerous-git.py", "codex", bash_payload("codex", "git commit --amend"))
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("confirmation", reason)

    def test_cursor_messages(self) -> None:
        _, out = run_hook("block-dangerous-git.py", "cursor", {"command": "git push"})
        self.assertIn("user_message", out)
        self.assertIn("agent_message", out)

    def test_invalid_json_allows(self) -> None:
        _, out = run_hook("block-dangerous-git.py", "cursor", "not json")
        self.assertEqual(out, {"permission": "allow"})
        _, out = run_hook("block-dangerous-git.py", "claude", "not json")
        self.assertIsNone(out)


class SecretsPretoolTest(unittest.TestCase):
    def payloads(self, client: str, text: str) -> list[dict]:
        if client == "cursor":
            return [
                {"tool_name": "Write", "tool_input": {"file_path": "a.py", "contents": text}},
                {"tool_name": "StrReplace", "tool_input": {"old_string": "x", "new_string": text}},
            ]
        if client == "claude":
            return [
                {"tool_name": "Write", "tool_input": {"file_path": "a.py", "content": text}},
                {"tool_name": "Edit", "tool_input": {"file_path": "a.py", "old_string": "x", "new_string": text}},
                {
                    "tool_name": "MultiEdit",
                    "tool_input": {"file_path": "a.py", "edits": [{"old_string": "x", "new_string": text}]},
                },
            ]
        patch = f"*** Begin Patch\n*** Add File: a.py\n+{text}\n*** End Patch\n"
        return [{"tool_name": "apply_patch", "tool_input": {"command": patch}}]

    def test_secret_denied(self) -> None:
        for client in ("cursor", "claude", "codex"):
            for payload in self.payloads(client, f'key = "{AWS_KEY}"'):
                with self.subTest(client=client, tool=payload["tool_name"]):
                    rc, out = run_hook("scan-secrets-pretool.py", client, payload)
                    self.assertEqual(rc, 0)
                    self.assertEqual(decision(client, out), "deny")

    def test_clean_allowed(self) -> None:
        for client in ("cursor", "claude", "codex"):
            for payload in self.payloads(client, "print('hello')  # see .env"):
                with self.subTest(client=client, tool=payload["tool_name"]):
                    rc, out = run_hook("scan-secrets-pretool.py", client, payload)
                    self.assertEqual(rc, 0)
                    self.assertEqual(decision(client, out), "allow")

    def test_localhost_url_allowed(self) -> None:
        payload = {"tool_name": "Write", "tool_input": {"content": "postgres://u:p@localhost/db"}}
        _, out = run_hook("scan-secrets-pretool.py", "claude", payload)
        self.assertIsNone(out)

    def test_codex_removed_secret_line_allowed(self) -> None:
        patch = (
            "*** Begin Patch\n*** Update File: a.py\n@@\n"
            f'-key = "{AWS_KEY}"\n'
            "+key = os.environ['KEY']\n*** End Patch\n"
        )
        payload = {"tool_name": "apply_patch", "tool_input": {"command": patch}}
        _, out = run_hook("scan-secrets-pretool.py", "codex", payload)
        self.assertIsNone(out)


class SecretsPromptTest(unittest.TestCase):
    def test_secret_blocked(self) -> None:
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": f"use {AWS_KEY} please"}
        _, out = run_hook("scan-secrets-prompt.py", "cursor", payload)
        self.assertFalse(out["continue"])
        for client in ("claude", "codex"):
            with self.subTest(client=client):
                rc, out = run_hook("scan-secrets-prompt.py", client, payload)
                self.assertEqual(rc, 0)
                self.assertEqual(out["decision"], "block")
                self.assertTrue(out["reason"])

    def test_clean_allowed(self) -> None:
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": "refactor the parser"}
        _, out = run_hook("scan-secrets-prompt.py", "cursor", payload)
        self.assertEqual(out, {"continue": True})
        for client in ("claude", "codex"):
            with self.subTest(client=client):
                rc, out = run_hook("scan-secrets-prompt.py", client, payload)
                self.assertEqual(rc, 0)
                self.assertIsNone(out)


if __name__ == "__main__":
    unittest.main()
