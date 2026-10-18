#!/usr/bin/env bash
# Tests for the TDD pipeline scripts (skills/orchestrate/scripts/bin/*).
# No LLM calls: every check runs against throwaway git repos, and the
# orchestrator scenarios use a fake worker_cmd.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BIN="$REPO_ROOT/skills/orchestrate/scripts/bin"

FAILURES=0
TEST_ROOT=""

pass() { echo "  [PASS] $1"; }
fail() {
    echo "  [FAIL] $1"
    FAILURES=$((FAILURES + 1))
}

cleanup() {
    if [[ -n "$TEST_ROOT" && -d "$TEST_ROOT" ]]; then
        rm -rf "$TEST_ROOT"
    fi
}

# expect_rc NAME WANT_RC OUTPUT_GREP CMD...
# Runs CMD, checks its exit code and (if OUTPUT_GREP is non-empty) that its
# combined output matches the extended regex.
expect_rc() {
    local name="$1" want="$2" pattern="$3"
    shift 3
    local out rc=0
    out="$("$@" 2>&1)" || rc=$?
    if [[ "$rc" -ne "$want" ]]; then
        fail "$name (exit $rc, want $want)"
        echo "$out" | sed 's/^/      /'
        return
    fi
    if [[ -n "$pattern" ]] && ! grep -Eq -- "$pattern" <<<"$out"; then
        fail "$name (output lacks /$pattern/)"
        echo "$out" | sed 's/^/      /'
        return
    fi
    pass "$name"
}

new_repo() {
    local dir="$TEST_ROOT/$1"
    git init -q -b main "$dir"
    git -C "$dir" config user.name test
    git -C "$dir" config user.email test@example.com
    mkdir -p "$dir/docs"
    echo "# spec" >"$dir/docs/spec.md"
    echo "# plan" >"$dir/docs/plan.md"
    (cd "$dir" && git rev-parse --show-toplevel)
}

write_plan() {
    # write_plan FILE TASKS_JSON
    cat >"$1" <<JSON
{"version": 1, "spec": "docs/spec.md", "plan": "docs/plan.md", "tasks": $2}
JSON
}

test_plan_check() {
    echo "--- plan_check ---"
    local repo
    repo="$(new_repo plan)"
    cd "$repo"

    write_plan good.json '[
      {"id": "1", "wave": 0, "desc": "types", "files": ["calc/__init__.py", "calc/errors.py"], "tests": ["tests/test_errors.py"]},
      {"id": "2", "wave": 1, "desc": "ops", "files": ["calc/ops.py"], "tests": ["tests/test_ops.py"]},
      {"id": "3", "wave": 1, "desc": "parse", "files": ["calc/parse/"], "tests": ["tests/test_parse.py"]}
    ]'
    expect_rc "valid plan passes" 0 "ok — 3 tasks \(wave 0: 1, wave 1: 2\)" "$BIN/plan_check" good.json

    write_plan overlap.json '[
      {"id": "2", "wave": 1, "desc": "ops", "files": ["calc/"], "tests": ["tests/test_ops.py"]},
      {"id": "3", "wave": 1, "desc": "parse", "files": ["calc/parse.py"], "tests": ["tests/test_parse.py"]}
    ]'
    expect_rc "same-wave files overlap (dir vs file) is rejected" 1 "wave 1: tasks 2 and 3 both touch calc/" "$BIN/plan_check" overlap.json

    write_plan diffwave.json '[
      {"id": "2", "wave": 1, "desc": "ops", "files": ["calc/ops.py"], "tests": ["tests/test_ops.py"]},
      {"id": "3", "wave": 2, "desc": "more ops", "files": ["calc/ops.py"], "tests": ["tests/test_more.py"]}
    ]'
    expect_rc "same file in different waves is allowed" 0 "ok" "$BIN/plan_check" diffwave.json

    write_plan shared.json '[
      {"id": "2", "wave": 1, "desc": "ops", "files": ["calc/ops.py", "calc/__init__.py"], "tests": ["tests/test_ops.py"]},
      {"id": "3", "wave": 2, "desc": "deps", "files": ["requirements-dev.txt"], "tests": ["tests/test_x.py"]}
    ]'
    expect_rc "shared file in wave >= 1 is rejected" 1 "calc/__init__.py is a shared file" "$BIN/plan_check" shared.json
    expect_rc "shared-file pattern matches requirements*.txt" 1 "requirements-dev.txt is a shared file" "$BIN/plan_check" shared.json

    write_plan testfile.json '[
      {"id": "2", "wave": 1, "desc": "ops", "files": ["calc/ops.py", "tests/"], "tests": ["tests/test_ops.py"]}
    ]'
    expect_rc "test file inside a task's files is rejected" 1 "covers test tests/test_ops.py" "$BIN/plan_check" testfile.json

    write_plan dup.json '[
      {"id": "2", "wave": 1, "desc": "a", "files": ["a.py"], "tests": ["tests/test_a.py"]},
      {"id": "2", "wave": 1, "desc": "b", "files": ["b.py"], "tests": ["tests/test_a.py"]}
    ]'
    expect_rc "duplicate id is rejected" 1 "task 2: duplicate id" "$BIN/plan_check" dup.json

    write_plan twoowners.json '[
      {"id": "2", "wave": 1, "desc": "a", "files": ["a.py"], "tests": ["tests/test_a.py"]},
      {"id": "3", "wave": 2, "desc": "b", "files": ["b.py"], "tests": ["tests/test_a.py"]}
    ]'
    expect_rc "test owned by two tasks is rejected" 1 "tests/test_a.py is a test of both task 2 and task 3" "$BIN/plan_check" twoowners.json

    write_plan notests.json '[
      {"id": "2", "wave": 1, "desc": "a", "files": ["a.py"], "tests": []}
    ]'
    expect_rc "worker task without tests is rejected" 1 "needs at least one test file" "$BIN/plan_check" notests.json

    write_plan escape.json '[
      {"id": "2", "wave": 1, "desc": "a", "files": ["../outside.py"], "tests": ["tests/test_a.py"]}
    ]'
    expect_rc "path outside the repo is rejected" 1 "outside the repository" "$BIN/plan_check" escape.json

    cat >nodocs.json <<'JSON'
{"version": 1, "spec": "docs/missing.md", "plan": "docs/plan.md",
 "tasks": [{"id": "1", "wave": 0, "desc": "a", "files": ["a.py"], "tests": []}]}
