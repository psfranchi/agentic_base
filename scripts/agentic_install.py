#!/usr/bin/env python3
"""Install or upgrade agentic_base into an app repo (the engine behind skill adopt-base).

Usage:
  python3 scripts/agentic_install.py --target ../my-app [--dry-run] [--yes]
      [--attribution {off,keep}] [--commit-guard {on,off}] [--machine-attribution {yes,no}]
      [--workflow {lean,full}] [--push-guard {on,off}] [--destructive-guard {on,off}]
      [--git {you,agent}] [--rewrite-guard {on,off}] [--commit-block {off,on}]

Source = the agentic_base checkout this script lives in. Steps:
  1. Copy template files into the target (see ``template_files``). Per-app state is kept:
     ``model_*`` frontmatter in ``.agents/agents/<role>.md``, app-only skills/agents, and in
     ``AGENTS.md`` the Stack section, the ``agentic:env`` block and preserved project notes.
     A foreign ``AGENTS.md`` is never lost: its content moves under "## Project notes (preserved)".
  2. Upgrade from <= 0.5 (``.cursor/``-only installs): old ``.cursor/agents`` ``model:`` values
     become ``model_cursor``; app-only ``.cursor/skills/<name>`` move into ``.agents/skills``;
     old rules / hooks / docs are deleted only when byte-identical to a shipped version,
     otherwise listed for manual review (never deleted). Customized copies of files the sync
     now owns are saved under ``.agentic/legacy/`` before the sync replaces them.
  3. Run the target's ``scripts/agentic_sync.py``, add ``.agentic/`` and ``__pycache__/`` to
     ``.gitignore``, then run ``scripts/agentic_doctor.py --target <app>`` if the source ships it.

Commit options live in the app's ``.agents/config.json`` (read by the sync and the git hook):
``attribution`` off (default: no AI co-author trailers) | keep, and ``commit_guard`` on (default:
deny git identity overrides) | off. Each one comes from its flag, else the existing config, else
the default. In a terminal (stdin is a TTY, no ``--yes``) every option without a flag is asked,
with the current value as default. With attribution=off, ``--machine-attribution yes`` (or a
"yes" at the prompt) also sets ``"attribution": false`` in ``~/.claude/settings.json`` (Claude is
the only client with a file setting; other keys are kept). The git safety guards
``push_guard`` / ``destructive_guard`` / ``rewrite_guard`` are on by default; ``commit_block`` on
denies every agent commit (merge / pull / rebase / … included). One question, "Who manages git?",
sets all four: you (recommended: guards on, commit_block off), agent (all off) or custom (asked
per key). ``--git you|agent`` answers it; per-key flags override the preset.

``--dry-run`` prints the plan and writes nothing (the app and ``~/.claude``). A second run changes nothing.
Python 3 stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SOURCE / "scripts"))

from agentic_sync import (  # noqa: E402
    CONFIG,
    CONFIG_CHOICES,
    WORKFLOW_RE,
    load_config,
    read_manifest,
    render_workflow_block,
    split_frontmatter,
)

FIRST_SYNC_VERSION = (0, 6, 0)
MODEL_KEYS = ("model_claude", "model_cursor", "model_codex")
TEMPLATE_ROLE_ORDER = ("explorer", "planner", "builder", "reviewer", "security", "verifier")

RUNTIME_SCRIPTS = (
    "agentic_sync.py", "herdr_crew.py", "herdr-crew", "agent_run.py", "agent-run", "agentic_worktree.py",
    "agentic_doctor.py",
)
DOCS = (
    "workflow.md",
    "overlay-guide.md",
    "recommended-skills.md",
    "mcp.md",
    "cloud-and-automations.md",
    "clients.md",
    "herdr.md",
)  # docs/adopt-dry-run.md is template-only (it drives examples/, which is not installed).
GITIGNORE_LINES = (".agentic/", "__pycache__/")
DOCTOR = "scripts/agentic_doctor.py"

AGENTS_MD = "AGENTS.md"
ENV_START, ENV_END = "<!-- agentic:env:start -->", "<!-- agentic:env:end -->"
ENV_RE = re.compile(re.escape(ENV_START) + r".*?" + re.escape(ENV_END), re.S)
# The template's own block describes the template author's machine: never ship it.
ENV_PLACEHOLDER = f"{ENV_START}\n_Environment: filled by `scripts/agentic_doctor.py` at install._\n{ENV_END}"
NOTES_HEADING = "## Project notes (preserved)"
NOTES_START = (
    "<!-- agentic:project-notes:start — kept verbatim by scripts/agentic_install.py "
    "(was this repo's own AGENTS.md); edit freely -->"
)
NOTES_END = "<!-- agentic:project-notes:end -->"
NOTES_RE = re.compile(
    r"^" + re.escape(NOTES_HEADING) + r"\n.*?^" + re.escape(NOTES_END) + r"\n?", re.M | re.S
)

# SHA-256 of files shipped by v0.3.0-v0.5.0 (``.cursor/``-only installs), from git history.
# Agent files are hashed with their ``model:`` line normalised to ``model: inherit``.
LEGACY_DELETE_IF_PRISTINE: dict[str, tuple[str, ...]] = {
    ".cursor/rules/00-core.mdc": ("0ddf0aa955f7f8fa047e81fa8ebde74218a4d71a8f2ad47b6b95bc3f5cb2fada",),
    ".cursor/rules/10-sdlc.mdc": ("3e07359978a8d5a0e07f9201dd14cdd982d86dc54d2820f645932a2b712d985f",),
    ".cursor/rules/15-orchestrator.mdc": ("a8f4441418a615ae9f638cabd9a60e62933a875385f3e6084e3d234b81352f13",),
    ".cursor/hooks/README.md": (
        "b3b43c24707d1addb0f0e6c17cd3065ab2330aaf488cc98f170c2842a9db9f72",
        "c668a2556e4996eed887cafa6e8b941830aa3485b912453e099c2c85315d8cf8",
    ),
    ".cursor/hooks/block-dangerous-git.py": ("987d6c81d3661c080c0e5b5eef1b43b9305b189198cbde223dc8b7389d254daf",),
    ".cursor/hooks/scan-secrets-pretool.py": (
        "fc128a037239aec60751c892244812c7266bfa2abc8b8fe4dd9de067ab55cdba",
        "c3336c8242a55f6aa75083f27c0cf20640af673ad68c9d17fe144c13f55c0364",
    ),
    ".cursor/hooks/scan-secrets-prompt.py": (
        "cdc9f45f4c736fa1fa08142f9e3b660fd1c50fc8fa1146533fd65a931b770d36",
        "bb69db466867947a0511d17894971ab83f023ee6f9a74a30ab683804eef623fb",
    ),
    "docs/adopt-dry-run.md": (
        "e58181e1e661cd3985e451965c33cc0da2688ce842426c397bac461fbcc8a776",
        "f268aeca3bb7524136d6fefe544300302c1eaad803f5f4501245eb13503db844",
        "34b03ab44ed6fe3f2c0619d1aadb7e6f480753a4d06f3a79a3ab44a417a04b78",
        "160def5d9b3e09ec211086f6512a72df2ab5206786c15701ef0ae2b1334d2808",
    ),
}
# Old copies the sync now overwrites: customized ones are backed up first.
LEGACY_SYNC_REPLACED: dict[str, tuple[str, ...]] = {
    ".cursor/rules/20-communication.mdc": ("3559945a999a8b0e41d58fc5d3a760dcbdf33baf5daceffaac8d01753d5df27a",),
    ".cursor/hooks.json": ("10a5198da5dfadf30951be43cfeac27f6ade515d9917d5e57fbcc95cfc8017f6",),
    ".cursor/agents/builder.md": (
        "d465ede1c82ea7dcee56a0837ef1f5eee3815284e448f4466b8d4a793fbe6b87",
        "7a6ff56ef587089f9d574fe8469d57802a080fb6f214b8c73857fd0cfbed10bb",
    ),
    ".cursor/agents/explorer.md": (
        "ba0041cf4ed7aeaafed31a837707b5f398ad6778222aa47f5a930089345a7957",
        "72cf2cdbbf14d2905e912957931ca4a1eb420d711d184a89ada8b358850d5d09",
    ),
    ".cursor/agents/planner.md": (
        "dedbad51dd81e9235377b37549de0e0e982d1367e39e5f1986c7d9e5ba508cc2",
        "cfd751f9d348c7d49bd53613a3b0ef720467d72978588164d7c4adc820b444cb",
    ),
    ".cursor/agents/reviewer.md": (
        "022807bd4ffe7590aa03a1dfbb9418b24d176e42c0fffb2a4c3273f31406af80",
        "d1dcef0fbfa2228d17b5c14f6ecd6f9a6147a63d6c02742c3178b264e8ac1152",
    ),
    ".cursor/agents/security.md": (
        "01673f11fe86d49b4bb09169cb40185d993fcea9cccfb28b05295d8029019872",
        "e457a9ec976873fb2d80b151d0b27d8037171f3e0ab571b47ff0d8f67a9310c1",
        "8cb96489ccc020d531d6c0657009d11f27ae339cd9b73e9fd844934e5ab147d5",
    ),
    ".cursor/agents/verifier.md": (
        "bf78b7b2e7317ae06587aac427d4dd14506af3cbba3e67b84a4ee3f777cfd1d0",
        "c5ffcd4acdcf56f41d3ce00d02f7f9ad3506392718b38aa46b33120c15be1279",
        "1a0b37c0fc8778ebae8e5b30822c2e790498b90d001c1d23b087f3876007f41c",
    ),
    ".cursor/skills/add-test/SKILL.md": ("0a0f2d8acfee7b7cd9ec039d440ceeb1a23e9f582db21d6854b6d8d9b1e84294",),
    ".cursor/skills/adopt-base/SKILL.md": (
        "2956d5f9c89eaf100d3d792fb348ff84682d39ac35c85dc6d057f115a5c7d748",
        "53026c781ecff4971ead042693ca1151cf92cccae476e42a4fd3157cc6a1b5cc",
        "0640b3a36f43919cbfb73a5d974de0dfd1ca23b19d192da1ef2f8bde50bb2b7a",
        "9c1e769f732e939741cfa8779a48df8a6a45e9b0513de62b0fba2cf3d129465f",
    ),
    ".cursor/skills/debug-incident/SKILL.md": ("00177f68bb6803764528d52165ca980372629e76b47bedf22eb3fe2a4bbbd994",),
    ".cursor/skills/explore-codebase/SKILL.md": ("c2659425a52c4da89ca00d01ca862d9936d207e127a00614c2148c8d9cf61d4d",),
    ".cursor/skills/fill-stack-overlay/SKILL.md": ("df2faf4652392b59e30604828a459734f2bd2050bde3aca8236fdaad3f327e32",),
    ".cursor/skills/migrate-schema/SKILL.md": ("6e3c93bcbbd9ee69ac6ab67f9fa93b142b9cca83c2a52dde4b97896dab450794",),
    ".cursor/skills/pr-review/SKILL.md": ("7ae431cc1110b99d1ed2a37d2002c15e2fd6fe84eea22b3918f7eb43cb2f502d",),
    ".cursor/skills/ship-checklist/SKILL.md": ("8cb994fba4f0d6a4206316ca48b64ff597deaf2814aa15fe82e24995cc16a7f1",),
}
LEGACY_STALE_AGENTS = (".cursor/agents/architect.md",)  # role removed in v0.3; always deleted (backed up)
LEGACY_BACKUP_DIR = ".agentic/legacy"
AGENTS_MD_BACKUP = ".agentic/backup/AGENTS.md"

CONFIG_PROMPTS = {
    "attribution": "Commit attribution (Claude/Codex/Cursor co-author trailers)",
    "commit_guard": "Commit identity guard",
    "workflow": (
        "Workflow after build (lean = stop and suggest review, recommended; "
        "full = auto reviewer + security, then verifier, after planned builds; costs more)"
    ),
    "push_guard": "Push guard: deny agent git push",
    "destructive_guard": "Destructive guard: deny reset --hard / clean -f / filter-branch",
    "rewrite_guard": "History-rewrite guard: deny rebase -i, confirm amend / rebase",
    "commit_block": "Block all agent commits (only you commit)",
}
GUARD_KEYS = ("push_guard", "destructive_guard", "rewrite_guard")  # on by default; off relaxes the git hook
GUARD_PROMPT_KEYS = (*GUARD_KEYS, "commit_block")
GIT_PRESETS = {  # "Who manages git?" answers; custom = ask each GUARD_PROMPT_KEYS entry
    "you": {"push_guard": "on", "destructive_guard": "on", "rewrite_guard": "on", "commit_block": "off"},
    "agent": {"push_guard": "off", "destructive_guard": "off", "rewrite_guard": "off", "commit_block": "off"},
}
GIT_PRESET_CHOICES = (*GIT_PRESETS, "custom")
GIT_PRESET_INTRO = (
    "Git safety guards stop agents from pushing, destroying uncommitted work or rewriting history.\n"
    "  you    = agents can't push, reset --hard / clean -f or rewrite history; you run those "
    "(agents still commit when asked) (recommended)\n"
    "  agent  = the agent manages git for you, all guards off (handy if you're not familiar with git)\n"
    "  custom = choose each guard and the commit block"
)
GIT_PRESET_PROMPT = "Who manages git?"
MACHINE_SETTINGS = ".claude/settings.json"  # under the user's home (Claude Code user settings)


# --- Plan -------------------------------------------------------------------------------


@dataclass
class Plan:
    writes: dict[str, bytes] = field(default_factory=dict)  # rel -> content
    modes: dict[str, int] = field(default_factory=dict)  # rel -> mode (executables)
    deletes: list[str] = field(default_factory=list)
    notes: dict[str, list[str]] = field(default_factory=dict)  # summary heading -> lines

    def note(self, heading: str, line: str) -> None:
        self.notes.setdefault(heading, []).append(line)

    def write(self, rel: str, content: bytes, mode: int | None = None) -> None:
        self.writes[rel] = content
        if mode is not None:
            self.modes[rel] = mode


REVIEW = "Left for manual review"
MIGRATED = "Migrated from the old .cursor/ install"
SKIPPED = "Skipped (exists, not ours)"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalise_legacy(rel: str, data: bytes) -> bytes:
    if rel.startswith(".cursor/agents/"):
        return re.sub(rb"(?m)^model:.*$", b"model: inherit", data)
    return data


def parse_version(text: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", text.strip())[:3]
    return tuple(int(n) for n in nums) if nums else (0,)


def is_legacy(target: Path) -> bool:
    """A <= 0.5 install: .cursor/-only layout."""
    version = target / "docs/agentic-base/VERSION"
    if version.exists() and parse_version(version.read_text(encoding="utf-8")) < FIRST_SYNC_VERSION:
        return True
    return not (target / ".agents").is_dir() and any((target / ".cursor/agents").glob("*.md"))


def is_installed(target: Path) -> bool:
    return (target / "docs/agentic-base/VERSION").exists() or (target / ".agents/.sync-manifest.json").exists()


def tree(d: Path) -> list[tuple[str, Path]]:
    if not d.is_dir():
        return []
    return sorted(
        (p.relative_to(d).as_posix(), p)
        for p in d.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.name != ".sync-manifest.json"
    )


def exec_mode(path: Path) -> int | None:
    return 0o755 if path.stat().st_mode & 0o111 else None


def template_files() -> list[tuple[str, Path]]:
    """(target rel, source path) for every plain-copied template file (AGENTS.md and agents excluded)."""
    out: list[tuple[str, Path]] = []
    for sub in ("skills", "hooks", "rules"):
        out += [(f".agents/{sub}/{rel}", p) for rel, p in tree(SOURCE / ".agents" / sub)]
    out += [(f"scripts/{n}", SOURCE / "scripts" / n) for n in RUNTIME_SCRIPTS if (SOURCE / "scripts" / n).exists()]
    out += [(f"docs/{n}", SOURCE / "docs" / n) for n in DOCS]
    out += [(f"overlays/_template/{rel}", p) for rel, p in tree(SOURCE / "overlays/_template")]
    out += [("docs/agentic-base/VERSION", SOURCE / "VERSION"), ("docs/agentic-base/CHANGELOG.md", SOURCE / "CHANGELOG.md")]
    return out


def legacy_cursor_model(target: Path, role: str) -> str | None:
    old = target / ".cursor/agents" / f"{role}.md"
    if not old.exists():
        return None
    m = re.search(r"(?m)^model:\s*(.+?)\s*$", old.read_text(encoding="utf-8", errors="replace"))
    value = m.group(1).strip("'\"") if m else ""
    return value if value and value != "inherit" else None


def plan_agents(target: Path, legacy: bool, plan: Plan) -> dict[str, dict[str, str]]:
    """Template agents with the target's models kept. Returns role -> models (all target agents)."""
    models: dict[str, dict[str, str]] = {}
    for src in sorted((SOURCE / ".agents/agents").glob("*.md")):
        role = src.stem
        text = src.read_text(encoding="utf-8")
        dest = target / ".agents/agents" / src.name
        keep: dict[str, str] = {}
        if dest.exists():
            meta, _ = split_frontmatter(dest.read_text(encoding="utf-8"))
            keep = {k: meta[k] for k in MODEL_KEYS if meta.get(k)}
        elif legacy and (old := legacy_cursor_model(target, role)):
            keep = {"model_cursor": old}
            plan.note(MIGRATED, f".cursor/agents/{role}.md model: {old} -> .agents/agents/{role}.md model_cursor")
        for key, value in keep.items():
            text = re.sub(rf"(?m)^{key}:.*$", lambda _m, k=key, v=value: f"{k}: {v}", text, count=1)
        plan.write(f".agents/agents/{src.name}", text.encode("utf-8"))
        meta, _ = split_frontmatter(text)
        models[role] = {k: meta.get(k, "inherit") or "inherit" for k in MODEL_KEYS}
    for extra in sorted((target / ".agents/agents").glob("*.md")):
        if extra.stem not in models:
            meta, _ = split_frontmatter(extra.read_text(encoding="utf-8"))
            models[extra.stem] = {k: meta.get(k, "inherit") or "inherit" for k in MODEL_KEYS}
    return models


