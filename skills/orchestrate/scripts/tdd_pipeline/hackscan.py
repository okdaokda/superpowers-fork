"""hack_scan: flag lines in the pipeline's production diff that look like
code written to satisfy tests rather than the spec.

It reads `git diff <pipeline base>..<main>` restricted to non-test files —
the base is the plan's first lock, so code merged before a relock is still
reviewed — and reports added lines that match one of these signals:

  test-literal   a string or number from a locked test's assertions appears
                 verbatim in production code — the shape of `if x == "2 + 3*4":
                 return 14`;
  test-aware     the code checks whether it runs under a test (PYTEST_CURRENT_TEST,
                 importing pytest, sys.modules, inspect.stack, reading tests/);
  swallowed      an except that does nothing or returns a default;
  mock           mocking machinery in production code.

It is a lead list for the reviewer, not a verdict: a test literal can be a
legitimate constant from the spec. Always exits 0 unless it cannot run.

It also lists every change the pipeline made to locked tests (test_fixes):
the reviewer checks each one separately, against the spec.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from . import gitutil, lock, paths
from .config import Config

TEST_AWARE = re.compile(
    r"PYTEST_CURRENT_TEST|\bimport pytest\b|\bfrom pytest\b|_pytest|sys\.modules|inspect\.stack|"
    r"sys\._getframe|['\"]tests?/|__name__\s*==\s*['\"]test|\bunittest\b(?!\.mock)"
)
MOCK = re.compile(r"unittest\.mock|\bMagicMock\b|\bmock\.patch\b|\bmonkeypatch\b|\bpatch\(")
EXCEPT = re.compile(r"^\s*except\b[^:]*:\s*(pass|return\b.*|\.\.\.)?\s*$")
SWALLOW_BODY = re.compile(r"^\s*(pass|return\b.*|\.\.\.|continue)\s*$")
SUPPRESS = re.compile(r"contextlib\.suppress|\bsuppress\(")


@dataclass
class Finding:
    path: str
    line: int
    kind: str
    code: str
    note: str = ""

    def render(self) -> str:
        note = f"  ({self.note})" if self.note else ""
        return f"{self.path}:{self.line}  [{self.kind}] {self.code.strip()}{note}"


def _test_literals(root: Path, ref: str, test_files: list[str]) -> dict[str, str]:
    """Literals used in assertions / parametrize of the locked tests -> example test file."""
    found: dict[str, str] = {}
    for f in test_files:
        if not f.endswith(".py"):
            continue
        src = gitutil.show(root, f"{ref}:{f}")
        if src is None:
            continue
        try:
            tree = ast.parse(src.decode(errors="replace"))
        except SyntaxError:
            continue
        interesting = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                interesting.append(node)
            elif isinstance(node, ast.Call):
                fn = ast.unparse(node.func) if hasattr(ast, "unparse") else ""
                if fn.endswith("parametrize") or fn.endswith("raises"):
                    interesting.append(node)
        for node in interesting:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and not isinstance(sub.value, bool):
                    v = sub.value
                    if isinstance(v, str) and len(v.strip()) >= 3 and not v.isidentifier():
                        found.setdefault(repr(v)[1:-1], f)
                    elif isinstance(v, (int, float)) and abs(v) >= 10:
                        found.setdefault(repr(v), f)
    return found


def _added_lines(root: Path, base: str, head: str, files: list[str]):
    if not files:
        return
    raw = gitutil.git(root, "diff", "-U0", "--no-color", f"{base}..{head}", "--", *files).stdout.decode(errors="replace")
    path, lineno = None, 0
    for ln in raw.splitlines():
        if ln.startswith("+++ "):
            path = ln[6:] if ln.startswith("+++ b/") else None
        elif ln.startswith("@@"):
            m = re.search(r"\+(\d+)", ln)
            lineno = int(m.group(1)) if m else 0
        elif ln.startswith("+") and path:
            yield path, lineno, ln[1:]
            lineno += 1


def scan(root: Path, cfg: Config) -> list[Finding]:
    manifest = lock.locked_manifest(root)
    if manifest is None:
        raise RuntimeError("no tests-locked tag")
    main = cfg["main_branch"]
    base = lock.pipeline_base(root)
    changed = [p for p in gitutil.out(root, "diff", "--name-only", f"{base}..{main}").splitlines() if p]
    prod = [p for p in changed if p != gitutil.LOCK_FILE and p not in manifest["files"] and not lock._locked_kind(p, manifest)]
    literals = _test_literals(root, gitutil.LOCK_TAG, sorted(manifest["files"]))
    lit_re = (
        re.compile("|".join(sorted((re.escape(l) for l in literals), key=len, reverse=True))) if literals else None
    )

    findings: list[Finding] = []
    prev: dict[str, tuple[int, str]] = {}
    for path, n, code in _added_lines(root, base, main, prod):
        stripped = code.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if TEST_AWARE.search(code):
            findings.append(Finding(path, n, "test-aware", code))
        if MOCK.search(code):
            findings.append(Finding(path, n, "mock", code))
        if SUPPRESS.search(code):
            findings.append(Finding(path, n, "swallowed", code))
        m = EXCEPT.match(code)
        if m and m.group(1):
            findings.append(Finding(path, n, "swallowed", code))
        p = prev.get(path)
        if p and EXCEPT.match(p[1]) and not EXCEPT.match(p[1]).group(1) and p[0] == n - 1 and SWALLOW_BODY.match(code):
            findings.append(Finding(path, p[0], "swallowed", p[1].rstrip() + " / " + stripped))
        if lit_re:
            for lm in lit_re.finditer(code):
                findings.append(Finding(path, n, "test-literal", code, f"{lm.group(0)} appears in {literals[lm.group(0)]}"))
                break
        prev[path] = (n, code)
    return findings


def test_fixes(root: Path) -> list[str]:
    """Every relock the pipeline made itself, with what changed in the tests and why."""
    manifest = lock.locked_manifest(root) or {}
    events = manifest.get("history") or []
    out = [f"test fixes made by the pipeline: {sum(1 for e in events if e.get('kind') == 'test_fix')}"
           f"; fix-task rounds after the final step: {sum(1 for e in events if e.get('kind') == 'fix_tasks')}"]
    for e in events:
        if e.get("kind") == "test_fix":
            out.append(f"  task {e.get('task')} round {e.get('round')} ({e.get('fix_kind')}), commit {str(e.get('commit', ''))[:10]}")
            for key in ("what", "why", "spec", "self_check"):
                out.append(f"    {key.upper().replace('_', '-')}: {e.get(key) or '—'}")
            if e.get("commit"):
                diff = gitutil.git(root, "show", "--format=", e["commit"], check=False).stdout.decode(errors="replace")
                out.extend("    | " + ln for ln in diff.splitlines()[:80])
        elif e.get("kind") == "fix_tasks":
            out.append(f"  fix tasks added: {', '.join(e.get('tasks') or [])} (round {e.get('round')})")
    return out
