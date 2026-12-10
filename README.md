# Agentic base template

Tech-agnostic agent template: six role agents, one lean SDLC contract, reusable skills and safety hooks — for **Claude Code** (primary), **Cursor** and **Codex CLI** from a single source.

**Version:** [`VERSION`](VERSION) (`0.7.0`). History: [`CHANGELOG.md`](CHANGELOG.md). On adopt, both land under `docs/agentic-base/` (the app's own changelog is untouched).

No framework overlay ships. After install, **`fill-stack-overlay`** builds one from the app.

## How it works

- [`AGENTS.md`](AGENTS.md) is the always-on contract every client reads (Claude via `CLAUDE.md` → `@AGENTS.md`, Cursor via `.cursor/rules/00-contract.mdc`, Codex natively). It includes a per-client **tool mapping**.
- [`.agents/`](.agents/) is the source of truth for agents, skills, hooks and rules.
- [`scripts/agentic_sync.py`](scripts/agentic_sync.py) renders native config into `.claude/`, `.cursor/`, `.codex/` and `CLAUDE.md`. Generated files are committed; never hand-edit them. Details: [`docs/clients.md`](docs/clients.md).

```bash
python3 scripts/agentic_sync.py          # render after editing .agents/ or AGENTS.md
python3 scripts/agentic_sync.py --check  # exit 1 on drift (CI-friendly)
python3 -m unittest discover -s tests    # hooks, sync, install, herdr-crew tests
```

## Install / upgrade

1. Put this repo next to the app (`projects/agentic_base` + `projects/my-app`).
2. Open **agentic_base** in your agent (Claude Code, Cursor or Codex).
3. Prompt: `Use this as the agentic template for ../my-app` (also: "install agentic base into …", `/adopt-base`).
4. **adopt-base** runs `python3 scripts/agentic_install.py --target ../my-app` (`--dry-run` first): copies `AGENTS.md`, `.agents/`, runtime scripts, docs and `overlays/_template`, runs the sync, updates `.gitignore`; then **fill-stack-overlay**. Every role installs as `inherit`; set per-role models later in the app's `.agents/agents/<role>.md`.
5. Work in **my-app**.

**Upgrade:** same prompt (or run the installer again). It keeps per-app models, extras, the Stack section and a foreign `AGENTS.md` (under "Project notes (preserved)"); `.cursor/`-only installs (<= 0.5) are migrated — `model:` → `model_cursor`, app skills → `.agents/skills/`, unmodified old rules/hooks removed, modified ones listed for review ([skill](.agents/skills/adopt-base/SKILL.md)). **Dry-run:** [docs/adopt-dry-run.md](docs/adopt-dry-run.md) + [examples/smoke-app](examples/smoke-app). **Not copied:** `examples/`, `tests/`, `docs/adopt-dry-run.md`.

## Layout

| Path | Contents | Edit? |
|------|----------|-------|
| [`AGENTS.md`](AGENTS.md), [`VERSION`](VERSION), [`CHANGELOG.md`](CHANGELOG.md) | Contract, version, history | Yes |
| [`.agents/agents/`](.agents/agents/) | explorer, planner, builder, reviewer, security, verifier | Yes |
| [`.agents/skills/`](.agents/skills/) | adopt-base, fill-stack-overlay, explore-codebase, ship-checklist, pr-review, debug-incident, add-test, migrate-schema | Yes |
| [`.agents/hooks/`](.agents/hooks/) | dangerous-git gate, secret scans (stdlib Python, per-client adapters) | Yes |
| [`.agents/rules/`](.agents/rules/) | communication ("caveman") rule | Yes |
| [`scripts/agentic_sync.py`](scripts/agentic_sync.py) | renderer | Yes |
| [`scripts/agentic_install.py`](scripts/agentic_install.py) | installer / upgrader (template-only) | Yes |
| `CLAUDE.md`, `.claude/`, `.cursor/`, `.codex/` | generated client config | No — re-sync |
| [`.cursor/BUGBOT.md`](.cursor/BUGBOT.md), `.cursor/rules/90-stack-placeholder.mdc` | Cursor extras (not generated; `90-stack.mdc` is rendered from the overlay) | Yes |
| [`docs/`](docs/) | [workflow](docs/workflow.md), [clients](docs/clients.md), [herdr](docs/herdr.md), [overlay-guide](docs/overlay-guide.md), [mcp](docs/mcp.md), [cloud-and-automations](docs/cloud-and-automations.md), [adopt-dry-run](docs/adopt-dry-run.md), [recommended-skills](docs/recommended-skills.md) | Yes |
| [`overlays/_template/`](overlays/_template/) | stack overlay slot | Yes |
| [`tests/`](tests/), [`examples/smoke-app/`](examples/smoke-app/) | template-only | Yes |

## Roles + default loop

| Role | Job |
|------|-----|
| **explorer** | Search/map (readonly) |
| **planner** | Plan when Plan mode is declined/skipped; architecture fit at design-time |
| **builder** | Implement approved plan |
| **reviewer** | Correctness / tests / regressions |
| **security** | OWASP / secrets |
| **verifier** | Prove acceptance criteria |

Default: explore (if searching) → plan (if non-trivial; Plan mode declined → planner) → build → **STOP** (suggest R/S/V). Ship: reviewer + security → verifier + ship-checklist. Visible agents in [herdr](docs/herdr.md) panes on ask. See [docs/workflow.md](docs/workflow.md).

## Status compression ("caveman")

In [`.agents/rules/communication.md`](.agents/rules/communication.md) — no third-party pack. Builder: terse status. Explorer/planner/reviewer/verifier: lite. Security, plans, errors, commits: never compressed.