# --- AGENTS.md ---------------------------------------------------------------------------


def section(text: str, heading: str) -> tuple[int, int] | None:
    """Span of ``## heading`` up to the next ``## `` heading (first occurrence)."""
    m = re.search(rf"(?m)^## {re.escape(heading)}[ \t]*\n", text)
    if not m:
        return None
    nxt = re.search(r"(?m)^## ", text[m.end():])
    return m.start(), (m.end() + nxt.start()) if nxt else len(text)


def replace_section(text: str, heading: str, body: str) -> str:
    span = section(text, heading)
    return text if span is None else text[: span[0]] + body + text[span[1]:]


def models_table(models: dict[str, dict[str, str]]) -> str:
    order = [r for r in TEMPLATE_ROLE_ORDER if r in models] + sorted(r for r in models if r not in TEMPLATE_ROLE_ORDER)
    rows = ["| Role | Claude | Cursor | Codex |", "|------|--------|--------|-------|"]
    rows += [f"| {r} | " + " | ".join(f"`{models[r][k]}`" for k in MODEL_KEYS) + " |" for r in order]
    return "\n".join(rows) + "\n"


def compose_agents_md(
    target: Path, models: dict[str, dict[str, str]], plan: Plan, config: dict[str, str] | None = None
) -> str:
    text = ENV_RE.sub(lambda _m: ENV_PLACEHOLDER, (SOURCE / AGENTS_MD).read_text(encoding="utf-8"), count=1)
    # Workflow block rendered from the resolved config, so a dry run shows a mode change.
    block = render_workflow_block(config or load_config(target))
    text = WORKFLOW_RE.sub(lambda _m: block, text, count=1)
    # Subagent models table always mirrors the final .agents/agents frontmatter.
    span = section(text, "Subagent models")
    if span:
        block = text[span[0] : span[1]]
        table = re.search(r"(?m)^\| Role \|.*\n(?:^\|.*\n)*", block)
        if table:
            block = block[: table.start()] + models_table(models) + block[table.end():]
        text = text[: span[0]] + block + text[span[1]:]

    dest = target / AGENTS_MD
    if not dest.exists():
        return text
    theirs = dest.read_text(encoding="utf-8")
    ours_first_line = text.splitlines()[0]
    if theirs.splitlines()[:1] != [ours_first_line]:
        plan.note(REVIEW, f"{AGENTS_MD}: your original content moved under '{NOTES_HEADING}' (verbatim) — review")
        return text.rstrip("\n") + f"\n\n{NOTES_HEADING}\n\n{NOTES_START}\n\n{theirs.strip(chr(10))}\n\n{NOTES_END}\n"

    # Re-sync of our own AGENTS.md: keep the app's Stack section (once filled), env block, project notes.
    stack = section(theirs, "Stack")
    if stack and "Overlay name: `_none_`" not in theirs[stack[0] : stack[1]]:
        ours = section(text, "Stack")
        body = theirs[stack[0] : stack[1]].rstrip("\n") + "\n"
        if ours and ours[1] < len(text):
            body += "\n"  # another section follows
        text = replace_section(text, "Stack", body)
        if ".cursor/skills/" in body:
            plan.note(REVIEW, f"{AGENTS_MD} Stack section still points at .cursor/skills/ — re-run fill-stack-overlay")
    env = ENV_RE.search(theirs)
    if env:
        text = ENV_RE.sub(lambda _m: env.group(0), text, count=1)
    notes = NOTES_RE.search(theirs)
    if notes:
        text = text.rstrip("\n") + "\n\n" + notes.group(0).rstrip("\n") + "\n"
    return text


