# Adopt dry-run (prove install)

Procedure to prove `adopt-base` (→ `scripts/agentic_install.py`) + `fill-stack-overlay` against a tiny stub app without touching a real product. Use it after template changes. `examples/` is **template-only** — never installed into apps; this doc is not installed either.

Run everything from the `agentic_base` root, into throwaway directories.

## 1. Fresh install into the smoke app

```bash
T=$(mktemp -d); cp -R examples/smoke-app "$T/app"
python3 scripts/agentic_install.py --target "$T/app" --dry-run   # plan only, writes nothing
python3 scripts/agentic_install.py --target "$T/app" --yes
python3 scripts/agentic_install.py --target "$T/app" --yes       # second run: "0 change(s)"
(cd "$T/app" && python3 scripts/agentic_sync.py --check && ls -a)
```

`--yes` without option flags takes the defaults (or the app's existing `.agents/config.json`). The summary shows `would create  .agents/config.json`, `Config: attribution=off commit_guard=on workflow=lean push_guard=on destructive_guard=on rewrite_guard=on commit_block=off` and a `Machine:` line.

### Install options

```bash
python3 scripts/agentic_install.py --target "$T/app"             # in a terminal: prompts, then Apply? [y/N] if anything changes
python3 scripts/agentic_install.py --target "$T/app" --dry-run --attribution keep   # "would update  .agents/config.json", 1 change
python3 scripts/agentic_install.py --target "$T/app" --dry-run --workflow full      # Config: … workflow=full …
HOME="$T" python3 scripts/agentic_install.py --target "$T/app" --yes \
  --attribution off --commit-guard on --machine-attribution yes  # writes "$T/.claude/settings.json", not your own
python3 scripts/agentic_install.py --target "$T/app" --yes --push-guard off --commit-block on
  # Guards off: push_guard / Commit block: on (agents cannot commit)
python3 scripts/agentic_install.py --target "$T/app" --dry-run --git agent
  # Config: … push_guard=off destructive_guard=off rewrite_guard=off commit_block=off
cat "$T/app/.agents/config.json"
```

In a terminal the installer asks `Commit attribution (Claude/Codex/Cursor co-author trailers) [OFF/keep]:` `Commit identity guard [ON/off]:` and `Workflow after build (lean = stop and suggest review, recommended; full = auto reviewer + security, then verifier, after planned builds; costs more) [LEAN/full]:`, then prints the git options (`Git safety guards stop agents from pushing, destroying uncommitted work or rewriting history.`, then `you    = agents can't push, reset --hard / clean -f or rewrite history; you run those (agents still commit when asked) (recommended)`, `agent  = the agent manages git for you, all guards off (handy if you're not familiar with git)`, `custom = choose each guard and the commit block`) and asks `Who manages git? [YOU/agent/custom]:` (default: the preset the current config matches, in caps). Only `custom` goes on to `Push guard: deny agent git push [ON/off]:` `Destructive guard: deny reset --hard / clean -f / filter-branch [ON/off]:` `History-rewrite guard: deny rebase -i, confirm amend / rebase [ON/off]:` `Block all agent commits (only you commit) [OFF/on]:` (current value in caps). Then, with attribution off and no `"attribution": false` in `~/.claude/settings.json`, `Also turn off Claude attribution for this machine (…)? [Y/n]`. Hook check in the app: with `"commit_guard": "off"`, `git config user.name X` is allowed and `git push` is still denied; after the `--push-guard off --commit-block on` run, `git push` is allowed and `git commit -m x` is denied.

Then, in an agent session on `$T/app`, run skill `fill-stack-overlay` (the stub should detect **node**) and re-check.

Agent-driven variant (sibling layout, same as real apps): copy the stub next to the template (`cp -R agentic_base/examples/smoke-app ./smoke-app`), open `agentic_base` in your agent and prompt `Use this as the agentic template for ../smoke-app`. The agent asks the install options (attribution, commit guard, workflow, "Who manages git?" (you / agent / custom; custom asks each guard and the commit block), and on Claude Code the machine setting) before the dry run, and passes them as `--attribution` / `--commit-guard` / `--workflow` / `--git` (or, for custom, `--push-guard` / `--destructive-guard` / `--rewrite-guard` / `--commit-block`) / `--machine-attribution` to both runs.

## 2. Upgrade from a v0.5.0 (`.cursor/`-only) install

Lay v0.5.0 out the way the old adopt did, then upgrade:

```bash
T=$(mktemp -d); mkdir "$T/v05"; cp -R examples/smoke-app "$T/app"
git archive 7f2ad03 | tar -x -C "$T/v05"          # v0.5.0 tree
A="$T/app"; mkdir -p "$A/docs/agentic-base" "$A/overlays"
cp "$T/v05/AGENTS.md" "$A/"
for d in workflow overlay-guide recommended-skills mcp cloud-and-automations adopt-dry-run; do cp "$T/v05/docs/$d.md" "$A/docs/"; done
cp "$T/v05/VERSION" "$T/v05/CHANGELOG.md" "$A/docs/agentic-base/"
cp -R "$T/v05/.cursor" "$A/"; cp -R "$T/v05/overlays/_template" "$A/overlays/"
sed -i 's/^model: inherit/model: some-model/' "$A/.cursor/agents/reviewer.md"   # optional: a per-app model
python3 scripts/agentic_install.py --target "$A" --dry-run
python3 scripts/agentic_install.py --target "$A" --yes
(cd "$A" && python3 scripts/agentic_sync.py --check)
```

Expect: mode "upgrade from <= 0.5"; `reviewer` `model_cursor: some-model`; old `00-core` / `10-sdlc` / `15-orchestrator` rules, `.cursor/hooks/` and `docs/adopt-dry-run.md` deleted (unmodified); anything you edited first is listed under "Left for manual review" instead. `tests/test_install.py` automates both runs.

## Checklist (target after install + overlay)

- [ ] Install did **not** prompt for subagent models; it asked (terminal or agent) only the install options (attribution, commit guard, workflow, git guards, commit block, machine)
- [ ] `.agents/config.json` holds the chosen `attribution` / `commit_guard` / `workflow` / `push_guard` / `destructive_guard` / `rewrite_guard` / `commit_block`; `.claude/settings.json` has `"attribution": false` when attribution is `off`, none of ours when `keep`
- [ ] `AGENTS.md` + `.agents/` (agents, skills, hooks, rules) + `scripts/agentic_sync.py`, `scripts/herdr_crew.py`, `scripts/herdr-crew`; `python3 scripts/agentic_sync.py --check` exits 0
- [ ] `AGENTS.md` has the `<!-- agentic:workflow:start -->` … `<!-- agentic:workflow:end -->` block, stating `Workflow mode: <lean|full>` per `.agents/config.json` (`--check` flags a stale block)
- [ ] `.agents/agents/` — explorer, planner, builder, reviewer, security, verifier; all `model_*: inherit` (fresh) or kept / migrated (upgrade), matching the `AGENTS.md` **Subagent models** table
- [ ] Generated: `CLAUDE.md`, `.claude/` (agents, skills, `settings.json` hooks), `.cursor/` (agents, skills, `rules/00-contract.mdc` + `20-communication.mdc`, `hooks.json`), `.codex/` (agents, `hooks.json`)
- [ ] `.cursor/rules/90-stack-placeholder.mdc` before the overlay; after `fill-stack-overlay` + sync, `.cursor/rules/90-stack.mdc` (generated) and no placeholder
- [ ] `.cursor/BUGBOT.md`
- [ ] `docs/` — workflow, overlay-guide, recommended-skills, mcp, cloud-and-automations, clients, herdr (no `adopt-dry-run.md`)
- [ ] `docs/agentic-base/VERSION` + `docs/agentic-base/CHANGELOG.md`
- [ ] `.gitignore` has `.agentic/` and `__pycache__/`
- [ ] `fill-stack-overlay` created `overlays/<stack>/`, copied `stack-commands` → `.agents/skills/stack-commands/` (rendered to every client), set the AGENTS.md Stack section
- [ ] Second installer run: `0 change(s)`
- [ ] **No secrets** copied — no `.env` with values, no tokens in hooks/skills/docs from the template

## Smoke stub

See [`examples/smoke-app/`](../examples/smoke-app/) — minimal Node package so overlay detection can pick `node`. Not a product.
