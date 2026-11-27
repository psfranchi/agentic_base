"""Shared patterns and per-client I/O adapters for the agentic_base hooks.

Python 3 stdlib only. Clients:

- ``cursor``: Cursor hooks (``beforeShellExecution`` / ``preToolUse`` /
  ``beforeSubmitPrompt``). Output is always one JSON object.
- ``claude``: Claude Code hooks (``PreToolUse`` / ``UserPromptSubmit``).
  Allow = exit 0 with no output.
- ``codex``: Codex CLI hooks (Claude-compatible schema). PreToolUse supports
  only ``permissionDecision: deny`` (``allow`` / ``ask`` are rejected by
  codex 0.172), so ``ask`` degrades to ``deny`` with a "needs user
  confirmation" reason.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any, NoReturn

CLIENTS = ("cursor", "claude", "codex")

# --- Secret patterns (high-confidence only) ---------------------------------

SECRET_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN(?: RSA| OPENSSH| EC)? PRIVATE KEY-----"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"-----BEGIN [A-Z0-9][A-Z0-9 \-]{2,40}-----"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgho_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(
        r"api[_-]?key\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{20,}",
        re.IGNORECASE,
    ),
]

# user:pass@host in URLs; local dev hosts are exempt (e.g. postgres://u:p@localhost/db).
URL_CREDENTIALS = re.compile(r"://[^\s:/@]+:[^\s@]+@([^\s/:?#]+)")
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})


def has_secret(text: str) -> bool:
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            return True
    return any(
        m.group(1).lower() not in LOCAL_HOSTS for m in URL_CREDENTIALS.finditer(text)
    )


def collect_strings(value: Any, out: list[str], depth: int = 0) -> None:
    """Collect every string in a JSON value, descending into nested JSON strings."""
    if depth > 8:
        return
    if isinstance(value, str):
        out.append(value)
        s = value.strip()
        if s and s[0] in "{[":
            try:
                collect_strings(json.loads(s), out, depth + 1)
            except json.JSONDecodeError:
                pass
        return
    if isinstance(value, dict):
        for v in value.values():
            collect_strings(v, out, depth + 1)
        return
    if isinstance(value, list):
        for item in value:
            collect_strings(item, out, depth + 1)


# --- Dangerous git rules -----------------------------------------------------

def normalize_command(command: str) -> str:
    return " ".join(command.strip().split())


def check_git(command: str) -> tuple[str, str, str] | None:
    """Return (decision, user_message, agent_message), or None to allow."""
    lower = normalize_command(command).lower()

    # Deny: any git push (including force)
    if re.search(r"(^|[;&|]\s*|&&\s*|\|\|\s*)git(\s+-C\s+\S+)?\s+push\b", lower):
        return (
            "deny",
            "Blocked: git push. You own remotes — agents must never push "
            "(including force-push). Push yourself when ready.",
            "Denied: agents must not git push or force-push. The user owns "
            "push. Do not retry push; ask the user to push if needed. "
            "Only commit when the user explicitly asked.",
        )

    # Deny: git reset --hard
    if re.search(r"\bgit(\s+-C\s+\S+)?\s+reset\b[^\n]*--hard\b", lower):
        return (
            "deny",
            "Blocked: git reset --hard (destructive).",
            "Denied: git reset --hard is destructive. Agents must not run it.",
        )

    # Deny: git clean -f / -fd (and similar force cleans)
    if re.search(
        r"\bgit(\s+-C\s+\S+)?\s+clean\b[^\n]*-(?:f|fd|ffd|dff)\b", lower
    ) or re.search(r"\bgit(\s+-C\s+\S+)?\s+clean\b[^\n]*--force\b", lower):
        return (
            "deny",
            "Blocked: git clean with force (destructive).",
            "Denied: git clean -f/-fd is destructive. Agents must not run it.",
        )

    # Deny: git filter-branch
    if re.search(r"\bgit(\s+-C\s+\S+)?\s+filter-branch\b", lower):
        return (
            "deny",
            "Blocked: git filter-branch (history rewrite).",
            "Denied: git filter-branch rewrites history. Agents must not run it.",
        )

    # Deny: interactive rebase
    if re.search(r"\bgit(\s+-C\s+\S+)?\s+rebase\b[^\n]*(-i|--interactive)\b", lower):
        return (
            "deny",
            "Blocked: interactive git rebase.",
            "Denied: interactive rebase (git rebase -i) is not allowed for agents.",
        )

    # Ask: git commit --amend
    if re.search(r"\bgit(\s+-C\s+\S+)?\s+commit\b[^\n]*--amend\b", lower):
        return (
            "ask",
            "Confirm git commit --amend. Agents may commit only when you "
            "explicitly asked; amend still needs your approval.",
            "Amend requires user confirmation. Only commit when the user "
            "explicitly asked; amend still needs UI ask. Do not push.",
        )

    # Ask: non-interactive rebase
    if re.search(r"\bgit(\s+-C\s+\S+)?\s+rebase\b", lower):
        return (
            "ask",
            "Confirm non-interactive git rebase.",
            "git rebase requires user confirmation before running. Do not push.",
        )

    return None


# --- CLI / input --------------------------------------------------------------


def parse_client(argv: list[str] | None = None) -> str:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--client", choices=CLIENTS, default="cursor")
    args, _ = parser.parse_known_args(argv)
    return args.client


def read_payload() -> dict | None:
    """Return the stdin JSON object, ``{}`` for empty input, None if invalid."""
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else {}


def tool_input(data: dict) -> dict:
    ti = data.get("tool_input")
    return ti if isinstance(ti, dict) else {}


def shell_command(client: str, data: dict) -> str:
    if client == "cursor":
        command = data.get("command") or ""
    else:
        command = tool_input(data).get("command") or data.get("command") or ""
    return command if isinstance(command, str) else str(command)


def _patch_added_lines(patch: str) -> str:
    """Added lines of an apply_patch / unified diff payload (removed lines are ignored)."""
    added = [
        line[1:]
        for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    return "\n".join(added)


def edit_payload_strings(client: str, data: dict) -> list[str]:
    """Strings to scan for secrets in a write/edit tool call."""
    chunks: list[str] = []
    if client == "cursor":
        collect_strings(data, chunks)
        return chunks
    ti = tool_input(data)
    tool = data.get("tool_name") or ""
    if client == "codex" and tool == "apply_patch":
        patch = ti.get("command") or ti.get("patch") or ti.get("input") or ""
        if isinstance(patch, list):
            patch = "\n".join(str(p) for p in patch)
        if isinstance(patch, str) and patch:
            chunks.append(_patch_added_lines(patch) if "\n+" in patch else patch)
            return chunks
    for key in ("content", "new_string", "contents", "text", "patch", "command", "input"):
        if key in ti:
            collect_strings(ti[key], chunks)
    edits = ti.get("edits")
    if isinstance(edits, list):
        for edit in edits:
            if isinstance(edit, dict) and "new_string" in edit:
                collect_strings(edit["new_string"], chunks)
    return chunks


# --- Output adapters -----------------------------------------------------------


def _emit(obj: dict | None) -> NoReturn:
    if obj is not None:
        print(json.dumps(obj))
    sys.exit(0)


def respond_tool(
    client: str,
    decision: str,
    user_message: str | None = None,
    agent_message: str | None = None,
) -> NoReturn:
    """Answer a shell / tool gate with allow | deny | ask."""
    if client == "cursor":
        out: dict = {"permission": decision}
        if user_message:
            out["user_message"] = user_message
        if agent_message:
            out["agent_message"] = agent_message
        _emit(out)

    if decision == "allow":
        _emit(None)

    reason = agent_message or user_message or "Blocked by project hook."
    if client == "codex" and decision == "ask":
        # Codex 0.172 rejects permissionDecision "ask"; fail safe to deny.
        decision = "deny"
        reason = (
            "Needs user confirmation (Codex hooks cannot ask): "
            + (user_message or "")
            + " "
            + (agent_message or "")
            + " Ask the user to run it themselves or approve explicitly."
        ).replace("  ", " ")
    _emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    )


def respond_prompt(client: str, block: bool, message: str | None = None) -> NoReturn:
    """Answer a prompt-submit gate."""
    if client == "cursor":
        out: dict = {"continue": not block}
        if message:
            out["user_message"] = message
        _emit(out)
    if not block:
        _emit(None)
    _emit({"decision": "block", "reason": message or "Blocked by project hook."})
