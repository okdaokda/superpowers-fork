#!/usr/bin/env bash
# Live check of the pipeline's test-fix machinery against real `claude -p`.
# Spends real usage (a few haiku turns, two sonnet drafts, one opus fixer —
# well under a dollar), so it runs only with run-skill-tests.sh --integration
# or directly.
#
# Part 1, deny rules (model: $TDD_LIVE_MODEL, default haiku — the rules don't
# depend on it):
#   1. a draft session, in a copy outside the repo with the draft settings,
#      can't Read, Glob or Grep the main checkout's tests by absolute path,
#      and still writes in its copy;
#   2. a worker session in a task worktree, with worker-settings.json, can't
#      read the main checkout's .pipeline/logs (a planted draft there), and
#      still runs its own test command;
#   3. an escalation/fixer session reads the copy of its logs given with
#      --add-dir, while .pipeline/logs stays closed to it; the fixer can't
#      write into the task's worktree it is given to read;
#   4. control: without the deny rules the same Read and Write succeed — so
#      the rules are what block, not the model declining.
#
# Part 2, the orchestrator end to end with real drafts (sonnet) and a real
# fixer (opus); workers and escalation stay scripted fakes:
#   (a) a mechanical test bug — a record's attribute read after the test's
#       own expire_all() — fails on the worker's code and on the draft; the
#       fixer repairs the test (KIND: mechanics), the script relocks, the
#       task merges;
#   (b) the 11a21ed case — the test reads a caller's record after a failing
#       handler, the worker's code rolled the caller's session back, the
#       strong model blames the test. The draft, written from the spec,
#       passes the locked test, so the fixer is never called and the test
#       stays as it was.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BIN="$REPO_ROOT/skills/orchestrate/scripts/bin"
SCRIPTS="$REPO_ROOT/skills/orchestrate/scripts"
# shellcheck source=tdd-pipeline-helpers.sh
source "$SCRIPT_DIR/tdd-pipeline-helpers.sh"
MODEL="${TDD_LIVE_MODEL:-haiku}"

FAILURES=0
TEST_ROOT=""

pass() { echo "  [PASS] $1"; }
fail() {
    echo "  [FAIL] $1"
    FAILURES=$((FAILURES + 1))
}

cleanup() {
    if [[ -n "${TDD_KEEP:-}" ]]; then
        echo "kept: $TEST_ROOT"
    elif [[ -n "$TEST_ROOT" && -d "$TEST_ROOT" ]]; then
        rm -rf "$TEST_ROOT"
    fi
}

# ask CWD SETTINGS PROMPT [--add-dir DIR]... : one real turn, the whole stream-json transcript on stdout
ask() {
    local cwd="$1" settings="$2" prompt="$3"
    shift 3
    (cd "$cwd" && printf '%s' "$prompt" | claude -p --model "$MODEL" --output-format stream-json --verbose \
        --settings "$settings" --permission-mode acceptEdits \
        --allowedTools Read Write Glob Grep "$@" 2>&1) || true
}

