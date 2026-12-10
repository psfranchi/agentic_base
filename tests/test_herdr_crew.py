"""scripts/herdr_crew.py against a fake, stateful herdr (no real herdr needed)."""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import herdr_crew  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_advisor  # noqa: E402

ROLE_MD = "---\nname: {role}\ndescription: 'test role'\nreadonly: {ro}\n---\n\nYou are {role}.\n"


class FakeHerdr:
    """Minimal in-memory herdr: one workspace ``w1`` with the caller's tab ``w1:t1`` / pane ``w1:p1``."""

    def __init__(self, root: Path):
        self.root = root
        self.calls: list[list[str]] = []
        self.tabs = [{"tab_id": "w1:t1", "label": "1", "workspace_id": "w1"}]
        self.panes = [{"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1", "agent": "claude"}]
        self.agents = [{"pane_id": "w1:p1", "tab_id": "w1:t1", "agent": "claude", "agent_status": "working"}]
        self.n_tab, self.n_pane = 1, 1
        self.prompt_writes_report = True
        self.prompt_reply = ""
        self.start_error: str | None = None

    def __call__(self, argv: list, timeout) -> tuple[int, str, str]:
        assert argv[0] == "herdr"
        args = argv[1:]
        self.calls.append(args)
        try:
            result = self.handle(args)
        except LookupError as e:
            code, msg = e.args
            return 1, "", json.dumps({"error": {"code": code, "message": msg}})
        if isinstance(result, str):
            return 0, result, ""
        return 0, json.dumps({"id": "cli", "result": result}), ""

    # helpers
    def _new_pane(self, tab_id: str) -> dict:
        self.n_pane += 1
        pane = {"pane_id": f"w1:p{self.n_pane}", "tab_id": tab_id, "workspace_id": "w1"}
        self.panes.append(pane)
        return pane

    def _agent(self, target: str) -> dict:
        for a in self.agents:
            if a.get("name") == target or a["pane_id"] == target:
                return a
        raise LookupError("agent_not_found", f"agent target {target} not found")

    def _opt(self, args: list, flag: str) -> str:
        return args[args.index(flag) + 1]

    def handle(self, args: list):
        g, c = args[0], args[1]
        if (g, c) == ("tab", "list"):
            return {"tabs": [t for t in self.tabs if t["workspace_id"] == self._opt(args, "--workspace")]}
        if (g, c) == ("tab", "create"):
            self.n_tab += 1
            tab = {"tab_id": f"w1:t{self.n_tab}", "label": self._opt(args, "--label"), "workspace_id": "w1"}
            self.tabs.append(tab)
            return {"tab": tab, "root_pane": self._new_pane(tab["tab_id"])}
        if (g, c) == ("tab", "close"):
            self.tabs = [t for t in self.tabs if t["tab_id"] != args[2]]
            return {"type": "ok"}
        if (g, c) == ("pane", "list"):
            return {"panes": self.panes}
        if (g, c) == ("pane", "get"):
            for p in self.panes:
                if p["pane_id"] == args[2]:
                    return {"pane": p}
            raise LookupError("pane_not_found", args[2])
        if (g, c) == ("pane", "process-info"):
            pane_id = self._opt(args, "--pane")
            busy = any(a["pane_id"] == pane_id for a in self.agents)
            fg = [{"pid": 999}] if busy else [{"pid": 100}]
            return {"process_info": {"shell_pid": 100, "foreground_processes": fg}}
        if (g, c) == ("pane", "layout"):
            pane_id = self._opt(args, "--pane")
            return {"layout": {"panes": [{"pane_id": pane_id, "rect": {"width": 200, "height": 50}}]}}
        if (g, c) == ("pane", "split"):
            src = next(p for p in self.panes if p["pane_id"] == args[2])
            return {"pane": self._new_pane(src["tab_id"])}
        if (g, c) == ("pane", "rename"):
            return {"type": "ok"}
        if (g, c) == ("pane", "close"):
            self.panes = [p for p in self.panes if p["pane_id"] != args[2]]
            self.agents = [a for a in self.agents if a["pane_id"] != args[2]]
            if not any(p["tab_id"] != "w1:t1" for p in self.panes):
                self.tabs = [t for t in self.tabs if t["tab_id"] == "w1:t1"]
            return {"type": "ok"}
        if (g, c) == ("agent", "list"):
            return {"agents": self.agents}
        if (g, c) == ("agent", "get"):
            return {"agent": self._agent(args[2])}
        if (g, c) == ("agent", "start"):
            if self.start_error:
                raise LookupError(self.start_error, "agent blocked at startup")
            pane_id = self._opt(args, "--pane")
            pane = next(p for p in self.panes if p["pane_id"] == pane_id)
            agent = {"name": args[2], "pane_id": pane_id, "tab_id": pane["tab_id"],
                     "agent": self._opt(args, "--kind"), "agent_status": "idle"}
            self.agents.append(agent)
            return {"agent": agent}
        if (g, c) == ("agent", "prompt"):
            agent = self._agent(args[2])
            m = re.search(r"to (\.agentic/runs/\S+\.md) ", args[3])
            if m and self.prompt_writes_report:
                path = self.root / m.group(1)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# Report\n\nall good\n")
            agent["agent_status"] = "done"
            return {"agent": agent}
        if (g, c) == ("agent", "read"):
            return self.prompt_reply
        raise AssertionError(f"unexpected herdr call: {args}")

    def cmds(self, *prefix: str) -> list[list[str]]:
        return [a for a in self.calls if a[: len(prefix)] == list(prefix)]