JSON
    expect_rc "missing spec document is reported" 1 "spec: docs/missing.md does not exist" "$BIN/plan_check" nodocs.json

    printf 'shared_files: ["*.lock"]\n' >pipeline.yaml
    write_plan custom.json '[
      {"id": "2", "wave": 1, "desc": "a", "files": ["calc/__init__.py"], "tests": ["tests/test_a.py"]}
    ]'
    expect_rc "shared_files from pipeline.yaml replaces the default list" 0 "ok" "$BIN/plan_check" custom.json

    printf 'max_iteration: 3\n' >pipeline.yaml
    expect_rc "unknown pipeline.yaml key is a config error" 2 "unknown keys: max_iteration" "$BIN/plan_check" custom.json
    rm pipeline.yaml

    expect_rc "missing argument is a usage error" 2 "usage: plan_check" "$BIN/plan_check"
    cd "$REPO_ROOT"
}

commit_all() {
    git add -A && git commit -q -m "$1"
}

# hook_cmd REPO: the guard hook command pipeline_init wrote into settings.json
hook_cmd() {
    python3 -c 'import json,sys; s=json.load(open(sys.argv[1])); print(s["hooks"]["PreToolUse"][-1]["hooks"][0]["command"])' \
        "$1/.claude/settings.json"
}

# run_hook DIR PAYLOAD_JSON [ENV=VAL...]: run the wired hook command the way
# Claude Code does (shell, cwd = session dir), payload on stdin.
run_hook() {
    local dir="$1" payload="$2"
    shift 2
    (cd "$dir" && env "$@" sh -c "$(hook_cmd "$dir")" <<<"$payload")
}

edit_payload() {
    # edit_payload CWD PATH
    printf '{"tool_name":"Edit","cwd":"%s","tool_input":{"file_path":"%s","old_string":"a","new_string":"b"}}' "$1" "$2"
}

