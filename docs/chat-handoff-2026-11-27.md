# Chat handoff — crew design and art_igas install

Saved so a new chat can continue without this thread.

Dates: discussion and install on 2026-10-23; this note written 2026-11-27.
Workspace of the chat: `agentic_base` (`/home/koz/projects/agentic_base`).
Related app: `art_igas` (`/home/koz/projects/art_igas`), sibling under `/home/koz/projects/`.

Nothing in this chat was committed. The crew roster in this template was **not** changed. The only file work was installing this base into `art_igas`.

A copy of this note also lives at `art_igas/docs/chat-handoff-2026-11-27.md`.

---

## 1. Question: more team roles?

The user asked whether agentic development works better as a fuller team:

- Add a **designer**?
- Treat the **orchestrator** as the lead?
- Make the **builder** a senior developer and architect?
- Or add a new **architect** agent?

### Decision (advice only — not implemented)

Keep the current roster. Do not add a standing designer. Do not add an architect agent. The builder stays the senior implementer. Architecture stays inside the plan.

The orchestrator is already the lead, in the only sense that helps: it routes work, it does not implement, and it stops after build. A “team lead” personality (status, seniority titles, re-deciding everyone’s output) fills the main context and weakens routing.

### Why the architect stays removed

An architect agent existed and was removed in template **0.2.0** (see `CHANGELOG.md`). Duties were folded in:

| When | Who | What |
|------|-----|------|
| Design time | Plan mode or `planner` | Boundaries, modularity, coupling, phases. User approves before anyone codes. |
| Implement time | `builder` | Match existing patterns, smallest change, readable structure. |
| Plan structure is wrong | `builder` stops | Send it back to planning. Do not silently redesign. |

A third agent between planner and builder repeats the same decision. The planner writes a design, the architect restates it, the builder hits the real files and either ignores the design or stops anyway. Extra handoff, less detail.

Calling the builder “senior developer and architect” is already what the role does. The seniority is the constraint: follow the approved plan, prefer the existing shape of the repo, refuse to silently redesign. A new title does not add a new artifact.

Add an architect again only for a rare case this loop does not cover: several builders implementing in parallel against a frozen interface, where the design document is the deliverable and nobody is coding yet.

If architecture decisions get lost, add a short **boundaries** section to the plan template. Same owner (`planner` / Plan mode). Do not add an agent. That plan-template tweak was suggested and **not** done.

### Why there is no standing designer

“Designer” splits into two jobs:

- **UI/UX** (layout, states, empty and error states, copy). Useful only on UI-shaped work, because the builder’s bias is a small correct diff, which is weak for interface work. If used, it is an optional route: a short spec becomes part of the plan; the builder still implements; the orchestrator decides whether the step is needed. Not a seventh permanent seat.
- **Solution design.** That is the planner. A second design role duplicates it.

`art_igas` is a local asset pipeline, not a UI product. A designer seat was not added there either.

### When a bigger crew performs worse

Specialization helps when jobs diverge: search vs edit, plan vs code, build vs an adversarial read. Parallel checks help on ship because `reviewer` and `security` look for different failures.

A fuller org chart performs worse when several agents share one decision. More roles mean more latency, more repeated context, and more chances the implementer follows a summary instead of the code.

The lean loop stays: explore → one plan → build → stop. Review stays on demand.

### Current crew (unchanged)

| Role | Job | Writes app code? |
|------|-----|------------------|
| Orchestrator (main agent) | Routes, holds the loop, stops after build | No |
| Explorer | Search and map | No |
| Planner or Plan mode | Approach, files, phases, boundaries | No |
| Builder | Smallest correct implementation of an approved plan | Yes |
| Reviewer, security, verifier | Independent checks, on request or on ship | No |

Source of truth: `AGENTS.md`, `.cursor/rules/15-orchestrator.mdc`, `docs/workflow.md`, `.cursor/agents/*.md`.

---

## 2. Question: update art_igas with this base

The user asked to update `art_igas` with this base, because the base may have changed.

### What we found

`art_igas` did **not** already have the agentic base. There was no `AGENTS.md`, no `docs/agentic-base/VERSION`, and no `.cursor/agents/`. This was a **first install of 0.5.0**, not a version bump.

Already present and **left untouched**:

- `.cursor/mcp.json` (project MCP config for the art-igas server)
- `.cursor/rules/game-assets.mdc` (use local `generate_asset`; do not invent placeholder PNGs; do not overwrite approved project8 art)
- `docs/APPROVE_PATH.md`
- `docs/PROJECT8_ASSET_BACKLOG.md`
- All app code (`src/`, `tests/`, `pyproject.toml`, and the rest)

`registry/assets.json` was already modified in git before the install (74-line diff). This chat did not edit it.

### What was installed (template 0.5.0)

Confirmed still present when this note was written (`art_igas/docs/agentic-base/VERSION` is `0.5.0`).

