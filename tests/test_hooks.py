"""Hook scripts: per-client input/output contracts (run via subprocess, JSON on stdin)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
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
        ("git filter-branch --tree-filter 'rm x' HEAD", "deny"),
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

    # Commands that only *mention* git push (heredoc bodies, quoted text) must pass;
    # anything a shell would actually execute must not.
    CONTEXT_CASES = [
        ("git push", "deny"),
        ("cd x && git push origin main", "deny"),
        ("git -C ../a push", "deny"),
        ('bash -c "git push"', "deny"),
        ("sh -lc 'cd a; git push'", "deny"),
        ('eval "git push"', "deny"),
        ("$(git push)", "deny"),
        ('echo "$(git push)"', "deny"),
        ("FOO=1 git --no-pager push", "deny"),
        ("bash <<EOF\ngit push\nEOF", "deny"),
        ("cat > notes.md <<'EOF'\nnever run git push here\nEOF\necho done", "allow"),
        ("cat > f <<EOF\n; git push --force\nEOF", "allow"),
        ("cat <<EOF > f\nx\nEOF\ngit push", "deny"),
        ('echo "do not git push"', "allow"),
        ('echo "a; git push"', "allow"),
        ('git commit -m "no push"', "allow"),
        ("rg 'git push' docs/", "allow"),
        ("git reset '--hard'", "deny"),
        ("git status && echo --amend", "allow"),
        # AI trailers in a commit message (raw text, incl. quotes / heredocs).
        ('git commit -m "x\n\nCo-Authored-By: Claude <noreply@example.com>"', "deny"),
        ("git commit -m \"$(cat <<'EOF'\nmsg\n\nCo-Authored-By: Claude\nEOF\n)\"", "deny"),
        ('git commit --trailer "Co-authored-by=Bot <b@x>" -m x', "deny"),
        ("git commit -m 'x' -m 'Generated with [Claude Code](https://claude.com)'", "deny"),
        ("git commit -m 'docs: forbid AI co-author trailers'", "allow"),
        ("git log --grep 'Co-authored-by:'", "allow"),
        ("cat > f <<'EOF'\nCo-authored-by: x\nEOF", "allow"),
        # Identity overrides.
        ("git config user.email a@b", "deny"),
        ("git config --global user.name X", "deny"),
        ("git config --unset user.name", "deny"),
        ("git config set user.email a@b", "deny"),
        ("git -c user.name=X commit -m m", "deny"),
        ('git commit --author="X <x@y>" -m m', "deny"),
        ("GIT_AUTHOR_NAME=X git commit -m m", "deny"),
        ("export GIT_COMMITTER_EMAIL=x@y", "deny"),
        ("env GIT_AUTHOR_EMAIL=x@y git commit -m m", "deny"),
        ("git config user.name", "allow"),
        ("git config --get user.email", "allow"),
        ("git config --list", "allow"),
        ("echo $(git config user.name)", "allow"),
        ("git -c core.pager=cat log", "allow"),
    ]

    def test_quotes_heredocs_and_payloads(self) -> None:
        for client in ("cursor", "claude", "codex"):
            for command, expected in self.CONTEXT_CASES:
                with self.subTest(client=client, command=command):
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


class GitConfigTest(unittest.TestCase):
    """block-dangerous-git.py honours <repo>/.agents/config.json (copied hooks in a temp repo)."""

    CODEX_TRAILER = "git commit -m 'x' -m 'Co-authored-by: Codex <noreply@openai.com>'"
    CODEX_GENERATED = "git commit -m 'x' -m 'Generated with [Codex](https://openai.com/codex/)'"
    CURSOR_GENERATED = "git commit -m 'x' -m 'Generated with Cursor'"
    CLAUDE_TRAILER = 'git commit -m "x\n\nCo-Authored-By: Claude <noreply@example.com>"'

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        shutil.copytree(
            HOOKS, self.root / ".agents" / "hooks", ignore=shutil.ignore_patterns("__pycache__")
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_config(self, config: dict | str) -> None:
        text = config if isinstance(config, str) else json.dumps(config)
        (self.root / ".agents" / "config.json").write_text(text)

    def check(self, cases: list[tuple[str, str]]) -> None:
        script = self.root / ".agents" / "hooks" / "block-dangerous-git.py"
        for client in ("cursor", "claude", "codex"):
            for command, expected in cases:
                with self.subTest(client=client, command=command):
                    if client == "codex" and expected == "ask":
                        expected = "deny"  # Codex 0.172 has no "ask"
                    proc = subprocess.run(
                        [sys.executable, str(script), "--client", client],
                        input=json.dumps(bash_payload(client, command)),
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    out = proc.stdout.strip()
                    self.assertEqual(decision(client, json.loads(out) if out else None), expected)

    def test_default_without_config(self) -> None:
        self.check(
            [
                (self.CODEX_TRAILER, "deny"),
                (self.CODEX_GENERATED, "deny"),
                (self.CURSOR_GENERATED, "deny"),
                ("git config user.name X", "deny"),
                ("git commit -m 'generated with care'", "allow"),
            ]
        )

    def test_commit_guard_off_allows_identity_only(self) -> None:
        self.write_config({"commit_guard": "off"})
        self.check(
            [
                ("git config user.name X", "allow"),
                ("GIT_AUTHOR_NAME=X git commit -m m", "allow"),
                ('git commit --author="X <x@y>" -m m', "allow"),
                ("git push", "deny"),
                ("git reset --hard HEAD~1", "deny"),
                ("git clean -fd", "deny"),
                ("git filter-branch", "deny"),
                ("git rebase -i HEAD~2", "deny"),
                (self.CODEX_TRAILER, "deny"),  # attribution still off
            ]
        )

    def test_attribution_keep_allows_trailers(self) -> None:
        self.write_config({"attribution": "keep"})
        self.check(
            [
                (self.CLAUDE_TRAILER, "allow"),
                (self.CODEX_TRAILER, "allow"),
                (self.CODEX_GENERATED, "allow"),
                ("git config user.name X", "deny"),  # guard still on
                ("git push", "deny"),
            ]
        )

    def test_broken_or_unknown_config_uses_defaults(self) -> None:
        unknown = {
            "attribution": "yes",
            "commit_guard": "nope",
            "push_guard": "maybe",
            "destructive_guard": "",
            "rewrite_guard": False,
            "commit_block": "yes",
        }
        for config in ("{not json", '["x"]', unknown):
            with self.subTest(config=config):
                self.write_config(config)
                self.check(
                    [
                        ("git config user.name X", "deny"),
                        (self.CODEX_TRAILER, "deny"),
                        *self.GUARD_DEFAULTS,
                    ]
                )

    # Default verdict of each guard group (all on, commit_block off).
    PUSH = [("git push origin main", "deny"), ("git push --force", "deny")]
    DESTRUCTIVE = [
        ("git reset --hard HEAD~1", "deny"),
        ("git clean -fd", "deny"),
        ("git filter-branch --tree-filter 'rm x' HEAD", "deny"),
    ]
    REWRITE = [
        ("git rebase -i HEAD~2", "deny"),
        ("git commit --amend --no-edit", "ask"),
        ("git rebase main", "ask"),
    ]
    GUARD_DEFAULTS = PUSH + DESTRUCTIVE + REWRITE + [
        ("git commit -m x", "allow"),
        ("git status", "allow"),
    ]
    GROUPS = {"push_guard": PUSH, "destructive_guard": DESTRUCTIVE, "rewrite_guard": REWRITE}

    def test_guard_defaults_unchanged(self) -> None:
        self.check(self.GUARD_DEFAULTS)
        self.write_config(
            {"push_guard": "on", "destructive_guard": "on", "rewrite_guard": "on", "commit_block": "off"}
        )
        self.check(self.GUARD_DEFAULTS)

    def test_each_guard_off_allows_only_its_group(self) -> None:
        for key, group in self.GROUPS.items():
            with self.subTest(key=key):
                self.write_config({key: "off"})
                cases = [(command, "allow") for command, _ in group]
                for other, other_group in self.GROUPS.items():
                    if other != key:
                        cases.extend(other_group)
                cases.append(("git config user.name X", "deny"))  # identity guard stays on
                self.check(cases)

    def test_commit_block_denies_all_commits(self) -> None:
        self.write_config({"commit_block": "on"})
        self.check(
            [
                ("git commit -m x", "deny"),
                ("git commit --amend", "deny"),
                ("git commit --amend --no-edit", "deny"),
                ("git add . && git commit -m x", "deny"),
                ("git status", "allow"),
                ("git add .", "allow"),
                ("git log --oneline", "allow"),
                ("git push", "deny"),
            ]
        )

    def test_commit_block_denies_every_commit_verb(self) -> None:
        self.write_config({"commit_block": "on", "rewrite_guard": "off"})
        verbs = [
            "git merge main",
            "git merge --squash feature",
            "git pull",
            "git pull --rebase origin main",
            "git cherry-pick abc123",
            "git revert HEAD",
            "git am < x.patch",
            "git rebase main",
            "git update-ref refs/heads/main abc123",
            "git commit-tree HEAD^{tree} -m x",
        ]
        wrapped = [
            "bash -c 'git commit -m x'",
            "git -C d commit -m x",
            "git -c a=b commit -m x",
            "FOO=1 git commit -m x",
            "x=$(git commit -m y)",
        ]
        allowed = [
            "git status",
            "git add .",
            "git log --oneline",
            "git diff HEAD",
            "git fetch origin",
            "git commit-graph write",
            "git merge-base main HEAD",
        ]
        self.check([(c, "deny") for c in verbs + wrapped] + [(c, "allow") for c in allowed])

    def test_commit_block_message(self) -> None:
        self.write_config({"commit_block": "on"})
        script = self.root / ".agents" / "hooks" / "block-dangerous-git.py"
        proc = subprocess.run(
            [sys.executable, str(script), "--client", "cursor"],
            input=json.dumps(bash_payload("cursor", "git commit --amend")),
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = json.loads(proc.stdout)
        self.assertEqual(out["permission"], "deny")
        self.assertIn("commit_block: on", out["agent_message"])
        self.assertIn("human-only", out["user_message"])
        self.assertIn("merge / pull / rebase", out["user_message"])

    def test_nested_json_config_uses_defaults(self) -> None:
        self.write_config("[" * 100000)
        self.check(self.GUARD_DEFAULTS)

    def test_hook_exception_denies(self) -> None:
        with open(self.root / ".agents" / "hooks" / "_hooklib.py", "a") as fh:
            fh.write(
                "\n\ndef check_git(*a, **k):\n    raise RuntimeError('boom')\n"
                "\n\ndef edit_payload_strings(*a, **k):\n    raise RuntimeError('boom')\n"
                "\n\ndef has_secret(*a, **k):\n    raise RuntimeError('boom')\n"
            )
        hooks = self.root / ".agents" / "hooks"
        for client in ("cursor", "claude", "codex"):
            for script, payload in (
                ("block-dangerous-git.py", bash_payload(client, "git status")),
                ("scan-secrets-pretool.py", {"tool_name": "Write", "tool_input": {"content": "x"}}),
            ):
                with self.subTest(client=client, script=script):
                    proc = subprocess.run(
                        [sys.executable, str(hooks / script), "--client", client],
                        input=json.dumps(payload),
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    out = json.loads(proc.stdout)
                    self.assertEqual(decision(client, out), "deny")
                    self.assertIn("RuntimeError", json.dumps(out))
            with self.subTest(client=client, script="scan-secrets-prompt.py"):
                proc = subprocess.run(
                    [sys.executable, str(hooks / "scan-secrets-prompt.py"), "--client", client],
                    input=json.dumps({"prompt": "hi"}),
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                out = json.loads(proc.stdout)
                if client == "cursor":
                    self.assertFalse(out["continue"])
                else:
                    self.assertEqual(out["decision"], "block")

    def test_invalid_hook_input_still_allows(self) -> None:
        hooks = self.root / ".agents" / "hooks"
        proc = subprocess.run(
            [sys.executable, str(hooks / "block-dangerous-git.py"), "--client", "claude"],
            input="not json",
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, ""))

    def test_rewrite_guard_off_keeps_commit_block(self) -> None:
        self.write_config({"rewrite_guard": "off", "commit_block": "on"})
        self.check(
            [("git commit --amend", "deny"), ("git rebase main", "deny"), ("git status", "allow")]
        )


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


class ConfigEditGuardTest(unittest.TestCase):
    """scan-secrets-pretool.py asks (Codex: denies) before edits to .agents/config.json."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        shutil.copytree(
            HOOKS, self.root / ".agents" / "hooks", ignore=shutil.ignore_patterns("__pycache__")
        )
        self.script = self.root / ".agents" / "hooks" / "scan-secrets-pretool.py"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_pretool(self, client: str, payload: dict) -> dict | None:
        proc = subprocess.run(
            [sys.executable, str(self.script), "--client", client],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout.strip()
        return json.loads(out) if out else None

    def payloads(self, client: str, path: str) -> list[dict]:
        content = '{"push_guard": "off"}'
        cwd = str(self.root)
        if client == "cursor":
            return [
                {"tool_name": "Write", "tool_input": {"file_path": path, "contents": content}, "cwd": cwd},
                {"tool_name": "StrReplace", "tool_input": {"path": path, "new_string": content}, "cwd": cwd},
            ]
        if client == "claude":
            return [
                {"tool_name": "Write", "tool_input": {"file_path": path, "content": content}, "cwd": cwd},
                {"tool_name": "Edit", "tool_input": {"file_path": path, "new_string": content}, "cwd": cwd},
                {
                    "tool_name": "MultiEdit",
                    "tool_input": {"file_path": path, "edits": [{"new_string": content}]},
                    "cwd": cwd,
                },
            ]
        patch = f"*** Begin Patch\n*** Update File: {path}\n@@\n-x\n+{content}\n*** End Patch\n"
        return [
            {"tool_name": "apply_patch", "tool_input": {"command": patch}, "cwd": cwd},
            {"tool_name": "Write", "tool_input": {"file_path": path, "content": content}, "cwd": cwd},
        ]

    def test_config_edit_asks(self) -> None:
        target = self.root / ".agents" / "config.json"
        for client in ("cursor", "claude", "codex"):
            for path in (str(target), ".agents/config.json", "./.agents/../.agents/config.json"):
                for payload in self.payloads(client, path):
                    with self.subTest(client=client, path=path, tool=payload["tool_name"]):
                        out = self.run_pretool(client, payload)
                        expected = "deny" if client == "codex" else "ask"
                        self.assertEqual(decision(client, out), expected)
                        self.assertIn("config.json", json.dumps(out))

    def test_codex_patch_move_to_config_denied(self) -> None:
        patch = (
            "*** Begin Patch\n*** Update File: notes.json\n*** Move to: .agents/config.json\n"
            "@@\n-x\n+y\n*** End Patch\n"
        )
        payload = {"tool_name": "apply_patch", "tool_input": {"command": patch}, "cwd": str(self.root)}
        self.assertEqual(decision("codex", self.run_pretool("codex", payload)), "deny")

    def test_other_files_allowed(self) -> None:
        for client in ("cursor", "claude", "codex"):
            for path in (".agents/hooks/_hooklib.py", "config.json", "src/.agents/config.json"):
                for payload in self.payloads(client, path):
                    with self.subTest(client=client, path=path, tool=payload["tool_name"]):
                        self.assertEqual(decision(client, self.run_pretool(client, payload)), "allow")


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


def plan_md(title: str, rows: list[tuple[str, str]] | None) -> str:
    text = f"# {title}\n\n## Context\n\nx\n"
    if rows is not None:
        text += "\n## Status\n\n| Phase | State | Notes |\n|-------|-------|-------|\n"
        text += "".join(f"| {phase} | {state} | |\n" for phase, state in rows)
        text += "\n## Later\n\n| a | todo |\n"
    return text


class ResumePlanTest(unittest.TestCase):
    """resume-plan.py runs from a temp repo root (copied hooks) so the real layout is used."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        hooks = self.root / ".agents" / "hooks"
        hooks.mkdir(parents=True)
        for name in ("_hooklib.py", "resume-plan.py"):
            shutil.copy(HOOKS / name, hooks / name)
        self.plans = self.root / ".agentic" / "plans"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, name: str, text: str) -> None:
        self.plans.mkdir(parents=True, exist_ok=True)
        (self.plans / name).write_text(text)

    def run_resume(self, client: str = "claude") -> tuple[int, str]:
        proc = subprocess.run(
            [sys.executable, str(self.root / ".agents/hooks/resume-plan.py"), "--client", client],
            input=json.dumps({"hook_event_name": "SessionStart", "source": "startup"}),
            capture_output=True,
            text=True,
            timeout=30,
        )
        return proc.returncode, proc.stdout.strip()

    def context(self, client: str = "claude") -> str:
        rc, out = self.run_resume(client)
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(list(data), ["hookSpecificOutput"])
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SessionStart")
        return data["hookSpecificOutput"]["additionalContext"]

    def test_no_plans_dir(self) -> None:
        self.assertEqual(self.run_resume(), (0, ""))

    def test_all_done_or_dropped(self) -> None:
        self.write("2026-01-01-a.md", plan_md("A", [("One", "done"), ("Two", "**dropped**")]))
        self.assertEqual(self.run_resume(), (0, ""))

    def test_no_status_table_ignored(self) -> None:
        self.write("2026-01-01-a.md", plan_md("A", None) + "\n| x | todo |\n")
        self.assertEqual(self.run_resume(), (0, ""))

    def test_underscore_files_skipped(self) -> None:
        self.write("_template.md", plan_md("T", [("One", "todo")]))
        self.assertEqual(self.run_resume(), (0, ""))

    def test_newest_open_plan_and_other_count(self) -> None:
        self.write("2026-01-01-old.md", plan_md("Old", [("Old phase", "todo")]))
        self.write("2026-02-01-new.md", plan_md("New", [("Built", "done"), ("Ship", "`Doing`"), ("Verify", "todo")]))
        self.write("2026-03-01-closed.md", plan_md("Closed", [("All", "done")]))
        text = self.context()
        lines = text.splitlines()
        self.assertEqual(lines[0], "Open plan: .agentic/plans/2026-02-01-new.md — New")
        self.assertEqual(lines[1], "Open: Ship (doing); Verify (todo)")
        self.assertEqual(lines[2], "1 other open plan(s) in .agentic/plans/.")
        self.assertIn("update its Status table", lines[3])
        self.assertNotIn("Old phase", text)
        self.assertNotIn("Later", text)  # only the first Status table counts

    def test_row_cap(self) -> None:
        self.write("2026-01-01-a.md", plan_md("A", [(f"P{i}", "todo") for i in range(11)]))
        line = self.context().splitlines()[1]
        self.assertIn("P7 (todo); +3 more", line)
        self.assertNotIn("P8", line)

    def test_char_cap(self) -> None:
        self.write("2026-01-01-a.md", plan_md("A", [("x" * 400 + str(i), "todo") for i in range(8)]))
        self.assertLessEqual(len(self.context()), 1500)

    def test_codex_same_shape_cursor_silent(self) -> None:
        self.write("2026-01-01-a.md", plan_md("A", [("One", "todo")]))
        self.assertEqual(self.context("codex"), self.context("claude"))
        self.assertEqual(self.run_resume("cursor"), (0, ""))

    def test_garbage_and_unreadable_fail_open(self) -> None:
        self.plans.mkdir(parents=True)
        (self.plans / "2026-01-02-bin.md").write_bytes(b"\xff\xfe\x00## Status\n|||\n")
        (self.plans / "2026-01-03-dir.md").mkdir()
        locked = self.plans / "2026-01-04-locked.md"
        locked.write_text(plan_md("Locked", [("L", "todo")]))
        locked.chmod(0)
        self.write("2026-01-01-ok.md", plan_md("Ok", [("One", "todo")]))
        try:
            text = self.context()
        finally:
            locked.chmod(0o644)
        if os.geteuid() != 0:  # root can still read the locked file
            self.assertIn("2026-01-01-ok.md", text)

    def test_broken_hooklib_fails_open(self) -> None:
        (self.root / ".agents/hooks/_hooklib.py").write_text("raise RuntimeError('boom')\n")
        self.write("2026-01-01-a.md", plan_md("A", [("One", "todo")]))
        self.assertEqual(self.run_resume(), (0, ""))


if __name__ == "__main__":
    unittest.main()
