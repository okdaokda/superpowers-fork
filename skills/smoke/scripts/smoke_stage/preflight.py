"""smoke_preflight: is it safe and possible to run the smoke scenarios now?

Refuses, naming the reason, when:
  1. the env file is missing, tracked by git, or not covered by .gitignore —
     secrets would end up in the repository with the next `git add -A`;
  2. a name from the example file has no value;
  3. an address in the values (`scheme://host`, `host:port`) or the Bot API
     base is outside allowed_hosts — the smoke run talks only to staging;
  4. a value equals one from a production env file — a smoke run on the
     production bot or database is the accident this stage must not cause;
  5. a configured check fails: `telegram_bot` (getMe answers ok), `tcp` (the
     port of a URL accepts a connection), `cmd` (exits 0).
Everything it prints passes through the redactor.
"""

from __future__ import annotations

import json
import os
import re
import socket
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from . import envfile, util
from .config import Config
from .redact import Redactor

DEFAULT_PORTS = {"postgres": 5432, "postgresql": 5432, "mysql": 3306, "redis": 6379, "rediss": 6379,
                 "amqp": 5672, "mongodb": 27017, "http": 80, "https": 443}
_HOSTPORT = re.compile(r"^\[?([A-Za-z0-9.\-:]+?)\]?:(\d{1,5})$")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://")
PROD_MIN_LEN = 8


def host_port(value: str) -> tuple[str, int | None] | None:
    """(host, port) of a URL or host:port value; None if it is neither."""
    v = value.strip()
    if _SCHEME.match(v):
        try:
            parts = urlsplit(v)
            host, port = parts.hostname, parts.port
        except ValueError:
            return None
        if not host:
            return None
        scheme = parts.scheme.split("+", 1)[0].lower()
        return host, port or DEFAULT_PORTS.get(scheme)
    m = _HOSTPORT.match(v)
    if m and not m.group(1).replace(":", "").isdigit():
        return m.group(1), int(m.group(2))
    return None


def smoke_env(cfg: Config) -> dict[str, str]:
    return envfile.load(cfg.root / cfg["env_file"])


def redactor(cfg: Config, env: dict[str, str] | None = None) -> Redactor:
    return Redactor(smoke_env(cfg) if env is None else env, cfg["public_env"])


def process_env(env: dict[str, str]) -> dict[str, str]:
    full = dict(os.environ)
    full.update(env)
    full["TDD_SMOKE"] = "1"
    return full


def _telegram(cfg: Config, token: str) -> str | None:
    url = cfg["telegram_api"].rstrip("/") + f"/bot{token}/getMe"
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return f"getMe answered HTTP {e.code} — wrong token or a revoked bot"
    except (urllib.error.URLError, OSError, ValueError) as e:
        return f"getMe failed: {e}"
    if not data.get("ok"):
        return f"getMe answered not ok: {data.get('description', data)}"
    return None


def _tcp(value: str) -> str | None:
    hp = host_port(value)
    if not hp or not hp[1]:
        return "not a URL or host:port with a known port"
    try:
        with socket.create_connection(hp, timeout=5):
            return None
    except OSError as e:
        return f"{hp[0]}:{hp[1]} does not accept connections ({e.strerror or e})"


def run_checks(cfg: Config, env: dict[str, str]) -> tuple[list[str], list[str]]:
    """(problems, ok lines) of the `checks` list; assumes values are present."""
    problems, ok = [], []
    for c in cfg["checks"]:
        kind = c["type"]
        if kind == "cmd":
            res = util.run_shell(util.expand(c["run"], cfg.root), cfg.root, 120, process_env(env))
            if res.rc == 0:
                ok.append(f"cmd ok: {c['run']}")
            else:
                problems.append(f"check cmd failed (exit {res.rc}): {c['run']}\n" + util.tail(res.output, 15))
            continue
        name = c["token_env"] if kind == "telegram_bot" else c["url_env"]
        value = env.get(name, "")
        if not value:
            problems.append(f"check {kind}: {name} has no value in {cfg['env_file']}")
            continue
        why = _telegram(cfg, value) if kind == "telegram_bot" else _tcp(value)
        if why:
            problems.append(f"check {kind} ({name}): {why}")
        else:
            ok.append(f"{kind} ok: {name}")
    return problems, ok


def preflight(cfg: Config, run_checks_too: bool = True) -> tuple[int, list[str], dict[str, str]]:
    """(rc, lines, env). rc 0 ok, 2 refused. Lines are already redacted."""
    root, env_rel = cfg.root, cfg["env_file"]
    env_path = root / env_rel
    problems: list[str] = []

    if not env_path.is_file():
        return 2, [f"smoke_preflight: refused — no {env_rel}. Copy {cfg['env_example']} to it and fill in the values "
                   "(your human partner does this: the values are secrets)"], {}
    env = envfile.load(env_path)
    red = redactor(cfg, env)
    if util.is_tracked(root, env_rel):
        problems.append(f"{env_rel} is tracked by git — remove it from the index (git rm --cached) and revoke "
                        "every secret in it: it is in the history")
    elif not util.is_ignored(root, env_rel):
        problems.append(f"{env_rel} is not in .gitignore — the next `git add -A` would commit the secrets")

    required = envfile.names(root / cfg["env_example"])
    if not (root / cfg["env_example"]).is_file():
        problems.append(f"no {cfg['env_example']} — it lists the variable names the scenarios need")
    missing = [n for n in required if not env.get(n)]
    if missing:
        problems.append(f"no value in {env_rel} for: {', '.join(missing)}")

    allowed = {h.lower() for h in cfg["allowed_hosts"]}
    targets = [(name, v) for name, v in env.items()] + [("telegram_api", cfg["telegram_api"])]
    if not any(c["type"] == "telegram_bot" for c in cfg["checks"]):
        targets.pop()
    for name, value in targets:
        hp = host_port(value)
        if hp and hp[0].lower() not in allowed:
            problems.append(f"{name} points at {hp[0]}, which is not in allowed_hosts ({', '.join(sorted(allowed))}) — "
                            "smoke runs only against staging; add the host to smoke.yaml if it is staging")

    for prod_rel in cfg["prod_env_files"]:
        prod = envfile.load(root / prod_rel)
        by_value = {v: k for k, v in prod.items() if len(v) >= PROD_MIN_LEN}
        for name, value in env.items():
            if name in cfg["public_env"] or value not in by_value:
                continue
            problems.append(f"{name} has the same value as {by_value[value]} in {prod_rel} (production) — "
                            "smoke must use a test bot, a test account and a throwaway database")

    if problems:
        return 2, [red(l) for l in ["smoke_preflight: refused:"] + [f"  - {p}" for p in problems]], env
    lines = [f"smoke_preflight: {env_rel} has all {len(required)} variable(s); addresses within allowed_hosts"]
    if run_checks_too:
        bad, ok = run_checks(cfg, env)
        lines += [f"  {l}" for l in ok]
        if bad:
            return 2, [red(l) for l in lines + ["smoke_preflight: refused — the environment is not reachable:"]
                       + [f"  - {p}" for p in bad]], env
    lines.append("smoke_preflight: ok")
    return 0, [red(l) for l in lines], env
