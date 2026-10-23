"""smoke.yaml: settings of the smoke stage.

The file lives at the repository root, is committed, and is hashed into
.smoke.lock together with the scenarios — the allowed hosts and the commands
that start the app are as much a part of "what was checked" as the scenarios.
Unknown keys are an error: a misspelled `allowed_host` falling back to the
default list is exactly the quiet misconfiguration that points a smoke run at
the wrong place.
"""

from __future__ import annotations

import copy
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG_NAME = "smoke.yaml"

DEFAULTS: dict[str, Any] = {
    # Scenarios. A conftest.py there keeps them out of every run without TDD_SMOKE=1.
    "dir": "tests/smoke/",
    # Values (gitignored) and the committed list of names every value needs.
    "env_file": ".env.smoke",
    "env_example": ".env.smoke.example",
    # The production env files: no smoke value may equal one of theirs.
    "prod_env_files": [".env"],
    # Variables whose values are not secret (ids, usernames) and stay unredacted.
    "public_env": [],
    # Every address found in the smoke values must point at one of these.
    "allowed_hosts": ["localhost", "127.0.0.1", "::1"],
    # Base URL of the Bot API for `telegram_bot` checks.
    "telegram_api": "https://api.telegram.org",
    "checks": [],
    # Commands. {root} is the repository root; {tests} in `cmd` expands to the
    # scenario directory, or to the failed scenarios on a retry.
    "setup_cmd": "",
    "app_cmd": "",
    "ready_timeout": 30,
    # {"log": "text in app.log"} or {"cmd": "exit 0 when ready"}; null: the app
    # only has to stay alive for ready_timeout seconds.
    "ready_check": None,
    "cmd": "python -m pytest -q {tests}",
    "teardown_cmd": "",
    "timeout": 900,
    # A failed scenario is rerun this many times; it fails only if every run fails.
    "smoke_retries": 1,
    # Fix rounds after a failed smoke run, then the failures go to a person.
    "max_smoke_rounds": 2,
}

_INT_KEYS = ("ready_timeout", "timeout", "smoke_retries", "max_smoke_rounds")
_LIST_KEYS = ("prod_env_files", "public_env", "allowed_hosts", "checks")
_STR_KEYS = ("dir", "env_file", "env_example", "telegram_api", "setup_cmd", "app_cmd", "cmd", "teardown_cmd")
CHECK_TYPES = {"telegram_bot": "token_env", "tcp": "url_env", "cmd": "run"}


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    root: Path
    values: dict[str, Any]

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    @property
    def dir(self) -> str:
        return self.values["dir"].strip("/") + "/"


def repo_root(start: Path | None = None) -> Path:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=start or Path.cwd(),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ConfigError("not inside a git repository") from e
    return Path(out).resolve()


def validate(data: dict[str, Any], source: str = CONFIG_NAME) -> dict[str, Any]:
    unknown = sorted(set(data) - set(DEFAULTS))
    if unknown:
        raise ConfigError(f"{source}: unknown keys: {', '.join(unknown)}")
    values = copy.deepcopy(DEFAULTS)
    values.update(data)
    for k in _INT_KEYS:
        if not isinstance(values[k], int) or isinstance(values[k], bool) or values[k] < 0:
            raise ConfigError(f"{source}: {k} must be a non-negative integer")
    for k in _LIST_KEYS:
        if not isinstance(values[k], list):
            raise ConfigError(f"{source}: {k} must be a list")
    for k in _STR_KEYS:
        if not isinstance(values[k], str):
            raise ConfigError(f"{source}: {k} must be a string")
    if not values["dir"].strip("/"):
        raise ConfigError(f"{source}: dir must name a directory")
    if "{tests}" not in values["cmd"]:
        raise ConfigError(f"{source}: cmd must contain {{tests}} so failed scenarios can be rerun alone")
    if not values["app_cmd"].strip():
        raise ConfigError(f"{source}: app_cmd is required — the smoke run starts the real app")
    rc = values["ready_check"]
    if rc is not None:
        if not (isinstance(rc, dict) and len(rc) == 1 and set(rc) <= {"log", "cmd"} and isinstance(next(iter(rc.values())), str)
                and next(iter(rc.values())).strip()):
            raise ConfigError(f"{source}: ready_check must be {{log: \"text\"}}, {{cmd: \"command\"}} or null")
    for i, c in enumerate(values["checks"]):
        where = f"{source}: checks[{i}]"
        if not isinstance(c, dict) or c.get("type") not in CHECK_TYPES:
            raise ConfigError(f"{where}: type must be one of {', '.join(CHECK_TYPES)}")
        need = CHECK_TYPES[c["type"]]
        if set(c) != {"type", need} or not isinstance(c[need], str) or not c[need].strip():
            raise ConfigError(f"{where}: a {c['type']} check takes exactly `{need}`")
    for k in ("allowed_hosts", "prod_env_files", "public_env"):
        if not all(isinstance(x, str) for x in values[k]):
            raise ConfigError(f"{source}: {k} must be a list of strings")
    return values


def parse(text: str, source: str = CONFIG_NAME) -> dict[str, Any]:
    import yaml

    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{source}: invalid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: top level must be a mapping")
    return validate(data, source)


def load(root: Path | None = None) -> Config:
    root = root or repo_root()
    path = root / CONFIG_NAME
    if not path.exists():
        raise ConfigError(f"no {CONFIG_NAME} at {root} (run smoke_init)")
    return Config(root=root, values=parse(path.read_text(encoding="utf-8")))


def smoke_dir(root: Path) -> str | None:
    """The scenario directory if the project has a smoke.yaml, else None (no validation)."""
    path = root / CONFIG_NAME
    if not path.exists():
        return None
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    d = data.get("dir") if isinstance(data, dict) else None
    return (d if isinstance(d, str) and d.strip("/") else DEFAULTS["dir"]).strip("/") + "/"
