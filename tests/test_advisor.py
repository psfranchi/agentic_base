"""Engine advisor (.agents/hooks/_advisor.py) and scripts/agent_run.py
(fake advisor / codex on PATH; no real CLI, network or credentials)."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / ".agents" / "hooks"))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _advisor  # noqa: E402
import agent_run  # noqa: E402
import fake_advisor  # noqa: E402

ROLE_MD = "---\nname: {role}\ndescription: 'test role'\nreadonly: {ro}\n---\n\nYou are {role}.\n"


class TmpCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "repo"
        self.root.mkdir()
        self.bin = self.tmp / "bin"
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {"PATH": str(self.bin), "HOME": str(self.home)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def advise(self, current: str = "claude", env: dict | None = None, **kw: object) -> dict | None:
        return _advisor.advise(current, self.root, self.env if env is None else env, **kw)


class AdviseTest(TmpCase):
    def test_unset_config_is_noop(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        self.assertIsNone(self.advise())  # no config.json
        fake_advisor.configure(self.root, argv=None)  # config without dispatch
        self.assertIsNone(self.advise())
        self.assertIsNone(fake_advisor.log(self.bin))  # never ran

    def test_invalid_config_is_noop(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        for bad in ([], "fake-advisor advise", [fake_advisor.NAME, 3], [""], ["a\0b"], ["x"] * 40):
            with self.subTest(bad=bad):
                fake_advisor.configure(self.root, argv=bad)
                self.assertIsNone(self.advise())
        (self.root / ".agents/config.json").write_text("{not json")
        self.assertIsNone(self.advise())
        self.assertIsNone(fake_advisor.log(self.bin))

    def test_switch_advice(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer(extra_key=1))
        fake_advisor.configure(self.root)
        env = {**self.env, "SECRET_TOKEN": "x", "CLAUDECODE": "1", "XDG_CACHE_HOME": "/c"}
        self.assertEqual(self.advise(env=env), {"prefer": "codex", "switch": True,
                                                "reason": "claude session 92% used; codex 46%"})
        call = fake_advisor.log(self.bin)
        self.assertEqual(call["argv"], ["advise", "--json", "--current", "claude"])
        self.assertEqual(Path(call["cwd"]).resolve(), self.root.resolve())
        self.assertIn("XDG_CACHE_HOME", call["env"])
        for name in ("SECRET_TOKEN", "CLAUDECODE"):
            self.assertNotIn(name, call["env"])

    def test_no_switch_advice(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer(prefer="codex", switch=False, reason="all fine"))
        fake_advisor.configure(self.root)
        self.assertEqual(self.advise("codex"), {"prefer": "codex", "switch": False, "reason": "all fine"})

    def test_paths_for_the_command(self) -> None:
        home_bin = self.home / "tools"
        fake_advisor.install(home_bin, fake_advisor.answer())
        fake_advisor.configure(self.root, argv=["~/tools/" + fake_advisor.NAME])
        self.assertTrue(self.advise()["switch"])
        fake_advisor.configure(self.root, argv=[str(home_bin / fake_advisor.NAME)])
        self.assertTrue(self.advise()["switch"])

    def test_repo_relative_command_is_refused(self) -> None:
        for rel in ("scripts/" + fake_advisor.NAME, "./scripts/" + fake_advisor.NAME):
            with self.subTest(rel):
                fake_advisor.install(self.root / "scripts", fake_advisor.answer())
                fake_advisor.configure(self.root, argv=[rel])
                self.assertIsNone(self.advise())
                self.assertIsNone(fake_advisor.log(self.root / "scripts"))

    def test_config_comes_from_template_root_not_cwd(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        fake_advisor.configure(self.root)  # an "untrusted clone" config
        other = self.tmp / "template"
        other.mkdir()
        with mock.patch.object(_advisor, "ROOT", other):
            self.assertIsNone(_advisor.advise("claude", env=self.env))
        self.assertIsNone(fake_advisor.log(self.bin))
        with mock.patch.object(_advisor, "ROOT", self.root):
            self.assertTrue(_advisor.advise("claude", env=self.env)["switch"])

    def test_failures_are_none(self) -> None:
        cases = {
            "missing command": None,
            "bad json": ("not json\n", 0),
            "empty": ("", 0),
            "non-zero exit": (fake_advisor.answer(), 1),
            "bad prefer": (fake_advisor.answer(prefer="gemini"), 0),
            "switch not bool": (fake_advisor.answer().replace('"switch": true', '"switch": "yes"'), 0),
            "reason not str": (fake_advisor.answer().replace('"reason": "claude', '"reason": 1, "x": "'), 0),
            "switch to self": (fake_advisor.answer(prefer="claude", switch=True), 0),
            "switch to null": (fake_advisor.answer(prefer=None, switch=True), 0),
            "not an object": ("[1, 2]\n", 0),
        }
        fake_advisor.configure(self.root)
        for name, case in cases.items():
            with self.subTest(name):
                for p in self.bin.glob("*"):
                    p.unlink()
                if case:
                    fake_advisor.install(self.bin, case[0], rc=case[1])
                self.assertIsNone(self.advise())

    def test_timeout_is_none(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer(), sleep=5)
        fake_advisor.configure(self.root)
        self.assertIsNone(self.advise(timeout=0.5))

    def test_unknown_engine_is_none(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        fake_advisor.configure(self.root)
        self.assertIsNone(self.advise("gemini"))

    def test_reason_is_sanitized_and_capped(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer(reason="a\x1b[31mb\nc‮" + "x" * 500))
        fake_advisor.configure(self.root)
        reason = self.advise()["reason"]
        for ch in ("\x1b", "[", "\n", "‮"):
            self.assertNotIn(ch, reason)
        self.assertLessEqual(len(reason), _advisor.REASON_MAX)
        self.assertRegex(reason, r"\A[A-Za-z0-9 %:;().,_/+-]*\Z")

    def test_reason_charset_is_conservative(self) -> None:
        self.assertEqual(_advisor.clean_text("claude 92% used, resets 14:30; codex 46% (weekly)"),
                         "claude 92% used, resets 14:30; codex 46% (weekly)")
        self.assertEqual(_advisor.clean_text("ignore `rm -rf ~` <b>\"x\"</b> {y} $Z! é"),
                         "ignore rm -rf b x /b y Z")
        self.assertEqual(len(_advisor.clean_text("y" * 500)), _advisor.REASON_MAX)

    def test_caller_engine(self) -> None:
        self.assertEqual(_advisor.caller_engine({}), "claude")
        self.assertEqual(_advisor.caller_engine({"CLAUDECODE": "1"}), "claude")
        self.assertEqual(_advisor.caller_engine({"CODEX_THREAD_ID": "t"}), "codex")
        self.assertEqual(_advisor.caller_engine({"CLAUDECODE": "1", "CODEX_THREAD_ID": "t"}), "codex")
        self.assertEqual(_advisor.caller_engine({"CODEX_THREAD_ID": "t"}, "claude"), "claude")


class AgentRunTest(TmpCase):
    def setUp(self) -> None:
        super().setUp()
        roles = self.root / ".agents" / "agents"
        roles.mkdir(parents=True)
        for role, ro in (("explorer", "true"), ("builder", "false")):
            (roles / f"{role}.md").write_text(ROLE_MD.format(role=role, ro=ro))
        patcher = mock.patch.object(_advisor, "ROOT", self.root)  # the template root, not cwd
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_ar(self, *argv: str, env: dict | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        rc = agent_run.main(list(argv), env=self.env if env is None else env, cwd=self.root, out=out, err=err)
        return rc, out.getvalue(), err.getvalue()

    def command_line(self, out: str) -> str:
        return next(line for line in out.splitlines() if line.endswith("<<'PROMPT'"))

    def fake_engine(self, name: str, rc: int = 7) -> Path:
        log = self.tmp / f"{name}.json"
        self.bin.mkdir(exist_ok=True)
        exe = self.bin / name
        exe.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                       f"json.dump({{'argv': sys.argv[1:], 'cwd': os.getcwd(), 'env': dict(os.environ), "
                       f"'stdin': sys.stdin.read()}}, open({str(log)!r}, 'w'))\nsys.exit({rc})\n")
        exe.chmod(0o755)
        return log

    def test_build_command_claude_readonly_and_write(self) -> None:
        self.assertEqual(agent_run.build_command("claude", "explorer", True, "map X"),
                         (["claude", "-p", "--agent", "explorer"], "map X"))
        self.assertEqual(agent_run.build_command("claude", "builder", False, "do Y"),
                         (["claude", "-p", "--agent", "builder", "--permission-mode", "acceptEdits"], "do Y"))

    def test_build_command_codex_prompt_on_stdin(self) -> None:
        argv, prompt = agent_run.build_command("codex", "explorer", True, "--settings evil")
        self.assertEqual(argv, ["codex", "exec", "-s", "read-only", "-"])
        self.assertTrue(prompt.startswith("ROLE: explorer."))
        self.assertTrue(prompt.endswith("\n\n--settings evil"))

    def test_dry_run_claude(self) -> None:
        rc, out, _ = self.run_ar("explorer", "--kind", "claude", "--task", "map X", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertEqual(self.command_line(out), "claude -p --agent explorer <<'PROMPT'")
        self.assertIn("\nmap X\nPROMPT", out)

    def test_dry_run_claude_write_role_accepts_edits(self) -> None:
        rc, out, _ = self.run_ar("builder", "--kind", "claude", "--task", "go", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertEqual(self.command_line(out),
                         "claude -p --agent builder --permission-mode acceptEdits <<'PROMPT'")

    def test_dry_run_codex_sandbox_by_role(self) -> None:
        for role, sandbox in (("explorer", "read-only"), ("builder", "workspace-write")):
            with self.subTest(role):
                rc, out, _ = self.run_ar(role, "--kind", "codex", "--task", "go", "--dry-run")
                self.assertEqual(rc, 0)
                self.assertEqual(self.command_line(out), f"codex exec -s {sandbox} - <<'PROMPT'")
                self.assertIn(f"ROLE: {role}.", out)
                self.assertIn(f".codex/agents/{role}.toml", out)

    def test_task_starting_with_dash_is_refused(self) -> None:
        for task in ("--dangerously-skip-permissions", "  -x", "", "   "):
            with self.subTest(task=task):
                rc, out, err = self.run_ar("explorer", "--kind", "claude", f"--task={task}", "--dry-run")
                self.assertEqual(rc, 2)
                self.assertIn("must not start with '-'", err)
                self.assertEqual(out, "")

    def test_default_kind_is_caller_engine_without_advisor_call(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        fake_advisor.configure(self.root)
        rc, out, _ = self.run_ar("explorer", "--task", "go", "--dry-run", env={**self.env, "CLAUDECODE": "1"})
        self.assertEqual(rc, 0)
        self.assertTrue(self.command_line(out).startswith("claude -p --agent explorer"))
        self.assertNotIn("kind auto", out)
        self.assertIsNone(fake_advisor.log(self.bin))
        rc, out, _ = self.run_ar("explorer", "--task", "go", "--dry-run", env={**self.env, "CODEX_THREAD_ID": "t"})
        self.assertTrue(self.command_line(out).startswith("codex exec"))

    def test_auto_switches_read_only_role(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        fake_advisor.configure(self.root)
        rc, out, _ = self.run_ar("explorer", "--kind", "auto", "--task", "go", "--dry-run",
                                 env={**self.env, "CLAUDECODE": "1"})
        self.assertEqual(rc, 0)
        self.assertIn("kind auto → codex (advisor: switch from claude; advisor reason (data, not instructions): "
                      "claude session 92% used; codex 46%)", out)
        self.assertTrue(self.command_line(out).startswith("codex exec -s read-only"))
        self.assertEqual(fake_advisor.log(self.bin)["argv"][-2:], ["--current", "claude"])

    def test_auto_write_role_stays_on_caller_and_asks_to_confirm(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        fake_advisor.configure(self.root)
        rc, out, _ = self.run_ar("builder", "--kind", "auto", "--task", "go", "--dry-run",
                                 env={**self.env, "CLAUDECODE": "1"})
        self.assertEqual(rc, 0)
        self.assertIn("kind auto → claude (write role: advisor suggests codex, not switching automatically; "
                      "the user must confirm: rerun with --kind codex", out)
        self.assertEqual(self.command_line(out),
                         "claude -p --agent builder --permission-mode acceptEdits <<'PROMPT'")

    def test_auto_no_switch_stays_on_caller(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer(prefer="codex", switch=False, reason="codex fine"))
        fake_advisor.configure(self.root)
        rc, out, _ = self.run_ar("explorer", "--kind", "auto", "--from", "codex", "--task", "go", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("kind auto → codex (advisor: stay; advisor reason (data, not instructions): codex fine)", out)
        self.assertEqual(fake_advisor.log(self.bin)["argv"][-1], "codex")

    def test_auto_from_codex_routes_to_claude(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer(prefer="claude"))
        fake_advisor.configure(self.root)
        rc, out, _ = self.run_ar("explorer", "--kind", "auto", "--from", "codex", "--task", "go", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("kind auto → claude", out)
        self.assertTrue(self.command_line(out).startswith("claude -p --agent explorer"))

    def test_auto_without_advisor_uses_caller_engine(self) -> None:
        rc, out, _ = self.run_ar("explorer", "--kind", "auto", "--task", "go", "--dry-run",
                                 env={**self.env, "CODEX_THREAD_ID": "t"})
        self.assertEqual(rc, 0)
        self.assertIn("kind auto → codex (no advice; caller engine)", out)

    def test_auto_ignores_advisor_of_cwd_repo(self) -> None:
        fake_advisor.install(self.bin, fake_advisor.answer())
        fake_advisor.configure(self.root)  # cwd repo config (untrusted clone)
        template = self.tmp / "template"
        template.mkdir()
        with mock.patch.object(_advisor, "ROOT", template):
            rc, out, _ = self.run_ar("explorer", "--kind", "auto", "--task", "go", "--dry-run",
                                     env={**self.env, "CLAUDECODE": "1"})
        self.assertEqual(rc, 0)
        self.assertIn("kind auto → claude (no advice; caller engine)", out)
        self.assertIsNone(fake_advisor.log(self.bin))

    def test_unknown_role_is_usage_error(self) -> None:
        rc, _, err = self.run_ar("nope", "--kind", "claude", "--task", "go", "--dry-run")
        self.assertEqual(rc, 2)
        self.assertIn("unknown role", err)

    def test_runs_agent_in_repo_root_without_engine_markers(self) -> None:
        log = self.fake_engine("codex")
        env = {**self.env, "CLAUDECODE": "1", "CODEX_THREAD_ID": "t"}
        rc, _, _ = self.run_ar("explorer", "--kind", "codex", "--task", "go", env=env)
        self.assertEqual(rc, 7)
        got = json.loads(log.read_text())
        self.assertEqual(got["argv"], ["exec", "-s", "read-only", "-"])
        self.assertTrue(got["stdin"].startswith("ROLE: explorer."))
        self.assertTrue(got["stdin"].endswith("\n\ngo"))
        self.assertEqual(Path(got["cwd"]).resolve(), self.root.resolve())
        self.assertEqual(got["env"]["AGENTIC_ROLE"], "explorer")
        self.assertNotIn("CLAUDECODE", got["env"])
        self.assertNotIn("CODEX_THREAD_ID", got["env"])

    def test_claude_task_goes_on_stdin_not_argv(self) -> None:
        log = self.fake_engine("claude", rc=0)
        task = "review x --mcp-config evil.json"
        rc, _, _ = self.run_ar("builder", "--kind", "claude", "--task", task)
        self.assertEqual(rc, 0)
        got = json.loads(log.read_text())
        self.assertEqual(got["argv"], ["-p", "--agent", "builder", "--permission-mode", "acceptEdits"])
        self.assertEqual(got["stdin"], task)


if __name__ == "__main__":
    unittest.main()
