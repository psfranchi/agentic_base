# herdr: visible agents in panes

[herdr](https://herdr.dev) is a terminal multiplexer for coding agents: workspaces, tabs and panes, with agent state (working / idle / blocked) tracked per pane. Here it is the **opt-in** way to watch role agents work. Built-in subagents stay the default.

## When

Only when the user asks: "in herdr", "visible", "in a pane", "spawn … in herdr", "use codex in a pane". Otherwise spawn roles with the client's subagent tool (`AGENTS.md` Tool mapping).

## One-time setup (global, per machine)

```bash
mkdir -p ~/.claude/skills/herdr ~/.agents/skills/herdr
herdr --skill > ~/.claude/skills/herdr/SKILL.md    # Claude Code
herdr --skill > ~/.agents/skills/herdr/SKILL.md    # Codex
herdr integration install claude                   # agent state hooks (working/idle/blocked)
herdr integration install codex
herdr integration status
```

The global `herdr` skill covers raw pane / tab / workspace control. The repo skill `herdr-crew` covers the role crew.

## Crew model

- All role agents live in **one tab labelled `crew`** in the current workspace (created on first spawn). The first agent takes the tab's root pane; later ones split it.
- Each pane is named after its agent (`builder`, `builder-2`, …) and gets `AGENTIC_ROLE=<role>`, so the agent follows `.agents/agents/<role>.md` instead of the orchestrator rules.
- Engine: **Claude** (`claude --agent <role>`) by default; **Codex** with `--kind codex` (sandbox read-only for readonly roles, workspace-write for builder; first prompt starts `ROLE: <role>`).
- Commands only work inside herdr (`HERDR_ENV=1`). Never auto-answer a blocked agent or an approval prompt — report it and ask the user.

## `scripts/herdr-crew`

| Command | Does |
|---------|------|
| `spawn <role> [--kind claude\|codex] [--name N] [--task TEXT] [--worktree BRANCH] [--timeout MS]` | Start a role agent in the `crew` tab. `--task` sends the task, waits, and prints the report path. `--worktree` runs it in a worktree (worktrunk if present, else `git worktree`). |
| `ask <name> TEXT` | Send a follow-up prompt to a crew agent |
| `read <name> [--lines N]` | Show recent pane output |
| `list` | Agents in the `crew` tab and their state |
| `close <name>` / `close --all` | Close crew panes only — never your own panes |
| `up [--kind claude\|codex] [--dir PATH]` | Inside herdr: new workspace for PATH with an orchestrator agent. Outside: prints the `herdr --session …` command to run |

All commands accept `--dry-run` (print the herdr commands instead of running them).

## Results

A `--task` agent writes its final report to `.agentic/runs/<name>.md` and replies with only that path; the orchestrator reads the file. `.agentic/` is gitignored.
