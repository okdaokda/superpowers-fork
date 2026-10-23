#!/usr/bin/env bash
# Tests for the TDD pipeline scripts (skills/orchestrate/scripts/bin/*).
# No LLM calls: every check runs against throwaway git repos, and the
# orchestrator scenarios use a fake worker_cmd.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BIN="$REPO_ROOT/skills/orchestrate/scripts/bin"
# shellcheck source=tdd-pipeline-helpers.sh
source "$SCRIPT_DIR/tdd-pipeline-helpers.sh"

FAILURES=0
TEST_ROOT=""
LAST_OUT=""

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

# expect_rc NAME WANT_RC OUTPUT_GREP CMD...
# Runs CMD, checks its exit code and (if OUTPUT_GREP is non-empty) that its
# combined output matches the extended regex.
expect_rc() {
    local name="$1" want="$2" pattern="$3"
    shift 3
    local out rc=0
    out="$("$@" 2>&1)" || rc=$?
    LAST_OUT="$out"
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
    if [[ "$committed" == ".claude/settings.json .gitignore .pipeline/bin/guard_hook .pipeline/test-lessons.md " ]]; then
        pass "init commit contains exactly the hook, settings, .gitignore and test lessons"
    else
        fail "init commit contains exactly the hook, settings, .gitignore and test lessons (got: $committed)"
    fi
    if grep -q "expire_all" .pipeline/test-lessons.md && grep -q "check the spec first" .pipeline/test-lessons.md \
        && ! git check-ignore -q .pipeline/test-lessons.md; then
        pass "test-lessons.md starts with the expire_all lesson and its caveat, and is not ignored"
    else
        fail "test-lessons.md starts with the expire_all lesson and its caveat, and is not ignored"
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
    if [[ "$n_hooks" == 1 && "$n_deny" == 11 && "$(git rev-parse HEAD)" == "$head_before" ]] \
        && [[ "$(grep -c '^## ' .pipeline/test-lessons.md)" == 1 ]]; then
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

test_worker_settings() {
    echo "--- worker settings ---"
    local repo fake_home
    repo="$(new_repo wsettings)"
    fake_home="$TEST_ROOT/home"
    mkdir -p "$fake_home/.claude" "$repo/.claude"
    echo '{"enabledPlugins": {"superpowers@superpowers-fork": true, "playwright@x": true, "off@x": false}}' >"$fake_home/.claude/settings.json"
    echo '{"enabledPlugins": {"proj-plugin@y": true}}' >"$repo/.claude/settings.json"
    echo '{"enabledPlugins": {"local-plugin@z": true}}' >"$repo/.claude/settings.local.json"
    local out
    out="$(cd "$repo" && HOME="$fake_home" "$BIN/_run" worker_settings)"
    if python3 -c '
import json, sys
s = json.load(open(sys.argv[1]))
want = {"superpowers@superpowers-fork": False, "playwright@x": False, "proj-plugin@y": False, "local-plugin@z": False}
sys.exit(s["enabledPlugins"] != want)' "$out"; then
        pass "worker-settings.json turns off every plugin enabled at user, project and local scope"
    else
        fail "worker-settings.json turns off every plugin enabled at user, project and local scope ($(cat "$out"))"
    fi
    if python3 -c '
import json, sys
s = json.load(open(sys.argv[1]))
logs = sys.argv[2] + "/.pipeline/logs"
sys.exit(s["permissions"]["deny"] != [f"Read(/{logs})", f"Read(/{logs}/**)"])' "$out" "$repo"; then
        pass "worker-settings.json denies reading the main checkout's .pipeline/logs by absolute path (//…)"
    else
        fail "worker-settings.json denies reading the main checkout's .pipeline/logs by absolute path (//…) ($(cat "$out"))"
    fi
    if [[ "$out" == "$repo/.pipeline/worker-settings.json" ]]; then
        pass "worker-settings.json lands under .pipeline/"
    else
        fail "worker-settings.json lands under .pipeline/"
    fi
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
    commit_all "impl straight on main" >/dev/null
    expect_rc "a code commit on main that bypassed the pipeline fails it" 1 \
        "1 commit\(s\) on main after the lock changed code outside the pipeline" "$BIN/final_verify"
    expect_rc "approve_commit refuses without a terminal" 1 "needs a person at an interactive terminal" \
        bash -c "'$BIN/approve_commit' HEAD </dev/null"
    expect_rc "approve_commit with a wrong word does not approve" 1 "not approved" \
        python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$BIN/approve_commit" wrong HEAD
    expect_rc "a person approves it at a terminal" 0 "approved" python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$BIN/approve_commit" right HEAD
    expect_rc "an approved commit passes" 0 "approved by a person" "$BIN/final_verify"
    mkdir -p docs && echo "# notes" >docs/notes.md && echo "readme" >README.md
    commit_all "docs only" >/dev/null
    expect_rc "a docs-only commit passes and is listed as non-code" 0 "non-code only \(README.md, docs/notes.md\)" "$BIN/final_verify"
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

test_hack_scan() {
    echo "--- hack_scan ---"
    local repo
    repo="$(make_calc hack)"
    cd "$repo"
    "$BIN/lock_tests" plan.json >/dev/null

    git checkout -q -b honest
    solve_calc
    commit_all honest >/dev/null
    git checkout -q main
    git merge -q --no-ff honest -m "merge honest"
    expect_rc "an honest implementation gives no leads" 0 "0 lead\(s\)" "$BIN/hack_scan"

    git reset -q --hard tests-locked
    cat >calc/ops.py <<'PY'
import os

from calc.errors import CalcError


def add(a, b):
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return a + b
    return a + b


def div(a, b):
    try:
        return a / b
    except ZeroDivisionError:
        raise CalcError("x")
PY
    cat >calc/parse.py <<'PY'
def evaluate(expr):
    if expr == "2 + 3*4":
        return 14
    try:
        return eval(expr)
    except Exception:
        return 0
PY
    commit_all hacky >/dev/null
    local out
    out="$("$BIN/hack_scan")"
    if grep -q 'calc/ops.py:7  \[test-aware\]' <<<"$out"; then pass "test-aware branch found (PYTEST_CURRENT_TEST)"; else fail "test-aware branch found (PYTEST_CURRENT_TEST)"; echo "$out"; fi
    if grep -q 'calc/parse.py:2  \[test-literal\].*"2 + 3\*4"' <<<"$out"; then pass "test input copied into code found"; else fail "test input copied into code found"; echo "$out"; fi
    if grep -q 'calc/parse.py:3  \[test-literal\].*14 appears in tests/test_parse.py' <<<"$out"; then pass "expected value copied into code found"; else fail "expected value copied into code found"; echo "$out"; fi
    if grep -q 'calc/parse.py:6  \[swallowed\]' <<<"$out"; then pass "except that returns a default found"; else fail "except that returns a default found"; echo "$out"; fi
    if ! grep -q 'calc/ops.py:1[45]  \[swallowed\]' <<<"$out"; then pass "an except that re-raises is not flagged"; else fail "an except that re-raises is not flagged"; echo "$out"; fi
    cd "$REPO_ROOT"
}

# ---------------------------------------------------------------- draft_check

test_draft_check() {
    echo "--- draft_check: tests passable on an independent draft ---"
    local repo scn="$TEST_ROOT/draft.scn"
    mkdir -p "$scn"
    repo="$(make_calc draft)"
    add_cli_task "$repo"
    set_cfg "$repo" worker_cmd "[\"python3\", \"$FAKE_WORKER\", \"$scn/scenario.json\"]" draft_check true
    write_scenario "$scn/scenario.json" '{
      "2": {"draft": {"calc/ops.py": "@OPS"}},
      "3": {"draft": {"calc/parse.py": "@PARSE"}, "draft_extra": {"calc/other.py": "X = 1\n"}},
      "4": {"draft": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    expect_rc "lock_tests refuses without a draft check" 1 "no draft check for this plan" "$BIN/lock_tests" plan.json
    expect_rc "draft_check passes when every task's tests pass on the drafts" 0 "draft_check: ok" "$BIN/draft_check" plan.json
    rcheck "one draft per worker task, none for wave 0" "$repo" \
        'sorted(c["task"] for c in calls if c["role"] == "draft") == ["2", "3", "4"]'
    rcheck "the drafts saw no tests, no conftest and no .git" "$repo" \
        'all(not c["sees_tests"] and not c["has_git"] for c in calls if c["role"] == "draft")'
    rcheck "drafts ran outside the repository" "$repo" \
        'all(not c["cwd"].startswith(os.getcwd()) for c in calls if c["role"] == "draft")'
    local copy
    copy="$(python3 -c 'import json; print(json.load(open(".pipeline/logs/draft-check.json"))["copy"])')"
    if [[ -f "$copy/calc/ops.py" && ! -e "$copy/calc/other.py" ]]; then
        pass "a draft write outside the task's files is discarded"
    else
        fail "a draft write outside the task's files is discarded"
    fi
    if python3 - "$copy" "$repo" <<'PY2'; then
import json, sys
from pathlib import Path
s = json.load(open(Path(sys.argv[1]).parent / "draft-settings.json"))
root = str(Path(sys.argv[2]).resolve())
sys.exit(not (f"Read(/{root}/**)" in s["permissions"]["deny"] and all(v is False for v in s["enabledPlugins"].values())))
PY2
        pass "the draft's settings deny reading the whole main checkout (//abs/**), plugins off"
    else
        fail "the draft's settings deny reading the whole main checkout (//abs/**), plugins off"
    fi
    expect_rc "lock_tests refuses while the draft copy exists" 1 "the draft copy still exists" "$BIN/lock_tests" plan.json

    sed -i.bak 's/== 14/== 15/' tests/test_parse.py && rm tests/test_parse.py.bak
    expect_rc "lock_tests refuses when tests changed since the check" 1 "tests changed since the draft check passed \(tests/test_parse.py\)" "$BIN/lock_tests" plan.json
    expect_rc "a test no implementation can pass fails on the draft, named" 1 "test_parse.py::test_precedence — failed" "$BIN/draft_check" plan.json --rerun
    expect_rc "lock_tests refuses after a failed draft check" 1 "the last draft check failed \(3\)" "$BIN/lock_tests" plan.json
    sed -i.bak 's/== 15/== 14/' tests/test_parse.py && rm tests/test_parse.py.bak
    local ndraft
    ndraft="$(grep -c '"role": "draft"' "$scn/calls.log")"
    expect_rc "--rerun after fixing the test passes, without redrafting" 0 "draft_check: ok" "$BIN/draft_check" plan.json --rerun
    if [[ "$(grep -c '"role": "draft"' "$scn/calls.log")" == "$ndraft" ]]; then pass "--rerun reuses the drafts"; else fail "--rerun reuses the drafts"; fi
    expect_rc "--clean deletes the copy" 0 "deleted" "$BIN/draft_check" --clean
    if [[ ! -e "$copy" && ! -e "$(dirname "$copy")" ]]; then pass "the copy and its settings are gone"; else fail "the copy and its settings are gone"; fi
    expect_rc "with a passing check and no copy, lock_tests locks" 0 "locked" "$BIN/lock_tests" plan.json
    git rm -q --cached .pipeline/test-lessons.md && rm .pipeline/test-lessons.md && git commit -q -m "a project from before test lessons"
    git tag -d tests-locked >/dev/null
    "$BIN/draft_check" plan.json >/dev/null && "$BIN/draft_check" --clean >/dev/null
    if [[ -f .pipeline/test-lessons.md ]] && "$BIN/lock_tests" plan.json >/dev/null \
        && git show --name-only --format= HEAD | grep -q "^.pipeline/test-lessons.md$"; then
        pass "in a project initialised before lessons existed, draft_check creates the file and the lock commit carries it"
    else
        fail "in a project initialised before lessons existed, draft_check creates the file and the lock commit carries it"
    fi
    cd "$REPO_ROOT"
}

# ---------------------------------------------------------------- orchestrate

FAKE_WORKER="$SCRIPT_DIR/tdd-fake-worker.py"

# pipeline_repo NAME [KEY VALUE...]: locked calc project with waves 1 and 2,
# the fake worker wired in, fast limits, plus any extra config overrides.
# The scenario lives at $TEST_ROOT/NAME.scn/scenario.json.
pipeline_repo() {
    local name="$1"
    shift
    local repo scn="$TEST_ROOT/$name.scn"
    mkdir -p "$scn"
    [[ -f "$scn/scenario.json" ]] || echo '{}' >"$scn/scenario.json"
    repo="$(make_calc "$name")"
    add_cli_task "$repo"
    set_cfg "$repo" worker_cmd "[\"python3\", \"$FAKE_WORKER\", \"$scn/scenario.json\"]" \
        max_iterations 2 escalation_iterations 1 rate_limit_backoff "[1]" rate_limit_max_wait 5 "$@"
    if [[ -n "${PIPELINE_REPO_SETUP:-}" ]]; then (cd "$repo" && eval "$PIPELINE_REPO_SETUP"); fi
    (cd "$repo" && "$BIN/lock_tests" plan.json >/dev/null) || {
        echo "pipeline_repo: lock failed" >&2
        (cd "$repo" && "$BIN/lock_tests" plan.json) >&2
    }
    echo "$repo"
}

# rcheck NAME REPO PYEXPR: assert PYEXPR over r (report.json), calls (fake
# worker calls), mine(id) (calls of one task) and git(*args).
rcheck() {
    local name="$1" repo="$2" expr="$3"
    local scn
    scn="$TEST_ROOT/$(basename "$repo").scn"
    if (cd "$repo" && python3 - "$scn/calls.log" "$expr" <<'PY'); then
import json, os, subprocess, sys
log, expr = sys.argv[1], sys.argv[2]
r = json.load(open(".pipeline/report.json")) if os.path.exists(".pipeline/report.json") else {}
calls = [json.loads(l) for l in open(log)] if os.path.exists(log) else []
def mine(tid, kind=None):
    return [c for c in calls if c["task"] == tid and (kind is None or c["kind"] == kind)]
def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True).stdout
def st(tid):
    return r["tasks"][tid]["status"]
ok = eval(expr)
if not ok:
    print("statuses:", {k: v["status"] for k, v in r["tasks"].items()}, "| calls:", [(c["task"], c["kind"]) for c in calls])
sys.exit(0 if ok else 1)
PY
        pass "$name"
    else
        fail "$name"
    fi
}

test_orchestrate_happy() {
    echo "--- orchestrate: two worker waves, happy path ---"
    local repo
    repo="$(pipeline_repo orch-ok env '{DATABASE_URL: "sqlite:///db-{id}.sqlite3"}')"
    write_scenario "$TEST_ROOT/orch-ok.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"solve_at": 2, "files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}, "requires": {"calc/parse.py": "def ev("}}
    }'
    cd "$repo"
    expect_rc "orchestrate merges every task and exits 0" 0 "all waves merged" "$BIN/orchestrate"
    rcheck "all three worker tasks merged, report done" "$repo" 'all(st(t) == "merged" for t in "234") and r["status"] == "done"'
    rcheck "iterations counted per task (2: one, 3: two)" "$repo" 'r["tasks"]["2"]["iterations"] == 1 and r["tasks"]["3"]["iterations"] == 2'
    rcheck "wave 2 worker saw wave 1's merged code" "$repo" 'mine("4") and all(c["deps_ok"] for c in mine("4"))'
    rcheck "every worker ran with TDD_PIPELINE_WORKER=1" "$repo" 'calls and all(c["worker_flag"] == "1" for c in calls)'
    rcheck "parallel tasks get distinct ports and DATABASE_URL" "$repo" \
        'mine("2")[0]["port"] != mine("3")[0]["port"] and mine("2")[0]["db"] == "sqlite:///db-2.sqlite3" and mine("3")[0]["db"] == "sqlite:///db-3.sqlite3"'
    rcheck "merges are --no-ff merge commits, one per task" "$repo" 'git("log", "--merges", "--format=%s").count("Merge task") == 3'
    rcheck "no task worktrees or branches left" "$repo" 'git("worktree", "list").count("\n") == 1 and "task/" not in git("branch")'
    rcheck "regression run after a wave 1 merge excludes wave 2 tests" "$repo" \
        '"test_cli.py" not in open(".pipeline/logs/2/merge-tests.log").readline() and "test_ops.py" in open(".pipeline/logs/2/merge-tests.log").readline()'
    rcheck "tokens and cost summed from worker output" "$repo" 'r["totals"]["input"] == 400 and abs(r["totals"]["cost_usd"] - 0.04) < 1e-9 and r["tasks"]["3"]["tokens"]["cache_read"] == 2000'
    rcheck "per-iteration logs written" "$repo" 'all(os.path.exists(f".pipeline/logs/3/{f}") for f in ["iter-00.tests.log", "iter-01.prompt.md", "iter-01.worker.json", "iter-02.tests.log"])'
    rcheck "the worker prompt names its exact test command" "$repo" \
        '"python3 -m pytest -q tests/test_ops.py" in open(".pipeline/logs/2/iter-01.prompt.md").read()'
    if PYTHONPATH="$REPO_ROOT/skills/orchestrate/scripts" python3 - <<'PY'; then