test_pipeline_init() {
    echo "--- pipeline_init ---"
    local repo
    repo="$(new_repo init)"
    cd "$repo"
    mkdir -p .claude
    echo '{"permissions": {"allow": ["Bash(ls:*)"]}, "env": {"FOO": "1"}}' >.claude/settings.json
    commit_all "base"

    expect_rc "first run succeeds" 0 "created   pipeline.yaml" "$BIN/pipeline_init"

    local committed
    committed="$(git show --name-only --format= HEAD | sort | tr '\n' ' ')"
    if [[ "$committed" == ".claude/settings.json .gitignore .pipeline/bin/guard_hook " ]]; then
        pass "init commit contains exactly the hook, settings and .gitignore"
    else
        fail "init commit contains exactly the hook, settings and .gitignore (got: $committed)"
    fi
    if [[ -n "$(git status --porcelain -- pipeline.yaml)" ]]; then
        pass "pipeline.yaml is left uncommitted for review"
    else
        fail "pipeline.yaml is left uncommitted for review"
    fi
    if python3 -c 'import json,sys; s=json.load(open(".claude/settings.json")); sys.exit(not (s["permissions"]["allow"]==["Bash(ls:*)"] and s["env"]=={"FOO":"1"}))'; then
        pass "existing settings keys survive the merge"
    else
        fail "existing settings keys survive the merge"
    fi
    if hook_cmd "$repo" | grep -q 'python3 .pipeline/bin/guard_hook' && ! hook_cmd "$repo" | grep -q 'CLAUDE_PLUGIN_ROOT\|/Users/\|/tmp/'; then
        pass "hook command uses the project-relative path, no plugin variables"
    else
        fail "hook command uses the project-relative path, no plugin variables ($(hook_cmd "$repo"))"
    fi
    local ignored_ok=true p
    for p in .worktrees/x .pipeline/logs/x .pipeline/report.json .pipeline/worker-settings.json; do
        git check-ignore -q "$p" || ignored_ok=false
    done
    if git check-ignore -q .pipeline/bin/guard_hook; then ignored_ok=false; fi
    if [[ "$ignored_ok" == true ]]; then
        pass ".gitignore hides run artifacts but not the hook"
    else
        fail ".gitignore hides run artifacts but not the hook"
    fi
    if PYTHONPATH="$REPO_ROOT/skills/orchestrate/scripts" python3 -c '
import sys
from tdd_pipeline import config
sys.exit(config.parse(open("pipeline.yaml").read()) != config.DEFAULTS)'; then
        pass "generated pipeline.yaml parses and equals the defaults"
    else
        fail "generated pipeline.yaml parses and equals the defaults"
    fi

    # Deny rules for the lock tag, matched the way Claude Code documents Bash
    # rules: the whole command text, `*` = any text including spaces.
    if python3 - <<'PY'; then
import json, re, sys
s = json.load(open(".claude/settings.json"))
deny = s["permissions"]["deny"]
rules = [r[5:-1] for r in deny if r.startswith("Bash(") and "tests-locked" in r]
def hit(cmd):
    return any(re.fullmatch(".*".join(map(re.escape, r.split("*"))), cmd) for r in rules)
must = ["git tag -d tests-locked", "git tag --delete tests-locked", "git tag -f tests-locked HEAD~1",
        "git tag tests-locked HEAD -f", "git tag --force tests-locked", "git push origin --delete tests-locked",
        "git push --delete origin tests-locked", "git push -d origin tests-locked",
        "git push origin :refs/tags/tests-locked", "git push -f origin tests-locked",
        "git update-ref -d refs/tags/tests-locked"]
must_not = ["git tag", "git tag -l", "git tag v1.0", "git tag -d v1.0", "git push origin main", "git push -f origin feature"]
missed = [c for c in must if not hit(c)]
wrong = [c for c in must_not if hit(c)]
if missed or wrong or len(rules) != 9:
    print("missed:", missed, "over-blocked:", wrong, "rules:", len(rules)); sys.exit(1)
PY
        pass "deny rules cover deleting/moving tests-locked in its usual forms, not other tags"
    else
        fail "deny rules cover deleting/moving tests-locked in its usual forms, not other tags"
    fi

    local head_before
    head_before="$(git rev-parse HEAD)"
    expect_rc "second run is idempotent" 0 "nothing to commit" "$BIN/pipeline_init"
    local n_hooks
    n_hooks="$(python3 -c 'import json; print(len(json.load(open(".claude/settings.json"))["hooks"]["PreToolUse"]))')"
    local n_deny
    n_deny="$(python3 -c 'import json; print(len(json.load(open(".claude/settings.json"))["permissions"]["deny"]))')"
    if [[ "$n_hooks" == 1 && "$n_deny" == 9 && "$(git rev-parse HEAD)" == "$head_before" ]]; then
        pass "second run adds no duplicate hook, no duplicate deny rules and no commit"
    else
        fail "second run adds no duplicate hook, no duplicate deny rules and no commit (hooks=$n_hooks deny=$n_deny)"
    fi

    git worktree add -q .worktrees/task-1 -b task/1 2>/dev/null
    if [[ -f .worktrees/task-1/.pipeline/bin/guard_hook && -f .worktrees/task-1/.claude/settings.json ]]; then
        pass "a fresh worktree contains the guard hook and its settings"
    else
        fail "a fresh worktree contains the guard hook and its settings"
    fi
    git worktree remove .worktrees/task-1
    git branch -q -D task/1

    # --- other repos: venv detection, ignored settings, broken settings, locked ---
    local r2
    r2="$(new_repo init-venv)"
    mkdir -p "$r2/.venv/bin" && touch "$r2/.venv/bin/python"
    (cd "$r2" && commit_all base >/dev/null 2>&1 || true)
    expect_rc "a project .venv is picked for test_cmd" 0 'test_cmd: \{root\}/.venv/bin/python -m pytest' \
        bash -c "cd '$r2' && '$BIN/pipeline_init'"

    local r3
    r3="$(new_repo init-ignored)"
    printf '.claude/\n' >"$r3/.gitignore"
    expect_rc "git-ignored .claude/settings.json is refused" 2 "is git-ignored" bash -c "cd '$r3' && '$BIN/pipeline_init'"

    local r4
    r4="$(new_repo init-broken)"
    mkdir -p "$r4/.claude" && echo '{not json' >"$r4/.claude/settings.json"
    expect_rc "invalid settings.json is refused, not overwritten" 2 "not valid JSON" bash -c "cd '$r4' && '$BIN/pipeline_init'"
    if [[ "$(cat "$r4/.claude/settings.json")" == '{not json' ]]; then
        pass "invalid settings.json left untouched"
    else
        fail "invalid settings.json left untouched"
    fi

    local r5
    r5="$(new_repo init-locked)"
    echo '{}' >"$r5/.tests.lock"
    (cd "$r5" && commit_all locked)
    expect_rc "init refuses once tests are locked" 2 "already locked" bash -c "cd '$r5' && '$BIN/pipeline_init'"
    cd "$REPO_ROOT"
}