# --- Legacy (<= 0.5) ---------------------------------------------------------------------


def plan_legacy(target: Path, plan: Plan) -> None:
    owned = set(read_manifest(target))
    for rel, hashes in sorted(LEGACY_DELETE_IF_PRISTINE.items()):
        path = target / rel
        if not path.exists():
            continue
        if sha256(path.read_bytes()) in hashes:
            plan.deletes.append(rel)
        else:
            plan.note(REVIEW, f"{rel}: modified old template file — not deleted; merge into AGENTS.md / .agents/ and remove")
    for rel, hashes in sorted(LEGACY_SYNC_REPLACED.items()):
        path = target / rel
        if not path.exists() or rel in owned:
            continue
        data = path.read_bytes()
        if sha256(normalise_legacy(rel, data)) not in hashes:
            plan.write(f"{LEGACY_BACKUP_DIR}/{rel}", data)
            plan.note(REVIEW, f"{rel}: customized; the sync replaces it — old copy in {LEGACY_BACKUP_DIR}/{rel}")
    for rel in LEGACY_STALE_AGENTS:
        path = target / rel
        if path.exists():
            plan.write(f"{LEGACY_BACKUP_DIR}/{rel}", path.read_bytes())
            plan.deletes.append(rel)
            plan.note(MIGRATED, f"{rel}: stale role removed (copy in {LEGACY_BACKUP_DIR}/{rel})")

    template_skills = {p.name for p in (SOURCE / ".agents/skills").iterdir() if p.is_dir()}
    old_skills = target / ".cursor/skills"
    for skill in sorted(p for p in old_skills.iterdir() if p.is_dir()) if old_skills.is_dir() else []:
        if skill.name in template_skills or (target / ".agents/skills" / skill.name).exists():
            continue
        if any(f".cursor/skills/{skill.name}/{rel}" in owned for rel, _ in tree(skill)):
            continue
        for rel, path in tree(skill):
            plan.write(f".agents/skills/{skill.name}/{rel}", path.read_bytes(), exec_mode(path))
        plan.note(MIGRATED, f".cursor/skills/{skill.name}/ -> .agents/skills/{skill.name}/ (now rendered for every client)")

    template_agents = {p.stem for p in (SOURCE / ".agents/agents").glob("*.md")} | {"architect"}
    for agent in sorted((target / ".cursor/agents").glob("*.md")):
        if agent.stem not in template_agents and f".cursor/agents/{agent.name}" not in owned:
            plan.note(REVIEW, f".cursor/agents/{agent.name}: app-only Cursor agent left as-is; port to .agents/agents/ to render it for every client")


