"""scripts/agentic_worktree.py: worktrunk detection (stubs) and the git fallback (real git, temp repos)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import agentic_worktree as worktree  # noqa: E402


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@unittest.skipUnless(shutil.which("git"), "git not installed")
class GitFallbackTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name).resolve()
        self.repo = self.base / "app"
        self.repo.mkdir()
        git("init", "-q", "-b", "main", cwd=self.repo)
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "init",
            cwd=self.repo)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_creates_sibling_worktree_then_reuses_it(self) -> None:
        plan = worktree.plan_worktree(self.repo, "feat/x")
        self.assertEqual(plan.tool, "git")
        self.assertEqual(plan.cmd[3:6], ["worktree", "add", "-b"])
        path = worktree.ensure_worktree(self.repo, plan)
        self.assertEqual(path, self.base / "app.feat-x")
        self.assertEqual(git("branch", "--show-current", cwd=path).strip(), "feat/x")
        again = worktree.plan_worktree(self.repo, "feat/x", base="main")
        self.assertEqual((again.tool, again.path, again.cmd), ("existing", path, None))
        self.assertIn("--base main ignored", again.note)
        # From inside the linked worktree, the same branch resolves to the same path.
        self.assertEqual(worktree.worktree_path(path, "feat/x"), path)

    def test_existing_branch_is_attached_without_b(self) -> None:
        git("branch", "topic", cwd=self.repo)
        plan = worktree.plan_worktree(self.repo, "topic", base="main")
        self.assertNotIn("-b", plan.cmd)
        self.assertIn("ignored", plan.note)
        self.assertEqual(worktree.ensure_worktree(self.repo, plan), self.base / "app.topic")

    def test_base(self) -> None:
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "two",
            cwd=self.repo)
        path = worktree.worktree_path(self.repo, "old", base="HEAD~1")
        self.assertEqual(git("log", "--format=%s", cwd=path).split(), ["init"])

    def test_rejects_bad_branch(self) -> None:
        for bad in ("-x", "a..b", "with space"):
            with self.assertRaises(worktree.WorktreeError):
                worktree.plan_worktree(self.repo, bad)

    def test_wt_plan(self) -> None:
        wt = worktree.Worktrunk("/opt/wt", "0.83.0", True)
        plan = worktree.plan_worktree(self.repo, "feat", base="main", worktrunk=wt)
        self.assertEqual(plan.tool, "wt")
        self.assertEqual(plan.cmd, ["/opt/wt", "-C", str(self.repo), "switch", "--create", "feat",
                                    "--base", "main", "--no-cd"])
        git("branch", "feat", cwd=self.repo)
        plan = worktree.plan_worktree(self.repo, "feat", worktrunk=wt)
        self.assertEqual(plan.cmd, ["/opt/wt", "-C", str(self.repo), "switch", "feat", "--no-cd"])


class FindWorktrunkTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.bin = self.tmp / "bin"
        self.extra = self.tmp / "cargo"
        self.bin.mkdir()
        self.extra.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def stub(self, d: Path, name: str, version: str = "wt 0.83.0") -> Path:
        p = d / name
        p.write_text(f"#!/bin/sh\necho '{version}'\n")
        p.chmod(0o755)
        return p

    def find(self, **env: str) -> "worktree.Worktrunk | None":
        return worktree.find_worktrunk({"PATH": str(self.bin), **env}, extra_dirs=(str(self.extra),))

    def test_missing(self) -> None:
        self.assertIsNone(self.find())

    def test_on_path(self) -> None:
        p = self.stub(self.bin, "wt")
        self.assertEqual(self.find(), worktree.Worktrunk(str(p), "0.83.0", True))

    def test_off_path_install_dir(self) -> None:
        p = self.stub(self.extra, "wt")
        self.assertEqual(self.find(), worktree.Worktrunk(str(p), "0.83.0", False))

    def test_other_wt_ignored(self) -> None:
        self.stub(self.bin, "wt", "something else")
        self.assertIsNone(self.find())

    def test_env_override(self) -> None:
        self.stub(self.bin, "wt")
        self.assertIsNone(self.find(AGENTIC_WORKTRUNK="0"))
        p = self.stub(self.tmp, "custom-wt")
        self.assertEqual(self.find(AGENTIC_WORKTRUNK=str(p)), worktree.Worktrunk(str(p), "0.83.0", False))


if __name__ == "__main__":
    unittest.main()