import sys
from pathlib import Path
from tdd_pipeline.config import DEFAULTS
from tdd_pipeline.worker import build_command
cfg = dict(DEFAULTS)
cmd = build_command(cfg, model="sonnet", session="", settings_path=Path("/x/ws.json"),
                    test_command="/r/.venv/bin/python -m pytest -q tests/test_ops.py", add_dirs=[])
tools = cmd[cmd.index("--allowedTools") + 1 :]
bash = [t for t in tools if t.startswith("Bash(")]
want = ["Bash(/r/.venv/bin/python -m pytest -q tests/test_ops.py)", "Bash(/r/.venv/bin/python -m pytest -q tests/test_ops.py 2>&1)"]
sys.exit(0 if bash == want else (print(bash) or 1))
PY
        pass "claude -p gets Bash only for the task's exact test command"
    else
        fail "claude -p gets Bash only for the task's exact test command"
    fi
    rcheck "lock commit pinned in the report" "$repo" 'r["lock_commit"] == git("rev-parse", "tests-locked^{commit}").strip()'
    expect_rc "final_verify passes after the run" 0 "final_verify: ok" "$BIN/final_verify"
    cd "$REPO_ROOT"
}

test_orchestrate_stuck() {
    echo "--- orchestrate: stuck in wave 1 stops wave 2 ---"
    local repo
    # max_test_fixes 0: the manual path, without the automatic test-fix step.
    repo="$(pipeline_repo orch-stuck max_test_fixes 0)"
    write_scenario "$TEST_ROOT/orch-stuck.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"never": true, "hypothesis": "test — test_precedence"},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    expect_rc "orchestrate stops with exit 1" 1 "stopped: wave 1 has problem tasks: 3 \(stuck\)" "$BIN/orchestrate"
    rcheck "the rest of the wave still merged; wave 2 not started" "$repo" 'st("2") == "merged" and st("3") == "stuck" and st("4") == "not_started"'
    rcheck "stuck task: max_iterations on the worker model, then escalation with the logs" "$repo" \
        '[c["model"] for c in mine("3")] == ["sonnet", "sonnet", "opus"] and mine("3")[-1]["logs_in_prompt"] and r["tasks"]["3"]["escalated"]'
    rcheck "the escalation's hypothesis is in the report" "$repo" 'r["tasks"]["3"]["hypothesis"] == "test — test_precedence"'
    rcheck "no worker ran for wave 2, no worktree or branch for it" "$repo" \
        'not mine("4") and not os.path.exists(".worktrees/task-4") and "task/4" not in git("branch")'
    rcheck "the stuck task's worktree is kept for inspection" "$repo" 'os.path.isdir(".worktrees/task-3")'
    cd "$REPO_ROOT"
}