# --- Commit options (.agents/config.json, ~/.claude/settings.json) --------------------------


def ask_choice(label: str, choices: tuple[str, ...], default: str, ask=input) -> str:
    """Ask until the answer is one of ``choices``; empty answer = ``default`` (shown in caps)."""
    shown = "/".join(c.upper() if c == default else c for c in choices)
    while True:
        answer = ask(f"{label} [{shown}]: ").strip().lower()
        if not answer:
            return default
        if answer in choices:
            return answer
        print(f"  please answer {' or '.join(choices)}")


def ask_yes_no(question: str, ask=input) -> bool:
    """[Y/n] question; empty answer = yes, re-asks on anything else."""
    while True:
        answer = ask(f"{question} [Y/n] ").strip().lower()
        if answer in ("", "y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  please answer y or n")


def git_preset_of(config: dict[str, str]) -> str:
    """The ``GIT_PRESETS`` name ``config``'s guard keys match, else ``custom``."""
    for name, values in GIT_PRESETS.items():
        if all(config[key] == value for key, value in values.items()):
            return name
    return "custom"


def resolve_config(
    target: Path, flags: dict[str, str | None], interactive: bool, ask=input, out=print
) -> dict[str, str]:
    """Each option: flag > existing ``.agents/config.json`` > default; prompts only if interactive.

    Guard keys (``GUARD_PROMPT_KEYS``): per-key flag > ``--git`` preset (``flags["git"]``) > the
    "Who manages git?" answer > existing config. The preset is asked once, at the first guard key
    without a flag (so never when all four are flagged or ``--git`` is given); its default is the
    preset the current config matches. Only ``custom`` asks the guard keys one by one.
    """
    current = load_config(target)
    preset = flags.get("git")
    config: dict[str, str] = {}
    for key, choices in CONFIG_CHOICES.items():
        if flags.get(key):
            config[key] = flags[key]
            continue
        if key in GUARD_PROMPT_KEYS and interactive and not preset:
            out(GIT_PRESET_INTRO)
            preset = ask_choice(GIT_PRESET_PROMPT, GIT_PRESET_CHOICES, git_preset_of(current), ask)
        if key in GUARD_PROMPT_KEYS and preset in GIT_PRESETS:
            config[key] = GIT_PRESETS[preset][key]
        elif interactive:
            config[key] = ask_choice(CONFIG_PROMPTS[key], choices, current[key], ask)
        else:
            config[key] = current[key]
    return config


