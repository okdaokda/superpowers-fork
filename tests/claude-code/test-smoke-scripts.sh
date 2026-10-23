#!/usr/bin/env bash
# Tests for the smoke stage scripts (skills/smoke/scripts/bin/*).
# No LLM calls and no network: a throwaway git repo with a fake app, a local
# stand-in for the Bot API, and scenarios that deliberately print the secrets.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
SBIN="$REPO_ROOT/skills/smoke/scripts/bin"

FAILURES=0
TEST_ROOT=""
STUB_PID=""

pass() { echo "  [PASS] $1"; }
fail() {
    echo "  [FAIL] $1"
    FAILURES=$((FAILURES + 1))
}

cleanup() {
    if [[ -n "$STUB_PID" ]]; then
        kill "$STUB_PID" 2>/dev/null || true
        wait "$STUB_PID" 2>/dev/null || true
    fi
    if [[ -n "${TDD_KEEP:-}" ]]; then
        echo "kept: $TEST_ROOT"
    elif [[ -n "$TEST_ROOT" && -d "$TEST_ROOT" ]]; then
        rm -rf "$TEST_ROOT"
    fi
}

# expect_rc NAME WANT_RC OUTPUT_GREP CMD...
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

TOKEN="123456:GOODtokenGOODtokenGOODtoken"
DB_PASS="s3cretDbPass"
SESSION="1BVtsOKwBu7-SESSIONSTRING-abcdef0123456789"

free_port() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }

start_stub() {
    # A Bot API stand-in: getMe is ok only for $TOKEN.
    local port="$1"
    python3 - "$port" "$TOKEN" <<'PY' &
import http.server, json, sys
port, token = int(sys.argv[1]), sys.argv[2]
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ok = self.path == f"/bot{token}/getMe"
        body = json.dumps({"ok": True, "result": {"username": "test_bot"}} if ok else {"ok": False, "description": "Unauthorized"}).encode()
        self.send_response(200 if ok else 401)
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
PY
    STUB_PID=$!
    for _ in $(seq 50); do
        python3 -c "import socket; socket.create_connection(('127.0.0.1', $port), 1)" 2>/dev/null && return
        sleep 0.1
    done
}

# make_project NAME: a repo with a fake app and smoke scenarios, smoke_init done.
make_project() {
    local dir="$TEST_ROOT/$1"
    git init -q -b main "$dir"
    git -C "$dir" config user.name test
    git -C "$dir" config user.email test@example.com
    (
        cd "$dir" || exit 1
        mkdir -p app tests
        cat >app/main.py <<'PY'
import os, pathlib, sys, time
root = pathlib.Path(__file__).resolve().parents[1]
from urllib.parse import quote, urlsplit
print("starting with token", os.environ.get("SMOKE_BOT_TOKEN"), flush=True)
print("GET https://api.telegram.org/bot" + quote(os.environ.get("SMOKE_BOT_TOKEN", ""), safe="") + "/getMe", flush=True)
print("password authentication failed:", urlsplit(os.environ.get("SMOKE_DATABASE_URL", "")).password, flush=True)
(root / "app.pid").write_text(str(os.getpid()))
if os.environ.get("APP_CRASH"):
    sys.exit(3)
time.sleep(float(os.environ.get("APP_DELAY", "0")))
(root / "greeting.txt").write_text("hello")
print("Start polling", flush=True)
while True:
    time.sleep(1)
PY
        cat >tests/test_unit.py <<'PY'
def test_unit():
    assert True
PY
        printf '.env\n' >.gitignore
        printf 'MAIN_BOT_TOKEN=999999:PRODtokenPRODtokenPRODtoken\nDATABASE_URL=postgres://u:prodpass1@prod.example.com/db\n' >.env
        git add -A && git commit -q -m init
        "$SBIN/smoke_init" >/dev/null
        cat >smoke.yaml <<YAML
dir: tests/smoke/
allowed_hosts: [localhost, 127.0.0.1]
telegram_api: "http://127.0.0.1:$STUB_PORT"
checks:
  - {type: telegram_bot, token_env: SMOKE_BOT_TOKEN}
  - {type: tcp, url_env: SMOKE_STUB_URL}
app_cmd: "exec python3 app/main.py"
ready_check: {log: "Start polling"}
ready_timeout: 10
cmd: "python3 -m pytest -q {tests}"
timeout: 120
smoke_retries: 1
max_smoke_rounds: 1
public_env: [SMOKE_STUB_URL]
YAML
        printf 'SMOKE_BOT_TOKEN=\nSMOKE_DATABASE_URL=\nSMOKE_SESSION=\nSMOKE_STUB_URL=\n' >.env.smoke.example
        cat >.env.smoke <<ENV
SMOKE_BOT_TOKEN=$TOKEN
SMOKE_DATABASE_URL=postgres://smoke:$DB_PASS@localhost:5432/smoke
SMOKE_SESSION=$SESSION
SMOKE_STUB_URL=http://127.0.0.1:$STUB_PORT
ENV
        cat >tests/smoke/test_greeting.py <<'PY'
import os, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_greeting():
    # Prints every secret, as a careless scenario would.
    print("token", os.environ["SMOKE_BOT_TOKEN"], "db", os.environ["SMOKE_DATABASE_URL"], "s", os.environ["SMOKE_SESSION"])
    assert (ROOT / "greeting.txt").read_text() == "hello"


def test_fails_when_asked():
    if os.environ.get("FAIL_SCENARIO"):
        assert os.environ["SMOKE_BOT_TOKEN"] == "x" + os.environ["SMOKE_SESSION"]


def test_flaky_when_asked():
    marker = ROOT / "flaky.marker"
    if os.environ.get("FLAKY_SCENARIO") and not marker.exists():
        marker.write_text("1")
        assert False, "first attempt fails"
PY
    )
    (cd "$dir" && git rev-parse --show-toplevel)
}