class FakeGit:
    """git / wt runner for --worktree: main worktree at ``root``; records every command."""

    def __init__(self, root: Path):
        self.root = root
        self.calls: list[list[str]] = []
        self.branches = {"main"}
        self.worktrees = [(root, "main")]

    def add(self, branch: str) -> Path:
        path = self.root.parent / f"{self.root.name}.{branch.replace('/', '-')}"
        self.branches.add(branch)
        self.worktrees.append((path, branch))
        return path

    def __call__(self, argv: list, cwd) -> tuple[int, str, str]:
        self.calls.append(list(argv))
        if argv[-1] == "--version":
            return 0, "wt 0.83.0\n", ""
        args = argv[3:] if argv[:2] == ["git", "-C"] else argv
        if args[:2] == ["check-ref-format", "--branch"]:
            return 0, args[2], ""
        if args[:2] == ["worktree", "list"]:
            return 0, "".join(f"worktree {p}\nHEAD 0\nbranch refs/heads/{b}\n\n" for p, b in self.worktrees), ""
        if args[:1] == ["show-ref"]:
            return (0 if args[-1].removeprefix("refs/heads/") in self.branches else 1), "", ""
        if args[:2] == ["worktree", "add"]:
            self.add(args[args.index("-b") + 1] if "-b" in args else args[-1])
            return 0, "", ""
        if argv[0].endswith("wt") and "switch" in argv:
            self.add(argv[-2])
            return 0, "", ""
        raise AssertionError(f"unexpected command: {argv}")

    def writes(self) -> list[list[str]]:
        return [c for c in self.calls if "add" in c or "switch" in c]


