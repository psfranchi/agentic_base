# Agentic base

A drop-in agent setup for any project: six role agents, one lean workflow contract, reusable skills and safety hooks. It works in **Claude Code** (primary), **Cursor** and **Codex CLI**, all generated from a single source.

**Version:** [`VERSION`](VERSION) (`0.8.0`) · [`CHANGELOG.md`](CHANGELOG.md)

## What you get

- **Six roles** that the main agent delegates to: `explorer` (search), `planner`, `builder`, `reviewer`, `security`, `verifier`. Every role follows your session's model unless you set one per project.
- **One contract,** [`AGENTS.md`](AGENTS.md), that every client reads. It sets the workflow: explore → plan → build → stop and suggest review (lean, the default) or, opt-in, auto-review after planned builds (full). Plans are saved in `.agentic/plans/` so work can resume in a new session.
- **Skills** for repeatable jobs: `adopt-base`, `fill-stack-overlay`, `explore-codebase`, `debug-incident`, `add-test`, `migrate-schema`, `pr-review`, `ship-checklist`, `herdr-crew`.
- **Safety hooks** on every client:
  - By default they block `git push`, `reset --hard`, `clean -f` and history rewrites (install asks who manages git: you, the recommended default, keeps them on; agent switches them off; custom sets each group).
  - They block secrets in edits and prompts.
  - Optionally, they block AI co-author trailers and changes to your git identity.
- **No framework baked in.** After install, `fill-stack-overlay` reads your app and writes its test / lint / build commands for the agents.

## Requirements