no_secrets() {
    # no_secrets NAME DIR OUTPUT: none of the secret forms anywhere
    local name="$1" dir="$2" out="$3" leak=""
    for s in "$TOKEN" "${TOKEN#*:}" "$DB_PASS" "$SESSION" "123456%3AGOODtoken"; do
        if grep -rqF -- "$s" "$dir/.smoke" 2>/dev/null || grep -qF -- "$s" <<<"$out"; then
            leak="$leak $s"
        fi
    done
    if [[ -z "$leak" ]]; then pass "$name"; else fail "$name (leaked:$leak)"; fi
}

test_config() {
    echo "--- config ---"
    local repo
    repo="$(make_project cfg)"
    cd "$repo"
    echo "bogus_key: 1" >>smoke.yaml
    expect_rc "unknown key is an error" 2 "unknown keys: bogus_key" "$SBIN/smoke_preflight"
    sed -i.bak '/bogus_key/d; s/{tests}/tests\/smoke/' smoke.yaml && rm smoke.yaml.bak
    expect_rc "cmd without {tests} is an error" 2 "must contain \{tests\}" "$SBIN/smoke_preflight"
}

test_init_and_isolation() {
    echo "--- smoke_init, isolation from ordinary runs ---"
    local repo
    repo="$(make_project init)"
    cd "$repo"
    [[ -f tests/smoke/conftest.py ]] && grep -q TDD_SMOKE tests/smoke/conftest.py \
        && pass "conftest guard written" || fail "conftest guard written"
    grep -qx '.env.smoke' .gitignore && grep -qx '\*.session' .gitignore && grep -qx '.smoke/' .gitignore \
        && pass ".gitignore lines" || fail ".gitignore lines"
    grep -q 'Read(\*\*/.env.smoke)' .claude/settings.json && grep -q 'Read(\*\*/\*.session)' .claude/settings.json \
        && pass "deny rules in .claude/settings.json" || fail "deny rules in .claude/settings.json"
    expect_rc "plain pytest does not collect the scenarios" 0 "1 passed" python3 -m pytest -q -p no:cacheprovider
    expect_rc "with TDD_SMOKE=1 they are collected" 1 "test_greeting" env TDD_SMOKE=1 python3 -m pytest -q -p no:cacheprovider tests/smoke
    expect_rc "smoke_init is idempotent" 0 "done" "$SBIN/smoke_init"
    [[ "$(grep -c '^.smoke/$' .gitignore)" == 1 ]] && pass "no duplicate .gitignore lines" || fail "no duplicate .gitignore lines"
}