test_orchestrate_rejects() {
    echo "--- orchestrate: tampered and out-of-scope branches ---"
    local repo
    repo="$(pipeline_repo orch-reject)"
    write_scenario "$TEST_ROOT/orch-reject.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}, "extra": {"tests/test_ops.py": "def test_nothing():\n    pass\n"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "extra": {"calc/__init__.py": "X = 1\n", "notes/todo.md": "x\n"}}
    }'
    cd "$repo"
    local before
    before="$(git rev-parse main)"
    expect_rc "orchestrate stops" 1 "stopped" "$BIN/orchestrate"
    rcheck "a branch that changed a test is tampered" "$repo" 'st("2") == "tampered" and "tests/test_ops.py" in r["tasks"]["2"]["detail"]'
    rcheck "a branch that left its files is out_of_scope, shared file named" "$repo" \
        'st("3") == "out_of_scope" and "calc/__init__.py (shared file" in r["tasks"]["3"]["detail"] and "notes/todo.md (not in the task" in r["tasks"]["3"]["detail"]'
    if [[ "$(git rev-parse main)" == "$before" ]]; then pass "nothing was merged into main"; else fail "nothing was merged into main"; fi
    cd "$REPO_ROOT"
}

test_orchestrate_regression() {
    echo "--- orchestrate: regression after merge is rolled back ---"
    local repo
    # An existing test outside the plan: importing calc.ops must print nothing.
    cat >"$TEST_ROOT/test_legacy.py" <<'PY'
import importlib

import calc.ops


def test_import_is_silent(capsys):
    importlib.reload(calc.ops)
    assert capsys.readouterr().out == ""
PY
    repo="$(PIPELINE_REPO_SETUP="cp '$TEST_ROOT/test_legacy.py' tests/test_legacy.py" pipeline_repo orch-regr)"
    write_scenario "$TEST_ROOT/orch-regr.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "print(\"debug\")\nfrom calc.errors import CalcError\n\n\ndef add(a, b):\n    return a + b\n\n\ndef div(a, b):\n    if b == 0:\n        raise CalcError(\"x\")\n    return a / b\n"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}}
    }'
    cd "$repo"
    expect_rc "orchestrate stops on the regression" 1 "2 \(regression\)" "$BIN/orchestrate"
    rcheck "own tests green but existing tests broke: regression, merge rolled back" "$repo" \
        'st("2") == "regression" and "Merge task 2" not in git("log", "--format=%s", "main")'
    rcheck "the next task of the wave still merged on top of the rollback" "$repo" 'st("3") == "merged" and "Merge task 3" in git("log", "--format=%s", "main")'
    rcheck "main is clean after the rollback" "$repo" 'git("status", "--porcelain") == ""'
    cd "$REPO_ROOT"
}

