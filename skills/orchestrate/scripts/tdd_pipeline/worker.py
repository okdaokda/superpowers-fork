"""Launching one worker turn: `claude -p` (or the configured worker_cmd).

This module holds the parts of a worker launch that don't depend on the
orchestration loop, so they can be tested on their own.
"""

from __future__ import annotations

import json
from pathlib import Path

WORKER_SETTINGS_REL = ".pipeline/worker-settings.json"
WORKER_ENV_FLAG = "TDD_PIPELINE_WORKER"


def _enabled_plugins(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    plugins = data.get("enabledPlugins") if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return []
    return [name for name, on in plugins.items() if on]


def worker_settings(root: Path, home: Path | None = None) -> dict:
    """Settings passed to every worker with --settings.

    Turns off every plugin enabled at user, project or local scope. A worker
    gets one narrow job from its prompt; plugin bootstraps (Superpowers'
    using-superpowers first of all) would load into each `claude -p` session,
    cost tokens on every turn, and push the worker toward brainstorming and
    planning workflows it must not run. Hooks stay on — the project's guard
    hook is what keeps the worker out of the tests — which is why this is
    done with settings and not with --bare (that drops hooks too).

    Flag settings outrank user/project/local, so `false` here wins.
    """
    home = home or Path.home()
    sources = [
        home / ".claude" / "settings.json",
        home / ".claude" / "settings.local.json",
        root / ".claude" / "settings.json",
        root / ".claude" / "settings.local.json",
    ]
    names = sorted({n for src in sources for n in _enabled_plugins(src)})
    return {"enabledPlugins": {n: False for n in names}}


def write_worker_settings(root: Path, home: Path | None = None) -> Path:
    path = root / WORKER_SETTINGS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(worker_settings(root, home), indent=2) + "\n", encoding="utf-8")
    return path
