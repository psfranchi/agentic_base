"""scripts/agentic_install.py: fresh install, re-run no-op, upgrade from a v0.5.0 install."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import agentic_install  # noqa: E402

INSTALL = REPO / "scripts" / "agentic_install.py"
SMOKE = REPO / "examples" / "smoke-app"
V050 = "7f2ad03"  # v0.5.0: the last .cursor/-only release


def install(target: Path, *args: str, home: Path | None = None) -> subprocess.CompletedProcess:
    env = None if home is None else {**os.environ, "HOME": str(home)}
    return subprocess.run(
        [sys.executable, str(INSTALL), "--target", str(target), *args],
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
        env=env,
    )


def fake_input(*answers: str):
    """input() stand-in: returns ``answers`` in order and records each prompt.

    ``ask.out`` is a print() stand-in that records into the same list, so tests see
    printed notes and prompts in order.
    """
    queue = list(answers)
    prompts: list[str] = []

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return queue.pop(0)

    ask.prompts = prompts  # type: ignore[attr-defined]
    ask.out = prompts.append  # type: ignore[attr-defined]
    return ask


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
        self.home = Path(self._tmp.name) / "home"  # never the real ~/.claude
        self.home.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_ok(self, *args: str) -> str:
        proc = install(self.app, *args, home=self.home)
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
            ".agents/hooks/_advisor.py",
            ".agents/rules/communication.md",
            "scripts/agentic_sync.py",
            "scripts/herdr_crew.py",
            "scripts/herdr-crew",
            "scripts/agent_run.py",
            "scripts/agent-run",
            "scripts/agentic_worktree.py",
            "scripts/agentic_doctor.py",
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
        self.assertTrue((self.app / "scripts/agent-run").stat().st_mode & 0o111)
        # Same contract as the template; the env block was regenerated by the doctor for this machine.
        ENV_RE = agentic_install.ENV_RE
        app_md = (self.app / "AGENTS.md").read_text()
        self.assertEqual(ENV_RE.sub("", app_md), ENV_RE.sub("", (REPO / "AGENTS.md").read_text()))
        self.assertIn("generated by scripts/agentic_doctor.py", ENV_RE.search(app_md).group(0))
        self.assertIn("agentic_doctor: AGENTS.md env block updated", out)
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
        custom_env = f"{agentic_install.ENV_START}\n_env: rg yes_\n{agentic_install.ENV_END}"
        text = agentic_install.ENV_RE.sub(lambda _m: custom_env, text)
        agents_md.write_text(text)
        # The installer keeps the app's env block (the doctor then regenerates it, see below).
        composed = agentic_install.compose_agents_md(self.app, {}, agentic_install.Plan())
        self.assertIn(custom_env, composed)

        self.run_ok("--yes")
        self.assertIn("model_claude: sonnet", builder.read_text())
        self.assertIn("model: sonnet", (self.app / ".claude/agents/builder.md").read_text())
        self.assertTrue(extra.exists())
        self.assertTrue((self.app / ".claude/skills/my-skill/SKILL.md").exists())
        text = agents_md.read_text()
        self.assertIn("- Overlay name: `node`", text)
        self.assertNotIn("_env: rg yes_", text)  # doctor re-ran: block reflects the machine again
        self.assertIn("generated by scripts/agentic_doctor.py", text)
        self.assertIn("| builder | `sonnet` | `inherit` | `inherit` |", text)
        self.assertTrue((self.app / ".agentic/backup/AGENTS.md").exists())
        self.assert_clean()
        self.assertIn("0 change(s)", self.run_ok("--yes"))

    def test_template_env_block_never_shipped(self) -> None:
        """The template's own (machine-specific) env block becomes the placeholder in a new app."""
        composed = agentic_install.compose_agents_md(self.app, {}, agentic_install.Plan())
        self.assertEqual(agentic_install.ENV_RE.search(composed).group(0), agentic_install.ENV_PLACEHOLDER)
        (self.app / "AGENTS.md").write_text("# Someone else's rules\n")
        composed = agentic_install.compose_agents_md(self.app, {}, agentic_install.Plan())
        self.assertEqual(agentic_install.ENV_RE.search(composed).group(0), agentic_install.ENV_PLACEHOLDER)

    def test_foreign_agents_and_claude_md_not_clobbered(self) -> None:
        (self.app / "AGENTS.md").write_text("# My app rules\n\n## Stack\n\nUse pnpm.\n")
        (self.app / "CLAUDE.md").write_text("# my claude notes\n")
        (self.app / "docs").mkdir()
        (self.app / "docs/workflow.md").write_text("# our own workflow\n")
        proc = install(self.app, "--yes", home=self.home)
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


    # --- Commit options -------------------------------------------------------------------

    GUARD_DEFAULTS = {"push_guard": "on", "destructive_guard": "on", "rewrite_guard": "on", "commit_block": "off"}

    def config(self) -> dict:
        return json.loads((self.app / ".agents/config.json").read_text())

    def expected(self, **values: str) -> dict:
        return {"attribution": "off", "commit_guard": "on", "workflow": "lean", **self.GUARD_DEFAULTS, **values}

    def test_yes_without_flags_writes_defaults(self) -> None:
        out = self.run_ok("--yes")
        self.assertEqual(self.config(), self.expected())
        self.assertTrue((self.app / ".agents/config.json").read_text().endswith("}\n"))
        self.assertIn("create  .agents/config.json", out)
        self.assertIn(
            "Config: attribution=off commit_guard=on workflow=lean "
            "push_guard=on destructive_guard=on rewrite_guard=on commit_block=off", out
        )
        self.assertNotIn("Guards off:", out)
        self.assertNotIn("Commit block:", out)
        self.assertIn("**Workflow mode: lean**", (self.app / "AGENTS.md").read_text())
        self.assertIn("Cursor: turn off commit attribution", out)
        self.assertIn("Codex: commit attribution is a workspace setting", out)
        self.assertEqual(list(self.home.iterdir()), [])  # no flag: machine settings untouched
        self.assert_clean()

    def test_flags_write_config_and_rerun_keeps_them(self) -> None:
        out = self.run_ok("--yes", "--attribution", "keep", "--commit-guard", "off")
        self.assertEqual(self.config(), self.expected(attribution="keep", commit_guard="off"))
        self.assertIn("Config: attribution=keep commit_guard=off", out)
        self.assertNotIn("Cursor: turn off commit attribution", out)
        self.assertNotIn('"attribution": false', (self.app / ".claude/settings.json").read_text())
        self.assert_clean()

        before = snapshot(self.app)
        out = self.run_ok("--yes")
        self.assertIn("0 change(s)", out)
        self.assertIn("Config: attribution=keep commit_guard=off", out)
        self.assertEqual(snapshot(self.app), before)

        out = self.run_ok("--yes", "--commit-guard", "on")
        self.assertIn("update  .agents/config.json", out)
        self.assertEqual(self.config(), self.expected(attribution="keep"))

    def test_workflow_flag_written_kept_and_rendered(self) -> None:
        out = self.run_ok("--yes", "--workflow", "full")
        self.assertEqual(self.config(), self.expected(workflow="full"))
        self.assertIn("Config: attribution=off commit_guard=on workflow=full", out)
        agents = (self.app / "AGENTS.md").read_text()
        self.assertIn("**Workflow mode: full**", agents)
        self.assertNotIn("**Workflow mode: lean**", agents)
        self.assert_clean()

        # Rerun without the flag keeps full; the block renders from config (no AGENTS.md diff).
        before = snapshot(self.app)
        out = self.run_ok("--dry-run")
        self.assertIn("0 change(s)", out)
        self.assertNotIn("AGENTS.md", out.split("Config:")[0])
        self.assertIn("workflow=full", out)
        out = self.run_ok("--yes")
        self.assertIn("0 change(s)", out)
        self.assertEqual(snapshot(self.app), before)

        # A dry run with a new mode shows AGENTS.md as changed, writes nothing.
        out = self.run_ok("--dry-run", "--workflow", "lean")
        self.assertIn("AGENTS.md", out.split("Config:")[0])
        self.assertEqual(snapshot(self.app), before)

        out = self.run_ok("--yes", "--workflow", "lean")
        self.assertIn("update  .agents/config.json", out)
        self.assertEqual(self.config()["workflow"], "lean")
        self.assertIn("**Workflow mode: lean**", (self.app / "AGENTS.md").read_text())
        self.assert_clean()

    def test_guard_flags_written_kept_and_summarized(self) -> None:
        out = self.run_ok("--yes", "--push-guard", "off", "--commit-block", "on")
        self.assertEqual(self.config(), self.expected(push_guard="off", commit_block="on"))
        self.assertIn("push_guard=off destructive_guard=on rewrite_guard=on commit_block=on", out)
        self.assertIn("Guards off: push_guard\n", out)
        self.assertIn("Commit block: on (agents cannot commit)", out)
        self.assert_clean()

        # Rerun without flags keeps them (and keeps printing the summary lines).
        before = snapshot(self.app)
        out = self.run_ok("--yes")
        self.assertIn("0 change(s)", out)
        self.assertIn("Guards off: push_guard", out)
        self.assertEqual(snapshot(self.app), before)

        out = self.run_ok("--yes", "--destructive-guard", "off", "--rewrite-guard", "off", "--commit-block", "off")
        self.assertEqual(
            self.config(),
            self.expected(push_guard="off", destructive_guard="off", rewrite_guard="off"),
        )
        self.assertIn("Guards off: push_guard destructive_guard rewrite_guard", out)
        self.assertNotIn("Commit block:", out)

        out = self.run_ok("--yes", "--push-guard", "on", "--destructive-guard", "on", "--rewrite-guard", "on")
        self.assertEqual(self.config(), self.expected())
        self.assertNotIn("Guards off:", out)
        self.assertNotIn("Commit block:", out)

    def test_git_preset_answers(self) -> None:
        resolve = agentic_install.resolve_config
        agent = dict(push_guard="off", destructive_guard="off", rewrite_guard="off")
        with contextlib.redirect_stdout(io.StringIO()):
            # you: guards on, commit block off, no per-guard prompts.
            (self.app / ".agents").mkdir()
            (self.app / ".agents/config.json").write_text(json.dumps(self.expected(commit_block="on")))
            ask = fake_input("", "", "", "you")
            self.assertEqual(resolve(self.app, {}, True, ask, out=ask.out), self.expected())
            self.assertEqual(ask.prompts[-1], "Who manages git? [you/agent/CUSTOM]: ")
            # agent: all off, no per-guard prompts.
            ask = fake_input("", "", "", "agent")
            self.assertEqual(resolve(self.app, {}, True, ask, out=ask.out), self.expected(**agent))
            self.assertEqual(len(ask.prompts), 5)
            # Default derived from config: an all-off config defaults to agent.
            (self.app / ".agents/config.json").write_text(json.dumps(self.expected(**agent)))
            ask = fake_input("", "", "", "")
            self.assertEqual(resolve(self.app, {}, True, ask, out=ask.out), self.expected(**agent))
            self.assertEqual(ask.prompts[-1], "Who manages git? [you/AGENT/custom]: ")
            # A per-guard flag overrides the answer; the rest follow the preset.
            ask = fake_input("", "", "", "agent")
            self.assertEqual(resolve(self.app, {"push_guard": "on"}, True, ask, out=ask.out),
                             self.expected(destructive_guard="off", rewrite_guard="off"))
            # custom with some guard flags: only the unflagged keys are asked.
            ask = fake_input("", "", "", "custom", "", "")
            resolve(self.app, {"push_guard": "on", "commit_block": "on"}, True, ask, out=ask.out)
            self.assertEqual(ask.prompts[-2:], [self.CUSTOM_PROMPTS[1].replace("[ON/off]", "[on/OFF]"),
                                                self.CUSTOM_PROMPTS[2].replace("[ON/off]", "[on/OFF]")])
            # --git given, or all four guard keys flagged: the preset isn't asked.
            for flags in ({"git": "you"}, {"git": "agent", "push_guard": "on"},
                          dict.fromkeys(agentic_install.GUARD_PROMPT_KEYS, "on")):
                ask = fake_input("", "", "")
                resolve(self.app, flags, True, ask, out=ask.out)
                self.assertEqual(ask.prompts, self.BASE_PROMPTS)
            self.assertEqual(resolve(self.app, {"git": "you"}, False, fake_input()), self.expected())
        self.assertEqual(agentic_install.git_preset_of(self.expected()), "you")
        self.assertEqual(agentic_install.git_preset_of(self.expected(**agent)), "agent")
        self.assertEqual(agentic_install.git_preset_of(self.expected(commit_block="on")), "custom")

    def test_git_flag_written_and_overridden(self) -> None:
        out = self.run_ok("--yes", "--git", "agent")
        agent = dict(push_guard="off", destructive_guard="off", rewrite_guard="off")
        self.assertEqual(self.config(), self.expected(**agent))
        self.assertIn("Guards off: push_guard destructive_guard rewrite_guard", out)
        self.assertNotIn("Commit block:", out)
        self.assert_clean()

        # Rerun without flags keeps them.
        before = snapshot(self.app)
        self.assertIn("0 change(s)", self.run_ok("--yes"))
        self.assertEqual(snapshot(self.app), before)

        # A per-guard flag overrides --git.
        out = self.run_ok("--yes", "--git", "you", "--rewrite-guard", "off", "--commit-block", "on")
        self.assertEqual(self.config(), self.expected(rewrite_guard="off", commit_block="on"))
        self.assertIn("Guards off: rewrite_guard\n", out)
        self.assertIn("Commit block: on (agents cannot commit)", out)

    def test_guard_summary(self) -> None:
        summary = agentic_install.guard_summary
        self.assertEqual(summary(self.expected()), [])
        self.assertEqual(summary(self.expected(rewrite_guard="off")), ["Guards off: rewrite_guard"])
        self.assertEqual(summary(self.expected(commit_block="on")), ["Commit block: on (agents cannot commit)"])

    def test_compose_agents_md_renders_workflow_block_from_config(self) -> None:
        self.run_ok("--yes")
        agents = self.app / "AGENTS.md"
        lean = agents.read_text()
        full_config = self.expected(workflow="full")
        composed = agentic_install.compose_agents_md(self.app, {}, agentic_install.Plan(), full_config)
        self.assertIn("**Workflow mode: full**", composed)
        self.assertNotIn("**Workflow mode: lean**", composed)
        # Without a config argument the app's .agents/config.json (lean) decides.
        composed = agentic_install.compose_agents_md(self.app, {}, agentic_install.Plan())
        self.assertIn("**Workflow mode: lean**", composed)
        # An old AGENTS.md without the block gets a rendered block.
        agents.write_text(agentic_install.WORKFLOW_RE.sub("", lean))
        composed = agentic_install.compose_agents_md(self.app, {}, agentic_install.Plan(), full_config)
        self.assertIn("<!-- agentic:workflow:start -->", composed)
        self.assertIn("**Workflow mode: full**", composed)

    def test_dry_run_lists_config_without_writing(self) -> None:
        before = snapshot(self.app)
        out = self.run_ok("--dry-run", "--attribution", "keep", "--workflow", "full", "--machine-attribution", "yes")
        self.assertIn("would create  .agents/config.json", out)
        self.assertIn("Config: attribution=keep commit_guard=on workflow=full", out)
        self.assertEqual(snapshot(self.app), before)
        out = self.run_ok("--dry-run", "--machine-attribution", "yes")
        self.assertIn('Machine: would set "attribution": false', out)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_machine_attribution_keeps_other_keys(self) -> None:
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"model": "opus", "attribution": {"commit": "x"}}))
        out = self.run_ok("--yes", "--machine-attribution", "yes")
        self.assertIn('Machine: set "attribution": false', out)
        self.assertEqual(json.loads(settings.read_text()), {"model": "opus", "attribution": False})
        out = self.run_ok("--yes", "--machine-attribution", "yes")
        self.assertIn("already has", out)

    def test_machine_attribution_creates_file_and_skips_on_keep_or_no(self) -> None:
        settings = self.home / ".claude/settings.json"
        self.run_ok("--yes", "--attribution", "keep", "--machine-attribution", "yes")
        self.assertFalse(settings.exists())
        self.run_ok("--yes", "--attribution", "off", "--machine-attribution", "no")
        self.assertFalse(settings.exists())
        self.run_ok("--yes", "--machine-attribution", "yes")
        self.assertEqual(json.loads(settings.read_text()), {"attribution": False})

    def test_machine_attribution_refuses_non_object(self) -> None:
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text("[1, 2]")
        out = self.run_ok("--yes", "--machine-attribution", "yes")
        self.assertIn("not a JSON object", out)
        self.assertEqual(settings.read_text(), "[1, 2]")

    BASE_PROMPTS = [
        "Commit attribution (Claude/Codex/Cursor co-author trailers) [OFF/keep]: ",
        "Commit identity guard [ON/off]: ",
        "Workflow after build (lean = stop and suggest review, recommended; "
        "full = auto reviewer + security, then verifier, after planned builds; costs more) [LEAN/full]: ",
    ]
    CUSTOM_PROMPTS = [
        "Push guard: deny agent git push [ON/off]: ",
        "Destructive guard: deny reset --hard / clean -f / filter-branch [ON/off]: ",
        "History-rewrite guard: deny rebase -i, confirm amend / rebase [ON/off]: ",
        "Block all agent commits (only you commit) [OFF/on]: ",
    ]

    def test_resolve_config_prompts(self) -> None:
        resolve = agentic_install.resolve_config
        intro = agentic_install.GIT_PRESET_INTRO
        with contextlib.redirect_stdout(io.StringIO()):
            # Empty answers -> defaults (preset you); the default is shown in caps.
            ask = fake_input(*[""] * 4)
            self.assertEqual(resolve(self.app, {}, True, ask, out=ask.out), self.expected())
            self.assertEqual(
                ask.prompts,
                [*self.BASE_PROMPTS, intro, "Who manages git? [YOU/agent/custom]: "],
            )
            self.assertIn("(recommended)", intro.splitlines()[1])
            self.assertIn("not familiar with git", intro.splitlines()[2])
            self.assertNotIn("comfortable", intro)
            # Invalid answer re-asks; flags are never prompted for.
            ask = fake_input("maybe", "KEEP", "Full", "custom", "off", "", "OFF", "on")
            self.assertEqual(resolve(self.app, {"commit_guard": "off"}, True, ask, out=ask.out),
                             self.expected(attribution="keep", commit_guard="off", workflow="full",
                                           push_guard="off", rewrite_guard="off", commit_block="on"))
            self.assertEqual(len(ask.prompts), 9)  # 2 asks + 1 re-ask, intro, preset, 4 custom
            self.assertEqual(ask.prompts[-4:], self.CUSTOM_PROMPTS)
            # Existing config value is the default (custom here: it matches no preset).
            (self.app / ".agents").mkdir()
            existing = self.expected(attribution="keep", commit_guard="off", workflow="full",
                                     destructive_guard="off", commit_block="on")
            (self.app / ".agents/config.json").write_text(json.dumps(existing))
            ask = fake_input(*[""] * 8)
            self.assertEqual(resolve(self.app, {}, True, ask, out=ask.out), existing)
            self.assertIn("[off/KEEP]", ask.prompts[0])
            self.assertIn("[on/OFF]", ask.prompts[1])
            self.assertIn("[lean/FULL]", ask.prompts[2])
            self.assertEqual(ask.prompts[4], "Who manages git? [you/agent/CUSTOM]: ")
            self.assertIn("[ON/off]", ask.prompts[5])
            self.assertIn("[on/OFF]", ask.prompts[6])
            self.assertIn("[off/ON]", ask.prompts[8])
            # Not interactive: existing values, no prompts.
            ask = fake_input()
            self.assertEqual(resolve(self.app, {}, False, ask, out=ask.out), existing)
            self.assertEqual(ask.prompts, [])
            # Machine yes/no prompt: empty = yes, invalid re-asks.
            ask = fake_input("x", "")
            self.assertTrue(agentic_install.ask_yes_no("Q?", ask))
            self.assertEqual(ask.prompts, ["Q? [Y/n] ", "Q? [Y/n] "])
            self.assertFalse(agentic_install.ask_yes_no("Q?", fake_input("n")))

if __name__ == "__main__":
    unittest.main()