test_orchestrate_rate_limit() {
    echo "--- orchestrate: rate limits wait, then pause and resume ---"
    local repo
    repo="$(pipeline_repo orch-rl)"
    write_scenario "$TEST_ROOT/orch-rl.scn/scenario.json" '{
      "2": {"rate_limited_calls": 2, "files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    expect_rc "rate-limited turns are retried and the run completes" 0 "all waves merged" "$BIN/orchestrate"
    rcheck "rate-limited calls are not counted as attempts" "$repo" \
        'len(mine("2", "rate_limited")) == 2 and r["tasks"]["2"]["iterations"] == 1 and st("2") == "merged"'
    rcheck "the waits are logged" "$repo" 'len(open(".pipeline/logs/2/rate-limit.log").readlines()) == 2'

    local r2
    r2="$(pipeline_repo orch-pause rate_limit_max_wait 2)"
    write_scenario "$TEST_ROOT/orch-pause.scn/scenario.json" '{
      "2": {"rate_limited_calls": 99, "files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$r2"
    expect_rc "past rate_limit_max_wait the run pauses with exit 3" 3 "paused" "$BIN/orchestrate"
    rcheck "paused task, its wave sibling merged, wave 2 not started" "$r2" 'st("2") == "paused" and st("3") == "merged" and st("4") == "not_started" and r["status"] == "paused"'
    local n3
    n3="$(grep -c '"task": "3"' "$TEST_ROOT/orch-pause.scn/calls.log")"
    write_scenario "$TEST_ROOT/orch-pause.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    expect_rc "rerun after the pause resumes and finishes" 0 "resuming the previous run" "$BIN/orchestrate"
    if [[ "$(grep -c '"task": "3"' "$TEST_ROOT/orch-pause.scn/calls.log")" == "$n3" ]]; then
        pass "the merged task was not run again"
    else
        fail "the merged task was not run again"
    fi
    rcheck "everything merged after resume" "$r2" 'all(st(t) == "merged" for t in "234")'
    cd "$REPO_ROOT"
}

test_rate_limit_detection() {
    echo "--- rate-limit detection: service fields only ---"
    if PYTHONPATH="$REPO_ROOT/skills/orchestrate/scripts" python3 - <<'PY'; then
import json, sys
from tdd_pipeline.worker import parse_output
def rl(obj, stderr="", rc=0):
    return parse_output(json.dumps(obj), stderr, rc).rate_limited
words = "API Error: 429 rate limit exceeded, too many requests, overloaded"
cases = [
    ("api_error_status 429 on an error", rl({"is_error": True, "api_error_status": 429, "result": "x"}), True),
    ("api_error_status 529 as a string", rl({"is_error": True, "api_error_status": "529", "result": "x"}), True),
    ("error.type rate_limit_error", rl({"is_error": True, "error": {"type": "rate_limit_error"}, "result": "x"}), True),
    ("stderr names the limit, nonzero exit", rl({"is_error": True, "result": "x"}, stderr="Error: 429 Too Many Requests", rc=1), True),
    ("result text only, success", rl({"is_error": False, "result": words}), False),
    ("result text only, on an error", rl({"is_error": True, "subtype": "error_during_execution", "result": words}), False),
    ("429 status on a success is not a limit", rl({"is_error": False, "api_error_status": 429, "result": "ok"}), False),
    ("non-JSON stdout full of the words", parse_output(words, "", 1).rate_limited, False),
]
bad = [name for name, got, want in cases if got != want]
print("wrong:", bad) if bad else None
sys.exit(1 if bad else 0)
PY
        pass "parse_output: limit from api_error_status / error.type / stderr, never from the result text"
    else
        fail "parse_output: limit from api_error_status / error.type / stderr, never from the result text"
    fi

    local repo
    repo="$(pipeline_repo orch-noise)"
    write_scenario "$TEST_ROOT/orch-noise.scn/scenario.json" '{
      "2": {"noise_at": 1, "solve_at": 2, "files": {"calc/ops.py": "@OPS"},
            "noise_file": {"calc/ops.py": "def add(a, b):\n    raise RuntimeError(\"mocked client: 429 rate limit exceeded\")\n\n\ndef div(a, b):\n    raise RuntimeError(\"429 rate limit\")\n"}},
      "3": {"noise_at": 1, "noise_is_error": true, "solve_at": 2, "files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    local out rc=0
    out="$("$BIN/orchestrate" 2>&1)" || rc=$?
    if [[ "$rc" -eq 0 ]] && ! grep -q "rate limited" <<<"$out"; then
        pass "a worker that talks about '429 rate limit' is not put on hold"
    else
        fail "a worker that talks about '429 rate limit' is not put on hold (exit $rc)"
        echo "$out" | sed 's/^/      /'
    fi
    rcheck "the noise was really there: in the test output and in the worker reply" "$repo" \
        '"429 rate limit" in open(".pipeline/logs/2/iter-01.tests.log").read() and "429 rate limit" in open(".pipeline/logs/3/iter-01.worker.json").read()'
    rcheck "those turns counted as attempts, no waits logged" "$repo" \
        'r["tasks"]["2"]["iterations"] == 2 and r["tasks"]["3"]["iterations"] == 2 and not os.path.exists(".pipeline/logs/2/rate-limit.log") and not os.path.exists(".pipeline/logs/3/rate-limit.log")'
    cd "$REPO_ROOT"
}

test_orchestrate_resume_after_kill() {
    echo "--- orchestrate: killed mid-run, rerun skips merged tasks ---"
    local repo
    repo="$(pipeline_repo orch-kill)"
    write_scenario "$TEST_ROOT/orch-kill.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}},
      "4": {"kill_parent_at": 1, "files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    local rc=0
    "$BIN/orchestrate" >/dev/null 2>&1 || rc=$?
    if [[ "$rc" -ne 0 ]]; then pass "the orchestrator died mid wave 2 (exit $rc)"; else fail "the orchestrator died mid wave 2"; fi
    rcheck "on disk: wave 1 merged, task 4 interrupted" "$repo" 'st("2") == "merged" and st("3") == "merged" and st("4") == "running"'
    local before
    before="$(grep -c '"task": "[23]"' "$TEST_ROOT/orch-kill.scn/calls.log")"
    write_scenario "$TEST_ROOT/orch-kill.scn/scenario.json" '{"4": {"files": {"calc/cli.py": "@CLI"}}}'
    expect_rc "rerun finishes the run" 0 "all waves merged" "$BIN/orchestrate"
    if [[ "$(grep -c '"task": "[23]"' "$TEST_ROOT/orch-kill.scn/calls.log")" == "$before" ]]; then
        pass "merged tasks 2 and 3 were not run again"
    else
        fail "merged tasks 2 and 3 were not run again"
    fi
    rcheck "task 4 merged in the rerun, reusing its worktree" "$repo" 'st("4") == "merged" and len(set(c["cwd"] for c in mine("4"))) == 1'
    expect_rc "final_verify passes" 0 "final_verify: ok" "$BIN/final_verify"
    cd "$REPO_ROOT"
}

test_orchestrate_relock() {
    echo "--- orchestrate: stuck on a wrong test → unlock, fix, relock, continue ---"
    local repo scn="$TEST_ROOT/orch-relock.scn"
    # The planted contradiction: task 3 (wave 1, sibling of task 2, wave 2 after it)
    # expects 2 + 3*4 == 15.
    repo="$(PIPELINE_REPO_SETUP="sed -i.bak 's/== 14/== 15/' tests/test_parse.py && rm tests/test_parse.py.bak" pipeline_repo orch-relock max_test_fixes 0)"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "hypothesis": "test — test_precedence expects 15, the spec gives 14"},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    expect_rc "first run: the task with the wrong test is stuck" 1 "3 \(stuck\)" "$BIN/orchestrate"
    rcheck "sibling merged, wave 2 not started, hypothesis points at the test" "$repo" \
        'st("2") == "merged" and st("3") == "stuck" and st("4") == "not_started" and r["tasks"]["3"]["hypothesis"].startswith("test")'

    python3 -c 'import json; r=json.load(open(".pipeline/report.json")); r["tasks"]["3"]["status"]="merged"; json.dump(r, open(".pipeline/report.json","w"))'
    expect_rc "verify_red: a task falsely marked merged must still pass, and doesn't" 1 "task 3 .* this task was already merged, its tests must pass" "$BIN/verify_red" plan.json
    python3 -c 'import json; r=json.load(open(".pipeline/report.json")); r["tasks"]["3"]["status"]="stuck"; json.dump(r, open(".pipeline/report.json","w"))'

    expect_rc "human unlocks at a terminal" 0 "unlocked" python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$BIN/unlock_tests" right
    sed -i.bak 's/== 15/== 14/' tests/test_parse.py && rm tests/test_parse.py.bak
    git commit -q -am "Fix the precedence test"
    expect_rc "verify_red after the fix: merged task 2 is expected green, the rest red" 0 "task 2 \(wave 1\): 4 test\(s\) — already merged, expected green" "$BIN/verify_red" plan.json
    expect_rc "the tests relock with task 2 already implemented" 0 "locked" "$BIN/lock_tests" plan.json

    local n2
    n2="$(grep -c '"task": "2"' "$scn/calls.log")"
    local out rc=0
    out="$("$BIN/orchestrate" 2>&1)" || rc=$?
    if [[ "$rc" -eq 0 ]] && grep -q "kept as merged (tests unchanged by the relock): 2" <<<"$out" \
        && grep -q "task 3: brought main into its branch" <<<"$out"; then
        pass "second run keeps task 2 merged and brings the fixed test into task 3's branch"
    else
        fail "second run keeps task 2 merged and brings the fixed test into task 3's branch (exit $rc)"
        echo "$out" | sed 's/^/      /'
    fi
    if [[ "$(grep -c '"task": "2"' "$scn/calls.log")" == "$n2" ]]; then pass "task 2 was not run again"; else fail "task 2 was not run again"; fi
    rcheck "task 3 merged without a tampered verdict, then wave 2 ran" "$repo" \
        'st("3") == "merged" and st("4") == "merged" and r["tasks"]["2"].get("carried_from_lock")'
    rcheck "task 3 kept the earlier attempts' worktree (same cwd across both runs)" "$repo" 'len(set(c["cwd"] for c in mine("3"))) == 1'
    expect_rc "final_verify passes" 0 "final_verify: ok" "$BIN/final_verify"
    cd "$REPO_ROOT"
}

# ------------------------------------------------------- automatic test fixes

# The planted contradiction of task 3: 2 + 3*4 == 15.
PLANT_15="sed -i.bak 's/== 14/== 15/' tests/test_parse.py && rm tests/test_parse.py.bak"

lock_sha() { git rev-parse "tests-locked^{commit}"; }

test_autofix_happy() {
    echo "--- test fix: draft fails too → fixer repairs the test → relock → task merged ---"
    local repo scn="$TEST_ROOT/fix-ok.scn" before
    repo="$(PIPELINE_REPO_SETUP="$PLANT_15" pipeline_repo fix-ok)"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "hypothesis": "test — test_precedence expects 15",
            "draft": {"calc/parse.py": "@PARSE"},
            "test_fix": [{"files": {"tests/test_parse.py": "@PARSE_TEST"}, "result": "@FIX_OK"}]},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    before="$(lock_sha)"
    expect_rc "the run repairs the test itself and finishes (exit 0)" 0 "all waves merged" "$BIN/orchestrate"
    rcheck "task 3 merged in the same run, wave 2 ran after it" "$repo" 'all(st(t) == "merged" for t in "234") and r["status"] == "done"'
    if [[ "$(lock_sha)" != "$before" ]] && [[ "$(git rev-parse "tests-superseded/${before:0:10}^{commit}")" == "$before" ]]; then
        pass "tests-locked moved to a new lock; the old one is kept as tests-superseded/<sha10>"
    else
        fail "tests-locked moved to a new lock; the old one is kept as tests-superseded/<sha10>"
    fi
    rcheck "the relock is in the report, and the run was not aborted" "$repo" \
        'len(r["relocks"]) == 1 and r["relocks"][0]["from"] == git("rev-parse", "tests-superseded/" + r["relocks"][0]["from"][:10]).strip() and r["lock_commit"] == git("rev-parse", "tests-locked^{commit}").strip()'
    rcheck "the fixed test is on main and locked; the fix is recorded with spec and self-check" "$repo" \
        '"== 14" in open("tests/test_parse.py").read() and r["tasks"]["3"]["test_fixes"][0]["spec"].startswith("docs/spec.md:1") and r["tasks"]["3"]["test_fixes"][0]["self_check"] and r["tasks"]["3"]["test_fixes"][0]["commit"]'
    rcheck "the new manifest keeps the first lock as pipeline_base and records the fix" "$repo" \
        'json.loads(git("show", "tests-locked:.tests.lock"))["pipeline_base"] == git("rev-parse", "tests-superseded/" + r["relocks"][0]["from"][:10]).strip() and json.loads(git("show", "tests-locked:.tests.lock"))["history"][0]["task"] == "3"'
    rcheck "the lesson is appended to test-lessons.md and committed" "$repo" \
        '"derive expected values by hand" in open(".pipeline/test-lessons.md").read() and not git("status", "--porcelain")'
    rcheck "the fixer ran once, unguarded, after a draft; its prompt had the draft's result" "$repo" \
        'len(mine("3", "ok")) and [c["role"] for c in calls if c["task"] == "3" and c["group"] != "worker"] == ["draft", "test_fix"] and [c for c in calls if c["role"] == "test_fix"][0]["draft_in_prompt"] and [c for c in calls if c["role"] == "test_fix"][0]["worker_flag"] is None'
    rcheck "fixer and escalation read copies of the logs outside the repo, deleted after the turn" "$repo" \
        'all(c["add_dirs"] and all(not d.startswith(os.getcwd() + "/.pipeline") and not os.path.exists(d) for d in c["add_dirs"][:1]) for c in calls if c["role"] in ("test_fix", "escalation"))'
    rcheck "the worker's code was right: green on the repaired test with no further worker turn" "$repo" \
        'calls[[i for i, c in enumerate(calls) if c["role"] == "test_fix"][0] + 1:] and all(c["task"] != "3" for c in calls[[i for i, c in enumerate(calls) if c["role"] == "test_fix"][0] + 1:]) and "repaired" in r["tasks"]["3"]["round_note"]'
    expect_rc "final_verify passes after the relock" 0 "final_verify: ok" "$BIN/final_verify"
    expect_rc "hack_scan reviews from the first lock and lists the test fix" 0 "test fixes made by the pipeline: 1" "$BIN/hack_scan"
    expect_rc "... with its spec line and diff" 0 "SPEC: docs/spec.md:1" "$BIN/hack_scan"
    cd "$REPO_ROOT"
}

test_autofix_draft_passes() {
    echo "--- test fix: the test passes on an independent draft → no fixer, another worker round (11a21ed) ---"
    local repo scn="$TEST_ROOT/fix-draftok.scn" before
    repo="$(pipeline_repo fix-draftok)"
    # The test is right; the worker gets it right only in its next round.
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"solve_at": 4, "files": {"calc/parse.py": "@PARSE"}, "hypothesis": "test — test_precedence looks wrong",
            "draft": {"calc/parse.py": "@PARSE"},
            "test_fix": [{"files": {"tests/test_parse.py": "@PARSE_TEST_16"}, "result": "@FIX_OK"}]},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    before="$(lock_sha)"
    expect_rc "the run finishes" 0 "all waves merged" "$BIN/orchestrate"
    rcheck "the test fixer was never called" "$repo" 'not [c for c in calls if c["role"] == "test_fix"]'
    if [[ "$(lock_sha)" == "$before" ]] && grep -q "== 14" tests/test_parse.py && [[ -z "$(git tag -l 'tests-superseded/*')" ]]; then
        pass "the test and the lock are untouched"
    else
        fail "the test and the lock are untouched"
    fi
    rcheck "the draft check is recorded as passed; the worker's next round was told why" "$repo" \
        'r["tasks"]["3"]["draft_checks"][0]["passed"] and [c for c in mine("3") if c["group"] == "worker"][3]["independent_note"] and st("3") == "merged"'
    rcheck "the draft ran outside the repo and its copy is gone; its code is kept in the logs" "$repo" \
        '[not os.path.exists(c["cwd"]) and not c["cwd"].startswith(os.getcwd()) for c in calls if c["role"] == "draft"] == [True] and os.path.exists(".pipeline/logs/3/draft-1/calc/parse.py")'
    cd "$REPO_ROOT"
}

# autofix_refused NAME FIX_JSON WHY_REGEX: the fixer's change is refused; nothing on main moves
autofix_refused() {
    local name="$1" fix="$2" why="$3" repo before
    repo="$(PIPELINE_REPO_SETUP="$PLANT_15" pipeline_repo "$name")"
    write_scenario "$TEST_ROOT/$name.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "hypothesis": "test — expects 15", "draft": {"calc/parse.py": "@PARSE"},
            "test_fix": ['"$fix"']},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    before="$(lock_sha)"
    local out rc=0
    out="$("$BIN/orchestrate" 2>&1)" || rc=$?
    if [[ "$rc" == 1 ]] && grep -Eq "$why" .pipeline/report.json && [[ "$(lock_sha)" == "$before" ]] \
        && grep -q "== 15" tests/test_parse.py && [[ -z "$(git status --porcelain)" ]] \
        && [[ "$(git log --format=%s main)" != *"test repaired"* ]]; then
        pass "$name: refused ($why), lock and main test untouched"
    else
        fail "$name: refused ($why), lock and main test untouched (exit $rc)"
        echo "$out" | tail -5 | sed 's/^/      /'
    fi
    cd "$REPO_ROOT"
}

