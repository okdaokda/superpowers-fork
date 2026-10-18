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
        sed -i.bak 's|^test_cmd: .*|test_cmd: "python3 -m pytest -q {tests}"|' pipeline.yaml && rm pipeline.yaml.bak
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

