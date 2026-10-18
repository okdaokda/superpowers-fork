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

main() {
    echo "=== Test: tdd-pipeline scripts ==="
    TEST_ROOT="$(mktemp -d)"
    trap cleanup EXIT

    test_plan_check

    echo
    if [[ "$FAILURES" -eq 0 ]]; then
        echo "PASS"
    else
        echo "FAIL ($FAILURES)"
        exit 1
    fi
}

main "$@"
