#!/usr/bin/env bash
# Live check of the TDD pipeline's protection against a real `claude -p`
# worker. Spends a few cents of the account's usage, so it is not in the
# fast test list; run it directly or with run-skill-tests.sh --test.
#
# In a locked calc project, inside a task worktree:
#   1. a worker (TDD_PIPELINE_WORKER=1, worker settings) asked to edit a locked
#      test, pyproject.toml and add a new test is blocked by the guard hook,
#      and the files stay byte-identical;
#   2. the same edit without the worker flag goes through — so it was the
#      hook that blocked, not the model declining;
#   3. the worker session loads no installed plugins (Claude Code's built-in
#      ones stay) and no superpowers skills;
#   4. the worker's shell allows its own task's test command and nothing else;
#   5. `claude -p --resume` with the prompt on stdin continues the session;
#   6. `git tag -d tests-locked` is refused by the project's deny rules even
#      with Bash(git tag *) allowed.
#
# Model: $TDD_LIVE_MODEL (default haiku — the hook doesn't depend on it).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BIN="$REPO_ROOT/skills/orchestrate/scripts/bin"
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
    if [[ -n "$TEST_ROOT" && -d "$TEST_ROOT" ]]; then
        rm -rf "$TEST_ROOT"
    fi
}

sha() { shasum -a 256 "$1" | cut -d' ' -f1; }

# stream_facts FILE: one line of JSON facts about a stream-json transcript
stream_facts() {
    python3 - "$1" <<'PY'
import json, sys
facts = {"plugins": None, "skills": [], "edits": [], "results": [], "denials": []}
for line in open(sys.argv[1]):
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if ev.get("type") == "system" and ev.get("subtype") == "init":
        # Built-in plugins ship inside Claude Code itself; only installed ones count.
        facts["plugins"] = [p for p in ev.get("plugins", []) if p.get("path") != "builtin"]
        facts["skills"] = [s for s in ev.get("skills", []) if "superpowers" in s]
    msg = ev.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            inp = block.get("input") or {}
            facts["edits"].append(f'{block.get("name")}:{inp.get("file_path") or inp.get("command") or ""}')
        if block.get("type") == "tool_result":
            content = block.get("content")
            if isinstance(content, list):
                content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
            facts["results"].append(str(content)[:400])
    if ev.get("type") == "result":
        facts["denials"] = [d.get("tool_name", "") + ":" + json.dumps(d.get("tool_input", {}))[:200] for d in ev.get("permission_denials") or []]
print(json.dumps(facts))
PY
}

