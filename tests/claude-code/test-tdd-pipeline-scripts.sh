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

    local head_before
    head_before="$(git rev-parse HEAD)"
    expect_rc "second run is idempotent" 0 "nothing to commit" "$BIN/pipeline_init"
    local n_hooks
    n_hooks="$(python3 -c 'import json; print(len(json.load(open(".claude/settings.json"))["hooks"]["PreToolUse"]))')"
    if [[ "$n_hooks" == 1 && "$(git rev-parse HEAD)" == "$head_before" ]]; then
        pass "second run adds no duplicate hook and no commit"
    else
        fail "second run adds no duplicate hook and no commit (hooks=$n_hooks)"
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

main() {
    echo "=== Test: tdd-pipeline scripts ==="
    TEST_ROOT="$(mktemp -d)"
    trap cleanup EXIT

    test_plan_check
    test_pipeline_init
    test_guard_hook

    echo
    if [[ "$FAILURES" -eq 0 ]]; then
        echo "PASS"
    else
        echo "FAIL ($FAILURES)"
        exit 1
    fi
}

main "$@"