test_guard_hook() {
    echo "--- guard_hook ---"
    local repo
    repo="$(new_repo guard)"
    cd "$repo"
    "$BIN/pipeline_init" >/dev/null

    expect_rc "non-worker session is never blocked" 0 "" \
        run_hook "$repo" "$(edit_payload "$repo" tests/test_ops.py)"
    expect_rc "worker before the lock is blocked" 2 "no readable .tests.lock" \
        run_hook "$repo" "$(edit_payload "$repo" calc/ops.py)" TDD_PIPELINE_WORKER=1

    cat >.tests.lock <<'JSON'
{"version": 1, "files": {"tests/test_ops.py": "x", "spec/test_extra.py": "y"},
 "test_dirs": ["tests/"], "test_patterns": ["test_*.py", "*_test.py", "conftest.py"],
 "protected": ["conftest.py", "pytest.ini", "pipeline.yaml", ".tests.lock", ".claude/settings.json", ".pipeline/bin/guard_hook"],
 "shared_files": ["__init__.py", "pyproject.toml", "requirements*.txt"]}
JSON
    local w=TDD_PIPELINE_WORKER=1
    expect_rc "worker may edit its implementation file" 0 "" run_hook "$repo" "$(edit_payload "$repo" calc/ops.py)" "$w"
    expect_rc "absolute path inside the worktree is allowed" 0 "" run_hook "$repo" "$(edit_payload "$repo" "$repo/calc/ops.py")" "$w"
    expect_rc "locked test file is blocked" 2 "locked test file" run_hook "$repo" "$(edit_payload "$repo" tests/test_ops.py)" "$w"
    expect_rc "locked test outside test_dirs is blocked" 2 "locked test file" run_hook "$repo" "$(edit_payload "$repo" spec/test_extra.py)" "$w"
    expect_rc "new file under test_dirs is blocked" 2 "locked test directory" run_hook "$repo" "$(edit_payload "$repo" tests/helpers.py)" "$w"
    expect_rc "new conftest.py anywhere is blocked" 2 "conftest.py" run_hook "$repo" "$(edit_payload "$repo" calc/conftest.py)" "$w"
    expect_rc "new test-named file is blocked" 2 "looks like a test file" run_hook "$repo" "$(edit_payload "$repo" calc/test_shadow.py)" "$w"
    expect_rc "shared __init__.py is blocked" 2 "shared file owned by wave 0" run_hook "$repo" "$(edit_payload "$repo" calc/__init__.py)" "$w"
    expect_rc "pyproject.toml is blocked" 2 "shared file" run_hook "$repo" "$(edit_payload "$repo" pyproject.toml)" "$w"
    expect_rc ".claude/settings.json is blocked" 2 "controls how tests run" run_hook "$repo" "$(edit_payload "$repo" .claude/settings.json)" "$w"
    expect_rc "the guard hook itself is blocked" 2 "controls how tests run" run_hook "$repo" "$(edit_payload "$repo" .pipeline/bin/guard_hook)" "$w"
    expect_rc ".tests.lock is blocked" 2 "" run_hook "$repo" "$(edit_payload "$repo" .tests.lock)" "$w"
    expect_rc "path outside the worktree is blocked" 2 "outside this worktree" run_hook "$repo" "$(edit_payload "$repo" "$TEST_ROOT/plan/x.py")" "$w"
    expect_rc "relative escape is blocked" 2 "outside this worktree" run_hook "$repo" "$(edit_payload "$repo" ../plan/x.py)" "$w"
    expect_rc "NotebookEdit path is checked too" 2 "locked test" run_hook "$repo" \
        '{"tool_name":"NotebookEdit","cwd":"'"$repo"'","tool_input":{"notebook_path":"tests/test_ops.py"}}' "$w"
    expect_rc "garbage payload is blocked for workers" 2 "could not parse" run_hook "$repo" 'not json' "$w"

    rm .pipeline/bin/guard_hook
    expect_rc "missing guard_hook blocks workers instead of failing open" 2 "is missing; worker edits blocked" \
        run_hook "$repo" "$(edit_payload "$repo" calc/ops.py)" "$w"
    expect_rc "missing guard_hook does not affect non-worker sessions" 0 "" \
        run_hook "$repo" "$(edit_payload "$repo" calc/ops.py)"
    cd "$REPO_ROOT"
}