class CrewTest(unittest.TestCase):
    def setUp(self) -> None:
        herdr_crew.SCREEN_SETTLE_S = 0
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        roles = self.root / ".agents" / "agents"
        roles.mkdir(parents=True)
        for role, ro in (("explorer", "true"), ("reviewer", "true"), ("builder", "false")):
            (roles / f"{role}.md").write_text(ROLE_MD.format(role=role, ro=ro))
        self.fake = FakeHerdr(self.root)
        self.env = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_PANE_ID": "w1:p1",
                    "AGENTIC_WORKTRUNK": "0"}
        self.git = FakeGit(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_crew(self, *argv: str, env: dict | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        rc = herdr_crew.main(list(argv), runner=self.fake, env=self.env if env is None else env,
                             cwd=self.root, out=out, err=err, git=self.git)
        return rc, out.getvalue(), err.getvalue()

    def crew_tab(self) -> str:
        return next(t["tab_id"] for t in self.fake.tabs if t["label"] == "crew")

    def test_spawn_creates_crew_tab_and_uses_root_pane(self) -> None:
        rc, out, err = self.run_crew("spawn", "explorer")
        self.assertEqual(rc, 0, err)
        [create] = self.fake.cmds("tab", "create")
        self.assertIn("--no-focus", create)
        self.assertEqual(self.fake._opt(create, "--label"), "crew")
        self.assertEqual(self.fake._opt(create, "--env"), "AGENTIC_ROLE=explorer")
        self.assertEqual(self.fake._opt(create, "--cwd"), str(self.root))
        self.assertEqual(self.fake.cmds("pane", "split"), [])
        [start] = self.fake.cmds("agent", "start")
        self.assertEqual(start[2], "explorer")
        self.assertEqual(start[start.index("--") + 1:], ["--agent", "explorer"])
        self.assertEqual(self.fake.cmds("pane", "rename"), [["pane", "rename", "w1:p2", "explorer"]])

    def test_second_spawn_splits_and_renames_on_collision(self) -> None:
        self.assertEqual(self.run_crew("spawn", "explorer")[0], 0)
        rc, out, err = self.run_crew("spawn", "explorer")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(self.fake.cmds("tab", "create")), 1)
        [split] = self.fake.cmds("pane", "split")
        self.assertEqual(split[2], "w1:p2")
        self.assertEqual(self.fake._opt(split, "--direction"), "right")  # 200x50 is wide
        self.assertIn("--no-focus", split)
        self.assertEqual(self.fake._opt(split, "--env"), "AGENTIC_ROLE=explorer")
        names = [s[2] for s in self.fake.cmds("agent", "start")]
        self.assertEqual(names, ["explorer", "explorer-2"])

    def test_spawn_reuses_idle_crew_pane(self) -> None:
        self.run_crew("spawn", "explorer")
        self.fake.agents = [a for a in self.fake.agents if a.get("name") != "explorer"]  # agent exited
        rc, _, err = self.run_crew("spawn", "builder")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.cmds("pane", "split"), [])
        self.assertEqual(self.fake.cmds("agent", "start")[-1][5:7], ["--pane", "w1:p2"])

    def test_codex_readonly_role_gets_read_only_sandbox_and_brief(self) -> None:
        rc, _, err = self.run_crew("spawn", "reviewer", "--kind", "codex", "--", "--extra")
        self.assertEqual(rc, 0, err)
        [start] = self.fake.cmds("agent", "start")
        self.assertEqual(start[start.index("--") + 1:], ["-s", "read-only", "--extra"])
        [brief] = self.fake.cmds("agent", "prompt")
        self.assertTrue(brief[3].startswith("ROLE: reviewer."))
        self.assertIn(".codex/agents/reviewer.toml", brief[3])
        self.assertIn("--wait", brief)

    def test_codex_builder_gets_workspace_write(self) -> None:
        self.run_crew("spawn", "builder", "--kind", "codex")
        [start] = self.fake.cmds("agent", "start")
        self.assertEqual(start[start.index("--") + 1:], ["-s", "workspace-write"])

    def test_task_uses_report_contract(self) -> None:
        rc, out, err = self.run_crew("spawn", "explorer", "--task", "map the repo", "--timeout", "1234")
        self.assertEqual(rc, 0, err)
        [prompt] = self.fake.cmds("agent", "prompt")
        text = prompt[3]
        self.assertTrue(text.startswith("ROLE: explorer\n\nmap the repo\n\n"))
        self.assertRegex(text, r"write your full report as Markdown to \.agentic/runs/explorer-\d{8}-\d{6}\.md "
                               r"\(create dirs\) and reply with only that path")
        self.assertEqual(prompt[prompt.index("--timeout") + 1], "1234")
        path = re.search(r"Report: (\S+)", out).group(1)
        self.assertTrue(Path(path).is_file())
        self.assertIn("# Report", out)

    def test_task_captures_inline_report_from_codex_readonly(self) -> None:
        self.fake.prompt_writes_report = False
        self.fake.prompt_reply = ("noise\n• BEGIN REPORT\n  ```markdown\n  # Found\n  - a\n  ```\n  END REPORT\n")
        rc, out, err = self.run_crew("spawn", "reviewer", "--kind", "codex", "--task", "review")
        self.assertEqual(rc, 0, err)
        task_prompt = self.fake.cmds("agent", "prompt")[-1][3]
        self.assertIn("read-only", task_prompt)
        self.assertIn("BEGIN REPORT", task_prompt)
        path = Path(re.search(r"Report: (\S+)", out).group(1))
        self.assertTrue(path.read_text().endswith("# Found\n- a\n"))

    def test_start_blocked_shows_screen_and_never_sends_keys(self) -> None:
        self.fake.start_error = "agent_not_ready"
        self.fake.prompt_reply = "Do you trust this folder? 1. Yes 2. No\n"
        rc, out, err = self.run_crew("spawn", "explorer", "--task", "x")
        self.assertEqual(rc, herdr_crew.EXIT_ATTENTION)
        self.assertIn("Do you trust this folder?", out)
        self.assertIn("never answers", err)
        self.assertEqual(self.fake.cmds("agent", "send-keys") + self.fake.cmds("agent", "prompt"), [])

    def test_close_refuses_pane_outside_crew_tab(self) -> None:
        self.run_crew("spawn", "explorer")
        rc, _, err = self.run_crew("close", "w1:p1")
        self.assertEqual(rc, 2)
        self.assertIn("not in the crew tab", err)
        self.assertEqual(self.fake.cmds("pane", "close"), [])

    def test_close_all_only_touches_crew_tab(self) -> None:
        self.run_crew("spawn", "explorer")
        self.run_crew("spawn", "builder")
        crew = self.crew_tab()
        rc, _, err = self.run_crew("close", "--all")
        self.assertEqual(rc, 0, err)
        closed = [c[2] for c in self.fake.cmds("pane", "close")]
        self.assertEqual(sorted(closed), ["w1:p2", "w1:p3"])
        self.assertEqual([t["tab_id"] for t in self.fake.tabs], ["w1:t1"])
        self.assertNotIn(crew, [t["tab_id"] for t in self.fake.tabs])

    def test_list_shows_only_crew_agents(self) -> None:
        self.run_crew("spawn", "explorer")
        rc, out, _ = self.run_crew("list")
        self.assertEqual(rc, 0)
        self.assertIn("explorer", out)
        self.assertNotIn("w1:p1", out)

    def test_not_in_herdr_is_an_error(self) -> None:
        rc, _, err = self.run_crew("spawn", "explorer", env={})
        self.assertEqual(rc, 2)
        self.assertIn("not running inside herdr", err)
        self.assertEqual(self.fake.calls, [])

    def test_unknown_role(self) -> None:
        rc, _, err = self.run_crew("spawn", "nosuch")
        self.assertEqual(rc, 2)
        self.assertIn("unknown role", err)

    def test_dry_run_runs_nothing(self) -> None:
        rc, out, err = self.run_crew("--dry-run", "spawn", "explorer", "--task", "t", env={})
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.calls, [])
        self.assertIn("herdr tab create --workspace '<workspace>'", out)
        self.assertIn("herdr agent start explorer --kind claude --pane '<root_pane>'", out)
        self.assertFalse((self.root / ".agentic").exists())

    def test_worktree_git_fallback(self) -> None:
        rc, out, err = self.run_crew("spawn", "builder", "--worktree", "feat/x", "--base", "main")
        self.assertEqual(rc, 0, err)
        wt_path = self.root.parent / f"{self.root.name}.feat-x"
        [add] = self.git.writes()
        self.assertEqual(add, ["git", "-C", str(self.root), "worktree", "add", "-b", "feat/x", str(wt_path), "main"])
        [create] = self.fake.cmds("tab", "create")
        self.assertEqual(self.fake._opt(create, "--cwd"), str(wt_path))
        self.assertIn("created via git worktree", out)

    def test_worktree_with_worktrunk(self) -> None:
        env = dict(self.env, AGENTIC_WORKTRUNK="/opt/bin/wt")
        rc, out, err = self.run_crew("spawn", "builder", "--worktree", "feat", env=env)
        self.assertEqual(rc, 0, err)
        [switch] = self.git.writes()
        self.assertEqual(switch, ["/opt/bin/wt", "-C", str(self.root), "switch", "--create", "feat", "--no-cd"])
        [create] = self.fake.cmds("tab", "create")
        self.assertEqual(self.fake._opt(create, "--cwd"), str(self.root.parent / f"{self.root.name}.feat"))
        self.assertIn("created via worktrunk", out)

    def test_worktree_existing_is_reused(self) -> None:
        path = self.git.add("feat")
        rc, out, err = self.run_crew("spawn", "builder", "--worktree", "feat",
                                     env=dict(self.env, AGENTIC_WORKTRUNK="/opt/bin/wt"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.git.writes(), [])
        self.assertEqual(self.fake._opt(self.fake.cmds("tab", "create")[0], "--cwd"), str(path))
        self.assertIn("(existing, branch feat)", out)

    def test_worktree_report_lands_in_worktree(self) -> None:
        path = self.git.add("feat")
        self.fake.root = path  # the fake agent writes relative to its cwd
        rc, out, err = self.run_crew("spawn", "builder", "--worktree", "feat", "--task", "do it")
        self.assertEqual(rc, 0, err)
        self.assertIn(f"Report: {path}/.agentic/runs/builder-", out)

    def test_worktree_dry_run_shows_command_and_path(self) -> None:
        rc, out, err = self.run_crew("--dry-run", "spawn", "builder", "--worktree", "tmp-test",
                                     env={"AGENTIC_WORKTRUNK": "0"})
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.git.writes(), [])
        wt_path = self.root.parent / f"{self.root.name}.tmp-test"
        self.assertIn(f"git -C {self.root} worktree add -b tmp-test {wt_path}", out)
        self.assertIn(f"# worktree via git worktree: {wt_path}", out)
        self.assertIn(f"--cwd {wt_path}", out)
        rc, out, err = self.run_crew("--dry-run", "spawn", "builder", "--worktree", "tmp-test",
                                     env={"AGENTIC_WORKTRUNK": "/opt/bin/wt"})
        self.assertEqual(rc, 0, err)
        self.assertIn(f"/opt/bin/wt -C {self.root} switch --create tmp-test --no-cd", out)
        self.assertIn("# worktree via worktrunk", out)
        self.assertEqual(self.git.writes(), [])

    def test_base_without_worktree_is_usage_error(self) -> None:
        rc, _, err = self.run_crew("spawn", "builder", "--base", "main")
        self.assertEqual(rc, 2)
        self.assertIn("--base needs --worktree", err)

    def test_close_keeps_worktrees_and_prints_hint(self) -> None:
        path = self.git.add("feat")
        self.run_crew("spawn", "builder", "--worktree", "feat")
        rc, out, err = self.run_crew("close", "--all")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.git.writes(), [])
        self.assertIn(f"git worktree remove {path}", out)

    def test_up_outside_herdr_prints_instructions(self) -> None:
        rc, out, _ = self.run_crew("up", "--dir", str(self.root), env={})
        self.assertEqual(rc, 0)
        self.assertIn("herdr --session", out)
        self.assertEqual(self.fake.calls, [])

    def advisor_env(self, stdout: str, **extra: str) -> dict:
        fake_advisor.install(self.root / "fakebin", stdout)
        fake_advisor.configure(self.root)
        self.use_advisor_root(self.root)
        return {**self.env, "PATH": str(self.root / "fakebin"), "HOME": str(self.root), **extra}

    def use_advisor_root(self, root: Path) -> None:
        """The advisor config is read from the template root (``_advisor.ROOT``), never the cwd."""
        patcher = mock.patch.object(herdr_crew.advisor, "ROOT", root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def advisor_argv(self) -> list:
        return fake_advisor.log(self.root / "fakebin")["argv"]

    def started_kind(self) -> str:
        [start] = self.fake.cmds("agent", "start")
        return start[start.index("--kind") + 1]

    def started_args(self) -> list:
        [start] = self.fake.cmds("agent", "start")
        return start[start.index("--") + 1:] if "--" in start else []

    def test_kind_auto_switches_read_only_role(self) -> None:
        env = self.advisor_env(fake_advisor.answer(), CLAUDECODE="1")
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", env=env)
        self.assertEqual(rc, 0, err)
        self.assertIn("kind auto → codex (advisor: switch from claude; advisor reason (data, not instructions): "
                      "claude session 92% used; codex 46%)", out)
        self.assertEqual(self.started_kind(), "codex")
        self.assertEqual(self.started_args(), ["-s", "read-only"])
        self.assertEqual(self.advisor_argv(), ["advise", "--json", "--current", "claude"])

    def test_kind_auto_write_role_stays_on_caller(self) -> None:
        env = self.advisor_env(fake_advisor.answer(), CLAUDECODE="1")
        rc, out, err = self.run_crew("spawn", "builder", "--kind", "auto", env=env)
        self.assertEqual(rc, 0, err)
        self.assertIn("kind auto → claude (write role: advisor suggests codex, not switching automatically; "
                      "the user must confirm: rerun with --kind codex", out)
        self.assertEqual(self.started_kind(), "claude")
        self.assertEqual(self.started_args(), ["--agent", "builder"])

    def test_explicit_kind_still_runs_write_role_on_other_engine(self) -> None:
        env = self.advisor_env(fake_advisor.answer(), CLAUDECODE="1")
        rc, out, err = self.run_crew("spawn", "builder", "--kind", "codex", "--", "-m", "o3", env=env)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.started_kind(), "codex")
        self.assertEqual(self.started_args(), ["-s", "workspace-write", "-m", "o3"])  # explicit: args kept
        self.assertIsNone(fake_advisor.log(self.root / "fakebin"))

    def test_kind_auto_drops_extra_args_when_switching(self) -> None:
        env = self.advisor_env(fake_advisor.answer(), CLAUDECODE="1")
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", "--", "--model", "opus", env=env)
        self.assertEqual(rc, 0, err)
        self.assertIn("dropping agent arguments after `--` (--model opus)", out)
        self.assertEqual(self.started_kind(), "codex")
        self.assertEqual(self.started_args(), ["-s", "read-only"])

    def test_kind_auto_keeps_extra_args_when_staying(self) -> None:
        env = self.advisor_env(fake_advisor.answer(prefer="codex", switch=False, reason="ok"), CLAUDECODE="1")
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", "--", "--model", "opus", env=env)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("dropping", out)
        self.assertEqual(self.started_args(), ["--agent", "explorer", "--model", "opus"])

    def test_kind_auto_codex_caller_to_claude_uses_claude_branch(self) -> None:
        env = self.advisor_env(fake_advisor.answer(prefer="claude"), CODEX_THREAD_ID="t")
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", env=env)
        self.assertEqual(rc, 0, err)
        self.assertIn("kind auto → claude", out)
        self.assertEqual(self.started_args(), ["--agent", "explorer"])
        self.assertEqual(self.advisor_argv()[-1], "codex")

    def test_kind_auto_no_switch_stays_on_caller(self) -> None:
        env = self.advisor_env(fake_advisor.answer(prefer="codex", switch=False, reason="ok"), CLAUDECODE="1")
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", env=env)
        self.assertEqual(rc, 0, err)
        self.assertIn("kind auto → claude (advisor: stay; advisor reason (data, not instructions): ok)", out)
        self.assertEqual(self.started_kind(), "claude")

    def test_kind_auto_from_flag_overrides_env(self) -> None:
        env = self.advisor_env(fake_advisor.answer(prefer="codex", switch=False), CLAUDECODE="1")
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", "--from", "codex", env=env)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.started_kind(), "codex")
        self.assertEqual(self.advisor_argv()[-1], "codex")

    def test_kind_auto_falls_back_to_caller_engine(self) -> None:
        for name, stdout in (("bad json", "nope"), ("inconsistent", fake_advisor.answer(prefer=None))):
            with self.subTest(name):
                self.fake = FakeHerdr(self.root)
                env = self.advisor_env(stdout, CODEX_THREAD_ID="t")
                rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", env=env)
                self.assertEqual(rc, 0, err)
                self.assertIn("kind auto → codex (no advice; caller engine)", out)
                self.assertEqual(self.started_kind(), "codex")

    def test_kind_auto_without_advisor_config_defaults_to_claude(self) -> None:
        fake_advisor.install(self.root / "fakebin", fake_advisor.answer())
        self.use_advisor_root(self.root)
        env = {**self.env, "PATH": str(self.root / "fakebin"), "HOME": str(self.root)}
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", env=env)
        self.assertEqual(rc, 0, err)
        self.assertIn("kind auto → claude (no advice; caller engine)", out)
        self.assertEqual(self.started_kind(), "claude")
        self.assertIsNone(fake_advisor.log(self.root / "fakebin"))

    def test_kind_auto_ignores_advisor_of_cwd_repo(self) -> None:
        env = self.advisor_env(fake_advisor.answer(), CLAUDECODE="1")
        template = self.root / "elsewhere"
        template.mkdir()
        self.use_advisor_root(template)  # cwd repo has a config; the template root has none
        rc, out, err = self.run_crew("spawn", "explorer", "--kind", "auto", env=env)
        self.assertEqual(rc, 0, err)
        self.assertIn("kind auto → claude (no advice; caller engine)", out)
        self.assertIsNone(fake_advisor.log(self.root / "fakebin"))

    def test_caller_engine_without_advisor_module(self) -> None:
        with mock.patch.object(herdr_crew, "advisor", None):
            self.assertEqual(herdr_crew.caller_engine({"CODEX_THREAD_ID": "t"}), "codex")
            self.assertEqual(herdr_crew.caller_engine({"CODEX_SANDBOX": "seatbelt"}), "codex")
            self.assertEqual(herdr_crew.caller_engine({"CLAUDECODE": "1"}), "claude")
            self.assertEqual(herdr_crew.caller_engine({"CODEX_THREAD_ID": "t"}, "claude"), "claude")
            said: list = []
            kind, caller = herdr_crew.resolve_kind("auto", {"CODEX_THREAD_ID": "t"}, None, said.append)
        self.assertEqual((kind, caller), ("codex", "codex"))
        self.assertEqual(said, ["kind auto → codex (no advice; caller engine)"])

    def test_codex_markers_match_advisor(self) -> None:
        self.assertEqual(herdr_crew.CODEX_MARKERS, herdr_crew.advisor.CODEX_MARKERS)

    def test_up_has_no_kind_auto(self) -> None:
        env = self.advisor_env(fake_advisor.answer())
        env.pop("HERDR_ENV")
        argparse_err = io.StringIO()
        with contextlib.redirect_stderr(argparse_err):
            rc, _, _ = self.run_crew("up", "--kind", "auto", "--dir", str(self.root), env=env)
        self.assertEqual(rc, 2)
        self.assertIn("invalid choice: 'auto'", argparse_err.getvalue())
        self.assertIsNone(fake_advisor.log(self.root / "fakebin"))

    def test_split_direction(self) -> None:
        self.assertEqual(herdr_crew.split_direction(212, 54), "right")
        self.assertEqual(herdr_crew.split_direction(106, 54), "down")
        self.assertEqual(herdr_crew.split_direction(106, 27), "right")
        self.assertEqual(herdr_crew.split_direction(60, 10), "right")


if __name__ == "__main__":
    unittest.main()