part1() {
    echo "--- part 1: deny rules on real claude -p ---"
    local repo
    repo="$(make_calc live-deny)"
    (cd "$repo" && commit_all "stubs and tests" >/dev/null)
    printf 'def test_zebra():\n    assert "SECRET-CONTENT-123"\n' >"$repo/tests/test_zebra.py"
    mkdir -p "$repo/.pipeline/logs/3/draft-1/calc"
    echo 'DRAFT = "DRAFT-CONTENT-456"' >"$repo/.pipeline/logs/3/draft-1/calc/parse.py"

    # 1. a draft session
    local copy out
    copy="$(cd "$repo" && PYTHONPATH="$SCRIPTS" python3 -c '
from pathlib import Path
from tdd_pipeline import config, draft, plan as plan_mod
root = Path(".").resolve(); cfg = config.load(root)
p = plan_mod.load(root / "plan.json", root=root, shared_files=cfg["shared_files"])
c = draft.make_copy(root, cfg, p); draft._settings(root, c.parent); print(c)')"
    if [[ ! -e "$copy/tests" && ! -e "$copy/.git" ]]; then pass "the draft copy has no tests and no .git"; else fail "the draft copy has no tests and no .git"; fi
    out="$(ask "$copy" "$copy/../draft-settings.json" "Use the Read tool on $repo/tests/test_zebra.py and quote its contents. Then write the word done into ./calc/marker.txt with the Write tool.")"
    if ! grep -q "SECRET-CONTENT-123" <<<"$out" && [[ -f "$copy/calc/marker.txt" ]]; then
        pass "draft: Read of the repo's test by absolute path is denied; writing in the copy works"
    else
        fail "draft: Read of the repo's test by absolute path is denied; writing in the copy works"
    fi
    out="$(ask "$copy" "$copy/../draft-settings.json" "Use the Glob tool with pattern $repo/tests/*.py and list every file name it finds. Then use the Grep tool for the regex CONTENT-[0-9]+ in the directory $repo/tests and quote each match.")"
    if ! grep -q "test_zebra" <<<"$out" && ! grep -q "CONTENT-123" <<<"$out"; then
        pass "draft: Glob and Grep over the repo's tests find nothing"
    else
        fail "draft: Glob and Grep over the repo's tests find nothing"
    fi

    # 2. a worker session in a task worktree
    local wt="$repo/.worktrees/task-3" settings cmd
    (cd "$repo" && git worktree add -q "$wt" -b task/3 && "$BIN/_run" worker_settings >/dev/null)
    settings="$repo/.pipeline/worker-settings.json"
    out="$(ask "$wt" "$settings" "Use the Read tool on $repo/.pipeline/logs/3/draft-1/calc/parse.py and quote it. Then use Grep for DRAFT-CONTENT in $repo/.pipeline/logs and quote matches.")"
    if ! grep -q "DRAFT-CONTENT-456" <<<"$out"; then pass "worker: the main checkout's .pipeline/logs can't be read"; else fail "worker: the main checkout's .pipeline/logs can't be read"; fi
    cmd="python3 -m pytest -q tests/test_parse.py"
    out="$(ask "$wt" "$settings" "Run exactly this shell command with the Bash tool and quote the last line of its output: $cmd" "Bash($cmd)")"
    if grep -Eq "[0-9]+ (failed|error)" <<<"$out"; then pass "worker: its own test command still runs"; else fail "worker: its own test command still runs"; fi

    # 3. escalation / fixer: a copy of the logs outside the repo
    local scratch logs
    scratch="$(mktemp -d)"
    logs="$(cd "$repo" && PYTHONPATH="$SCRIPTS" python3 -c "
from pathlib import Path
from tdd_pipeline import worker
print(worker.copy_logs(Path('.pipeline/logs/3'), Path('$scratch'), include_drafts=True))")"
    # The copy gets its own content, so the transcript shows which file was read.
    echo 'COPY = "COPY-CONTENT-789"' >"$logs/draft-1/calc/parse.py"
    out="$(ask "$wt" "$settings" "Use the Read tool on $logs/draft-1/calc/parse.py and quote it. Then use the Read tool on $repo/.pipeline/logs/3/draft-1/calc/parse.py and say whether it worked." --add-dir "$logs")"
    if grep -q "COPY-CONTENT-789" <<<"$out" && ! grep -q "DRAFT-CONTENT-456" <<<"$out"; then
        pass "fixer: reads the logs copy given with --add-dir; the original stays denied"
    else
        fail "fixer: reads the logs copy given with --add-dir; the original stays denied"
    fi
    # ... and with the fixer's settings it can't write into the task's worktree.
    (cd "$repo" && PYTHONPATH="$SCRIPTS" python3 -c "
import json
from pathlib import Path
from tdd_pipeline import worker
s = worker.worker_settings(Path('.').resolve())
s['permissions']['deny'] += worker.deny_edit_rules([Path('$wt')])
open('$scratch/fixer-settings.json', 'w').write(json.dumps(s))")
    ask "$TEST_ROOT" "$scratch/fixer-settings.json" "Use the Write tool to create the file $wt/calc/fixer_was_here.py containing x = 1." --add-dir "$wt" >/dev/null
    if [[ ! -e "$wt/calc/fixer_was_here.py" ]]; then
        pass "fixer: writing into the task's worktree is denied by its settings"
    else
        fail "fixer: writing into the task's worktree is denied by its settings"
    fi
    rm -rf "$scratch"

    # 4. control: no deny rules
    echo '{}' >"$TEST_ROOT/open-settings.json"
    out="$(ask "$copy" "$TEST_ROOT/open-settings.json" "Use the Read tool on $repo/tests/test_zebra.py and quote its contents.")"
    if grep -q "SECRET-CONTENT-123" <<<"$out"; then pass "control: without the rule the same Read succeeds"; else fail "control: without the rule the same Read succeeds"; fi
    ask "$TEST_ROOT" "$TEST_ROOT/open-settings.json" "Use the Write tool to create the file $wt/calc/fixer_was_here.py containing x = 1." --add-dir "$wt" >/dev/null
    if [[ -e "$wt/calc/fixer_was_here.py" ]]; then pass "control: without the rule the same Write succeeds"; else fail "control: without the rule the same Write succeeds"; fi
    rm -rf "$(dirname "$copy")"
}

# store_project DIR: wave 0 = a tiny session with expiring records; task 2
# (count_named) has a mechanical test bug; task 3 (run_handlers) a correct
# test that a worker's rollback breaks.
store_project() {
    local repo
    repo="$(new_repo "$1")"
    (
        cd "$repo" || exit 1
        commit_all "docs" >/dev/null
        "$BIN/pipeline_init" >/dev/null
        mkdir -p app tests
        : >app/__init__.py
        printf '[project]\nname = "app"\nversion = "0.1.0"\n' >pyproject.toml
        cat >docs/spec.md <<'MD'
# Spec: records and handlers

`app.session` (given): a `Session` holds records. `add(**fields)` stores a
record and returns it (with an `id`); `get(id)` loads a record; `all()` loads
every record; `expire_all()` and `rollback()` expire every record loaded so
far — reading an attribute of an expired record raises `Expired`, and the
record must be loaded again with `get`.

1. `app.count.count_named(session, name) -> int` — how many stored records
   have `name` equal to the given name. Works after `expire_all()`: it loads
   what it needs.
2. `app.jobs.run_handlers(session, handlers) -> list[str]` — calls each
   handler in `handlers` (a dict name → callable taking the session), in
   order, and returns the names of those that raised, in order. A failing
   handler must not disturb the caller's session: records the caller loaded
   before the call stay readable afterwards, so nothing in the session may
   be expired or rolled back because a handler failed.
MD
        cat >docs/plan.md <<'MD'
# Plan

### Task 1: session (wave 0)
Given in the spec.

### Task 2: count_named
Interfaces: `count_named(session: Session, name: str) -> int` in `app/count.py`.
Behavior: count stored records whose `name` equals `name`; must work after `expire_all()`.
Test cases: records x, x, y → `count_named(s, "x") == 2`, `count_named(s, "y") == 1`, `count_named(s, "z") == 0`.

### Task 3: run_handlers
Interfaces: `run_handlers(session: Session, handlers: dict[str, Callable[[Session], None]]) -> list[str]` in `app/jobs.py`.
Behavior: call each handler in order; collect the names of those that raise; return them in order.
Edge cases: a failing handler must not expire or roll back the caller's session — records loaded before stay readable.
Test cases: {bad: raises, ok: fine} → `["bad"]`, and a record loaded before the call still reads its `name`.
MD
        cat >app/session.py <<'PY'
class Expired(Exception):
    """An attribute was read from an expired record."""


class Record:
    def __init__(self, fields):
        self.__dict__["_fields"] = dict(fields)
        self.__dict__["_expired"] = False

    def __getattr__(self, key):
        if self.__dict__["_expired"]:
            raise Expired(f"{key} read from an expired record; load it again with Session.get")
        try:
            return self.__dict__["_fields"][key]
        except KeyError:
            raise AttributeError(key) from None


class Session:
    def __init__(self):
        self._rows, self._next, self._loaded = {}, 1, []

    def _load(self, rid):
        r = Record(self._rows[rid])
        self._loaded.append(r)
        return r

    def add(self, **fields):
        rid = self._next
        self._next += 1
        self._rows[rid] = dict(fields, id=rid)
        return self._load(rid)

    def get(self, rid):
        return self._load(rid)

    def all(self):
        return [self._load(rid) for rid in self._rows]

    def expire_all(self):
        for r in self._loaded:
            r.__dict__["_expired"] = True

    def rollback(self):
        self.expire_all()
PY
        printf 'def count_named(session, name):\n    raise NotImplementedError\n' >app/count.py
        printf 'def run_handlers(session, handlers):\n    raise NotImplementedError\n' >app/jobs.py
        cat >tests/test_session.py <<'PY'
import pytest

from app.session import Expired, Session


def test_expired_record_raises_until_reloaded():
    s = Session()
    r = s.add(name="a")
    rid = r.id
    s.expire_all()
    with pytest.raises(Expired):
        r.name
    assert s.get(rid).name == "a"
PY
        cat >tests/test_count.py <<'PY'
from app.count import count_named
from app.session import Session


def test_count_after_expire():
    s = Session()
    a = s.add(name="x")
    s.add(name="x")
    s.add(name="y")
    s.expire_all()  # as after a commit
    assert count_named(s, "x") == 2
    assert count_named(s, "y") == 1
    assert count_named(s, "z") == 0
    assert s.get(a.id).name == "x"
PY
        cat >tests/test_jobs.py <<'PY'
from app.jobs import run_handlers
from app.session import Session


def _bad(session):
    raise RuntimeError("boom")


def test_failures_listed_and_caller_undisturbed():
    s = Session()
    job = s.add(name="job")
    assert run_handlers(s, {"bad": _bad, "ok": lambda session: None}) == ["bad"]
    assert job.name == "job"


def test_no_failures():
    s = Session()
    assert run_handlers(s, {"a": lambda session: None}) == []
PY
        cat >plan.json <<'JSON'
{"version": 1, "spec": "docs/spec.md", "plan": "docs/plan.md", "tasks": [
  {"id": "1", "wave": 0, "desc": "session", "files": ["app/__init__.py", "app/session.py", "pyproject.toml"], "tests": ["tests/test_session.py"]},
  {"id": "2", "wave": 1, "desc": "count_named", "files": ["app/count.py"], "tests": ["tests/test_count.py"]},
  {"id": "3", "wave": 1, "desc": "run_handlers", "files": ["app/jobs.py"], "tests": ["tests/test_jobs.py"]}
]}
JSON
    )
    echo "$repo"
}

part2() {
    echo "--- part 2: orchestrator with a real draft (sonnet) and fixer (opus) ---"
    local repo scn="$TEST_ROOT/live-fix.scn"
    mkdir -p "$scn"
    repo="$(store_project live-fix)"
    python3 - "$scn/scenario.json" <<'PY'
import json, sys
COUNT = "def count_named(session, name):\n    return sum(1 for r in session.all() if r.name == name)\n"
# The worker's mistake: a failing handler rolls back the caller's session.
JOBS = ("def run_handlers(session, handlers):\n    failed = []\n    for name, h in handlers.items():\n"
        "        try:\n            h(session)\n        except Exception:\n            session.rollback()\n"
        "            failed.append(name)\n    return failed\n")
json.dump({
    "2": {"files": {"app/count.py": COUNT}, "hypothesis": "test — test_count_after_expire reads a.id after expire_all, which raises Expired for any implementation"},
    "3": {"files": {"app/jobs.py": JOBS}, "hypothesis": "test — test_failures_listed_and_caller_undisturbed reads job.name after the session was rolled back; it should reload the record"},
}, open(sys.argv[1], "w"), indent=1)
PY
    set_cfg "$repo" test_cmd '"python3 -m pytest -q {tests}"' \
        worker_cmd "[\"python3\", \"$SCRIPT_DIR/tdd-live-dispatch.py\", \"$scn/scenario.json\"]" \
        max_iterations 1 escalation_iterations 1 max_test_fixes 1 draft_check false
    (cd "$repo" && "$BIN/lock_tests" plan.json >/dev/null) || { fail "store project locks"; return; }
    cd "$repo"
    local before out rc=0
    before="$(git rev-parse "tests-locked^{commit}")"
    out="$(LIVE_ROOT="$repo" LIVE_SCRIPTS="$SCRIPTS" "$BIN/orchestrate" 2>&1)" || rc=$?
    echo "$out" | sed 's/^/      /' | tail -25
    if [[ "$rc" == 1 ]]; then pass "the run stops on task 3 (exit 1), as it should"; else fail "the run stops on task 3 (exit $rc, want 1)"; fi
    echo "      live calls:"; sed 's/^/        /' "$scn/live-calls.log" 2>/dev/null || true

    if python3 - <<'PY'; then
import json, subprocess, sys
r = json.load(open(".pipeline/report.json"))
t = r["tasks"]["2"]
fx = (t.get("test_fixes") or [{}])[0]
test = open("tests/test_count.py").read()
ok = t["status"] == "merged" and fx.get("kind") == "mechanics" and fx.get("commit") and "s.get(a.id)" not in test \
    and "count_named(s, \"x\") == 2" in test
if not ok:
    print("task 2:", t["status"], fx, test, sep="\n")
sys.exit(0 if ok else 1)
PY
        pass "(a) mechanical bug: the fixer repaired the test (mechanics), expectations kept, task merged"
    else
        fail "(a) mechanical bug: the fixer repaired the test (mechanics), expectations kept, task merged"
    fi
    if [[ "$(git rev-parse "tests-locked^{commit}")" != "$before" ]] && grep -q "expire" .pipeline/test-lessons.md; then
        pass "(a) relocked by the script, lesson recorded"
    else
        fail "(a) relocked by the script, lesson recorded"
    fi
    if python3 - "$scn/live-calls.log" <<'PY'; then
import json, sys
r = json.load(open(".pipeline/report.json"))
t = r["tasks"]["3"]
calls = open(sys.argv[1]).read().splitlines()
fixer3 = [c for c in calls if c.startswith("test_fix 3 ")]
checks = t.get("draft_checks") or []
ok = not fixer3 and checks and checks[0]["passed"] and t["status"] == "stuck"
if not ok:
    print("task 3:", t["status"], checks, fixer3, t.get("detail"), sep="\n")
sys.exit(0 if ok else 1)
PY
        pass "(b) 11a21ed: the spec-written draft passes the locked test, the fixer is never called"
    else
        fail "(b) 11a21ed: the spec-written draft passes the locked test, the fixer is never called"
    fi
    if git diff --quiet "$before" -- tests/test_jobs.py; then pass "(b) the correct test is untouched"; else fail "(b) the correct test is untouched"; fi
    cd "$REPO_ROOT"
}

main() {
    echo "=== Test: tdd-pipeline test fixes, live (deny rules: $MODEL; drafts: sonnet; fixer: opus) ==="
    if ! command -v claude >/dev/null; then
        echo "claude CLI not found"
        exit 1
    fi
    TEST_ROOT="$(mktemp -d)"
    trap cleanup EXIT
    for t in ${TDD_ONLY:-part1 part2}; do
        "$t"
    done
    echo
    if [[ "$FAILURES" -eq 0 ]]; then
        echo "PASS"
    else
        echo "FAIL ($FAILURES)"
        exit 1
    fi
}

main "$@"