- `AGENTS.md` — template contract, Stack section filled for this app
- `docs/workflow.md`, `docs/overlay-guide.md`, `docs/recommended-skills.md`, `docs/mcp.md`, `docs/cloud-and-automations.md`, `docs/adopt-dry-run.md`
- `docs/agentic-base/CHANGELOG.md` and `docs/agentic-base/VERSION` (app root changelog was not touched; there wasn’t one)
- `.cursor/agents/`: explorer, planner, builder, reviewer, security, verifier. Every `model:` is `inherit`. Subagent models table in `AGENTS.md` matches.
- `.cursor/rules/`: `00-core.mdc`, `10-sdlc.mdc`, `15-orchestrator.mdc`, `20-communication.mdc`, `90-stack.mdc`
- `90-stack-placeholder.mdc` was copied then **removed** after the real stack rule was wired
- `.cursor/skills/**` from the template, plus `.cursor/skills/stack-commands/` copied from the overlay
- `.cursor/hooks.json` and `.cursor/hooks/*.py` (scripts left executable)
- `.cursor/BUGBOT.md`
- `overlays/_template/` (empty slot) and `overlays/python/` (filled)

No `architect.md` (that role is gone). `examples/` from the template was not copied.

### Stack overlay: `python`

Detected from `pyproject.toml` (not Django). FastAPI + uvicorn, MCP stdio server, hatchling, `uv`, Python >= 3.11. Lockfile: `uv.lock`.

| Action | Command |
|--------|---------|
| Test | `SPEC_ONLY=true uv run pytest -q` |
| Lint / format | **none configured** — do not invent ruff/black |
| Dev / serve | `uv run uvicorn src.main:app --host 127.0.0.1 --port 8765` |
| Spec-only serve | `SPEC_ONLY=true uv run uvicorn src.main:app --host 127.0.0.1 --port 8765` |
| Install | `uv sync` |
| MCP | `uv run art-igas-mcp` (or `uv run python -m src.mcp.server`) |
| Build | none documented |

Layout the overlay records:

- App: `src/` — HTTP `src/main.py`, routes `src/api/routes.py`, MCP `src/mcp/server.py`
- Tests: `tests/` (`pytest`, `asyncio_mode = auto`)
- Also: `schemas/`, `config/*.yaml`, `context/`, `prompts/`, `comfy-workflows/`, `registry/assets.json`, `generated/` (local candidates)
- Env key names only (from `.env.example`): `OLLAMA_HOST`, `COMFYUI_URL`, `GENERATED_ROOT`, `PROJECT8_ROOT`, `SPEC_ONLY`, `OLLAMA_MODEL`, `COMFYUI_IMAGE_MODEL`, `COMFYUI_LORA_NAME`, `COMFYUI_LORA_STRENGTH`, `COMFYUI_LORA_TRIGGER`

Conventions recorded in the overlay:

- Asset types: `character`, `enemy`, `item`
- Generation-related tests run with `SPEC_ONLY=true` so ComfyUI is not required
- Candidates stay under `generated/` until a human approves a copy into project8
- Do not overwrite approved production art under project8
- Follow `.cursor/rules/game-assets.mdc` for game art
- Do not commit `.env`

Pointers:

- Brief: `art_igas/overlays/python/AGENTS.stack.md`
- Rules: `art_igas/overlays/python/rules/stack.mdc` → `.cursor/rules/90-stack.mdc` (they match)
- Commands skill source: `art_igas/overlays/python/skills/stack-commands/`
- Commands skill runtime: `art_igas/.cursor/skills/stack-commands/`

`AGENTS.md` Stack section in art_igas names overlay `python` and points at those paths. It also says app-specific asset rules stay in `.cursor/rules/game-assets.mdc`.

### art_igas in one paragraph

Local AI game-asset generator for sibling Godot project `project8`. Cursor (MCP / HTTP) → art_igas (FastAPI + MCP) → context + art bible → Ollama writes an `AssetSpec` → ComfyUI draws candidate PNGs → `generated/` + `registry/assets.json`. Production art in project8 is never auto-overwritten. README is the product doc. Install is `uv sync` after copying `.env.example` to `.env`.

### Git state at install time

New base files were **untracked**. `registry/assets.json` was the only tracked modification, and it predated the install. No commit was made. Re-check `git status` in `art_igas` before assuming that is still true.

---

## 3. How to continue

- Day-to-day app work: open **`art_igas`**, not this template. The base there is the 0.5.0 install above.
- Template / crew changes: stay in **`agentic_base`**. The “no architect, no standing designer” conclusion is advice in this note. It is not a new rule file. Changing the roster still needs an explicit ask.
- Re-sync later: skill `adopt-base`, upgrade section. Compare `agentic_base/VERSION` to `art_igas/docs/agentic-base/VERSION`. Preserve any per-role `model:` values and the app’s `game-assets.mdc` and `mcp.json`. Refresh `fill-stack-overlay` only if stack wiring is missing or outdated.
- Do not commit unless the user asks.