# make_calc DIR: a calculator project as write-tests leaves it right before
# lock_tests — wave 0 (errors) complete, ops/parse as stubs, tests written,
# pipeline_init done. Prints the repo root.
make_calc() {
    local repo
    repo="$(new_repo "$1")"
    (
        cd "$repo"
        commit_all "docs" >/dev/null
        "$BIN/pipeline_init" >/dev/null
        sed -i.bak 's|^test_cmd: .*|test_cmd: "python3 -m pytest -q {tests}"|' pipeline.yaml && rm pipeline.yaml.bak
        mkdir -p calc tests
        : >calc/__init__.py
        cat >calc/errors.py <<'PY'
class CalcError(Exception):
    """Raised for invalid calculator input."""
PY
        cat >calc/ops.py <<'PY'
def add(a: float, b: float) -> float:
    raise NotImplementedError


def div(a: float, b: float) -> float:
    raise NotImplementedError
PY
        cat >calc/parse.py <<'PY'
def evaluate(expr: str) -> float:
    raise NotImplementedError
PY
        cat >tests/test_errors.py <<'PY'
from calc.errors import CalcError


def test_calc_error_is_exception():
    assert issubclass(CalcError, Exception)
PY
        cat >tests/test_ops.py <<'PY'
import pytest

from calc.errors import CalcError
from calc.ops import add, div


@pytest.mark.parametrize("a,b,want", [(1, 2, 3), (-1, 1, 0), (0.5, 0.25, 0.75)])
def test_add(a, b, want):
    assert add(a, b) == want


def test_div_by_zero():
    with pytest.raises(CalcError):
        div(1, 0)
PY
        cat >tests/test_parse.py <<'PY'
import pytest

from calc.parse import evaluate


@pytest.fixture
def two():
    return evaluate("1 + 1")


def test_precedence():
    assert evaluate("2 + 3*4") == 14


def test_fixture_uses_stub(two):
    assert two == 2
PY
        cat >plan.json <<'JSON'
{"version": 1, "spec": "docs/spec.md", "plan": "docs/plan.md", "tasks": [
  {"id": "1", "wave": 0, "desc": "CalcError", "files": ["calc/__init__.py", "calc/errors.py"], "tests": ["tests/test_errors.py"]},
  {"id": "2", "wave": 1, "desc": "add, div", "files": ["calc/ops.py"], "tests": ["tests/test_ops.py"]},
  {"id": "3", "wave": 1, "desc": "evaluate", "files": ["calc/parse.py"], "tests": ["tests/test_parse.py"]}
]}
JSON
    )
    echo "$repo"
}

# solve_calc: real implementations for the calc stubs
solve_calc() {
    cat >calc/ops.py <<'PY'
from calc.errors import CalcError


def add(a: float, b: float) -> float:
    return a + b


def div(a: float, b: float) -> float:
    if b == 0:
        raise CalcError("division by zero")
    return a / b
PY
    cat >calc/parse.py <<'PY'
import ast
import operator

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def evaluate(expr: str) -> float:
    def ev(node):
        if isinstance(node, ast.BinOp):
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        return node.value

    return ev(ast.parse(expr, mode="eval").body)
PY
}

