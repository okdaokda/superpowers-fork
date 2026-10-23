"""smoke_init: set a project up for smoke scenarios. Idempotent; commits nothing
(smoke_lock commits these files together with the scenarios).

  1. smoke.yaml from the skill's template, if there is none;
  2. .env.smoke.example — the variable names, no values;
  3. <dir>/conftest.py that keeps the scenarios out of every pytest run
     without TDD_SMOKE=1 (a plain pytest, the TDD pipeline, implementers);
  4. .gitignore lines for the env file, Telethon/Pyrogram sessions, .smoke/;
  5. deny rules in .claude/settings.json so no Claude session in the project
     reads the env file or a session file (other keys kept).
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import CONFIG_NAME, DEFAULTS, Config, parse

TEMPLATE = Path(__file__).resolve().parents[2] / "smoke.example.yaml"

CONFTEST = '''"""Smoke scenarios run only inside smoke_run (TDD_SMOKE=1): they need the real
app, real accounts and the values from .env.smoke. Everywhere else — a plain
pytest, the TDD pipeline, an implementer's test run — they are not collected.
Created by smoke_init."""

import os

if os.environ.get("TDD_SMOKE") != "1":
    collect_ignore_glob = ["*"]
'''

EXAMPLE = """# Variables the smoke scenarios need. Names only: the values go to .env.smoke,
# which is gitignored and filled in by a person. smoke_preflight refuses to run
# while any of these has no value there.
"""


def deny_rules(env_file: str) -> list[str]:
    return [f"Read(**/{env_file})", "Read(**/*.session)", "Read(**/*.session-journal)"]


def gitignore_lines(cfg_values: dict) -> list[str]:
    return [cfg_values["env_file"], "*.session", "*.session-journal", ".smoke/"]


def smoke_init(root: Path) -> tuple[int, list[str]]:
    lines = []
    cfg_path = root / CONFIG_NAME
    if cfg_path.exists():
        values = parse(cfg_path.read_text(encoding="utf-8"))
        lines.append(f"smoke_init: {CONFIG_NAME} exists, kept")
    else:
        cfg_path.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        values = dict(DEFAULTS, app_cmd="x")
        lines.append(f"smoke_init: wrote {CONFIG_NAME} — fill in app_cmd, setup_cmd, checks and allowed_hosts")
    cfg = Config(root=root, values=values)

    example = root / cfg["env_example"]
    if not example.exists():
        example.write_text(EXAMPLE, encoding="utf-8")
        lines.append(f"smoke_init: wrote {cfg['env_example']} — list the variable names")

    conftest = root / cfg.dir / "conftest.py"
    if not conftest.exists():
        conftest.parent.mkdir(parents=True, exist_ok=True)
        conftest.write_text(CONFTEST, encoding="utf-8")
        lines.append(f"smoke_init: wrote {cfg.dir}conftest.py (scenarios run only with TDD_SMOKE=1)")
    elif "TDD_SMOKE" not in conftest.read_text(encoding="utf-8"):
        lines.append(f"smoke_init: WARNING — {cfg.dir}conftest.py exists without the TDD_SMOKE guard; add it, or "
                     "every ordinary test run will try the scenarios")

    gi = root / ".gitignore"
    have = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    add = [l for l in gitignore_lines(cfg.values) if l not in have]
    if add:
        text = "\n".join(have) + ("\n" if have else "") + "# smoke\n" + "\n".join(add) + "\n"
        gi.write_text(text, encoding="utf-8")
        lines.append(f"smoke_init: .gitignore += {', '.join(add)}")

    sp = root / ".claude" / "settings.json"
    try:
        data = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}
    except ValueError:
        return 1, lines + [f"smoke_init: {sp.relative_to(root)} is not valid JSON — fix it and rerun"]
    deny = data.setdefault("permissions", {}).setdefault("deny", [])
    new = [r for r in deny_rules(cfg["env_file"]) if r not in deny]
    if new:
        deny.extend(new)
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        lines.append(f"smoke_init: .claude/settings.json deny += {', '.join(new)}")
    lines.append("smoke_init: done — write the scenarios, then smoke_lock")
    return 0, lines
