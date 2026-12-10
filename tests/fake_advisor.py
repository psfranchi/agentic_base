"""A fake engine advisor for tests: an executable in ``bin_dir`` that prints a canned answer and
logs its argv / env names / cwd to ``<bin_dir>/advisor.log.json``; ``configure`` points
``<root>/.agents/config.json`` (``dispatch.advisor``) at it."""

from __future__ import annotations

import json
import sys
from pathlib import Path

NAME = "fake-advisor"
SCRIPT = """#!{python}
import json, os, sys, time
with open({log!r}, "w") as f:
    json.dump({{"argv": sys.argv[1:], "env": sorted(os.environ), "cwd": os.getcwd()}}, f)
time.sleep({sleep!r})
sys.stdout.write({stdout!r})
sys.exit({rc!r})
"""


def answer(prefer: "str | None" = "codex", switch: bool = True,
           reason: str = "claude session 92% used; codex 46%", **extra: object) -> str:
    return json.dumps({"prefer": prefer, "switch": switch, "reason": reason, **extra}) + "\n"


def install(bin_dir: Path, stdout: str = "", rc: int = 0, sleep: float = 0.0) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / NAME
    path.write_text(SCRIPT.format(python=sys.executable, log=str(bin_dir / "advisor.log.json"),
                                  sleep=sleep, stdout=stdout, rc=rc))
    path.chmod(0o755)
    return path


def configure(root: Path, argv: "object" = (NAME, "advise", "--json"), **other: object) -> None:
    cfg = root / ".agents" / "config.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    data = {"attribution": "off", **other}
    if argv is not None:
        data["dispatch"] = {"advisor": list(argv) if isinstance(argv, tuple) else argv}
    cfg.write_text(json.dumps(data))


def log(bin_dir: Path) -> "dict | None":
    p = bin_dir / "advisor.log.json"
    return json.loads(p.read_text()) if p.exists() else None
