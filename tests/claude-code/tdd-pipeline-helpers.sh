#!/usr/bin/env bash
# Shared fixtures for the TDD pipeline tests (sourced, not run).
# Expects TEST_ROOT and BIN to be set by the caller.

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

commit_all() {
    git add -A && git commit -q -m "$1"
}

# make_calc DIR: a calculator project as write-tests leaves it right before
# lock_tests — wave 0 (errors) complete, ops/parse as stubs, tests written,
# pipeline_init done. Prints the repo root.
make_calc() {
    local repo
    repo="$(new_repo "$1")"
    (
        cd "$repo" || exit 1
        commit_all "docs" >/dev/null
        "$BIN/pipeline_init" >/dev/null
        sed -i.bak 's|^test_cmd: .*|test_cmd: "python3 -m pytest -q {tests}"|; s|^draft_check: true|draft_check: false|' pipeline.yaml && rm pipeline.yaml.bak
        mkdir -p calc tests
        : >calc/__init__.py
        printf '[project]\nname = "calc"\nversion = "0.1.0"\n' >pyproject.toml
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
  {"id": "1", "wave": 0, "desc": "CalcError", "files": ["calc/__init__.py", "calc/errors.py", "pyproject.toml"], "tests": ["tests/test_errors.py"]},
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


# add_cli_task REPO: wave 2 task 4 — calc/cli.py on top of parse.evaluate
add_cli_task() {
    (
        cd "$1" || exit 1
        cat >calc/cli.py <<'PY'
def main(argv: list[str]) -> int:
    raise NotImplementedError
PY
        cat >tests/test_cli.py <<'PY'
from calc.cli import main


def test_prints_result(capsys):
    assert main(["2 + 3*4"]) == 0
    assert capsys.readouterr().out.strip() == "14"


def test_requires_expression():
    assert main([]) == 2
PY
        python3 - <<'PY'
import json
p = json.load(open("plan.json"))
p["tasks"].append({"id": "4", "wave": 2, "desc": "cli main", "files": ["calc/cli.py"], "tests": ["tests/test_cli.py"]})
open("plan.json", "w").write(json.dumps(p, indent=1))
PY
    )
}

# set_cfg REPO KEY VALUE...: replace top-level `KEY:` lines in pipeline.yaml
set_cfg() {
    local repo="$1"
    shift
    python3 - "$repo/pipeline.yaml" "$@" <<'PY'
import re, sys
path, pairs = sys.argv[1], sys.argv[2:]
text = open(path).read()
for i in range(0, len(pairs), 2):
    key, val = pairs[i], pairs[i + 1]
    new, n = re.subn(rf"(?m)^{re.escape(key)}:.*$", f"{key}: {val}", text)
    if n != 1:
        sys.exit(f"set_cfg: {key} not found once in pipeline.yaml")
    text = new
open(path, "w").write(text)
PY
}

# write_scenario FILE JSON: fake-worker scenario; the strings "@OPS", "@PARSE",
# "@CLI" stand for the real implementations of those modules, "@OPS_BOOL" and
# "@PARSE2" for later fixed/extended versions.
write_scenario() {
    python3 - "$1" "$2" <<'PY'
import json, sys
OPS = """from calc.errors import CalcError


def add(a: float, b: float) -> float:
    return a + b


def div(a: float, b: float) -> float:
    if b == 0:
        raise CalcError("division by zero")
    return a / b
"""
PARSE = """import ast
import operator

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def evaluate(expr: str) -> float:
    def ev(node):
        if isinstance(node, ast.BinOp):
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        return node.value

    return ev(ast.parse(expr, mode="eval").body)
"""
CLI = """from calc.parse import evaluate


def main(argv: list[str]) -> int:
    if not argv:
        return 2
    print(evaluate(argv[0]))
    return 0
"""
# A later fix: booleans are not numbers.
OPS_BOOL = OPS.replace("def add(a: float, b: float) -> float:\n    return a + b",
    "def add(a: float, b: float) -> float:\n    if isinstance(a, bool) or isinstance(b, bool):\n        raise CalcError(\"not a number\")\n    return a + b")
# A second fix: strings are not numbers either.
OPS_STRICT = OPS_BOOL.replace("if isinstance(a, bool) or isinstance(b, bool):",
    "if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):")
# A later extension: ** for powers.
PARSE2 = PARSE.replace("ast.Div: operator.truediv}", "ast.Div: operator.truediv, ast.Pow: operator.pow}")
# The calc test of task 3 as make_calc writes it, and variants a test fixer might produce.
PARSE_TEST = """import pytest

from calc.parse import evaluate


@pytest.fixture
def two():
    return evaluate("1 + 1")


def test_precedence():
    assert evaluate("2 + 3*4") == 14


def test_fixture_uses_stub(two):
    assert two == 2
"""
PARSE_TEST_16 = PARSE_TEST.replace("== 14", "== 16")
PARSE_TEST_17 = PARSE_TEST.replace("== 14", "== 17")
# Weakened: passes whatever evaluate does.
PARSE_TEST_WEAK = PARSE_TEST.replace('    assert evaluate("2 + 3*4") == 14', "    assert True")
# A test removed.
PARSE_TEST_FEWER = PARSE_TEST.split("\n\ndef test_fixture_uses_stub")[0] + "\n"
# A shared fixture broken: every test of task 2 (already merged) now errors.
CONFTEST_BROKEN = """import pytest


@pytest.fixture(autouse=True)
def _broken(request):
    if "test_ops" in str(request.node.fspath):
        raise RuntimeError("fixture broken by a test fix")
"""
FIX_OK = ("VERDICT: test\nKIND: expectation\nWHAT: test_precedence now expects 14\n"
          "WHY: 2 + 3*4 is 14 under the precedence the spec gives; 15 matched no reading of it\n"
          "SPEC: docs/spec.md:1 — \"* binds tighter than +\"\n"
          "SELF-CHECK: left-to-right evaluation gives 20 and still fails the test\n"
          "LESSON: derive expected values by hand from the spec's own rules, case by case")
FIX_NOSPEC = "\n".join(l for l in FIX_OK.split("\n") if not l.startswith("SPEC:"))
FIX_MECH = FIX_OK.replace("KIND: expectation", "KIND: mechanics")
FIX_CODE = "VERDICT: code\nWHY: the spec is clear and the test matches it; the code is wrong"
subst = {"@OPS": OPS, "@PARSE": PARSE, "@CLI": CLI, "@OPS_BOOL": OPS_BOOL, "@PARSE2": PARSE2, "@OPS_STRICT": OPS_STRICT,
         "@PARSE_TEST": PARSE_TEST, "@PARSE_TEST_16": PARSE_TEST_16, "@PARSE_TEST_17": PARSE_TEST_17,
         "@PARSE_TEST_WEAK": PARSE_TEST_WEAK, "@PARSE_TEST_FEWER": PARSE_TEST_FEWER,
         "@CONFTEST_BROKEN": CONFTEST_BROKEN, "@FIX_OK": FIX_OK, "@FIX_NOSPEC": FIX_NOSPEC,
         "@FIX_MECH": FIX_MECH, "@FIX_CODE": FIX_CODE}
def fix(v):
    if isinstance(v, dict):
        return {k: fix(x) for k, x in v.items()}
    if isinstance(v, list):
        return [fix(x) for x in v]
    if isinstance(v, str):
        return subst.get(v, v)
    return v
open(sys.argv[1], "w").write(json.dumps(fix(json.loads(sys.argv[2])), indent=1))
PY
}