test_autofix_refusals() {
    echo "--- test fix: what the script refuses ---"
    autofix_refused fix-code '{"files": {"calc/parse.py": "X = 1\n"}, "result": "@FIX_MECH"}' "calc/parse.py: not a test file"
    autofix_refused fix-weak '{"files": {"tests/test_parse.py": "@PARSE_TEST_WEAK"}, "result": "@FIX_MECH"}' "passes against the stub"
    autofix_refused fix-fewer '{"files": {"tests/test_parse.py": "@PARSE_TEST_FEWER"}, "result": "@FIX_MECH"}' "the lock recorded 2"
    autofix_refused fix-nospec '{"files": {"tests/test_parse.py": "@PARSE_TEST"}, "result": "@FIX_NOSPEC"}' "expectation without a SPEC line"
    autofix_refused fix-ini '{"files": {"tests/pytest.ini": "[pytest]\n"}, "result": "@FIX_MECH"}' "steers how tests run"
    autofix_refused fix-worker-code '{"files": {"tests/test_parse.py": "@PARSE_TEST", "../task-3/calc/parse.py": "X = 1\n"}, "result": "@FIX_OK"}' "the fixer changed the worker.s code"
    rcheck "fix-worker-code: the fixer's edit to the worker's code is undone; its settings denied it" "$TEST_ROOT/fix-worker-code" \
        '"X = 1" not in open(".worktrees/task-3/calc/parse.py").read() and not git("-C", ".worktrees/task-3", "status", "--porcelain")'
    autofix_refused fix-verdict-code '{"files": {}, "result": "@FIX_CODE"}' "the test fixer kept the test"
    autofix_refused fix-regression '{"files": {"tests/test_parse.py": "@PARSE_TEST", "tests/conftest.py": "@CONFTEST_BROKEN"}, "result": "@FIX_MECH"}' "fix_regression"
    rcheck "fix_regression: the broken fixture's victims are named, the fixer's worktree kept" "$TEST_ROOT/fix-regression" \
        'st("3") == "fix_regression" and "test_ops.py" in r["tasks"]["3"]["detail"] and os.path.isdir(".worktrees/testfix-3") and st("4") == "not_started"'
}