def guard_summary(config: dict[str, str]) -> list[str]:
    """Summary lines for relaxed git guards; empty with the defaults."""
    lines = []
    off = [key for key in GUARD_KEYS if config[key] == "off"]
    if off:
        lines.append("Guards off: " + " ".join(off))
    if config["commit_block"] == "on":
        lines.append("Commit block: on (agents cannot commit)")
    return lines


def plan_config(target: Path, config: dict[str, str], plan: Plan) -> None:
    """Write the options into ``.agents/config.json``, keeping any other keys the app put there."""
    path = target / CONFIG
    data: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = None
        if isinstance(loaded, dict):
            data = loaded
        else:
            plan.note(REVIEW, f"{CONFIG}: was not a valid JSON object — rewritten with the chosen options")
    data.update(config)
    plan.write(CONFIG, (json.dumps(data, indent=2) + "\n").encode("utf-8"))


def machine_settings_path() -> Path:
    return Path.home() / MACHINE_SETTINGS


def read_machine_settings(path: Path) -> dict | None:
    """User settings as a dict ({} if missing); None if unreadable or not a JSON object."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_machine_attribution(path: Path) -> None:
    data = read_machine_settings(path)
    if data is None:
        raise ValueError(f"{path} is not a JSON object")
    data["attribution"] = False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def resolve_machine_attribution(
    config: dict[str, str], flag: str | None, interactive: bool, plan: Plan, ask=input
) -> tuple[bool, str]:
    """(write ~/.claude/settings.json?, summary line). Only when attribution=off."""
    path = machine_settings_path()
    if config["attribution"] != "off":
        return False, f"Machine: {path} left as-is (attribution=keep)"
    settings = read_machine_settings(path)
    if settings is not None and settings.get("attribution") is False:
        return False, f"Machine: {path} already has \"attribution\": false"
    if flag == "yes":
        want = True
    elif flag is None and interactive:
        want = ask_yes_no(f"Also turn off Claude attribution for this machine ({path})?", ask)
    else:
        want = False
    if not want:
        return False, f"Machine: {path} left as-is"
    if settings is None:
        plan.note(REVIEW, f"{path}: not a JSON object — add \"attribution\": false yourself")
        return False, f"Machine: {path} left as-is (not a JSON object)"
    return True, f"Machine: set \"attribution\": false in {path}"


# --- Build the plan ------------------------------------------------------------------------


def same_title(dest: Path, data: bytes) -> bool:
    return dest.read_bytes().split(b"\n", 1)[0].strip() == data.split(b"\n", 1)[0].strip()


def build_plan(target: Path, config: dict[str, str] | None = None) -> tuple[Plan, bool]:
    plan = Plan()
    config = config or load_config(target)
    plan_config(target, config, plan)
    legacy = is_legacy(target)
    if legacy:
        plan_legacy(target, plan)
    models = plan_agents(target, legacy, plan)
    plan.write(AGENTS_MD, compose_agents_md(target, models, plan, config).encode("utf-8"))

    for rel, src in template_files():
        dest = target / rel
        data = src.read_bytes()
        # Never clobber an app's own doc with the same name (ours keep the template's title line).
        if rel.startswith("docs/") and rel.endswith(".md") and dest.exists() and not same_title(dest, data):
            plan.note(SKIPPED, f"{rel}: the app has its own file with this name — template copy not installed")
            continue
        plan.write(rel, data, exec_mode(src))

    if not (target / ".cursor/BUGBOT.md").exists():
        plan.write(".cursor/BUGBOT.md", (SOURCE / ".cursor/BUGBOT.md").read_bytes())
    has_overlay_rule = any(
        p.parent.parent.name != "_template" for p in (target / "overlays").glob("*/rules/stack.mdc")
    )
    rules = target / ".cursor/rules"
    if not has_overlay_rule and not any(rules.glob("90-stack*.mdc")):
        placeholder = ".cursor/rules/90-stack-placeholder.mdc"
        plan.write(placeholder, (SOURCE / placeholder).read_bytes())

    gitignore = target / ".gitignore"
    current = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    have = {ln.strip().lstrip("/") for ln in current.splitlines()}
    missing = [ln for ln in GITIGNORE_LINES if ln not in have and ln.rstrip("/") not in have]
    if missing:
        sep = "" if not current or current.endswith("\n") else "\n"
        plan.write(".gitignore", (current + sep + "\n".join(missing) + "\n").encode("utf-8"))
    return plan, legacy


# --- Apply ----------------------------------------------------------------------------------


@dataclass
class Changes:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    chmod: list[str] = field(default_factory=list)

    def count(self) -> int:
        return len(self.created) + len(self.updated) + len(self.deleted) + len(self.chmod)


def safe_path(target: Path, rel: str) -> Path:
    path = (target / rel).resolve()
    if target not in path.parents:
        raise ValueError(f"refusing path outside target: {rel}")
    return path


def diff_plan(target: Path, plan: Plan) -> Changes:
    ch = Changes()
    for rel, content in sorted(plan.writes.items()):
        path = safe_path(target, rel)
        if not path.exists():
            ch.created.append(rel)
        elif path.read_bytes() != content:
            ch.updated.append(rel)
        elif rel in plan.modes and (path.stat().st_mode & 0o777) != plan.modes[rel]:
            ch.chmod.append(rel)
    ch.deleted = sorted(rel for rel in plan.deletes if safe_path(target, rel).exists())
    return ch


def apply(target: Path, plan: Plan, ch: Changes) -> None:
    agents_md = target / AGENTS_MD
    if AGENTS_MD in ch.updated:
        backup = safe_path(target, AGENTS_MD_BACKUP)
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(agents_md.read_bytes())
    # Backups first, so nothing is overwritten or deleted before its copy exists.
    for rel in sorted(plan.writes, key=lambda r: not r.startswith(LEGACY_BACKUP_DIR)):
        if rel in ch.created or rel in ch.updated:
            path = safe_path(target, rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(plan.writes[rel])
        if rel in plan.modes:
            path = safe_path(target, rel)
            if (path.stat().st_mode & 0o777) != plan.modes[rel]:
                path.chmod(plan.modes[rel])
    for rel in ch.deleted:
        path = safe_path(target, rel)
        path.unlink()
        d = path.parent
        while d != target and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


def run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)


def print_summary(target: Path, plan: Plan, ch: Changes, legacy: bool, dry: bool) -> None:
    verb = "would " if dry else ""
    mode = "upgrade from <= 0.5" if legacy else ("re-sync" if is_installed(target) else "fresh install")
    print(f"agentic_install: {mode} -> {target}  (source {SOURCE}, version {(SOURCE / 'VERSION').read_text().strip()})")
    for label, items in (("create", ch.created), ("update", ch.updated), ("delete", ch.deleted), ("chmod", ch.chmod)):
        for rel in items:
            print(f"  {verb}{label:<7} {rel}")
    if AGENTS_MD in ch.updated:
        print(f"  {verb}backup  {AGENTS_MD} -> {AGENTS_MD_BACKUP}")
    print(f"agentic_install: {ch.count()} change(s){' planned' if dry else ''}")
    for heading in (MIGRATED, SKIPPED, REVIEW):
        if plan.notes.get(heading):
            print(f"{heading}:")
            for line in plan.notes[heading]:
                print(f"  - {line}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--target", required=True, help="app repo to install into")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    ap.add_argument("--yes", action="store_true", help="apply without the interactive confirmation and prompts")
    ap.add_argument("--attribution", choices=CONFIG_CHOICES["attribution"],
                    help="AI co-author trailers on commits: off (default, hook denies them) or keep")
    ap.add_argument("--commit-guard", choices=CONFIG_CHOICES["commit_guard"],
                    help="deny git identity overrides: on (default) or off")
    ap.add_argument("--machine-attribution", choices=("yes", "no"),
                    help='with attribution=off, also set "attribution": false in ~/.claude/settings.json')
    ap.add_argument("--workflow", choices=CONFIG_CHOICES["workflow"],
                    help="after a planned build: lean (default, stop and suggest review) or full "
                         "(auto reviewer + security, then verifier)")
    ap.add_argument("--git", choices=tuple(GIT_PRESETS),
                    help="who manages git: you (recommended; push / destructive / rewrite guards on, "
                         "commit block off) or agent (all off); per-guard flags below override it")
    guard_help = "; recommended: on (you manage git)"
    ap.add_argument("--push-guard", choices=CONFIG_CHOICES["push_guard"],
                    help="deny agent git push: on (default) or off" + guard_help)
    ap.add_argument("--destructive-guard", choices=CONFIG_CHOICES["destructive_guard"],
                    help="deny git reset --hard / clean -f / filter-branch: on (default) or off" + guard_help)
    ap.add_argument("--rewrite-guard", choices=CONFIG_CHOICES["rewrite_guard"],
                    help="deny git rebase -i, confirm commit --amend / rebase: on (default) or off" + guard_help)
    ap.add_argument("--commit-block", choices=CONFIG_CHOICES["commit_block"],
                    help="deny every agent commit, incl. merge / pull / rebase (only you commit): off (default) or on; "
                         "recommended: off (you manage git, agents commit only when asked)")
    args = ap.parse_args(argv)

    target = Path(args.target).resolve()
    if not target.is_dir():
        print(f"error: target {target} is not a directory", file=sys.stderr)
        return 2
    if target == SOURCE:
        print("error: target is the template itself; use scripts/agentic_sync.py here", file=sys.stderr)
        return 2

    interactive = sys.stdin.isatty() and not args.yes
    flags = {
        "attribution": args.attribution,
        "commit_guard": args.commit_guard,
        "workflow": args.workflow,
        "push_guard": args.push_guard,
        "destructive_guard": args.destructive_guard,
        "rewrite_guard": args.rewrite_guard,
        "commit_block": args.commit_block,
        "git": args.git,
    }
    config = resolve_config(target, flags, interactive)
    plan, legacy = build_plan(target, config)
    set_machine, machine_line = resolve_machine_attribution(config, args.machine_attribution, interactive, plan)
    ch = diff_plan(target, plan)
    print_summary(target, plan, ch, legacy, args.dry_run)
    print("Config: " + " ".join(f"{key}={config[key]}" for key in CONFIG_CHOICES))
    for line in guard_summary(config):
        print(line)
    print(machine_line.replace("Machine: set", "Machine: would set") if args.dry_run else machine_line)
    if args.dry_run:
        print("agentic_install: dry run — then run scripts/agentic_sync.py --target, update .gitignore, run the doctor")
        return 0
    if ch.count() and not args.yes and sys.stdin.isatty():
        if input("Apply? [y/N] ").strip().lower() not in ("y", "yes"):
            print("agentic_install: aborted, nothing written")
            return 1
    apply(target, plan, ch)
    if set_machine:
        write_machine_attribution(machine_settings_path())

    sync = run([sys.executable, str(target / "scripts/agentic_sync.py"), "--target", str(target)], target)
    print(sync.stdout.rstrip())
    warnings = [ln for ln in sync.stderr.splitlines() if ln.strip()]
    if sync.returncode != 0:
        print("\n".join(warnings), file=sys.stderr)
        print("agentic_install: sync failed", file=sys.stderr)
        return sync.returncode
    if (target / DOCTOR).exists():
        doctor = run([sys.executable, str(target / DOCTOR), "--target", str(target)], target)
        if doctor.stdout.strip():
            print(doctor.stdout.rstrip())
        if doctor.returncode != 0:
            warnings.append(f"agentic_doctor exited {doctor.returncode}: {doctor.stderr.strip()}")
    if warnings:
        print(f"{REVIEW} (sync / doctor):")
        for line in warnings:
            print(f"  - {line}")

    has_stack = any(p.parent.name != "_template" for p in (target / "overlays").glob("*/AGENTS.stack.md"))
    print(
        "Next: "
        + ("stack overlay present — check the AGENTS.md Stack section." if has_stack
           else "run skill fill-stack-overlay on the app (no overlays/<stack>/ yet).")
        + " Then reload agents: Claude Code /agents (or restart); Codex: trust the folder and review hooks once in the TUI."
    )
    if config["attribution"] == "off":
        print("  - Cursor: turn off commit attribution in Cursor Settings (UI only; the git hook blocks the trailer anyway).")
        print("  - Codex: commit attribution is a workspace setting — turn it off there; the git hook blocks the trailer either way.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
