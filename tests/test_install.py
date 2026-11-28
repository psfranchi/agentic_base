"""scripts/agentic_install.py: fresh install, re-run no-op, upgrade from a v0.5.0 install."""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INSTALL = REPO / "scripts" / "agentic_install.py"
SMOKE = REPO / "examples" / "smoke-app"
V050 = "7f2ad03"  # v0.5.0: the last .cursor/-only release


def install(target: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(INSTALL), "--target", str(target), *args],
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )


def check(target: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(target / "scripts/agentic_sync.py"), "--target", str(target), "--check"],
        capture_output=True,
        text=True,
        timeout=60,
    )


def snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    return {
        p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mode)
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }


def lay_out_v050(app: Path) -> None:
    """Install v0.5.0 into app the way the old adopt-base did (.cursor/ copies)."""
    proc = subprocess.run(["git", "-C", str(REPO), "archive", V050], capture_output=True, timeout=60)
    if proc.returncode != 0:
        raise unittest.SkipTest(f"git archive {V050} unavailable: {proc.stderr.decode()}")
    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
            tar.extractall(old, filter="data")
        shutil.copy2(old / "AGENTS.md", app / "AGENTS.md")
        (app / "docs/agentic-base").mkdir(parents=True)
        for doc in ("workflow", "overlay-guide", "recommended-skills", "mcp", "cloud-and-automations", "adopt-dry-run"):
            shutil.copy2(old / "docs" / f"{doc}.md", app / "docs" / f"{doc}.md")
        for name in ("VERSION", "CHANGELOG.md"):
            shutil.copy2(old / name, app / "docs/agentic-base" / name)
        shutil.copytree(old / ".cursor", app / ".cursor")
        shutil.copytree(old / "overlays/_template", app / "overlays/_template")