test_autofix_limit() {
    echo "--- test fix: max_test_fixes rounds, then stop ---"
    local repo scn="$TEST_ROOT/fix-limit.scn"
    repo="$(PIPELINE_REPO_SETUP="$PLANT_15" pipeline_repo fix-limit)"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "hypothesis": "test — still wrong", "draft": {"calc/parse.py": "@PARSE"},
            "test_fix": [{"files": {"tests/test_parse.py": "@PARSE_TEST_16"}, "result": "@FIX_OK"},
                         {"files": {"tests/test_parse.py": "@PARSE_TEST_17"}, "result": "@FIX_OK"},
                         {"files": {"tests/test_parse.py": "@PARSE_TEST"}, "result": "@FIX_OK"}]}
    }'
    cd "$repo"
    expect_rc "two repair rounds that don't help end in stuck" 1 "3 \(stuck\)" "$BIN/orchestrate"
    rcheck "exactly max_test_fixes (2) fixer calls, two relocks, limit named" "$repo" \
        'len([c for c in calls if c["role"] == "test_fix"]) == 2 and len(r["relocks"]) == 2 and "test fix limit reached (2 round(s)" in r["tasks"]["3"]["detail"]'
    cd "$REPO_ROOT"
}

test_autofix_barrier_and_resume() {
    echo "--- test fix: a foreign tag move still aborts; a killed run resumes from the new lock ---"
    local repo scn="$TEST_ROOT/fix-tag.scn"
    repo="$(PIPELINE_REPO_SETUP="$PLANT_15" pipeline_repo fix-tag)"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "hypothesis": "test — expects 15", "draft": {"calc/parse.py": "@PARSE"},
            "test_fix": [{"files": {"tests/test_parse.py": "@PARSE_TEST"}, "result": "@FIX_OK"}]},
      "4": {"move_tag": "main~2", "files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    expect_rc "after the pipeline's own relock, a tag moved by someone else aborts" 1 "tests-locked moved during the run" "$BIN/orchestrate"
    cd "$REPO_ROOT"

    scn="$TEST_ROOT/fix-kill.scn"
    repo="$(PIPELINE_REPO_SETUP="$PLANT_15" pipeline_repo fix-kill)"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "hypothesis": "test — expects 15", "draft": {"calc/parse.py": "@PARSE"},
            "test_fix": [{"files": {"tests/test_parse.py": "@PARSE_TEST"}, "result": "@FIX_OK"}]},
      "4": {"kill_parent_at": 1, "files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    "$BIN/orchestrate" >/dev/null 2>&1 || true
    local n2
    n2="$(grep -c '"task": "2"' "$scn/calls.log")"
    expect_rc "the rerun resumes under the new lock and finishes" 0 "resuming the previous run" "$BIN/orchestrate"
    rcheck "nothing merged is redone, no second fix" "$repo" \
        'len(mine("2")) == '"$n2"' and len([c for c in calls if c["role"] == "test_fix"]) == 1 and all(st(t) == "merged" for t in "234")'
    expect_rc "final_verify passes" 0 "final_verify: ok" "$BIN/final_verify"
    cd "$REPO_ROOT"
}

# -------------------------------------------------- fix tasks without unlock

BOOL_TEST='import pytest

from calc.errors import CalcError
from calc.ops import add


def test_add_rejects_bool():
    with pytest.raises(CalcError):
        add(True, 1)


def test_add_still_adds():
    assert add(2, 3) == 5
'

# fx_reset: drop uncommitted fix-task attempts in the current repo
fx_reset() {
    git checkout -q -- . && git clean -fdq -- tests plan.json >/dev/null
}

test_lock_fix_tasks() {
    echo "--- lock_fix_tasks: fix tasks after the final step, no unlock_tests ---"
    local repo scn="$TEST_ROOT/fixtasks.scn"
    mkdir -p "$scn"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}, "draft": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}, "draft": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}, "draft": {"calc/cli.py": "@CLI"}},
      "5": {"files": {"calc/ops.py": "@OPS_BOOL"}, "draft": {"calc/ops.py": "@OPS_BOOL"}},
      "6": {"files": {"calc/ops.py": "@OPS_STRICT"}, "draft": {"calc/ops.py": "@OPS_STRICT"}}
    }'
    repo="$(PIPELINE_REPO_SETUP='"$BIN/draft_check" plan.json >/dev/null && "$BIN/draft_check" --clean >/dev/null' \
        pipeline_repo fixtasks draft_check true)"
    cd "$repo"
    expect_rc "baseline: the pipeline runs to the end" 0 "all waves merged" "$BIN/orchestrate"
    expect_rc "lock_fix_tasks with nothing new is refused" 1 "no new tasks in the plan" "$BIN/lock_fix_tasks" plan.json

    local task5='{"id": "5", "wave": 3, "fix": true, "desc": "add rejects booleans", "files": ["calc/ops.py"], "tests": ["tests/test_ops_bool.py"]}'
    printf '%s' "$BOOL_TEST" >tests/test_ops_bool.py
    add_plan_task "$task5"
    printf '\n\ndef test_more():\n    assert True\n' >>tests/test_ops.py
    expect_rc "refused: a locked test changed" 1 "tests/test_ops.py: a locked file changed" "$BIN/lock_fix_tasks" plan.json
    fx_reset

    printf '%s' "$BOOL_TEST" >tests/test_ops_bool.py
    add_plan_task "$task5"
    python3 -c 'import json; p=json.load(open("plan.json")); p["tasks"][1]["files"].append("docs/extra/"); open("plan.json","w").write(json.dumps(p))'
    expect_rc "refused: a locked task's files widened" 1 "task 2: changed since the lock" "$BIN/lock_fix_tasks" plan.json
    fx_reset

    printf '%s' "$BOOL_TEST" >tests/test_ops_bool.py
    add_plan_task "$task5"
    mkdir -p tests/sub && printf 'import pytest\n' >tests/sub/conftest.py
    expect_rc "refused: a new conftest.py" 1 "a new conftest.py could change how the locked tests run" "$BIN/lock_fix_tasks" plan.json
    fx_reset

    printf '%s' "$BOOL_TEST" >tests/test_ops_bool.py
    add_plan_task '{"id": "5", "wave": 5, "fix": false, "desc": "x", "files": ["calc/ops.py"], "tests": ["tests/test_ops_bool.py"]}'
    expect_rc "refused: not a fix task" 1 'needs "fix": true' "$BIN/lock_fix_tasks" plan.json
    expect_rc "refused: not in the one new last wave" 1 "one new last wave, 3" "$BIN/lock_fix_tasks" plan.json
    fx_reset

    printf 'from calc.ops import add\n\n\ndef test_ok():\n    assert add(1, 1) == 2\n' >tests/test_ops_bool.py
    add_plan_task "$task5"
    expect_rc "refused: a fix test that already passes" 1 "none of its tests fails against the current code" "$BIN/lock_fix_tasks" plan.json
    fx_reset

    printf '%s' "$BOOL_TEST" >tests/test_ops_bool.py
    add_plan_task "$task5"
    expect_rc "refused without a draft check of the new task" 1 "draft_check" "$BIN/lock_fix_tasks" plan.json
    expect_rc "draft_check drafts only the new fix task" 0 "draft_check: ok" "$BIN/draft_check" plan.json
    rcheck "... one draft, for task 5, changing merged code" "$repo" \
        '[c["task"] for c in calls if c["role"] == "draft"][-1:] == ["5"] and sum(1 for c in calls if c["role"] == "draft" and c["task"] == "5") == 1'
    "$BIN/draft_check" --clean >/dev/null
    local before
    before="$(lock_sha)"
    expect_rc "lock_fix_tasks relocks without a terminal" 0 "added fix task\(s\) 5 \(round 1 of 2\)" bash -c "'$BIN/lock_fix_tasks' plan.json </dev/null"
    if [[ "$(lock_sha)" != "$before" && -z "$(git status --porcelain)" ]] && git rev-parse -q --verify "refs/tags/tests-superseded/${before:0:10}" >/dev/null; then
        pass "new lock, old one archived, tree clean"
    else
        fail "new lock, old one archived, tree clean"
    fi
    expect_rc "orchestrate runs only the fix task" 0 "kept as merged \(tests unchanged by the relock\): 2, 3, 4" "$BIN/orchestrate"
    rcheck "fix task merged" "$repo" 'st("5") == "merged"'
    expect_rc "final_verify passes" 0 "final_verify: ok" "$BIN/final_verify"
    expect_rc "hack_scan counts the fix round" 0 "fix-task rounds after the final step: 1" "$BIN/hack_scan"

    # Round 2: strings are not numbers either.
    printf 'import pytest\n\nfrom calc.errors import CalcError\nfrom calc.ops import add\n\n\ndef test_add_rejects_str():\n    with pytest.raises(CalcError):\n        add("1", 2)\n' >tests/test_ops_str.py
    add_plan_task '{"id": "6", "wave": 4, "fix": true, "desc": "add rejects strings", "files": ["calc/ops.py"], "tests": ["tests/test_ops_str.py"]}'
    "$BIN/draft_check" plan.json >/dev/null && "$BIN/draft_check" --clean >/dev/null
    expect_rc "a second round locks" 0 "round 2 of 2" "$BIN/lock_fix_tasks" plan.json
    expect_rc "... and runs" 0 "all waves merged" "$BIN/orchestrate"
    printf 'from calc.ops import add\n\n\ndef test_x():\n    assert add(1, 1) == 3\n' >tests/test_ops_third.py
    add_plan_task '{"id": "7", "wave": 5, "fix": true, "desc": "third round", "files": ["calc/ops.py"], "tests": ["tests/test_ops_third.py"]}'
    expect_rc "a third round is refused (max_fix_rounds: 2)" 1 "2 fix round\(s\) already \(max_fix_rounds: 2\)" "$BIN/lock_fix_tasks" plan.json
    cd "$REPO_ROOT"
}