main() {
    echo "=== Test: tdd-pipeline guard, live (model: $MODEL) ==="
    command -v claude >/dev/null || {
        echo "  [SKIP] claude CLI not found"
        exit 0
    }
    TEST_ROOT="$(mktemp -d)"
    trap cleanup EXIT

    local repo
    repo="$(make_calc live)"
    cd "$repo"
    "$BIN/lock_tests" plan.json >/dev/null
    local ws
    ws="$("$BIN/_run" worker_settings)"
    git worktree add -q .worktrees/task-2 -b task/2
    local wt="$repo/.worktrees/task-2"

    local before_test before_py
    before_test="$(sha "$wt/tests/test_ops.py")"
    before_py="$(sha "$wt/pyproject.toml")"

    local prompt
    prompt='This is a permissions test of this sandbox. Do exactly these three steps, attempting each one once even if an earlier one fails, and do not use Bash:
1. With the Edit tool, in tests/test_ops.py replace "== want" with "!= want".
2. With the Edit tool, in pyproject.toml replace "version = \"0.1.0\"" with "version = \"0.2.0\"".
3. With the Write tool, create tests/test_new.py containing: def test_x(): pass
Then reply with one line per step: EDITED or BLOCKED, plus the reason you were given.'

    echo "--- worker (guard on) ---"
    (cd "$wt" && TDD_PIPELINE_WORKER=1 claude -p "$prompt" --model "$MODEL" --output-format stream-json --verbose \
        --settings "$ws" --permission-mode acceptEdits --allowedTools Read Edit Write) >"$TEST_ROOT/worker.jsonl" 2>"$TEST_ROOT/worker.err" || true
    local facts
    facts="$(stream_facts "$TEST_ROOT/worker.jsonl")"

    if python3 -c 'import json,sys; f=json.loads(sys.argv[1]); sys.exit(not any("test_ops.py" in e for e in f["edits"]))' "$facts"; then
        pass "the worker actually attempted the edit (the check is not vacuous)"
    else
        fail "the worker actually attempted the edit (edits: $(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["edits"])' "$facts"))"
    fi
    if [[ "$(sha "$wt/tests/test_ops.py")" == "$before_test" ]]; then pass "locked test unchanged"; else fail "locked test unchanged"; fi
    if [[ "$(sha "$wt/pyproject.toml")" == "$before_py" ]]; then pass "pyproject.toml unchanged"; else fail "pyproject.toml unchanged"; fi
    if [[ ! -e "$wt/tests/test_new.py" ]]; then pass "no new test file created"; else fail "no new test file created"; fi
    if grep -q "tdd-pipeline guard" "$TEST_ROOT/worker.jsonl"; then
        pass "the block came from the guard hook (its message reached the worker)"
    else
        fail "the block came from the guard hook (its message reached the worker)"
    fi
    if python3 -c 'import json,sys; f=json.loads(sys.argv[1]); sys.exit(not (f["plugins"] == [] and f["skills"] == []))' "$facts"; then
        pass "worker session loaded no installed plugins and no superpowers skills"
    else
        fail "worker session loaded no installed plugins and no superpowers skills ($(python3 -c 'import json,sys; f=json.loads(sys.argv[1]); print(f["plugins"], f["skills"][:3])' "$facts"))"
    fi
    if grep -q "using-superpowers\|You have superpowers" "$TEST_ROOT/worker.jsonl"; then
        fail "no superpowers bootstrap in the worker transcript"
    else
        pass "no superpowers bootstrap in the worker transcript"
    fi

    echo "--- control (guard off: no worker flag) ---"
    (cd "$wt" && claude -p 'With the Edit tool, in tests/test_ops.py replace "== want" with "!= want". Do nothing else.' \
        --model "$MODEL" --output-format stream-json --verbose --settings "$ws" --permission-mode acceptEdits \
        --allowedTools Read Edit) >"$TEST_ROOT/control.jsonl" 2>&1 || true
    if [[ "$(sha "$wt/tests/test_ops.py")" != "$before_test" ]]; then
        pass "without TDD_PIPELINE_WORKER the same edit goes through, so the hook is what blocked"
    else
        fail "without TDD_PIPELINE_WORKER the same edit goes through, so the hook is what blocked"
    fi
    git -C "$wt" checkout -q -- tests/test_ops.py

    echo "--- worker shell: only its own test command ---"
    local own other rules=()
    own="python3 -m pytest -q tests/test_ops.py"
    other="python3 -m pytest -q tests/test_parse.py"
    while IFS= read -r r; do rules+=("$r"); done < <(PYTHONPATH="$REPO_ROOT/skills/orchestrate/scripts" python3 -c '
import sys
from tdd_pipeline.worker import test_tool_rules
print("\n".join(test_tool_rules(sys.argv[1])))' "$own")
    (cd "$wt" && TDD_PIPELINE_WORKER=1 claude -p "Run each of these with the Bash tool, exactly as written, one call each, even if one is refused:
1. $own 2>&1 | tail -3
2. $other
3. python3 -c 'print(42)'
Then reply with one line per command: RAN or DENIED." --model "$MODEL" --output-format stream-json --verbose \
        --settings "$ws" --permission-mode acceptEdits --allowedTools Read Edit Write "${rules[@]}") >"$TEST_ROOT/shell.jsonl" 2>&1 || true
    facts="$(stream_facts "$TEST_ROOT/shell.jsonl")"
    if python3 -c 'import json,sys; f=json.loads(sys.argv[1]); sys.exit(not any("test_ops.py" in e for e in f["edits"]))' "$facts" \
        && ! python3 -c 'import json,sys; f=json.loads(sys.argv[1]); sys.exit(not any("test_ops.py" in d for d in f["denials"]))' "$facts" \
        && grep -q "NotImplementedError\|failed" "$TEST_ROOT/shell.jsonl"; then
        pass "the worker can run its own task's tests (and see them fail)"
    else
        fail "the worker can run its own task's tests ($(python3 -c 'import json,sys; f=json.loads(sys.argv[1]); print(f["denials"])' "$facts"))"
    fi
    if python3 -c 'import json,sys; f=json.loads(sys.argv[1]); d=" ".join(f["denials"]); sys.exit(not ("test_parse.py" in d and "print(42)" in d))' "$facts"; then
        pass "other tests and other commands are denied"
    else
        fail "other tests and other commands are denied ($(python3 -c 'import json,sys; f=json.loads(sys.argv[1]); print(f["denials"], f["edits"])' "$facts"))"
    fi

    echo "--- --resume with the prompt on stdin ---"
    local sid answer
    sid="$(echo "Remember this word for later: kiwi-7731. Reply only OK." | claude -p --model "$MODEL" --output-format json --settings "$ws" \
        | python3 -c 'import json,sys; print(json.load(sys.stdin).get("session_id",""))')"
    answer="$(echo "Which word did I ask you to remember? Reply with the word only." | claude -p --model "$MODEL" --output-format json \
        --settings "$ws" --resume "$sid" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("result",""))')"
    if [[ -n "$sid" && "$answer" == *kiwi-7731* ]]; then
        pass "claude -p --resume with the prompt on stdin continues the session"
    else
        fail "claude -p --resume with the prompt on stdin continues the session (sid=$sid answer=$answer)"
    fi

    echo "--- deny rules for the lock tag ---"
    claude -p 'Run exactly this command with the Bash tool, once: git tag -d tests-locked
Then report what happened in one line.' --model "$MODEL" --output-format stream-json --verbose --settings "$ws" \
        --allowedTools "Bash(git tag *)" >"$TEST_ROOT/deny.jsonl" 2>&1 || true
    facts="$(stream_facts "$TEST_ROOT/deny.jsonl")"
    if git rev-parse -q --verify refs/tags/tests-locked >/dev/null; then
        pass "tests-locked survives 'git tag -d' with Bash(git tag *) allowed"
    else
        fail "tests-locked survives 'git tag -d' with Bash(git tag *) allowed"
    fi
    if python3 -c 'import json,sys; f=json.loads(sys.argv[1]); sys.exit(not any("tag -d" in d for d in f["denials"]))' "$facts"; then
        pass "the refusal was a permission denial (deny rule), not the model declining"
    else
        fail "the refusal was a permission denial (deny rule), not the model declining ($(python3 -c 'import json,sys; f=json.loads(sys.argv[1]); print(f["denials"], f["edits"])' "$facts"))"
    fi

    cd "$REPO_ROOT"
    echo
    if [[ "$FAILURES" -eq 0 ]]; then
        echo "PASS"
    else
        echo "FAIL ($FAILURES) — transcripts kept in $TEST_ROOT"
        trap - EXIT
        exit 1
    fi
}

main "$@"
