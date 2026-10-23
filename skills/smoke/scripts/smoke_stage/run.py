"""smoke_run: start the real app and run the user scenarios against it.

  1. compare the scenarios with .smoke.lock — a run on changed ones is shown
     with its diff and never counted green (exit 4);
  2. smoke_preflight — refused: exit 2, nothing started;
  3. setup_cmd (database, migrations), then app_cmd in the background in its
     own process group, then wait for ready_check (a line in the app log or a
     command exiting 0) or, without one, for the app to stay up ready_timeout s;
  4. the scenarios (`cmd` with TDD_SMOKE=1 and the env file's values); each
     failed one is rerun up to smoke_retries times on its own, and fails only
     if every attempt does — a scenario that passed on a rerun is marked flaky;
  5. always: the app's whole process group stopped, teardown_cmd.

The app's raw output goes to a private temp file and only its redacted copy
lands in .smoke/logs/round-N/; the same for the scenario output. The round is
recorded in .smoke/report.json; a failed round says how many fix rounds are
left (max_smoke_rounds), counted per lock.

Exit: 0 all passed; 1 a scenario failed (or none ran); 2 refused or the app
did not come up; 4 the scenarios differ from the lock.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import lock, util
from .config import Config
from .preflight import preflight, process_env
from .redact import Redactor

STATE_DIR = ".smoke"
JUNIT_FLAGS = "-p no:cacheprovider -o junit_family=xunit1"


@dataclass
class Scenario:
    id: str
    file: str
    name: str
    outcome: str = "passed"  # passed | failed
    attempts: int = 1
    flaky: bool = False
    message: str = ""


@dataclass
class Round:
    n: int
    lock: str
    started: str
    head: str = ""  # the commit the app ran from (close_pipeline compares it with main)
    approved: bool = True
    status: str = "error"  # passed | failed | error | refused
    scenarios: list[Scenario] = field(default_factory=list)
    detail: str = ""
    logs: str = ""


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def report_path(cfg: Config) -> Path:
    return cfg.root / STATE_DIR / "report.json"


def load_report(cfg: Config) -> dict:
    try:
        data = json.loads(report_path(cfg).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"rounds": []}
    except (OSError, ValueError):
        return {"rounds": []}


def failed_rounds(report: dict, lock_sha: str) -> int:
    return sum(1 for r in report.get("rounds", []) if r.get("lock") == lock_sha and r.get("approved")
               and r.get("status") == "failed")


def _parse_junit(xml_path: Path) -> list[Scenario] | None:
    try:
        tree = ET.parse(xml_path)
    except (OSError, ET.ParseError):
        return None
    out = []
    for tc in tree.getroot().iter("testcase"):
        file = (tc.attrib.get("file") or "").replace("\\", "/")
        name, classname = tc.attrib.get("name", ""), tc.attrib.get("classname", "")
        children = {c.tag: c for c in tc}
        if "skipped" in children:
            continue
        module = file[:-3].replace("/", ".") if file.endswith(".py") else ""
        if classname and module and classname.startswith(module + "."):
            name = classname[len(module) + 1:].replace(".", "::") + "::" + name
        bad = children.get("failure") if "failure" in children else children.get("error")
        sid = f"{file}::{name}" if file and name else (file or name)
        if not classname and bad is not None and bad.attrib.get("message") == "collection failure":
            sid, name = file or name, "<collection>"
        sc = Scenario(id=sid, file=file, name=name)
        if bad is not None:
            sc.outcome = "failed"
            text = (bad.text or "").strip()
            e_lines = [ln[1:].strip() for ln in text.splitlines() if ln.startswith("E ")]
            sc.message = " | ".join(e_lines[-3:]) or bad.attrib.get("message", "") or util.tail(text, 1)
        out.append(sc)
    return out


def _run_scenarios(cfg: Config, targets: list[str], env: dict[str, str], log: Path, red: Redactor) -> tuple[list[Scenario] | None, str]:
    with tempfile.TemporaryDirectory(prefix="smoke-") as tmp:
        xml_path = Path(tmp) / "junit.xml"
        cmd = util.expand(cfg["cmd"], cfg.root, targets) + f" {JUNIT_FLAGS} --junitxml={xml_path}"
        res = util.run_shell(cmd, cfg.root, cfg["timeout"], env)
        log.write_text(red(f"$ {cmd}\n{res.output}"), encoding="utf-8")
        if res.timed_out:
            return None, f"the scenarios timed out after {cfg['timeout']}s"
        cases = _parse_junit(xml_path)
        for c in cases or []:
            c.message = red(c.message)
        if cases is None:
            return None, f"no JUnit report from the scenario command (exit {res.rc}) — is `cmd` a pytest call?\n" + util.tail(res.output, 20)
        return cases, ""


class _App:
    def __init__(self, cfg: Config, env: dict[str, str]):
        self.cfg = cfg
        fd, name = tempfile.mkstemp(prefix="smoke-app-", suffix=".log")
        os.chmod(name, 0o600)
        self.raw_path = Path(name)
        self._out = os.fdopen(fd, "wb")
        self.proc = subprocess.Popen(["bash", "-c", util.expand(cfg["app_cmd"], cfg.root)], cwd=cfg.root, env=env,
                                     stdout=self._out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     start_new_session=True)

    def text(self) -> str:
        self._out.flush()
        return self.raw_path.read_text(encoding="utf-8", errors="replace")

    def wait_ready(self, env: dict[str, str]) -> str:
        """'' when ready, else why not."""
        check, deadline = self.cfg["ready_check"], time.monotonic() + self.cfg["ready_timeout"]
        while True:
            if self.proc.poll() is not None:
                return f"the app exited with {self.proc.returncode} before it was ready"
            if check and "log" in check and check["log"] in self.text():
                return ""
            if check and "cmd" in check:
                res = util.run_shell(util.expand(check["cmd"], self.cfg.root), self.cfg.root, 10, env)
                if res.rc == 0:
                    return ""
            if time.monotonic() >= deadline:
                if not check:
                    return ""
                what = f"`{check['log']}` in its log" if "log" in check else f"`{check['cmd']}` exiting 0"
                return f"the app was not ready after {self.cfg['ready_timeout']}s (waited for {what})"
            time.sleep(0.2)

    def stop(self) -> str:
        util.kill_group(self.proc)
        self._out.close()
        text = self.raw_path.read_text(encoding="utf-8", errors="replace")
        self.raw_path.unlink(missing_ok=True)
        return text


def smoke_run(cfg: Config) -> tuple[int, list[str]]:
    lines: list[str] = []
    m = lock.manifest(cfg)
    if m is None:
        return 2, [f"smoke_run: refused — no {lock.LOCK_FILE}. The plan's smoke task ends with smoke_lock; "
                   "without it nothing shows the scenarios were not adjusted to the code"]
    changed = lock.changes(cfg, m)
    lock_sha = lock.lock_commit(cfg)

    report = load_report(cfg)
    rounds = report.setdefault("rounds", [])
    rnd = Round(n=len(rounds) + 1, lock=lock_sha, started=_now(), approved=not changed,
                head=util.git_out(cfg.root, "rev-parse", "HEAD"))
    log_dir = cfg.root / STATE_DIR / "logs" / f"round-{rnd.n}"
    rnd.logs = str(log_dir.relative_to(cfg.root))

    def finish(rc: int, out: list[str]) -> tuple[int, list[str]]:
        report["rounds"].append(asdict(rnd))
        report["last"] = asdict(rnd)
        report_path(cfg).parent.mkdir(parents=True, exist_ok=True)
        report_path(cfg).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return rc, out

    pf_rc, pf_lines, env = preflight(cfg)
    red = Redactor(env, cfg["public_env"])
    if changed:
        lines += ["smoke_run: the scenarios differ from the lock — this run is NOT counted green until your human "
                  "partner runs smoke_approve:", *[f"  {c}" for c in changed], red(lock.diff(cfg, m)), ""]
    lines += pf_lines
    if pf_rc != 0:
        rnd.status, rnd.detail = "refused", "preflight"
        return finish(2, lines)

    log_dir.mkdir(parents=True, exist_ok=True)
    penv = process_env(env)
    if cfg["setup_cmd"].strip():
        res = util.run_shell(util.expand(cfg["setup_cmd"], cfg.root), cfg.root, cfg["timeout"], penv)
        (log_dir / "setup.log").write_text(red(res.output), encoding="utf-8")
        if res.rc != 0:
            rnd.detail = f"setup_cmd failed (exit {res.rc})"
            return finish(2, lines + [f"smoke_run: {rnd.detail}:", red(util.tail(res.output, 30))])

    app = _App(cfg, penv)
    try:
        why = app.wait_ready(penv)
        if why:
            rnd.detail = why
            return finish(2, lines + [f"smoke_run: {why}. Last lines of the app log:", red(util.tail(app.text(), 30))])
        lines.append(f"smoke_run: the app is up ({cfg['app_cmd']})")

        cases, err = _run_scenarios(cfg, [cfg.dir], penv, log_dir / "run.log", red)
        if cases is None:
            rnd.detail = err
            return finish(1, lines + [red(f"smoke_run: {err}")])
        for attempt in range(2, cfg["smoke_retries"] + 2):
            failed = [c for c in cases if c.outcome == "failed"]
            if not failed:
                break
            ids = sorted({c.file if c.name == "<collection>" else c.id for c in failed})
            lines.append(f"smoke_run: {len(failed)} scenario(s) failed — rerunning them (attempt {attempt})")
            again, err = _run_scenarios(cfg, ids, penv, log_dir / f"run-attempt{attempt}.log", red)
            by_id = {c.id: c for c in again or []}
            for c in failed:
                c.attempts = attempt
                new = by_id.get(c.id)
                if new is not None and new.outcome == "passed":
                    c.outcome, c.flaky = "passed", True
                elif new is not None:
                    c.message = new.message
        rnd.scenarios = cases
    finally:
        app_text = app.stop()
        (log_dir / "app.log").write_text(red(app_text), encoding="utf-8")
        if cfg["teardown_cmd"].strip():
            res = util.run_shell(util.expand(cfg["teardown_cmd"], cfg.root), cfg.root, 300, penv)
            (log_dir / "teardown.log").write_text(red(res.output), encoding="utf-8")
            if res.rc != 0:
                lines.append(f"smoke_run: teardown_cmd failed (exit {res.rc}), see {rnd.logs}/teardown.log")

    if not cases:
        rnd.detail = "no scenario ran"
        return finish(1, lines + [f"smoke_run: no scenario ran — is {cfg.dir} empty, or is its conftest.py not "
                                  "letting them in with TDD_SMOKE=1?"])
    for c in cases:
        mark = "PASS " if c.outcome == "passed" else "FAIL "
        extra = f" (flaky: passed on attempt {c.attempts})" if c.flaky else ""
        lines.append(red(f"  {mark}{c.id}{extra}" + (f" — {c.message}" if c.outcome == "failed" else "")))
    failed = [c for c in cases if c.outcome == "failed"]
    rnd.status = "failed" if failed else "passed"
    lines.append(f"smoke_run: {len(cases) - len(failed)} passed, {len(failed)} failed; logs in {rnd.logs}/")

    rc = 1 if failed else 0
    if changed:
        rc = 4
        lines.append("smoke_run: not counted — the scenarios differ from the lock (smoke_approve)")
    elif failed:
        used = failed_rounds(report, lock_sha) + 1
        mx = cfg["max_smoke_rounds"]
        if used <= mx:
            lines.append(f"smoke_run: fix round {used} of {mx} may start — reproduce each failure with an ordinary test first")
        else:
            lines.append(f"smoke_run: max_smoke_rounds ({mx}) used up — no more fix rounds; hand the failures "
                         "to your human partner")
    return finish(rc, lines)