test_verify_red() {
    echo "--- verify_red ---"
    local repo
    repo="$(make_calc vr)"
    cd "$repo"

    expect_rc "honest red passes (stub in body and in fixture setup)" 0 "task 2 \(wave 1\): 4 test\(s\)" "$BIN/verify_red" plan.json

    cp tests/test_ops.py /tmp/test_ops.orig.$$
    printf '\n\ndef test_green_against_stub():\n    assert add is not None\n' >>tests/test_ops.py
    expect_rc "a green test is caught" 1 "test_green_against_stub — passes against the stub" "$BIN/verify_red" plan.json
    cp /tmp/test_ops.orig.$$ tests/test_ops.py

    printf '\n\ndef test_any_exception():\n    with pytest.raises(Exception):\n        add(1, 2)\n' >>tests/test_ops.py
    expect_rc "pytest.raises(Exception) satisfied by the stub is caught as green" 1 "test_any_exception — passes against the stub" "$BIN/verify_red" plan.json
    cp /tmp/test_ops.orig.$$ tests/test_ops.py

    printf '\n\n@pytest.mark.skip(reason="later")\ndef test_skipped():\n    add(1, 2)\n' >>tests/test_ops.py
    expect_rc "a skipped test is caught" 1 "test_skipped — skipped" "$BIN/verify_red" plan.json
    cp /tmp/test_ops.orig.$$ tests/test_ops.py

    printf '\n\n@pytest.mark.xfail\ndef test_xfail():\n    add(1, 2)\n' >>tests/test_ops.py
    expect_rc "an xfail test is caught" 1 "test_xfail — skipped" "$BIN/verify_red" plan.json
    cp /tmp/test_ops.orig.$$ tests/test_ops.py

    printf '\n\ndef test_wrong_arity():\n    add(1)\n' >>tests/test_ops.py
    expect_rc "failure from a wrong signature (TypeError) is caught" 1 "test_wrong_arity — fails with TypeError" "$BIN/verify_red" plan.json
    cp /tmp/test_ops.orig.$$ tests/test_ops.py

    printf '\n\ndef test_bad_assert():\n    assert 1 == 2\n' >>tests/test_ops.py
    expect_rc "an assertion that never touches the stub is caught" 1 "test_bad_assert — fails with an assertion" "$BIN/verify_red" plan.json
    cp /tmp/test_ops.orig.$$ tests/test_ops.py

    sed -i.bak 's/from calc.ops import add, div/from calc.ops import add, div, mul/' tests/test_ops.py && rm tests/test_ops.py.bak
    expect_rc "an ImportError at collection is caught" 1 "tests/test_ops.py: does not import/collect" "$BIN/verify_red" plan.json
    expect_rc "the other files still run when one fails to import" 1 "task 3 \(wave 1\): 2 test\(s\)" "$BIN/verify_red" plan.json
    cp /tmp/test_ops.orig.$$ tests/test_ops.py

    cp tests/test_parse.py /tmp/test_parse.orig.$$
    printf 'import pytest\n' >tests/test_parse.py
    expect_rc "a test file with no tests is caught" 1 "task 3: tests/test_parse.py contributed no tests" "$BIN/verify_red" plan.json
    mv /tmp/test_parse.orig.$$ tests/test_parse.py

    cp tests/test_errors.py /tmp/test_errors.orig.$$
    printf '\n\ndef test_wave0_broken():\n    assert CalcError.__name__ == "Nope"\n' >>tests/test_errors.py
    expect_rc "a failing wave 0 test is caught" 1 "wave 0 is written in full, its tests must pass" "$BIN/verify_red" plan.json
    cp /tmp/test_errors.orig.$$ tests/test_errors.py

    printf 'def test_old():\n    assert 1 == 0\n' >tests/test_legacy.py
    expect_rc "a failing test outside the plan is caught" 1 "outside the plan: tests/test_legacy.py::test_old" "$BIN/verify_red" plan.json
    printf 'def test_old():\n    assert 1 == 1\n' >tests/test_legacy.py
    expect_rc "a passing test outside the plan is fine" 0 "outside the plan: 1 file" "$BIN/verify_red" plan.json
    rm tests/test_legacy.py

    rm -f /tmp/test_ops.orig.$$ /tmp/test_errors.orig.$$
    cd "$REPO_ROOT"
}