test_preflight() {
    echo "--- smoke_preflight ---"
    local repo
    repo="$(make_project pf)"
    cd "$repo"
    expect_rc "ok with a good env" 0 "telegram_bot ok" "$SBIN/smoke_preflight"
    no_secrets "preflight prints no secret" "$repo" "$LAST_OUT"

    mv .env.smoke "$TEST_ROOT/env.moved"
    expect_rc "no env file" 2 "no .env.smoke" "$SBIN/smoke_preflight"
    mv "$TEST_ROOT/env.moved" .env.smoke

    git add -f .env.smoke
    expect_rc "env file tracked by git" 2 "tracked by git" "$SBIN/smoke_preflight"
    git rm -q --cached .env.smoke

    cp .gitignore "$TEST_ROOT/gi.bak"
    sed -i.bak '/^.env.smoke$/d' .gitignore && rm .gitignore.bak
    expect_rc "env file not ignored" 2 "not in .gitignore" "$SBIN/smoke_preflight"
    cp "$TEST_ROOT/gi.bak" .gitignore

    cp .env.smoke env.bak
    sed -i.bak 's/^SMOKE_SESSION=.*/SMOKE_SESSION=/' .env.smoke && rm .env.smoke.bak
    expect_rc "empty variable" 2 "no value .* SMOKE_SESSION" "$SBIN/smoke_preflight"
    cp env.bak .env.smoke

    sed -i.bak 's/@localhost:5432/@db.prod.example.com:5432/' .env.smoke && rm .env.smoke.bak
    expect_rc "host outside allowed_hosts" 2 "SMOKE_DATABASE_URL points at db.prod.example.com" "$SBIN/smoke_preflight"
    no_secrets "refusal prints no secret" "$repo" "$LAST_OUT"
    cp env.bak .env.smoke

    printf 'MAIN_BOT_TOKEN=%s\n' "$TOKEN" >.env
    expect_rc "value equal to production" 2 "SMOKE_BOT_TOKEN has the same value as MAIN_BOT_TOKEN in .env" "$SBIN/smoke_preflight"
    printf 'MAIN_BOT_TOKEN=999999:PRODtokenPRODtokenPRODtoken\n' >.env

    sed -i.bak 's/GOODtokenGOODtoken/BADtokenBADtokenX/' .env.smoke && rm .env.smoke.bak
    expect_rc "getMe refuses a wrong token" 2 "getMe answered HTTP 401" "$SBIN/smoke_preflight"
    cp env.bak .env.smoke

    sed -i.bak "s|^SMOKE_STUB_URL=.*|SMOKE_STUB_URL=http://127.0.0.1:$(free_port)|" .env.smoke && rm .env.smoke.bak
    expect_rc "closed port" 2 "does not accept connections" "$SBIN/smoke_preflight"
    cp env.bak .env.smoke
    rm env.bak
}

test_lock() {
    echo "--- smoke_lock, smoke_approve ---"
    local repo
    repo="$(make_project lk)"
    cd "$repo"
    expect_rc "smoke_run refuses without a lock" 2 "no .smoke.lock" "$SBIN/smoke_run"

    cp tests/smoke/test_greeting.py keep.py
    printf '\nTOKEN = "%s"\n' "$TOKEN" >>tests/smoke/test_greeting.py
    expect_rc "smoke_lock refuses a secret written into a scenario" 1 "written into: tests/smoke/test_greeting.py" "$SBIN/smoke_lock"
    no_secrets "that refusal prints no secret" "$repo" "$LAST_OUT"
    mv keep.py tests/smoke/test_greeting.py

    expect_rc "smoke_lock locks and commits" 0 "locked 1 scenario file" "$SBIN/smoke_lock"
    git ls-files --error-unmatch .smoke.lock smoke.yaml .env.smoke.example tests/smoke/conftest.py >/dev/null 2>&1 \
        && pass "lock, config and conftest committed" || fail "lock, config and conftest committed"
    git ls-files --error-unmatch .env.smoke >/dev/null 2>&1 && fail "env file not committed" || pass "env file not committed"
    [[ -z "$(git status --porcelain)" ]] && pass "tree clean after smoke_lock" || fail "tree clean after smoke_lock"
    expect_rc "second smoke_lock refuses" 3 "smoke_approve" "$SBIN/smoke_lock"

    expect_rc "green run on locked scenarios" 0 "3 passed, 0 failed" "$SBIN/smoke_run"

    sed -i.bak 's/== "hello"/in ("hello", "anything")/' tests/smoke/test_greeting.py && rm tests/smoke/test_greeting.py.bak
    expect_rc "changed scenario: shown, not counted" 4 "differ from the lock" "$SBIN/smoke_run"
    grep -q 'anything' <<<"$LAST_OUT" && pass "the diff is shown" || fail "the diff is shown"
    python3 -c 'import json,sys; r=json.load(open(".smoke/report.json"))["last"]; sys.exit(0 if r["approved"] is False else 1)' \
        && pass "report marks the round unapproved" || fail "report marks the round unapproved"

    expect_rc "smoke_approve needs a terminal" 1 "interactive terminal" "$SBIN/smoke_approve" </dev/null
    expect_rc "smoke_approve with a wrong word" 1 "did not match" python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$SBIN/smoke_approve" wrong
    expect_rc "smoke_approve by a person" 0 "approved 1 change" python3 "$SCRIPT_DIR/tdd-pty-unlock.py" "$SBIN/smoke_approve" right
    expect_rc "after approval the run counts" 0 "3 passed" "$SBIN/smoke_run"
}