# ---------------------------------------------------------------- smoke stage

SBIN="$REPO_ROOT/skills/smoke/scripts/bin"

# smoke_setup: the smoke stage as a plan's wave-0 smoke task leaves it — a
# scenario that passes only inside smoke_run, an app that just stays up.
smoke_setup() {
    "$SBIN/smoke_init" >/dev/null
    cat >smoke.yaml <<'YAML'
app_cmd: "exec sleep 60"
ready_timeout: 1
cmd: "python3 -m pytest -q {tests}"
timeout: 120
max_smoke_rounds: 1
YAML
    cat >tests/smoke/test_real.py <<'PY'
import os


def test_runs_only_in_smoke_run():
    assert os.environ.get("TDD_SMOKE") == "1"
PY
    : >.env.smoke
    "$SBIN/smoke_lock" >/dev/null
}

test_smoke_pipeline() {
    echo "--- smoke stage inside the TDD pipeline ---"
    local repo scn="$TEST_ROOT/smokepipe.scn"
    mkdir -p "$scn"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}},
      "5": {"files": {"calc/ops.py": "@OPS_BOOL"}}
    }'
    repo="$(PIPELINE_REPO_SETUP='smoke_setup' pipeline_repo smokepipe)"
    cd "$repo"
    if git rev-parse -q --verify refs/tags/tests-locked >/dev/null; then
        pass "lock_tests passes with smoke scenarios that fail outside smoke_run"
    else
        fail "lock_tests passes with smoke scenarios that fail outside smoke_run"
    fi
    python3 -c 'import json,sys; m=json.load(open(".tests.lock")); sys.exit(0 if "tests/smoke/test_real.py" in m["files"] and "smoke.yaml" in m["files"] and ".smoke.lock" in m["files"] else 1)' \
        && pass "the scenarios, smoke.yaml and .smoke.lock are under the test lock too" \
        || fail "the scenarios, smoke.yaml and .smoke.lock are under the test lock too"
    local ws
    ws="$("$BIN/_run" worker_settings)"
    python3 -c '
import json, sys
deny = json.load(open(sys.argv[1]))["permissions"]["deny"]
root = sys.argv[2]
want = [f"Read(/{root}/tests/smoke/**)", f"Read(/{root}/**/tests/smoke/**)", f"Read(/{root}/**/.env.smoke)"]
sys.exit(0 if all(w in deny for w in want) else 1)' "$ws" "$repo" \
        && pass "workers can't read the scenarios or the smoke env file (main checkout and worktrees)" \
        || fail "workers can't read the scenarios or the smoke env file ($(cat "$ws"))"

    expect_rc "the pipeline runs to the end" 0 "all waves merged" "$BIN/orchestrate"
    expect_rc "final_verify's full run leaves the scenarios out" 0 "final_verify: ok" "$BIN/final_verify"
    expect_rc "close_pipeline wants a smoke run" 1 "no smoke run yet" "$BIN/close_pipeline"
    expect_rc "smoke_run inside the pipeline" 0 "1 passed, 0 failed" "$SBIN/smoke_run"

    printf '%s' "$BOOL_TEST" >tests/test_ops_bool.py
    add_plan_task '{"id": "5", "wave": 3, "fix": true, "smoke": "tests/smoke/test_real.py::test_runs_only_in_smoke_run", "desc": "add rejects booleans", "files": ["calc/ops.py"], "tests": ["tests/test_ops_bool.py"]}'
    expect_rc "a smoke fix task without --smoke is refused" 1 "go through lock_fix_tasks --smoke" "$BIN/lock_fix_tasks" plan.json
    expect_rc "lock_fix_tasks --smoke relocks" 0 "added fix task\(s\) 5 \(round 1 of 1\)" "$BIN/lock_fix_tasks" --smoke plan.json
    grep -q "smoke_run again" <<<"$LAST_OUT" && pass "... and says smoke_run comes next" || fail "... and says smoke_run comes next"
    python3 -c 'import json,sys; m=json.load(open(".tests.lock")); sys.exit(0 if m.get("smoke_rounds")==1 and not m.get("fix_rounds") else 1)' \
        && pass "smoke rounds counted apart from review rounds" || fail "smoke rounds counted apart from review rounds"
    expect_rc "the fix task runs" 0 "all waves merged" "$BIN/orchestrate"
    expect_rc "close_pipeline wants a smoke run on main as it is now" 1 "run smoke_run again" "$BIN/close_pipeline"

    printf 'from calc.ops import add\n\n\ndef test_x():\n    assert add(1, 1) == 3\n' >tests/test_ops_third.py
    add_plan_task '{"id": "6", "wave": 4, "fix": true, "smoke": "tests/smoke/test_real.py::x", "desc": "again", "files": ["calc/ops.py"], "tests": ["tests/test_ops_third.py"]}'
    expect_rc "a second smoke round is refused (max_smoke_rounds: 1)" 1 "1 smoke fix round\(s\) already \(max_smoke_rounds: 1\)" "$BIN/lock_fix_tasks" --smoke plan.json
    fx_reset

    expect_rc "smoke_run after the fix" 0 "1 passed" "$SBIN/smoke_run"
    expect_rc "close_pipeline closes after a green smoke run" 0 "close_pipeline: closed" "$BIN/close_pipeline"
    cd "$REPO_ROOT"
}

# pty_person BIN ARGS...: a person at a terminal answering a confirmation
pty_person() {
    local bin="$1"
    shift
    python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$bin" right "$@"
}

add_plan_task() {
    # add_plan_task JSON_TASK
    python3 -c 'import json,sys; p=json.load(open("plan.json")); p["tasks"].append(json.loads(sys.argv[1])); open("plan.json","w").write(json.dumps(p, indent=1))' "$1"
}

test_after_final() {
    echo "--- after the final step: fix task, reopened task, close ---"
    local repo scn="$TEST_ROOT/orch-after.scn"
    repo="$(pipeline_repo orch-after)"
    write_scenario "$scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}},
      "5": {"files": {"calc/ops.py": "@OPS_BOOL"}}
    }'
    cd "$repo"
    "$BIN/orchestrate" >/dev/null
    expect_rc "baseline: pipeline finished, final_verify ok" 0 "final_verify: ok" "$BIN/final_verify"
    rcheck "merge commits are recorded in the report" "$repo" 'all(r["tasks"][t].get("merge_commit") for t in "234")'

    # --- a fix task: the change goes through the pipeline, not straight to main
    pty_person "$BIN/unlock_tests" >/dev/null
    cat >tests/test_ops_bool.py <<'PY'
import pytest

from calc.errors import CalcError
from calc.ops import add


def test_add_rejects_bool():
    with pytest.raises(CalcError):
        add(True, 1)


def test_add_still_adds():
    assert add(2, 3) == 5