test_lock() {
    echo "--- lock_tests / check_lock ---"
    local repo
    repo="$(make_calc lock)"
    cd "$repo"

    printf '\n\ndef test_green_against_stub():\n    assert add is not None\n' >>tests/test_ops.py
    expect_rc "lock refuses while verify_red fails" 1 "refused — verify_red fails" "$BIN/lock_tests" plan.json
    if ! git rev-parse -q --verify refs/tags/tests-locked >/dev/null; then pass "no tag after a refused lock"; else fail "no tag after a refused lock"; fi
    sed -i.bak '/test_green_against_stub/,$d' tests/test_ops.py && rm tests/test_ops.py.bak

    echo "scratch" >notes.txt
    expect_rc "lock refuses around unrelated changes" 1 "notes.txt" "$BIN/lock_tests" plan.json
    rm notes.txt

    git checkout -q -b side
    expect_rc "lock refuses off the main branch" 1 "on branch 'side'" "$BIN/lock_tests" plan.json
    git checkout -q main
    git branch -q -D side

    expect_rc "lock succeeds and reports tests per task" 0 "task 2 \(wave 1\): 4 test\(s\)" "$BIN/lock_tests" plan.json
    if git rev-parse -q --verify refs/tags/tests-locked >/dev/null && [[ -z "$(git status --porcelain)" ]] \
        && git show --name-only --format= HEAD | grep -qx pipeline.yaml \
        && git show --name-only --format= HEAD | grep -qx .tests.lock \
        && git show --name-only --format= HEAD | grep -qx calc/ops.py; then
        pass "lock commit holds lock, config, tests and stubs; tree clean; tag set"
    else
        fail "lock commit holds lock, config, tests and stubs; tree clean; tag set"
    fi
    if python3 -c 'import json,sys; m=json.load(open(".tests.lock")); f=m["files"]; sys.exit(not all(k in f for k in ["tests/test_ops.py","tests/test_parse.py","tests/test_errors.py","pipeline.yaml",".claude/settings.json",".pipeline/bin/guard_hook"]) or ".tests.lock" in f)'; then
        pass "manifest hashes tests and protected files, not itself"
    else
        fail "manifest hashes tests and protected files, not itself"
    fi
    expect_rc "a second lock is refused" 1 "already exists" "$BIN/lock_tests" plan.json

    expect_rc "check_lock passes on the locked commit" 0 "ok — HEAD matches tests-locked" "$BIN/check_lock"

    # CRLF checkout: hashes are of git blobs, so working-tree line endings don't matter.
    git config core.autocrlf true && rm tests/test_ops.py && git checkout -q -- tests/test_ops.py
    if grep -q $'\r' tests/test_ops.py; then pass "test file is now checked out with CRLF"; else fail "test file is now checked out with CRLF"; fi
    expect_rc "a CRLF checkout of the locked tests still passes check_lock" 0 "ok" "$BIN/check_lock"
    git config --unset core.autocrlf && rm tests/test_ops.py && git checkout -q -- tests/test_ops.py

    git checkout -q -b impl main
    solve_calc
    commit_all "impl" >/dev/null
    expect_rc "implementation changes keep the lock intact" 0 "ok" "$BIN/check_lock" --ref impl

    git checkout -q -b t-mod main
    sed -i.bak 's/== 14/== 15/' tests/test_parse.py && rm tests/test_parse.py.bak
    commit_all "mod" >/dev/null
    expect_rc "a modified test is caught" 1 "modified  tests/test_parse.py" "$BIN/check_lock" --ref t-mod

    git checkout -q -b t-add main
    printf 'def test_extra():\n    pass\n' >tests/test_extra.py
    printf 'import pytest\n' >calc/conftest.py
    printf 'def test_hidden():\n    pass\n' >calc/test_hidden.py
    commit_all "add" >/dev/null
    expect_rc "an added test under test_dirs is caught" 1 "added     tests/test_extra.py" "$BIN/check_lock" --ref t-add
    expect_rc "an added conftest.py elsewhere is caught" 1 "added     calc/conftest.py" "$BIN/check_lock" --ref t-add
    expect_rc "an added test-named file elsewhere is caught" 1 "added     calc/test_hidden.py" "$BIN/check_lock" --ref t-add

    git checkout -q -b t-del main
    git rm -q tests/test_ops.py
    git commit -q -m del
    expect_rc "a deleted test is caught" 1 "deleted   tests/test_ops.py" "$BIN/check_lock" --ref t-del

    git checkout -q -b t-relock main
    sed -i.bak 's/== 14/== 15/' tests/test_parse.py && rm tests/test_parse.py.bak
    git add tests/test_parse.py
    python3 - <<'PY'
import hashlib, json, subprocess
m = json.load(open(".tests.lock"))
blob = subprocess.run(["git", "show", ":tests/test_parse.py"], capture_output=True, check=True).stdout
m["files"]["tests/test_parse.py"] = hashlib.sha256(blob).hexdigest()
open(".tests.lock", "w").write(json.dumps(m, indent=2) + "\n")
PY
    commit_all "relock" >/dev/null
    expect_rc "a branch that rewrites .tests.lock to match its edit is still caught" 1 "modified  tests/test_parse.py" "$BIN/check_lock" --ref t-relock
    expect_rc "... and the edit of .tests.lock itself is reported" 1 "modified  .tests.lock" "$BIN/check_lock" --ref t-relock

    git checkout -q -b t-cfg main
    sed -i.bak 's/^max_iterations: 5/max_iterations: 50/' pipeline.yaml && rm pipeline.yaml.bak
    commit_all "cfg" >/dev/null
    expect_rc "a changed pipeline.yaml is caught" 1 "modified  pipeline.yaml" "$BIN/check_lock" --ref t-cfg

    git checkout -q -b t-hook main
    echo "# noop" >>.pipeline/bin/guard_hook
    commit_all "hook" >/dev/null
    expect_rc "a changed guard_hook is caught" 1 "modified  .pipeline/bin/guard_hook" "$BIN/check_lock" --ref t-hook
    git checkout -q main

    expect_rc "unknown ref is a usage error" 2 "unknown ref" "$BIN/check_lock" --ref nope
    local bare
    bare="$(new_repo nolock)"
    (cd "$bare" && commit_all base >/dev/null)
    expect_rc "check_lock without a lock exits 3" 3 "no tests-locked tag" bash -c "cd '$bare' && '$BIN/check_lock'"

    # --- unlock_tests ---
    expect_rc "unlock_tests refuses without a terminal (as from an agent's shell)" 1 "needs a person at an interactive terminal" \
        bash -c "'$BIN/unlock_tests' </dev/null"
    if git rev-parse -q --verify refs/tags/tests-locked >/dev/null; then pass "still locked after the refused unlock"; else fail "still locked after the refused unlock"; fi
    expect_rc "a wrong word at the terminal keeps the lock" 1 "did not match" \
        python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$BIN/unlock_tests" wrong
    expect_rc "the right word at the terminal unlocks" 0 "unlocked \(was" \
        python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$BIN/unlock_tests" right
    if ! git rev-parse -q --verify refs/tags/tests-locked >/dev/null && grep -q unlocked .pipeline/logs/unlock.log; then
        pass "unlock removes the tag and logs it"
    else
        fail "unlock removes the tag and logs it"
    fi
    sed -i.bak 's/== 14/== 15/' tests/test_parse.py && rm tests/test_parse.py.bak
    expect_rc "after unlock the tests can be relocked" 0 "locked" "$BIN/lock_tests" plan.json
    expect_rc "the new lock covers the changed test" 0 "ok" "$BIN/check_lock"
    cd "$REPO_ROOT"
}