class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.app = Path(self._tmp.name) / "app"
        shutil.copytree(SMOKE, self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_ok(self, *args: str) -> str:
        proc = install(self.app, *args)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def assert_clean(self) -> None:
        proc = check(self.app)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_dry_run_writes_nothing(self) -> None:
        before = snapshot(self.app)
        out = self.run_ok("--dry-run")
        self.assertIn("would create  AGENTS.md", out)
        self.assertEqual(snapshot(self.app), before)

    def test_fresh_install_and_second_run_noop(self) -> None:
        out = self.run_ok("--yes")
        self.assertIn("fresh install", out)
        self.assertIn("fill-stack-overlay", out)
        for rel in (
            "AGENTS.md",
            "CLAUDE.md",
            ".agents/agents/builder.md",
            ".agents/skills/explore-codebase/SKILL.md",
            ".agents/hooks/_hooklib.py",
            ".agents/rules/communication.md",
            "scripts/agentic_sync.py",
            "scripts/herdr_crew.py",
            "scripts/herdr-crew",
            "docs/workflow.md",
            "docs/clients.md",
            "docs/herdr.md",
            "docs/agentic-base/VERSION",
            "docs/agentic-base/CHANGELOG.md",
            "overlays/_template/rules/stack.mdc",
            ".cursor/BUGBOT.md",
            ".cursor/rules/90-stack-placeholder.mdc",
            ".claude/agents/builder.md",
            ".codex/agents/builder.toml",
            ".cursor/rules/00-contract.mdc",
        ):
            self.assertTrue((self.app / rel).is_file(), rel)
        for rel in ("docs/adopt-dry-run.md", "scripts/agentic_install.py", "examples", "tests"):
            self.assertFalse((self.app / rel).exists(), rel)
        self.assertTrue((self.app / "scripts/herdr-crew").stat().st_mode & 0o111)
        self.assertEqual((self.app / "AGENTS.md").read_bytes(), (REPO / "AGENTS.md").read_bytes())
        lines = (self.app / ".gitignore").read_text().splitlines()
        self.assertIn("node_modules/", lines)
        self.assertIn(".agentic/", lines)
        self.assertIn("__pycache__/", lines)
        self.assert_clean()

        before = snapshot(self.app)
        out = self.run_ok("--yes")
        self.assertIn("0 change(s)", out)
        self.assertIn("0 written, 0 removed", out)
        self.assertEqual(snapshot(self.app), before)

    def test_resync_keeps_models_stack_env_and_extras(self) -> None:
        self.run_ok("--yes")
        builder = self.app / ".agents/agents/builder.md"
        builder.write_text(builder.read_text().replace("model_claude: inherit", "model_claude: sonnet"))
        extra = self.app / ".agents/skills/my-skill/SKILL.md"
        extra.parent.mkdir(parents=True)
        extra.write_text("---\nname: my-skill\ndescription: mine\n---\nbody\n")
        agents_md = self.app / "AGENTS.md"
        text = agents_md.read_text()
        text = text.replace("- Overlay name: `_none_` (set to the detected id)", "- Overlay name: `node`")
        text = text.replace("_Environment: filled by `scripts/agentic_doctor.py` at install._", "_env: rg yes_")
        agents_md.write_text(text)

        self.run_ok("--yes")
        self.assertIn("model_claude: sonnet", builder.read_text())
        self.assertIn("model: sonnet", (self.app / ".claude/agents/builder.md").read_text())
        self.assertTrue(extra.exists())
        self.assertTrue((self.app / ".claude/skills/my-skill/SKILL.md").exists())
        text = agents_md.read_text()
        self.assertIn("- Overlay name: `node`", text)
        self.assertIn("_env: rg yes_", text)
        self.assertIn("| builder | `sonnet` | `inherit` | `inherit` |", text)
        self.assertTrue((self.app / ".agentic/backup/AGENTS.md").exists())
        self.assert_clean()
        self.assertIn("0 change(s)", self.run_ok("--yes"))

    def test_foreign_agents_and_claude_md_not_clobbered(self) -> None:
        (self.app / "AGENTS.md").write_text("# My app rules\n\n## Stack\n\nUse pnpm.\n")
        (self.app / "CLAUDE.md").write_text("# my claude notes\n")
        (self.app / "docs").mkdir()
        (self.app / "docs/workflow.md").write_text("# our own workflow\n")
        proc = install(self.app, "--yes")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = (self.app / "AGENTS.md").read_text()
        self.assertTrue(text.startswith("# Agentic Base"))
        self.assertIn("## Project notes (preserved)", text)
        self.assertIn("# My app rules\n\n## Stack\n\nUse pnpm.\n", text)
        self.assertIn("Overlay name: `_none_`", text)  # our Stack section, not theirs
        self.assertEqual((self.app / ".agentic/backup/AGENTS.md").read_text(), "# My app rules\n\n## Stack\n\nUse pnpm.\n")
        self.assertEqual((self.app / "CLAUDE.md").read_text(), "# my claude notes\n")
        self.assertIn("@AGENTS.md", proc.stdout)  # sync warning surfaced in the summary
        self.assertEqual((self.app / "docs/workflow.md").read_text(), "# our own workflow\n")
        self.assertIn("docs/workflow.md", proc.stdout)
        self.assert_clean()
        # Re-run keeps the preserved notes exactly once.
        self.assertIn("0 change(s)", self.run_ok("--yes"))
        self.assertEqual((self.app / "AGENTS.md").read_text().count("# My app rules"), 1)

    def test_upgrade_from_v050(self) -> None:
        lay_out_v050(self.app)
        reviewer = self.app / ".cursor/agents/reviewer.md"
        reviewer.write_text(reviewer.read_text().replace("model: inherit", "model: some-model"))
        app_skill = self.app / ".cursor/skills/stack-commands/SKILL.md"
        app_skill.parent.mkdir()
        skill_text = "---\nname: stack-commands\ndescription: >-\n  Node commands.\n---\n\n# Commands\n"
        app_skill.write_text(skill_text)
        sdlc = self.app / ".cursor/rules/10-sdlc.mdc"
        sdlc.write_text(sdlc.read_text() + "\n- Our own rule.\n")
        explore = self.app / ".cursor/skills/explore-codebase/SKILL.md"
        explore.write_text(explore.read_text() + "\nlocal tweak\n")
        architect = self.app / ".cursor/agents/architect.md"
        architect.write_text("---\nname: architect\n---\nold\n")

        before = snapshot(self.app)
        self.assertIn("upgrade from <= 0.5", self.run_ok("--dry-run"))
        self.assertEqual(snapshot(self.app), before)

        out = self.run_ok("--yes")
        # Models migrated.
        self.assertIn("model_cursor: some-model", (self.app / ".agents/agents/reviewer.md").read_text())
        self.assertIn("model: some-model", reviewer.read_text())
        self.assertIn("| reviewer | `inherit` | `some-model` | `inherit` |", (self.app / "AGENTS.md").read_text())
        # App-only skill moved to .agents and rendered for every client.
        self.assertEqual((self.app / ".agents/skills/stack-commands/SKILL.md").read_text(), skill_text)
        for root in (".claude", ".cursor"):
            rendered = (self.app / root / "skills/stack-commands/SKILL.md").read_text()
            self.assertIn("Node commands.", rendered)
            self.assertIn("generated by", rendered)
        # Unmodified old rules / hooks / docs gone; modified rule kept and reported.
        for rel in (
            ".cursor/rules/00-core.mdc",
            ".cursor/rules/15-orchestrator.mdc",
            ".cursor/hooks",
            "docs/adopt-dry-run.md",
            ".cursor/agents/architect.md",
        ):
            self.assertFalse((self.app / rel).exists(), rel)
        self.assertTrue(sdlc.exists())
        self.assertIn(".cursor/rules/10-sdlc.mdc: modified", out)
        # Customized template copy the sync replaced is backed up.
        self.assertIn("local tweak", (self.app / ".agentic/legacy/.cursor/skills/explore-codebase/SKILL.md").read_text())
        self.assertIn(".cursor/skills/explore-codebase/SKILL.md: customized", out)
        self.assertTrue((self.app / ".agentic/legacy/.cursor/agents/architect.md").exists())
        # Stack placeholder stays until an overlay exists; old copies are now sync-owned.
        self.assertTrue((self.app / ".cursor/rules/90-stack-placeholder.mdc").exists())
        self.assertIn("generated by", (self.app / ".cursor/agents/builder.md").read_text())
        self.assertEqual((self.app / "docs/agentic-base/VERSION").read_text(), (REPO / "VERSION").read_text())
        self.assert_clean()
        self.assertIn("0 change(s)", self.run_ok("--yes"))
        self.assert_clean()

    def test_modified_rule_never_deleted_with_yes(self) -> None:
        lay_out_v050(self.app)
        core = self.app / ".cursor/rules/00-core.mdc"
        core.write_text(core.read_text() + "\nmine\n")
        self.run_ok("--yes")
        self.assertTrue(core.read_text().endswith("\nmine\n"))


if __name__ == "__main__":
    unittest.main()
