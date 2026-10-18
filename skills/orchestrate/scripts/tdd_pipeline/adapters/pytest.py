"""pytest adapter: per-test outcomes from JUnit XML (xunit1, which carries `file`).

Flags appended to the project's test_cmd and why:
  --junitxml / -o junit_family=xunit1   per-test outcome and file path;
  --continue-on-collection-errors       by default one file that fails to import
                                        aborts the whole session, hiding every
                                        other result;
  -p no:cacheprovider                   no .pytest_cache left in the tree.
Files that don't exist are reported up front instead of passed to pytest,
which would otherwise refuse to run anything at all (exit 4).
"""

from __future__ import annotations

import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .. import runner
from .base import ERROR, FAILED, PASSED, SKIPPED, Adapter, Case, Report

FLAGS = "-p no:cacheprovider --continue-on-collection-errors -o junit_family=xunit1"
_EXC_RE = re.compile(r"^([A-Za-z_][\w.]*)(?::|$)")
_SETUP_RE = re.compile(r'^failed on (setup|teardown) with "(.*)"$', re.S)


def exc_type_of(message: str) -> str:
    """Exception class name from a pytest crash message, "" if not stated.

    pytest writes "NotImplementedError", "pkg.mod.CalcError: text", or for a
    bare assert just "assert 1 == 2" — the last has no type and stays "".
    """
    m = _EXC_RE.match(message.strip())
    return m.group(1).rsplit(".", 1)[-1] if m else ""


def _reason(el: ET.Element) -> str:
    text = (el.text or "").strip()
    e_lines = [ln[1:].strip() for ln in text.splitlines() if ln.startswith("E ")]
    if e_lines:
        return " | ".join(e_lines[-3:])
    if el.attrib.get("message"):
        return el.attrib["message"].strip()
    return text.splitlines()[-1].strip() if text else ""


class PytestAdapter(Adapter):
    def run_detailed(self, test_cmd, tests, root, cwd, timeout, env=None):
        report = Report()
        present = []
        for t in tests:
            if (cwd / t).is_file():
                present.append(t)
            else:
                report.collection_errors[t] = "file does not exist"
        if not present:
            return report

        with tempfile.TemporaryDirectory(prefix="tdd-pipeline-") as tmp:
            xml_path = Path(tmp) / "junit.xml"
            cmd = runner.expand(test_cmd, tests=present, root=root, worktree=cwd) + f" {FLAGS} --junitxml={xml_path}"
            report.result = runner.run_shell(cmd, cwd=cwd, timeout=timeout, env=env)
            if report.result.timed_out:
                report.fatal = f"test run timed out after {timeout}s"
                return report
            if not xml_path.exists():
                report.fatal = (
                    f"pytest wrote no JUnit report (exit {report.result.rc}); is test_cmd a pytest invocation?\n"
                    + runner.tail(report.result.output, 30)
                )
                return report
            try:
                tree = ET.parse(xml_path)
            except ET.ParseError as e:
                report.fatal = f"unreadable JUnit report: {e}"
                return report

        for tc in tree.getroot().iter("testcase"):
            file = (tc.attrib.get("file") or "").replace("\\", "/")
            name = tc.attrib.get("name", "")
            classname = tc.attrib.get("classname", "")
            children = {c.tag: c for c in tc}

            if not classname and "error" in children and children["error"].attrib.get("message") == "collection failure":
                report.collection_errors[file or name] = _reason(children["error"])
                continue

            module = file[:-3].replace("/", ".") if file.endswith(".py") else ""
            if classname and module and classname.startswith(module + "."):
                name = classname[len(module) + 1 :].replace(".", "::") + "::" + name

            case = Case(file=file, name=name, outcome=PASSED)
            if "failure" in children:
                el = children["failure"]
                case.outcome = FAILED
                case.message = el.attrib.get("message", "")
                case.exc_type = exc_type_of(case.message)
            elif "error" in children:
                el = children["error"]
                case.outcome = ERROR
                msg = el.attrib.get("message", "")
                m = _SETUP_RE.match(msg)
                if m:
                    case.phase, msg = m.group(1), m.group(2)
                case.message = msg
                case.exc_type = exc_type_of(msg)
            elif "skipped" in children:
                el = children["skipped"]
                case.outcome = SKIPPED
                case.message = (el.attrib.get("type", "") + " " + el.attrib.get("message", "")).strip()
            report.cases.append(case)
        return report