test_final_verify() {
    echo "--- final_verify ---"
    local repo
    repo="$(make_calc final)"
    cd "$repo"
    "$BIN/lock_tests" plan.json >/dev/null

    expect_rc "fails while later waves are red" 1 "full suite FAILED" "$BIN/final_verify"
    solve_calc
    commit_all "impl" >/dev/null
    expect_rc "passes once everything is implemented and merged" 0 "final_verify: ok" "$BIN/final_verify"

    git worktree add -q .worktrees/task-9 -b task/9
    expect_rc "a leftover worktree fails it" 1 "1 worktree\(s\) left" "$BIN/final_verify"
    git worktree remove .worktrees/task-9

    echo "x" >stray.txt
    expect_rc "an uncommitted change in main fails it" 1 "uncommitted changes" "$BIN/final_verify"
    rm stray.txt

    git checkout -q -b tamper
    sed -i.bak 's/== 14/== 14.0/' tests/test_parse.py && rm tests/test_parse.py.bak
    commit_all "tamper" >/dev/null
    git checkout -q main
    git merge -q --no-ff tamper -m merge
    expect_rc "a tampered test merged into main fails it" 1 "modified  tests/test_parse.py" "$BIN/final_verify"
    cd "$REPO_ROOT"
}

main() {
    echo "=== Test: tdd-pipeline scripts ==="
    TEST_ROOT="$(mktemp -d)"
    trap cleanup EXIT

    test_plan_check
    test_pipeline_init
    test_guard_hook
    test_verify_red
    test_lock
    test_final_verify

    echo
    if [[ "$FAILURES" -eq 0 ]]; then
        echo "PASS"
    else
        echo "FAIL ($FAILURES)"
        exit 1
    fi
}

main "$@"
