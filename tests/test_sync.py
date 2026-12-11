"""scripts/agentic_sync.py: render, check, idempotency, ownership."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SYNC = REPO / "scripts" / "agentic_sync.py"


def sync(target: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SYNC), "--target", str(target), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


class SyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)
        shutil.copytree(
            REPO / ".agents",
            self.target / ".agents",
            ignore=shutil.ignore_patterns(".sync-manifest.json", "__pycache__"),
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_ok(self, *args: str) -> str:
        proc = sync(self.target, *args)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def test_render_check_and_idempotent(self) -> None:
        self.assertEqual(sync(self.target, "--check").returncode, 1)
        self.run_ok()
        self.assertIn("up to date", self.run_ok("--check"))
        self.assertIn("0 written, 0 removed", self.run_ok())

        roles = sorted(p.stem for p in (self.target / ".agents/agents").glob("*.md"))
        for root, ext in ((".claude", "md"), (".cursor", "md"), (".codex", "toml")):
            got = sorted(p.stem for p in (self.target / root / "agents").glob(f"*.{ext}"))
            self.assertEqual(got, roles, root)
        for f in (self.target / ".codex/agents").glob("*.toml"):
            data = tomllib.loads(f.read_text())
            self.assertTrue(data["name"] and data["description"])
            self.assertTrue(data["developer_instructions"].strip())
        explorer = tomllib.loads((self.target / ".codex/agents/explorer.toml").read_text())
        self.assertEqual(explorer["sandbox_mode"], "read-only")
        builder = tomllib.loads((self.target / ".codex/agents/builder.toml").read_text())
        self.assertNotIn("sandbox_mode", builder)
        self.assertNotIn("model", builder)
        claude_explorer = (self.target / ".claude/agents/explorer.md").read_text()
        self.assertIn("disallowedTools: Edit, Write, NotebookEdit", claude_explorer)
        self.assertNotIn("disallowedTools", (self.target / ".claude/agents/builder.md").read_text())
        self.assertIn("readonly: true", (self.target / ".cursor/agents/explorer.md").read_text())
        self.assertTrue((self.target / ".cursor/rules/20-communication.mdc").exists())
        self.assertTrue((self.target / ".claude/skills/explore-codebase/SKILL.md").exists())
        self.assertTrue((self.target / ".cursor/skills/explore-codebase/SKILL.md").exists())
        for hooks in (".cursor/hooks.json", ".codex/hooks.json"):
            self.assertIn("hooks", json.loads((self.target / hooks).read_text()))

    def test_model_override(self) -> None:
        path = self.target / ".agents/agents/explorer.md"
        path.write_text(
            path.read_text()
            .replace("model_codex: inherit", "model_codex: gpt-5-mini")
            .replace("model_claude: inherit", "model_claude: haiku")
        )
        self.run_ok()
        data = tomllib.loads((self.target / ".codex/agents/explorer.toml").read_text())
        self.assertEqual(data["model"], "gpt-5-mini")
        self.assertIn("model: haiku", (self.target / ".claude/agents/explorer.md").read_text())

    def test_user_extra_file_survives(self) -> None:
        self.run_ok()
        extra = self.target / ".claude/agents/my-own.md"
        extra.write_text("---\nname: my-own\ndescription: mine\n---\nbody\n")
        self.run_ok()
        self.assertIn("up to date", self.run_ok("--check"))
        self.assertTrue(extra.exists())

    def test_settings_extra_keys_preserved(self) -> None:
        settings = self.target / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"Stop": []}}))
        self.run_ok()
        data = json.loads(settings.read_text())
        self.assertEqual(data["permissions"], {"allow": ["Bash(ls)"]})
        self.assertEqual(sorted(data["hooks"]), ["PreToolUse", "SessionStart", "UserPromptSubmit"])
        self.assertIn("--client claude", json.dumps(data["hooks"]))
        self.assertIn("0 written", self.run_ok())

    def test_settings_attribution_default_false(self) -> None:
        self.run_ok()
        data = json.loads((self.target / ".claude/settings.json").read_text())
        self.assertIs(data["attribution"], False)
        self.assertIn("up to date", self.run_ok("--check"))

    def test_settings_attribution_preserved(self) -> None:
        settings = self.target / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"attribution": {"commit": "x"}}))
        self.run_ok()
        data = json.loads(settings.read_text())
        self.assertEqual(data["attribution"], {"commit": "x"})
        self.assertIn("up to date", self.run_ok("--check"))

    def write_config(self, config: dict | str) -> None:
        text = config if isinstance(config, str) else json.dumps(config)
        (self.target / ".agents/config.json").write_text(text)

    def settings(self) -> dict:
        return json.loads((self.target / ".claude/settings.json").read_text())

    def test_config_off_sets_attribution_false(self) -> None:
        self.write_config({"attribution": "off", "commit_guard": "on"})
        self.run_ok()
        self.assertIs(self.settings()["attribution"], False)
        self.assertIn("up to date", self.run_ok("--check"))

    def copy_agents_md(self) -> Path:
        dest = self.target / "AGENTS.md"
        shutil.copy(REPO / "AGENTS.md", dest)
        return dest

    def test_workflow_full_renders_full_block(self) -> None:
        agents_md = self.copy_agents_md()
        self.write_config({"workflow": "full"})
        self.run_ok()
        text = agents_md.read_text()
        self.assertIn("**Workflow mode: full**", text)
        self.assertIn("then `verifier`", text)
        self.assertIn("approved plan", text)
        self.assertIn("unplanned builds", text)
        self.assertIn("not** the ship gate", text)
        self.assertIn("Generated by scripts/agentic_sync.py", text)
        self.assertIn("## Routing cheat sheet", text)  # rest of the file kept
        self.assertIn("up to date", self.run_ok("--check"))

    def test_workflow_default_and_unknown_render_lean(self) -> None:
        agents_md = self.copy_agents_md()
        self.run_ok()
        self.assertIn("**Workflow mode: lean**", agents_md.read_text())
        self.assertIn("**SUGGEST**", agents_md.read_text())
        self.write_config({"workflow": "auto"})
        proc = sync(self.target)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("unknown workflow='auto'", proc.stderr)
        self.assertIn("**Workflow mode: lean**", agents_md.read_text())

    def test_workflow_missing_markers_warns(self) -> None:
        agents_md = self.target / "AGENTS.md"
        agents_md.write_text("# My contract\n\nno markers here\n")
        proc = sync(self.target)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("no <!-- agentic:workflow:start --> block", proc.stderr)
        self.assertEqual(agents_md.read_text(), "# My contract\n\nno markers here\n")
        self.assertIn("up to date", self.run_ok("--check"))

    def test_workflow_check_flags_stale_block(self) -> None:
        self.copy_agents_md()
        self.run_ok()
        self.write_config({"workflow": "full"})
        proc = sync(self.target, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("drifted  AGENTS.md", proc.stdout)

    def test_config_choices_match_hooklib(self) -> None:
        sys.path.insert(0, str(REPO / "scripts"))
        sys.path.insert(0, str(REPO / ".agents/hooks"))
        try:
            import _hooklib
            import agentic_sync
        finally:
            del sys.path[:2]
        self.assertEqual(agentic_sync.CONFIG_CHOICES, _hooklib.CONFIG_CHOICES)

    def test_config_keep_removes_our_false(self) -> None:
        self.run_ok()
        self.assertIs(self.settings()["attribution"], False)
        self.write_config({"attribution": "keep"})
        self.assertEqual(sync(self.target, "--check").returncode, 1)
        self.run_ok()
        self.assertNotIn("attribution", self.settings())
        self.assertIn("up to date", self.run_ok("--check"))
        self.assertTrue((self.target / ".agents/config.json").exists())
        self.assertNotIn(".agents/config.json", (self.target / ".agents/.sync-manifest.json").read_text())

    def test_config_keep_preserves_custom_attribution(self) -> None:
        self.write_config({"attribution": "keep"})
        settings = self.target / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"attribution": {"commit": "x"}}))
        self.run_ok()
        self.assertEqual(self.settings()["attribution"], {"commit": "x"})
        self.assertIn("up to date", self.run_ok("--check"))

    def test_config_unknown_values_use_defaults(self) -> None:
        self.write_config({"attribution": "maybe", "commit_guard": "nope"})
        proc = sync(self.target)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("unknown attribution='maybe'", proc.stderr)
        self.assertIn("unknown commit_guard='nope'", proc.stderr)
        self.assertIs(self.settings()["attribution"], False)
        self.assertIn("up to date", self.run_ok("--check"))

    def test_config_invalid_json_uses_defaults(self) -> None:
        self.write_config("{not json")
        proc = sync(self.target)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("not a valid JSON object", proc.stderr)
        self.assertIs(self.settings()["attribution"], False)

    def test_removed_skill_is_pruned(self) -> None:
        self.run_ok()
        shutil.rmtree(self.target / ".agents/skills/pr-review")
        proc = sync(self.target, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("stale", proc.stdout)
        self.run_ok()
        for root in (".claude", ".cursor"):
            self.assertFalse((self.target / root / "skills/pr-review").exists(), root)
        manifest = json.loads((self.target / ".agents/.sync-manifest.json").read_text())
        self.assertFalse([f for f in manifest["files"] if "pr-review" in f])
        self.assertIn("up to date", self.run_ok("--check"))

    def test_drift_detected(self) -> None:
        self.run_ok()
        (self.target / ".cursor/agents/builder.md").write_text("hand edit\n")
        proc = sync(self.target, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn(".cursor/agents/builder.md", proc.stdout)

    def test_client_subset_keeps_other_clients(self) -> None:
        self.run_ok()
        self.run_ok("--clients", "claude")
        self.assertTrue((self.target / ".codex/agents/builder.toml").exists())
        self.assertIn("up to date", self.run_ok("--check"))

    def test_claude_md_and_cursor_contract(self) -> None:
        self.run_ok()
        claude_md = (self.target / "CLAUDE.md").read_text()
        self.assertEqual(claude_md.splitlines()[0], "@AGENTS.md")
        self.assertNotIn("@overlays/", claude_md)
        self.assertIn(".agentic/plans/", claude_md)
        manifest = json.loads((self.target / ".agents/.sync-manifest.json").read_text())
        self.assertIn("CLAUDE.md", manifest["files"])
        contract = (self.target / ".cursor/rules/00-contract.mdc").read_text()
        self.assertIn("alwaysApply: true", contract)
        self.assertIn("AGENTS.md", contract)

    def test_claude_md_imports_real_stack_brief(self) -> None:
        for stack in ("_template", "node"):
            brief = self.target / "overlays" / stack / "AGENTS.stack.md"
            brief.parent.mkdir(parents=True)
            brief.write_text("# brief\n")
        self.run_ok()
        lines = (self.target / "CLAUDE.md").read_text().splitlines()
        self.assertEqual(lines[:2], ["@AGENTS.md", "@overlays/node/AGENTS.stack.md"])
        self.assertNotIn("@overlays/_template/AGENTS.stack.md", lines)

    def test_user_owned_claude_md_is_kept(self) -> None:
        mine = self.target / "CLAUDE.md"
        mine.write_text("# my notes\n")
        proc = sync(self.target)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("@AGENTS.md", proc.stderr)
        self.assertEqual(mine.read_text(), "# my notes\n")
        manifest = json.loads((self.target / ".agents/.sync-manifest.json").read_text())
        self.assertNotIn("CLAUDE.md", manifest["files"])
        self.assertIn("up to date", self.run_ok("--check"))
        # Importing the contract silences the warning; still never overwritten.
        mine.write_text("@AGENTS.md\n# my notes\n")
        proc = sync(self.target)
        self.assertNotIn("warning", proc.stderr)
        self.assertEqual(mine.read_text(), "@AGENTS.md\n# my notes\n")

    def add_overlay(self, stack: str, rule: str = "---\ndescription: node\nalwaysApply: true\n---\n\n# Stack\n") -> Path:
        path = self.target / "overlays" / stack / "rules/stack.mdc"
        path.parent.mkdir(parents=True)
        path.write_text(rule)
        return path

    def test_stack_rule_rendered_and_placeholder_removed(self) -> None:
        placeholder = self.target / ".cursor/rules/90-stack-placeholder.mdc"
        placeholder.parent.mkdir(parents=True)
        shutil.copy2(REPO / ".cursor/rules/90-stack-placeholder.mdc", placeholder)
        self.add_overlay("_template")
        self.run_ok()
        self.assertFalse((self.target / ".cursor/rules/90-stack.mdc").exists())
        self.assertTrue(placeholder.exists())  # no real overlay yet

        rule = self.add_overlay("node")
        self.assertIn("stale    .cursor/rules/90-stack-placeholder.mdc", sync(self.target, "--check").stdout)
        self.run_ok()
        rendered = (self.target / ".cursor/rules/90-stack.mdc").read_text()
        self.assertTrue(rendered.startswith("---\ndescription: node\nalwaysApply: true\n---\n"))
        self.assertIn("edit overlays/node/rules/stack.mdc instead", rendered)
        self.assertFalse(placeholder.exists())
        manifest = json.loads((self.target / ".agents/.sync-manifest.json").read_text())
        self.assertIn(".cursor/rules/90-stack.mdc", manifest["files"])
        self.assertIn("up to date", self.run_ok("--check"))
        # Overlay rule edits flow through; removing the overlay prunes the rendered rule.
        rule.write_text(rule.read_text() + "- new\n")
        self.run_ok()
        self.assertIn("- new", (self.target / ".cursor/rules/90-stack.mdc").read_text())
        shutil.rmtree(self.target / "overlays/node")
        self.run_ok()
        self.assertFalse((self.target / ".cursor/rules/90-stack.mdc").exists())

    def test_edited_placeholder_kept(self) -> None:
        placeholder = self.target / ".cursor/rules/90-stack-placeholder.mdc"
        placeholder.parent.mkdir(parents=True)
        placeholder.write_text("my notes\n")
        self.add_overlay("node")
        proc = sync(self.target)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("90-stack-placeholder.mdc was edited", proc.stderr)
        self.assertTrue(placeholder.exists())
        self.assertIn("up to date", self.run_ok("--check"))

    def test_hand_copied_stack_rule_adopted_custom_kept(self) -> None:
        rule = self.add_overlay("node")
        dest = self.target / ".cursor/rules/90-stack.mdc"
        dest.parent.mkdir(parents=True)
        shutil.copy2(rule, dest)  # the pre-0.6 fill-stack-overlay copy
        self.run_ok()
        self.assertIn("generated by", dest.read_text())

        manifest = self.target / ".agents/.sync-manifest.json"
        data = json.loads(manifest.read_text())
        data["files"].remove(".cursor/rules/90-stack.mdc")
        manifest.write_text(json.dumps(data))
        dest.write_text("hand written\n")
        proc = sync(self.target)
        self.assertIn("90-stack.mdc is user-owned", proc.stderr)
        self.assertEqual(dest.read_text(), "hand written\n")
        self.assertIn("up to date", self.run_ok("--check"))

    def test_several_overlays_render_no_stack_rule(self) -> None:
        self.add_overlay("node")
        self.add_overlay("go")
        proc = sync(self.target)
        self.assertIn("several stack overlays", proc.stderr)
        self.assertFalse((self.target / ".cursor/rules/90-stack.mdc").exists())

    def test_session_start_hook_wired_for_claude_and_codex_only(self) -> None:
        self.run_ok()
        claude = json.loads((self.target / ".claude/settings.json").read_text())["hooks"]
        codex = json.loads((self.target / ".codex/hooks.json").read_text())["hooks"]
        cursor = json.loads((self.target / ".cursor/hooks.json").read_text())["hooks"]
        for hooks, client in ((claude, "claude"), (codex, "codex")):
            with self.subTest(client=client):
                cmd = hooks["SessionStart"][0]["hooks"][0]["command"]
                self.assertIn(".agents/hooks/resume-plan.py", cmd)
                self.assertIn(f"--client {client}", cmd)
        self.assertNotIn("resume-plan.py", json.dumps(cursor))
        self.assertNotIn("sessionStart", cursor)

    def test_repo_is_in_sync(self) -> None:
        proc = sync(REPO, "--check")
        self.assertEqual(proc.returncode, 0, proc.stdout)


if __name__ == "__main__":
    unittest.main()
