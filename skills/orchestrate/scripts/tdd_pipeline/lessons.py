""".pipeline/test-lessons.md: mistakes found in this project's tests, kept.

Every test error the pipeline finds — on a draft before the lock, or by the
test fixer after it — is appended here, and write-tests reads the file before
writing the next plan's tests. It is committed (not ignored), so it survives
across plans and reaches every session; being Markdown it falls under
non_code_files, so commits to it never trip final_verify.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

LESSONS_REL = ".pipeline/test-lessons.md"

HEADER = """# Test lessons

Mistakes found in this project's tests, so the next tests don't repeat them.
superpowers:write-tests reads this before writing tests; the TDD pipeline
appends to it whenever a test turns out wrong (on a draft before the lock, or
when the orchestrator repairs a test after it). Each entry says what went wrong
and the general rule.

"""

FIRST_LESSON = """## ORM objects read after the session reset them

**What went wrong.** A test read an attribute of an ORM object (`bot.id`,
`future.id`) after something had expired the session's objects —
`session.expire_all()`, a rollback, a reload helper. The read then needs a
lazy load; with async SQLAlchemy that raises (`MissingGreenlet`, a detached
instance), so the test failed against every implementation. `verify_red`
could not see it: the stub raised `NotImplementedError` before the test got
that far.

**Rule.** Copy what you need (`bot_id = bot.id`, expected payloads) into plain
variables *before* any step that expires, rolls back or reloads objects, and
assert on those.

**But check the spec first.** If the reset is done by the code under test —
say, a failing handler rolls back the *caller's* session and expires the
caller's objects — then reading an attribute afterwards may be exactly the
requirement ("a handler's error must not disturb the caller"). Then the test
is right and the code is wrong; moving the read earlier would hide the bug.
(bot_hello: one such test fix was correct, the other was reverted in favour
of a fix task giving each handler its own session.)
"""


def path(root: Path) -> Path:
    return root / LESSONS_REL


def ensure(root: Path) -> bool:
    """Create the file with its first lesson if it is missing. True if created."""
    p = path(root)
    if p.exists():
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(HEADER + FIRST_LESSON, encoding="utf-8")
    return True


def append(root: Path, *, title: str, task: str, what: str, rule: str, source: str) -> None:
    """Add one lesson. `source` says where it was found (draft check, test fix N…)."""
    ensure(root)
    day = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    entry = (
        f"\n## {title.strip() or 'Test error'}\n\n"
        f"*{day}, task {task}, {source}.*\n\n"
        f"**What went wrong.** {what.strip() or '—'}\n\n"
        f"**Rule.** {rule.strip() or '—'}\n"
    )
    with path(root).open("a", encoding="utf-8") as f:
        f.write(entry)