test_run() {
    echo "--- smoke_run ---"
    local repo pid
    repo="$(make_project run)"
    cd "$repo"
    "$SBIN/smoke_lock" >/dev/null

    expect_rc "green run" 0 "PASS tests/smoke/test_greeting.py::test_greeting" "$SBIN/smoke_run"
    no_secrets "green run: no secret in output or .smoke/" "$repo" "$LAST_OUT"
    grep -q '«SMOKE:SMOKE_BOT_TOKEN»' .smoke/logs/round-1/app.log && pass "app log kept, redacted" || fail "app log kept, redacted"
    pid="$(cat app.pid)"
    kill -0 "$pid" 2>/dev/null && fail "app stopped after the run" || pass "app stopped after the run"

    rm -f flaky.marker
    expect_rc "flaky scenario passes on the rerun" 0 "flaky: passed on attempt 2" env FLAKY_SCENARIO=1 "$SBIN/smoke_run"
    python3 -c '
import json, sys
sc = {s["name"]: s for s in json.load(open(".smoke/report.json"))["last"]["scenarios"]}
f = sc["test_flaky_when_asked"]
sys.exit(0 if f["flaky"] and f["attempts"] == 2 and f["outcome"] == "passed" else 1)' \
        && pass "report shows the rerun" || fail "report shows the rerun"

    expect_rc "failed scenario" 1 "FAIL tests/smoke/test_greeting.py::test_fails_when_asked" env FAIL_SCENARIO=1 "$SBIN/smoke_run"
    grep -q "rerunning them (attempt 2)" <<<"$LAST_OUT" && pass "a failure is rerun once" || fail "a failure is rerun once"
    grep -q "fix round 1 of 1" <<<"$LAST_OUT" && pass "first failure opens fix round 1" || fail "first failure opens fix round 1"
    no_secrets "failed run: no secret in output or .smoke/" "$repo" "$LAST_OUT"
    grep -rq '«SMOKE:SMOKE_SESSION»' .smoke/logs && pass "scenario output kept, redacted" || fail "scenario output kept, redacted"
    expect_rc "second failure: rounds used up" 1 "max_smoke_rounds \(1\) used up" env FAIL_SCENARIO=1 "$SBIN/smoke_run"

    expect_rc "app crashing before ready" 2 "exited with 3 before it was ready" env APP_CRASH=1 "$SBIN/smoke_run"
    sed -i.bak 's/ready_timeout: 10/ready_timeout: 1/' smoke.yaml && rm smoke.yaml.bak
    git commit -qam "shorter timeout"
    expect_rc "app not ready in time" 2 "not ready after 1s" env APP_DELAY=5 "$SBIN/smoke_run"
    pid="$(cat app.pid)"
    sleep 0.5
    kill -0 "$pid" 2>/dev/null && fail "slow app stopped too" || pass "slow app stopped too"
}

main() {
    trap cleanup EXIT
    TEST_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/smoke-tests.XXXXXX")"
    TEST_ROOT="$(cd "$TEST_ROOT" && pwd -P)"
    if ! python3 -c 'import pytest' 2>/dev/null; then
        echo "SKIP: python3 has no pytest"
        exit 0
    fi
    STUB_PORT="$(free_port)"
    start_stub "$STUB_PORT"
    echo "=== smoke scripts ==="
    test_config
    test_init_and_isolation
    test_preflight
    test_lock
    test_run
    echo
    if [[ "$FAILURES" -eq 0 ]]; then
        echo "All smoke script tests passed"
    else
        echo "$FAILURES smoke script test(s) failed"
        exit 1
    fi
}

main "$@"
