"""pipeline_init: prepare a project for the TDD pipeline.

Idempotent; each step reports what it did or why it kept what was there:
  1. pipeline.yaml from the example (kept if present);
  2. .pipeline/bin/guard_hook copied from the plugin;
  3. the PreToolUse hook merged into .claude/settings.json (other keys kept);
  4. .gitignore lines for worktrees and the pipeline's run artifacts;
  5. .pipeline/test-lessons.md with its first lesson (kept if present);
  6. a commit of the hook, settings, .gitignore and lessons — and only those paths.

The commit matters: worker worktrees are git checkouts, so anything left
uncommitted (or ignored) is simply absent there. A hook whose script is
missing fails as "not found", which Claude Code treats as a non-blocking
error — the edit it should have stopped would go through silently.
pipeline.yaml stays uncommitted on purpose: it is for review first, and
lock_tests commits it with the tests.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from . import config as config_mod
from . import lessons

LOCK_TAG_NAME = "tests-locked"
HOOK_REL = ".pipeline/bin/guard_hook"
SETTINGS_REL = ".claude/settings.json"
HOOK_MATCHER = "Edit|Write|MultiEdit|NotebookEdit"
# Relative to the project root on purpose: workers start in their worktree's
# root, and a plugin path would point every worktree at the same script.
# The existence check makes a missing script block instead of fail open.
HOOK_COMMAND = (
    '[ "${TDD_PIPELINE_WORKER:-}" = 1 ] || exit 0; '
    f"[ -f {HOOK_REL} ] || {{ echo 'tdd-pipeline guard: {HOOK_REL} is missing; worker edits blocked' >&2; exit 2; }}; "
    f"exec python3 {HOOK_REL}"
)
# Claude Code deny rules against removing or moving the lock tag. A cheap extra
# layer only: deny rules match command text, so `git -C . tag -d …` or
# `bash -c '…'` get past them (Claude Code's docs say so plainly). What
# actually catches a moved tag is the orchestrator pinning its commit at start.
# A `*` matches any text, spaces included, so "-d" also covers --delete and
# "-f" --force, in either argument order.
TAG_DENY_RULES = [
    "Bash(git tag *-d*tests-locked*)",
    "Bash(git tag *tests-locked*-d*)",
    "Bash(git tag *-f*tests-locked*)",
    "Bash(git tag *tests-locked*-f*)",
    "Bash(git push *-d*tests-locked*)",
    "Bash(git push *tests-locked*-d*)",
    "Bash(git push *-f*tests-locked*)",
    "Bash(git push *:*tests-locked*)",
    "Bash(git update-ref *tests-locked*)",
    # approve_commit's record: a person approves, not the session.
    "Bash(git tag *tests-approved*)",
    "Bash(git update-ref *tests-approved*)",
]
IGNORE_LINES = [
    ".worktrees/",
    ".pipeline/logs/",
    ".pipeline/report.json",
    ".pipeline/worker-settings.json",
    "__pycache__/",
    ".pytest_cache/",
]

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
HOOK_SOURCE = SCRIPTS_DIR / "guard_hook"
EXAMPLE_CONFIG = SCRIPTS_DIR.parent / "pipeline.example.yaml"


class InitError(RuntimeError):
    pass


def _git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=check)


def _is_ignored(root: Path, rel: str) -> bool:
    return _git(root, "check-ignore", "-q", "--no-index", rel, check=False).returncode == 0


def _hook_present(settings: dict) -> bool:
    for entry in (settings.get("hooks") or {}).get("PreToolUse") or []:
        for h in entry.get("hooks") or []:
            if HOOK_REL in str(h.get("command", "")):
                return True
    return False


def _pick_test_cmd(root: Path) -> str:
    if (root / ".venv" / "bin" / "python").exists():
        return "{root}/.venv/bin/python -m pytest -q {tests}"
    return config_mod.DEFAULTS["test_cmd"]


def run(root: Path) -> list[str]:
    report: list[str] = []

    if _git(root, "cat-file", "-e", "HEAD:.tests.lock", check=False).returncode == 0:
        raise InitError("tests are already locked here (.tests.lock in HEAD); pipeline_init only runs before the lock")
    if _is_ignored(root, SETTINGS_REL):
        raise InitError(
            f"{SETTINGS_REL} is git-ignored, so worker worktrees would not get the guard hook. "
            "Un-ignore it (it is the shared, committed settings file) and run pipeline_init again."
        )
    if _is_ignored(root, HOOK_REL):
        raise InitError(f"{HOOK_REL} is git-ignored; un-ignore .pipeline/bin/ so the hook reaches worker worktrees")

    # 1. pipeline.yaml
    cfg_path = root / config_mod.CONFIG_NAME
    if cfg_path.exists():
        config_mod.parse(cfg_path.read_text(encoding="utf-8"))  # fail early on a broken file
        report.append(f"kept      {config_mod.CONFIG_NAME} (already present)")
    else:
        text = EXAMPLE_CONFIG.read_text(encoding="utf-8")
        default_line = f'test_cmd: "{config_mod.DEFAULTS["test_cmd"]}"'
        chosen = _pick_test_cmd(root)
        if chosen != config_mod.DEFAULTS["test_cmd"]:
            assert default_line in text
            text = text.replace(default_line, f'test_cmd: "{chosen}"', 1)
        cfg_path.write_text(text, encoding="utf-8")
        report.append(f"created   {config_mod.CONFIG_NAME} (test_cmd: {chosen}) — review it before lock_tests")

    # 2. guard_hook
    hook_dst = root / HOOK_REL
    if hook_dst.exists() and hook_dst.read_bytes() == HOOK_SOURCE.read_bytes():
        report.append(f"kept      {HOOK_REL} (up to date)")
    else:
        verb = "updated" if hook_dst.exists() else "created"
        hook_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HOOK_SOURCE, hook_dst)
        hook_dst.chmod(0o755)
        report.append(f"{verb:<9} {HOOK_REL}")

    # 3. .claude/settings.json
    settings_path = root / SETTINGS_REL
    settings: dict = {}
    if settings_path.exists():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError as e:
            raise InitError(f"{SETTINGS_REL} is not valid JSON ({e}); fix it and rerun") from e
        if not isinstance(settings, dict):
            raise InitError(f"{SETTINGS_REL} must be a JSON object")
    changes = []
    if not _hook_present(settings):
        hooks = settings.setdefault("hooks", {})
        hooks.setdefault("PreToolUse", []).append(
            {"matcher": HOOK_MATCHER, "hooks": [{"type": "command", "command": HOOK_COMMAND}]}
        )
        changes.append("PreToolUse guard hook")
    perms = settings.setdefault("permissions", {})
    deny = perms.setdefault("deny", [])
    if not isinstance(deny, list):
        raise InitError(f"{SETTINGS_REL}: permissions.deny must be a list")
    new_rules = [r for r in TAG_DENY_RULES if r not in deny]
    if new_rules:
        deny.extend(new_rules)
        changes.append(f"{len(new_rules)} deny rules for the {LOCK_TAG_NAME} tag")
    if changes:
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        report.append(f"updated   {SETTINGS_REL} (+ {', '.join(changes)})")
    else:
        report.append(f"kept      {SETTINGS_REL} (guard hook and deny rules present)")

    # 4. .gitignore
    gi_path = root / ".gitignore"
    existing = gi_path.read_text(encoding="utf-8").splitlines() if gi_path.exists() else []
    missing = [line for line in IGNORE_LINES if line not in existing]
    if missing:
        text = gi_path.read_text(encoding="utf-8") if gi_path.exists() else ""
        if text and not text.endswith("\n"):
            text += "\n"
        text += "\n# tdd-pipeline\n" + "\n".join(missing) + "\n"
        gi_path.write_text(text, encoding="utf-8")
        report.append(f"updated   .gitignore (+ {', '.join(missing)})")
    else:
        report.append("kept      .gitignore (entries present)")

    # 5. test lessons
    if lessons.ensure(root):
        report.append(f"created   {lessons.LESSONS_REL} (first lesson: ORM objects read after a session reset)")
    else:
        report.append(f"kept      {lessons.LESSONS_REL} (already present)")

    # 6. commit exactly these paths, whatever else is staged or dirty
    paths = [HOOK_REL, SETTINGS_REL, ".gitignore", lessons.LESSONS_REL]
    _git(root, "add", "--", *paths)
    if _git(root, "diff", "--cached", "--quiet", "--", *paths, check=False).returncode == 0:
        report.append("commit    nothing to commit")
    else:
        res = _git(
            root, "commit", "-q", "-m",
            "Add: TDD pipeline guard hook, its settings entry, ignores and test lessons (pipeline_init)",
            "--", *paths, check=False,
        )
        if res.returncode != 0:
            raise InitError(f"git commit failed: {res.stderr.strip() or res.stdout.strip()}")
        sha = _git(root, "rev-parse", "--short", "HEAD").stdout.strip()
        report.append(f"commit    {sha} ({', '.join(paths)})")
    return report