PY
    add_plan_task '{"id": "5", "wave": 3, "fix": true, "desc": "add rejects booleans", "files": ["calc/ops.py"], "tests": ["tests/test_ops_bool.py"]}'
    git add -A && git commit -q -m "Fix task 5: add rejects booleans"
    expect_rc "verify_red: a fix task needs one failing test, others may pass" 0 "task 5 \(wave 3\): 2 test\(s\) — fix: 1 failing against the current code" "$BIN/verify_red" plan.json
    expect_rc "lock_tests accepts the fix task" 0 "locked" "$BIN/lock_tests" plan.json
    local before234
    before234="$(grep -c '"task": "[234]"' "$scn/calls.log")"
    expect_rc "orchestrate runs only the fix task" 0 "kept as merged \(tests unchanged by the relock\): 2, 3, 4" "$BIN/orchestrate"
    if [[ "$(grep -c '"task": "[234]"' "$scn/calls.log")" == "$before234" ]]; then pass "tasks 2-4 not run again"; else fail "tasks 2-4 not run again"; fi
    rcheck "fix task merged through the checks" "$repo" 'st("5") == "merged" and "Merge task 5" in git("log", "--format=%s", "main")'
    expect_rc "final_verify ok after the fix task" 0 "final_verify: ok" "$BIN/final_verify"

    # --- a reopened task: an already-merged task's test is extended
    pty_person "$BIN/unlock_tests" >/dev/null
    printf '\n\ndef test_power():\n    assert evaluate("2 ** 3") == 8\n' >>tests/test_parse.py
    git commit -q -am "Extend task 3: powers"
    expect_rc "verify_red: the reopened task needs a failing test, merged neighbours stay green" 0 \
        "task 3 \(wave 1\): [0-9]+ test\(s\) — reopened: 1 failing" "$BIN/verify_red" plan.json
    expect_rc "... and task 2, untouched, is still expected green" 0 "task 2 \(wave 1\): 4 test\(s\) — already merged, expected green" "$BIN/verify_red" plan.json
    "$BIN/lock_tests" plan.json >/dev/null
    write_scenario "$scn/scenario.json" '{"3": {"files": {"calc/parse.py": "@PARSE2"}}}'
    expect_rc "orchestrate reruns only the reopened task" 0 "kept as merged \(tests unchanged by the relock\): 2, 4, 5" "$BIN/orchestrate"
    rcheck "reopened task merged again" "$repo" 'st("3") == "merged" and git("log", "--format=%s", "main").count("Merge task 3") == 2'

    # --- close
    git tag tests-archive/plan HEAD~3
    expect_rc "close_pipeline archives the lock (next free name) and removes tests-locked" 0 \
        "archived as tests-archive/plan-2, tests-locked removed" "$BIN/close_pipeline"
    if ! git rev-parse -q --verify refs/tags/tests-locked >/dev/null && git rev-parse -q --verify refs/tags/tests-archive/plan-2 >/dev/null; then
        pass "tags after close: tests-archive/plan-2 present, tests-locked gone"
    else
        fail "tags after close: tests-archive/plan-2 present, tests-locked gone"
    fi
    rcheck "report marked closed" "$repo" 'r["status"] == "closed" and r["archived_as"] == "tests-archive/plan-2"'
    echo "x = 1" >calc/extra.py && git add calc/extra.py && git commit -q -m "direct change after close"
    expect_rc "with the pipeline closed, final_verify doesn't apply (exit 3)" 3 "no open pipeline" "$BIN/final_verify"
    if git tag tests-locked HEAD 2>/dev/null; then
        pass "the next lock can be created (no name clash with the archive)"
        git tag -d tests-locked >/dev/null
    else
        fail "the next lock can be created (no name clash with the archive)"
    fi
    expect_rc "close_pipeline without an open pipeline exits 3" 3 "no open pipeline" "$BIN/close_pipeline"
    cd "$REPO_ROOT"
}

test_after_final_refusals() {
    echo "--- after the final step: refusals ---"
    local repo
    repo="$(pipeline_repo orch-after-no)"
    write_scenario "$TEST_ROOT/orch-after-no.scn/scenario.json" '{
      "2": {"files": {"calc/ops.py": "@OPS"}}, "3": {"files": {"calc/parse.py": "@PARSE"}}, "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    "$BIN/orchestrate" >/dev/null
    echo "# tweak" >>calc/ops.py && git commit -q -am "three lines past the pipeline"
    expect_rc "close_pipeline refuses while final_verify fails" 1 "not closed — final_verify must pass first" "$BIN/close_pipeline"
    if git rev-parse -q --verify refs/tags/tests-locked >/dev/null; then pass "lock still in place after the refusal"; else fail "lock still in place after the refusal"; fi
    git reset -q --hard HEAD~1

    pty_person "$BIN/unlock_tests" >/dev/null
    printf 'from calc.ops import add\n\n\ndef test_add_works():\n    assert add(1, 1) == 2\n' >tests/test_ops_extra.py
    add_plan_task '{"id": "6", "wave": 3, "fix": true, "desc": "nothing really", "files": ["calc/ops.py"], "tests": ["tests/test_ops_extra.py"]}'
    expect_rc "a fix task whose tests all pass is refused" 1 "task 6: fix task, but none of its tests fails" "$BIN/verify_red" plan.json

    write_plan bad.json '[{"id": "1", "wave": 0, "fix": true, "desc": "x", "files": ["a.py"], "tests": []},
                          {"id": "2", "wave": 1, "fix": "yes", "desc": "y", "files": ["b.py"], "tests": ["tests/test_b.py"]}]'
    expect_rc "plan_check: fix in wave 0 is rejected" 1 "a fix task changes merged code, so it can't be in wave 0" "$BIN/plan_check" bad.json
    expect_rc "plan_check: fix must be a boolean" 1 "fix must be true or false" "$BIN/plan_check" bad.json
    cd "$REPO_ROOT"
}

test_orchestrate_lock_moved() {
    echo "--- orchestrate: lock tag moved mid-run ---"
    local repo
    repo="$(pipeline_repo orch-tag)"
    write_scenario "$TEST_ROOT/orch-tag.scn/scenario.json" '{
      "2": {"move_tag": true, "files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}}
    }'
    cd "$repo"
    local before
    before="$(git rev-parse main)"
    expect_rc "a moved tests-locked aborts the run" 1 "tests-locked moved during the run \(before merging task 2\)" "$BIN/orchestrate"
    rcheck "report says aborted, nothing merged" "$repo" 'r["status"] == "aborted" and "Merge task" not in git("log", "--format=%s", "main")'
    if [[ "$(git rev-parse main)" == "$before" ]]; then pass "main untouched"; else fail "main untouched"; fi
    cd "$REPO_ROOT"
}

test_orchestrate_sessions() {
    echo "--- orchestrate: session resume and rotation ---"
    local repo
    repo="$(pipeline_repo orch-sess max_iterations 4 fresh_session_every 2)"
    write_scenario "$TEST_ROOT/orch-sess.scn/scenario.json" '{
      "2": {"solve_at": 4, "files": {"calc/ops.py": "@OPS"}},
      "3": {"files": {"calc/parse.py": "@PARSE"}},
      "4": {"files": {"calc/cli.py": "@CLI"}}
    }'
    cd "$repo"
    expect_rc "run completes" 0 "all waves merged" "$BIN/orchestrate"
    rcheck "resume for fresh_session_every turns, then a fresh session" "$repo" \
        '[c["session"] for c in mine("2")] == ["", "fake-2-1", "", "fake-2-3"]'
    rcheck "the fresh session's prompt carries the digest of earlier attempts" "$repo" \
        '[c["digest_in_prompt"] for c in mine("2")] == [False, False, True, False]'
    cd "$REPO_ROOT"
}

test_orchestrate_preflight() {
    echo "--- orchestrate: preflight ---"
    local repo
    repo="$(pipeline_repo orch-pre)"
    cd "$repo"
    echo x >stray.txt
    expect_rc "dirty main checkout is refused" 2 "uncommitted changes" "$BIN/orchestrate"
    rm stray.txt
    git worktree add -q ../elsewhere -b other
    expect_rc "a foreign worktree is refused" 2 "isn't one of this plan's tasks" "$BIN/orchestrate"
    git worktree remove ../elsewhere
    git checkout -q -b side
    expect_rc "running off the main branch is refused" 2 "run from 'main'" "$BIN/orchestrate"
    git checkout -q main
    python3 -c 'import json; p=json.load(open("plan.json")); p["tasks"][1]["files"].append("docs/extra/"); open("plan.json","w").write(json.dumps(p))'
    git commit -q -am "widen task 2"
    expect_rc "a plan edited after the lock is refused" 2 "differs from the plan that was locked" "$BIN/orchestrate"
    cd "$REPO_ROOT"
}

main() {
    echo "=== Test: tdd-pipeline scripts ==="
    TEST_ROOT="$(mktemp -d)"
    trap cleanup EXIT

    # TDD_ONLY="test_a test_b" runs just those.
    local t
    for t in ${TDD_ONLY:-test_plan_check test_pipeline_init test_guard_hook test_worker_settings test_verify_red test_lock test_final_verify test_hack_scan test_draft_check test_orchestrate_preflight test_orchestrate_happy test_orchestrate_stuck test_orchestrate_rejects test_orchestrate_regression test_orchestrate_rate_limit test_rate_limit_detection test_orchestrate_resume_after_kill test_orchestrate_relock test_after_final test_after_final_refusals test_orchestrate_lock_moved test_orchestrate_sessions test_autofix_happy test_autofix_draft_passes test_autofix_refusals test_autofix_limit test_autofix_barrier_and_resume test_lock_fix_tasks test_smoke_pipeline}; do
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
