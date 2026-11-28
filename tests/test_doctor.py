"""scripts/agentic_doctor.py against a fake PATH of stub executables."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import agentic_doctor as doctor  # noqa: E402

HERDR_STATUS = """pi: not installed (/x/pi.ts)
claude: current (v11) (/x/claude.sh)
codex: outdated (v9) (/x/codex.sh)
"""
HERDR_SKILL = "# herdr skill\nuse panes\n"
AGENTS_MD = f"# Contract\n\n## Tools\n\n{doctor.ENV_PLACEHOLDER}\n\n## Worktrees\n\ntext\n"


class DoctorTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.app = self.tmp / "app"
        self.app.mkdir()
        (self.app / "AGENTS.md").write_text(AGENTS_MD)
        for name in ("git", "python3", "rg", "fdfind", "batcat", "jq", "tree"):
            self.stub(name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def stub(self, name: str, stdout: str = "") -> None:
        path = self.bin / name
        path.write_text(f"#!/bin/sh\ncat <<'EOF'\n{stdout}EOF\n" if stdout else "#!/bin/sh\nexit 0\n")
        path.chmod(0o755)

    def stub_herdr(self, skill_rc: int = 0) -> None:
        """herdr stub: ``integration status`` -> HERDR_STATUS, ``--skill`` -> HERDR_SKILL."""
        path = self.bin / "herdr"
        path.write_text(
            "#!/bin/sh\n"
            f'if [ "$1" = "--skill" ]; then\ncat <<\'EOF\'\n{HERDR_SKILL}EOF\nexit {skill_rc}\nfi\n'
            f"cat <<'EOF'\n{HERDR_STATUS}EOF\n"
        )
        path.chmod(0o755)

    def skill_file(self, kind: str, text: str) -> None:
        path = self.tmp / doctor.HERDR_SKILL_PATHS[kind]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_doctor(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        env = {"PATH": str(self.bin), "HOME": str(self.tmp)}
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = doctor.main(["--target", str(self.app), *argv], env=env, worktrunk_dirs=())
        return rc, out.getvalue()

    def block(self) -> str:
        return doctor.ENV_RE.search((self.app / "AGENTS.md").read_text()).group(0)

    def test_aliases_and_missing(self) -> None:
        rc, out = self.run_doctor()
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"fd\s+recommended\s+alias \(fdfind\)\s+fdfind")
        self.assertRegex(out, r"bat\s+recommended\s+alias \(batcat\)\s+batcat")
        self.assertRegex(out, r"shellcheck\s+recommended\s+MISSING")
        block = self.block()
        self.assertIn("| fd | `fdfind` |", block)
        self.assertIn("| bat | `batcat` |", block)
        self.assertNotIn("| shellcheck |", block)
        self.assertIn("shellcheck (recommended)", block)
        self.assertIn("claude (optional)", block)
        self.assertIn("herdr: not installed", block)

    def test_worktrunk_missing_suggests_and_falls_back(self) -> None:
        rc, out = self.run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("worktrunk: not installed", out)
        self.assertIn("https://github.com/max-sixty/worktrunk", out)
        self.assertIn("Worktrees: git worktree (worktrunk not installed — see docs/clients.md)", self.block())

    def test_worktrunk_present(self) -> None:
        self.stub("wt", "wt 0.83.0\n")
        rc, out = self.run_doctor()
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"worktrunk\s+recommended\s+present 0\.83\.0\s+wt")
        self.assertIn("Worktrees: worktrunk (`wt switch --create <branch>`", self.block())

    def test_wt_that_is_not_worktrunk_is_ignored(self) -> None:
        self.stub("wt", "Windows Terminal 1.0\n")
        self.run_doctor()
        self.assertIn("Worktrees: git worktree", self.block())

    def test_worktrunk_disabled_by_env(self) -> None:
        self.stub("wt", "wt 0.83.0\n")
        out = io.StringIO()
        env = {"PATH": str(self.bin), "HOME": str(self.tmp), "AGENTIC_WORKTRUNK": "0"}
        with contextlib.redirect_stdout(out):
            doctor.main(["--target", str(self.app)], env=env, worktrunk_dirs=())
        self.assertIn("Worktrees: git worktree", self.block())

    def test_herdr_integrations(self) -> None:
        self.stub_herdr()
        self.run_doctor()
        self.assertIn("herdr: installed; integrations: claude current, codex outdated; "
                      "skill: claude missing, codex missing.", self.block())

    def test_herdr_skill_current_outdated_missing(self) -> None:
        self.stub_herdr()
        self.skill_file("claude", HERDR_SKILL)
        self.skill_file("codex", "# old skill\n")
        _, out = self.run_doctor("--no-write")
        self.assertIn("skill: claude current, codex outdated.", out)
        self.assertNotIn("herdr skill (claude)", out)
        self.assertIn("herdr skill (codex): outdated. Fix: "
                      "`mkdir -p ~/.agents/skills/herdr && herdr --skill > ~/.agents/skills/herdr/SKILL.md`", out)

    def test_herdr_skill_missing_prints_fix(self) -> None:
        self.stub_herdr()
        _, out = self.run_doctor("--no-write")
        self.assertIn("herdr skill (claude): missing. Fix: "
                      "`mkdir -p ~/.claude/skills/herdr && herdr --skill > ~/.claude/skills/herdr/SKILL.md`", out)
        self.assertIn("herdr skill (codex): missing.", out)

    def test_herdr_skill_unknown_when_skill_command_fails(self) -> None:
        self.stub_herdr(skill_rc=1)
        self.skill_file("claude", HERDR_SKILL)
        rc, out = self.run_doctor("--json", "--no-write")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["herdr_skills"], {"claude": "unknown", "codex": "missing"})

    def test_herdr_absent_no_skill_check(self) -> None:
        _, out = self.run_doctor("--json", "--no-write")
        data = json.loads(out)
        self.assertEqual(data["herdr_skills"], {})
        self.assertNotIn("skill:", data["env_block"])
        self.assertNotIn("herdr skill", out)

    def test_idempotent_write(self) -> None:
        self.run_doctor()
        first = (self.app / "AGENTS.md").read_text()
        _, out = self.run_doctor()
        self.assertIn("env block unchanged", out)
        self.assertEqual((self.app / "AGENTS.md").read_text(), first)
        self.assertTrue(first.endswith("## Worktrees\n\ntext\n"))  # rest of the file untouched

    def test_no_write(self) -> None:
        rc, out = self.run_doctor("--no-write")
        self.assertEqual(rc, 0)
        self.assertEqual((self.app / "AGENTS.md").read_text(), AGENTS_MD)
        self.assertNotIn("env block", out)

    def test_json(self) -> None:
        rc, out = self.run_doctor("--json", "--no-write")
        data = json.loads(out)
        fd = next(t for t in data["tools"] if t["tool"] == "fd")
        self.assertEqual((fd["status"], fd["invoke"]), ("alias", "fdfind"))
        self.assertEqual(data["missing_required"], [])
        self.assertIsNone(data["worktrunk"])

    def test_missing_git_exits_1(self) -> None:
        (self.bin / "git").unlink()
        rc, out = self.run_doctor()
        self.assertEqual(rc, 1)
        self.assertIn("ERROR: required tool(s) missing: git", out)
        self.assertIn("git (required)", self.block())

    def test_no_block_in_agents_md_is_skipped(self) -> None:
        (self.app / "AGENTS.md").write_text("# Mine\n")
        _, out = self.run_doctor()
        self.assertIn("skipped: no <!-- agentic:env:start --> block", out)
        self.assertEqual((self.app / "AGENTS.md").read_text(), "# Mine\n")


if __name__ == "__main__":
    unittest.main()