- `git` and `python3`. The scripts and hooks use only the Python standard library.
- At least one of Claude Code, Cursor or Codex CLI.
- Recommended, not required: `rg`, `fd`, `jq`, `bat`, `tree`, `shellcheck`. Also optionally [worktrunk](https://github.com/max-sixty/worktrunk) for worktrees and [herdr](#optional-herdr-watch-agents-work-in-panes) for agents in panes. The installer runs a doctor that lists what's missing and how to install it; it never installs anything itself.

## Install

### 1. Get the template

Clone it **next to your projects**. The examples below assume this layout:

```
~/projects/
├── agentic_base/   ← this repo
└── my-app/         ← your project
```

```bash
cd ~/projects
git clone https://github.com/psfranchi/agentic_base.git
```

Or skip this step: install method **C** below has your agent clone it for you.

### 2. Install into your project

Pick whichever fits. All four run the same installer, and all four ask the same questions (see [What the install asks](#what-the-install-asks)).

**A. From your agent, opened in `agentic_base`**

Open `agentic_base` in Claude Code, Cursor or Codex and say:

```
Use this as the agentic template for ../my-app
```

(Also understood: "install agentic base into ../my-app", or `/adopt-base ../my-app` in Claude Code.)

**B. From your agent, opened in your project**

Open `my-app` and say:

```
Install the agentic base from ../agentic_base into this project.
Follow ../agentic_base/.agents/skills/adopt-base/SKILL.md.
```

The agent reads the template's install procedure and runs it against the current project.

**C. From your agent, with just the GitHub URL** (nothing cloned yet)

Open your project and say:

```
Install the agentic base from https://github.com/psfranchi/agentic_base into this project.
Clone it next to this project (../agentic_base) if it isn't there yet, or pull it if it is,
then follow ../agentic_base/.agents/skills/adopt-base/SKILL.md.
```

Cloning next to the project, rather than into a temp folder, keeps the template around, so upgrades later are a `pull` plus the same prompt.

**D. From a terminal (either folder)**

```bash
# from inside your project
cd ~/projects/my-app
python3 ../agentic_base/scripts/agentic_install.py --target . --dry-run   # preview, writes nothing
python3 ../agentic_base/scripts/agentic_install.py --target .             # asks, then installs

# or from inside agentic_base
cd ~/projects/agentic_base
python3 scripts/agentic_install.py --target ../my-app
```

In a terminal the installer prompts for each option and confirms before writing. For scripts or CI, add `--yes` and pass the options as flags (below).

### What the install asks

| Question | Flag | Default | What it does |
|----------|------|---------|--------------|
| Commit attribution | `--attribution off\|keep` | `off` | `off`: no AI `Co-authored-by` / "Generated with" lines, and the git hook denies commits that carry them. `keep`: the client's own attribution is allowed. |
| Commit identity guard | `--commit-guard on\|off` | `on` | `on`: agents can't change `git config user.*`, or use `--author` or `GIT_AUTHOR_*` to change who a commit is from. |
| Workflow after build | `--workflow lean\|full` | `lean` | `lean`: stop after a build and suggest review. `full`: after a **planned** build, auto-run reviewer + security, then verifier (costs more; no auto fix loop, not the ship gate). |
| Who manages git? | `--git you\|agent` | `you` | Sets the four git keys below in one answer. `you` (recommended): push / destructive / history-rewrite guards on, commit block off, so agents commit only when you ask and you run pushes, resets and rewrites. `agent`: all four off, the agent manages git for you (handy if you're not familiar with git). `custom` (prompt only): asks each key below. The default is whichever preset your current config matches. |
| Push guard (custom) | `--push-guard on\|off` | `on` | `on`: agents can't `git push` (incl. `--force`). |
| Destructive guard (custom) | `--destructive-guard on\|off` | `on` | `on`: agents can't run `reset --hard`, `clean -f` or `filter-branch`, which destroy uncommitted work. |
| History-rewrite guard (custom) | `--rewrite-guard on\|off` | `on` | `on`: agents can't run `rebase -i`; `commit --amend` and `rebase` need your confirmation (denied on Codex). |
| Block all agent commits (custom) | `--commit-block off\|on` | `off` | `on`: agents can't create commits at all (`commit` incl. amend, `merge`, `pull`, `rebase`, `cherry-pick`, `revert`, `am`, …); only you commit. |
| Also on this machine (Claude only) | `--machine-attribution yes\|no` | asked | Sets `"attribution": false` in `~/.claude/settings.json` for every project, keeping your other settings. |

Git safety guards stop agents from pushing, destroying uncommitted work or rewriting history. A per-guard flag overrides `--git`; with `--git`, or all four per-guard flags, the installer doesn't ask the question. The secrets guard is always on. Answers are saved in the project's `.agents/config.json`, and re-runs use them as the defaults.

- **Cursor:** turn off commit attribution in Cursor's settings.
- **Codex:** attribution is a workspace setting, and the hook blocks the trailer either way.

### 3. After install

1. **Stack overlay:** the agent runs `fill-stack-overlay` (or ask it to). It detects your stack and fills the test / lint / build commands into the overlay. Check the **Stack** section of your project's `AGENTS.md`.
2. **Load it in your client:**
   - **Claude Code:** open the project and run `/agents`, or restart.
   - **Codex:** trust the folder once and approve the hooks review in the TUI. Repeat after `.codex/hooks.json` changes.
   - **Cursor:** nothing to do.
3. **Commit** the new files in your project. The generated `.claude/`, `.cursor/`, `.codex/` and `CLAUDE.md` are meant to be committed. `.agentic/` (plans, runs, backups) is gitignored.

### Upgrade

Pull the template (`git -C ~/projects/agentic_base pull`), then run the same install again (A–D). Method C pulls for you.

- **What it keeps:** your per-role models, your own skills and agents, the Stack section, your install options (commit options, workflow mode, git guards, commit block), and any project notes in `AGENTS.md`.
- **A foreign `AGENTS.md`** (not ours) is kept under "Project notes (preserved)".
- **Older `.cursor/`-only installs** (≤ 0.5) are migrated automatically.

A run with nothing to change reports `0 change(s)`. Walkthrough: [`docs/adopt-dry-run.md`](docs/adopt-dry-run.md).

### Install prompt examples

Copy one, and swap in your project name. These work the same in Claude Code, Cursor and Codex.

| Case | Prompt |
|------|--------|
| Fresh install, agent in `agentic_base` | `Use this as the agentic template for ../my-app` |
| Fresh install, agent in your project | `Install the agentic base from ../agentic_base into this project. Follow ../agentic_base/.agents/skills/adopt-base/SKILL.md.` |
| Fresh install, only the GitHub URL | `Install the agentic base from https://github.com/psfranchi/agentic_base into this project. Clone it to ../agentic_base if missing (pull if present), then follow ../agentic_base/.agents/skills/adopt-base/SKILL.md.` |
| Preview only, write nothing | `Dry-run the agentic base install for ../my-app and show me the summary. Don't apply it.` |
| Choose the options up front | `Install the agentic base into ../my-app with attribution keep and commit guard on.` |
| Upgrade an installed project | `Upgrade the agentic base in ../my-app` (from your project: `Pull ../agentic_base and upgrade the agentic base in this project`) |
| Change the commit options later | `Re-run adopt-base for this project and let me change the commit options.` |
| Several projects | `Install the agentic base into ../app-one and ../app-two, one at a time, asking me the options for each.` |
| Stack overlay (if it didn't run) | `Run fill-stack-overlay for this project.` |
| Check the machine | `Run the agentic doctor and tell me what's missing.` |

## Using it

Work in your project as usual; the contract routes the work:

| You ask | What happens |
|---------|--------------|
| "Where is X?" / "How does Y work?" | `explorer` searches and reports paths and findings |
| A bigger or unclear change | Plan mode (or `planner`), and nothing is edited until you OK it. The plan is saved to `.agentic/plans/` with a Status table |
| "Build it" | `builder` implements the approved plan, then **stops** and suggests review (lean, default). In full mode the orchestrator then runs reviewer + security, then verifier |
| "Review" / "security check" / "verify" | `reviewer` / `security` / `verifier` |
| "Ship it" / "merge-ready" | reviewer + security, then verifier and `ship-checklist` |

Agents never push, and they commit only when you ask. More detail: [`docs/workflow.md`](docs/workflow.md).

### Day-to-day prompt examples

| Case | Prompt |
|------|--------|
| Find something | `Where do we validate the signup form?` |
| Understand a subsystem | `Explore how payments flow from checkout to the webhook.` |
| Plan a feature | `Plan adding CSV export to the reports page.` |
| Build the approved plan | `Build it.` (or `Build phase 1 only.`) |
| Small obvious fix | `Fix the typo in the login error message.` |
| Bug | `The dashboard crashes after login. Reproduce and fix it.` |
| Add a test | `Add a regression test for the date parsing bug.` |
| Schema change | `Add a nullable timezone column to users.` |
| Review | `Review the current diff.` · `Run a security review on the auth changes.` · `Verify phase 2 against the plan.` |
| Ship | `Ship it.` (or `Is this merge-ready?`) |
| Resume later | `Continue the plan.` (it reads the newest open plan in `.agentic/plans/`) |
| Commit | `Commit this phase.` (agents commit only when asked, never push) |

## Optional: herdr (watch agents work in panes)

**Recommended, opt-in.** By default role agents run as hidden subagents. [herdr](https://herdr.dev/tui/) (Herdr TUI) is a terminal multiplexer for coding agents. With it, each role agent runs in its own visible pane, in a `crew` tab, showing whether it's working, idle or blocked. You can watch it, step in, or run several builders in parallel worktrees.

**Install** (Linux / macOS; [other options](https://herdr.dev/tui/docs/install/)):

```bash
curl -fsSL https://herdr.dev/install.sh | sh     # or: brew install herdr  /  mise use -g herdr
```

**One-time setup per machine.** These commands let your agent drive herdr and let herdr track agent state:

```bash
mkdir -p ~/.claude/skills/herdr ~/.agents/skills/herdr
herdr --skill > ~/.claude/skills/herdr/SKILL.md    # Claude Code
herdr --skill > ~/.agents/skills/herdr/SKILL.md    # Codex
herdr integration install claude
herdr integration install codex
herdr integration status
```

`python3 scripts/agentic_doctor.py` checks all of this and prints the fix for anything missing or outdated. Re-run the `herdr --skill` lines after updating herdr with `herdr update`.

**Use it.** Start `herdr`, open your agent inside it, and add "in crew" to a request:

```
explore the auth flow in crew
use crew to build it
2 builders in crew, one per worktree
```

Without those words, agents stay hidden subagents. Commands, worktrees and engine choice (`--kind claude|codex|auto`) are covered in [`docs/herdr.md`](docs/herdr.md).

## Working on the template itself

The source of truth is `AGENTS.md` and `.agents/`. Everything client-specific is generated from them:

```bash
python3 scripts/agentic_sync.py          # render .claude/, .cursor/, .codex/, CLAUDE.md
python3 scripts/agentic_sync.py --check  # exit 1 on drift (CI-friendly)
python3 -m unittest discover -s tests    # hooks, sync, install, herdr-crew tests
```

| Path | Contents | Edit? |
|------|----------|-------|
| [`AGENTS.md`](AGENTS.md) | The contract every client reads | Yes |
| [`.agents/agents/`](.agents/agents/) | Role definitions | Yes |
| [`.agents/skills/`](.agents/skills/) | Skills | Yes |
| [`.agents/hooks/`](.agents/hooks/) | Git guard, secret scans, resume-plan (stdlib Python) | Yes |
| [`.agents/rules/`](.agents/rules/) | Communication ("caveman") rule | Yes |
| `.agents/config.json` | Per-project options: commit options, workflow mode, git guards, commit block, optional `dispatch.advisor` | Yes (per project) |
| [`scripts/`](scripts/) | Sync, installer, doctor, herdr-crew, agent-run, worktrees | Yes |
| `CLAUDE.md`, `.claude/`, `.cursor/`, `.codex/` | Generated client config | No: re-run the sync |
| [`overlays/_template/`](overlays/_template/) | Stack overlay template | Yes |
| [`tests/`](tests/), [`examples/smoke-app/`](examples/smoke-app/) | Template-only (not installed) | Yes |

## Docs

| Doc | For |
|-----|-----|
| [`docs/workflow.md`](docs/workflow.md) | The full workflow and role rules |
| [`docs/clients.md`](docs/clients.md) | Per-client layout and quirks, sync, doctor, worktrees |
| [`docs/herdr.md`](docs/herdr.md) | herdr crew, worktrees, engine advisor |
| [`docs/overlay-guide.md`](docs/overlay-guide.md) | Writing a stack overlay |
| [`docs/adopt-dry-run.md`](docs/adopt-dry-run.md) | Install / upgrade walkthrough |
| [`docs/recommended-skills.md`](docs/recommended-skills.md) | Skills and when to use them |
| [`docs/mcp.md`](docs/mcp.md), [`docs/cloud-and-automations.md`](docs/cloud-and-automations.md) | Optional integrations |
