"""The orchestrator: waves of workers in worktrees, merged one by one behind checks.

    preflight      clean main, lock intact and pinned, plan valid, no foreign worktrees
    per wave       (waves 1, 2, … — wave 0 was written whole by write-tests)
      tasks        in parallel (cfg.parallel): worktree + branch task/<id> from main,
                   setup_cmd, then the loop below
      merges       one by one, plan order: lock pin → check_lock(branch) → scope →
                   merge --no-ff → regression tests on main (wave 0 + merged tasks +
                   tests outside the plan) → keep or roll back
      test fixes   a task stuck with the strong model blaming a test: a fresh
                   independent draft runs that test first. Passes there → the test
                   is fine, the worker gets another round. Fails there too → the
                   test fixer (test_fix_model) may repair it; the script checks
                   the repair, relocks, and the task runs again (_fix_tests)
      stop         if any task of the wave ended in a problem status

    task loop      run its tests (exit code decides) → if red: a worker turn →
                   the orchestrator commits what changed → run tests again …
                   max_iterations on worker_model, resuming its session for
                   fresh_session_every turns, then a fresh session with a digest;
                   then escalation_iterations fresh turns on escalation_model with
                   every log; still red → stuck, with the model's hypothesis.

A rate-limited turn is not an attempt: it waits (rate_limit_backoff) and
retries; past rate_limit_max_wait the task is `paused` and the run can be
resumed later. The tag tests-locked is pinned at start; if it ever points
elsewhere, the run stops — moving it is how a lock would be quietly undone.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import draft, gitutil, lessons, lock, paths, runner, testfix, worker
from .config import Config
from .gitutil import LOCK_TAG
from .plan import Plan, Task
from .report import PROBLEM_STATUSES, Report
from .verify import outside_plan_tests, prior_state, verify_red

NOTE_DRAFT_PASSED = (
    "Before this round the pipeline checked your task's tests against an independent implementation written from "
    "the spec alone, without seeing the tests: they pass on it. So the tests are satisfiable and the spec can be "
    "met — the problem is in this branch's code. Re-read the spec and the plan's Behavior and Edge cases, compare "
    "them with what the code does on the failing test, and fix the code. Don't work around the test."
)

EXIT_DONE, EXIT_STOPPED, EXIT_USAGE, EXIT_PAUSED = 0, 1, 2, 3


class Abort(RuntimeError):
    """Stops the whole run (lock moved, main in a bad state)."""


class Orchestrator:
    def __init__(self, root: Path, cfg: Config, plan: Plan, plan_path: str, out=print, sleep=time.sleep):
        self.root = root
        self.cfg = cfg
        self.plan = plan
        self.plan_path = plan_path
        self.out = out
        self.sleep = sleep
        self.git_lock = threading.Lock()  # serializes git writes across worktrees
        self.lock_commit = ""
        self.report: Report | None = None
        self.settings_path = root / worker.WORKER_SETTINGS_REL
        self.wt_dir = root / cfg["worktrees_dir"]
        self.slots = {t.id: i for i, t in enumerate(plan.tasks)}

    # ------------------------------------------------------------------ setup

    def _say(self, msg: str) -> None:
        self.out(f"orchestrate: {msg}")

    def preflight(self) -> None:
        problems = []
        if not gitutil.tag_exists(self.root):
            raise Abort(f"no {LOCK_TAG} tag — run write-tests (lock_tests) first")
        self.lock_commit = gitutil.out(self.root, "rev-parse", f"{LOCK_TAG}^{{commit}}")
        branch = gitutil.current_branch(self.root)
        if branch != self.cfg["main_branch"]:
            problems.append(f"checked out {branch!r}; run from {self.cfg['main_branch']!r}")
        dirty = gitutil.status_paths(self.root)
        if dirty:
            problems.append("the main checkout has uncommitted changes: " + ", ".join(dirty[:10]))
        if (self.root / ".git" / "MERGE_HEAD").exists():
            problems.append("a merge is in progress in the main checkout")
        rc, lines = lock.check_lock(self.root, self.cfg["main_branch"])
        if rc != 0:
            problems.extend(lines)
        manifest = lock.locked_manifest(self.root) or {}
        if manifest.get("plan") != self.plan_path:
            problems.append(f"the lock was made for {manifest.get('plan')!r}, not {self.plan_path!r}")
        else:
            # The plan decides each task's files, i.e. what the scope check lets
            # through; a plan edited after the lock could widen that silently.
            blob = gitutil.show(self.root, f"{self.cfg['main_branch']}:{self.plan_path}")
            if blob is None or hashlib.sha256(blob).hexdigest() != manifest.get("plan_sha256"):
                problems.append(f"{self.plan_path} on {self.cfg['main_branch']} differs from the plan that was locked (plan_sha256)")
        ours = {(self.wt_dir / f"{kind}-{t.id}").resolve() for t in self.plan.tasks for kind in ("task", "testfix")}
        for w in gitutil.worktrees(self.root):
            p = Path(w["worktree"]).resolve()
            if p != self.root.resolve() and p not in ours:
                problems.append(f"a worktree that isn't one of this plan's tasks exists: {p}")
        if problems:
            raise Abort("preflight failed:\n  " + "\n  ".join(problems))

    def _merged_with_same_tests(self, old: dict) -> set[str]:
        """Tasks merged under the previous lock whose test files hash the same now.

        After unlock_tests → fix → lock_tests, only the tasks whose tests
        actually changed need running again; the rest stay merged.
        """
        prev = gitutil.show(self.root, f"{old.get('lock_commit', '')}:{gitutil.LOCK_FILE}") if old.get("lock_commit") else None
        cur = lock.locked_manifest(self.root)
        if prev is None or cur is None:
            return set()
        prev_files = json.loads(prev).get("files", {})
        keep = set()
        for t in self.plan.tasks:
            o = (old.get("tasks") or {}).get(t.id) or {}
            if t.wave >= 1 and o.get("status") == "merged" and all(
                prev_files.get(p) is not None and prev_files.get(p) == cur["files"].get(p) for p in t.tests
            ):
                keep.add(t.id)
        return keep

    def check_pin(self, when: str) -> None:
        cur = gitutil.git(self.root, "rev-parse", "--verify", "--quiet", f"refs/tags/{LOCK_TAG}^{{commit}}", check=False)
        now = cur.stdout.decode().strip()
        if now != self.lock_commit:
            moved = f"now {now[:10]}" if now else "deleted"
            raise Abort(
                f"{LOCK_TAG} moved during the run ({when}): was {self.lock_commit[:10]}, {moved}. "
                "Nothing more is merged; a lock that changes mid-run no longer vouches for the tests."
            )

    # ------------------------------------------------------------------- run

    def run(self) -> int:
        try:
            self.preflight()
        except Abort as e:
            self._say(str(e))
            return EXIT_USAGE
        self.report, note = Report.load_or_new(
            self.root, self.lock_commit, self.plan_path, self.plan, carry_over=self._merged_with_same_tests
        )
        self.report.set(lock_commit=self.lock_commit)
        worker.write_worker_settings(self.root)
        self._say(f"{note}; lock {LOCK_TAG} pinned at {self.lock_commit[:10]}")

        waves = [w for w in self.plan.waves() if w >= 1]
        try:
            for i, wave in enumerate(waves):
                self.check_pin(f"before wave {wave}")
                tasks = [t for t in self.plan.tasks_in(wave) if self.report.task(t.id)["status"] != "merged"]
                if tasks:
                    self._run_wave(wave, tasks)
                    self._merge_wave(wave, tasks)
                self._fix_tests(wave)
                problems = {
                    t.id: self.report.task(t.id)["status"]
                    for t in self.plan.tasks_in(wave)
                    if self.report.task(t.id)["status"] in PROBLEM_STATUSES
                }
                self._say(f"wave {wave}: " + ", ".join(f"{t.id}={self.report.task(t.id)['status']}" for t in self.plan.tasks_in(wave)))
                if problems:
                    later = [t for w in waves[i + 1 :] for t in self.plan.tasks_in(w)]
                    for t in later:
                        if self.report.task(t.id)["status"] != "merged":
                            self.report.update_task(t.id, status="not_started")
                    paused = all(s == "paused" for s in problems.values())
                    reason = f"wave {wave} has problem tasks: " + ", ".join(f"{k} ({v})" for k, v in problems.items())
                    self.report.set(status="paused" if paused else "stopped", stop_reason=reason, finished=_now())
                    self._say(f"stopped: {reason}. Later waves not started. See {self.report.path.relative_to(self.root)}")
                    return EXIT_PAUSED if paused else EXIT_STOPPED
        except Abort as e:
            self.report.set(status="aborted", stop_reason=str(e), finished=_now())
            self._say(f"ABORTED: {e}")
            return EXIT_STOPPED
        self.report.set(status="done", finished=_now())
        tot = self.report.data["totals"]
        self._say(
            f"all waves merged. tokens: in {tot['input']}, out {tot['output']}, cache read {tot['cache_read']}, "
            f"cache write {tot['cache_creation']}; cost ${tot['cost_usd']:.4f}. Next: final_verify."
        )
        return EXIT_DONE

    # ------------------------------------------------------------------ wave

    def _run_wave(self, wave: int, tasks: list[Task]) -> None:
        self._say(f"wave {wave}: {len(tasks)} task(s), up to {self.cfg['parallel']} in parallel")
        with ThreadPoolExecutor(max_workers=self.cfg["parallel"]) as pool:
            futures = [pool.submit(self._task_safe, t) for t in tasks]
            for f in futures:
                f.result()

    def _task_safe(self, task: Task) -> None:
        try:
            self._task(task)
        except Exception as e:  # one task's crash must not take its wave down
            self.report.update_task(task.id, status="error", detail=f"{type(e).__name__}: {e}")
            self._say(f"task {task.id}: error — {e}")

    def _env(self, task: Task, wt: Path) -> dict:
        # Distinct per task, so parallel test runs never share a port or a DB.
        return runner.task_env(self.cfg, task.id, self.cfg["port_base"] + self.slots[task.id], wt)

    def _main_env(self, where: Path | None = None) -> dict:
        return runner.task_env(self.cfg, "main", self.cfg["port_base"] + len(self.plan.tasks), where or self.root)

    def _worktree(self, task: Task) -> Path:
        wt = self.wt_dir / f"task-{task.id}"
        branch = f"task/{task.id}"
        with self.git_lock:
            if wt.exists() and any(Path(w["worktree"]).resolve() == wt.resolve() for w in gitutil.worktrees(self.root)):
                return wt  # resumed: keep the earlier attempts' commits
            self.wt_dir.mkdir(parents=True, exist_ok=True)
            if gitutil.ref_exists(self.root, f"refs/heads/{branch}"):
                gitutil.git(self.root, "worktree", "add", "-q", str(wt), branch)
            else:
                gitutil.git(self.root, "worktree", "add", "-q", "-b", branch, str(wt), self.cfg["main_branch"])
        return wt

    def _test_command(self, task: Task, wt: Path) -> str:
        """The task's test command — what decides green, and the only one its worker may run."""
        return runner.expand(self.cfg["test_cmd"], tests=task.tests, root=self.root, worktree=wt, task_id=task.id)

    def _sync_with_main(self, task: Task, wt: Path) -> bool:
        """Bring main into a task branch that predates it (a resumed or relocked run).

        A branch made before a relock carries the old tests and would read as
        tampered; one made before a sibling merged lacks that code. Merging main
        in keeps the worker's code and brings the current tests. Returns False
        (status conflict) if they collide.
        """
        main = self.cfg["main_branch"]
        if gitutil.ok(wt, "merge-base", "--is-ancestor", main, "HEAD"):
            return True
        self._commit_turn(wt, f"Task {task.id}: changes left from an interrupted turn")
        with self.git_lock:
            m = gitutil.git(wt, "merge", "--no-edit", "-m", f"Task {task.id}: bring in {main}", main, check=False)
            if m.returncode != 0:
                gitutil.git(wt, "merge", "--abort", check=False)
                self.report.update_task(
                    task.id, status="conflict",
                    detail=f"bringing {main} into task/{task.id} conflicted: " + (m.stdout + m.stderr).decode(errors="replace").strip()[-300:],
                )
                return False
        self._say(f"task {task.id}: brought {main} into its branch (it predated the current {main})")
        return True

    def _run_tests(self, task: Task, wt: Path, env: dict) -> runner.CmdResult:
        return runner.run_shell(self._test_command(task, wt), cwd=wt, timeout=self.cfg["test_timeout"], env=env)

    def _commit_turn(self, wt: Path, msg: str) -> bool:
        with self.git_lock:
            gitutil.git(wt, "add", "-A")
            if gitutil.ok(wt, "diff", "--cached", "--quiet"):
                return False
            gitutil.git(wt, "commit", "-q", "--no-verify", "-m", msg)
            return True

    # ------------------------------------------------------------------ task

    def _task(self, task: Task) -> None:
        rep = self.report
        tid = task.id
        log_dir = self.root / rep.task(tid)["log_dir"]
        log_dir.mkdir(parents=True, exist_ok=True)
        rep.update_task(tid, status="running", detail="", hypothesis="")
        wt = self._worktree(task)
        env = self._env(task, wt)
        if not self._sync_with_main(task, wt):
            return

        if self.cfg["setup_cmd"] and not (log_dir / "setup.done").exists():
            cmd = runner.expand(self.cfg["setup_cmd"], root=self.root, worktree=wt, task_id=tid)
            res = runner.run_shell(cmd, cwd=wt, timeout=self.cfg["test_timeout"], env=env)
            (log_dir / "setup.log").write_text(res.output, encoding="utf-8")
            if res.rc != 0:
                rep.update_task(tid, status="error", detail=f"setup_cmd failed (exit {res.rc}), see {log_dir}/setup.log")
                return
            (log_dir / "setup.done").write_text("ok\n")

        n = len(rep.task(tid)["attempts"])
        res = self._run_tests(task, wt, env)
        (log_dir / f"iter-{n:02d}.tests.log").write_text(res.output, encoding="utf-8")
        if res.rc == 0:
            rep.update_task(tid, status="green")
            self._say(f"task {tid}: green")
            return

        # A round starts afresh after each test-fix step (_fix_tests): the
        # limits count this round's turns only, and its first prompt says why.
        rnd = rep.task(tid).get("round", 0)
        note = rep.task(tid).get("round_note", "") if rnd else ""
        this_round = [a for a in rep.task(tid)["attempts"] if a.get("round", 0) == rnd]
        digest = [a["tried"] for a in rep.task(tid)["attempts"] if a.get("tried")]
        tail = runner.tail(res.output, self.cfg["log_tail_lines"])
        worker_turns = sum(1 for a in this_round if not a.get("escalation"))
        session, since_fresh = "", 0

        # Cheap model: resume the same session for a few turns, then start over
        # with a digest so stale failure logs don't crowd its context.
        while worker_turns < self.cfg["max_iterations"]:
            fresh = not session or since_fresh >= self.cfg["fresh_session_every"]
            prompt = (
                worker.first_prompt(task, self.plan, self._test_command(task, wt), tail, digest, note=note)
                if fresh else worker.resume_prompt(tail)
            )
            outcome = self._attempt(task, wt, env, log_dir, prompt, self.cfg["worker_model"], "" if fresh else session, escalation=False)
            if outcome is None:
                return  # paused
            turn, res = outcome
            worker_turns += 1
            session = turn.session_id or session
            since_fresh = 1 if fresh else since_fresh + 1
            if turn.line("TRIED"):
                digest.append(turn.line("TRIED"))
            if res.rc == 0:
                rep.update_task(tid, status="green")
                self._say(f"task {tid}: green after {rep.task(tid)['iterations']} iteration(s)")
                return
            tail = runner.tail(res.output, self.cfg["log_tail_lines"])

        # Strong model, fresh sessions, with every log — a copy outside the
        # repository: the main checkout's .pipeline/logs is closed to every
        # session (it holds independent drafts a session must not copy).
        rep.update_task(tid, escalated=True)
        self._say(f"task {tid}: still red after {worker_turns} iteration(s); escalating to {self.cfg['escalation_model']}")
        hypothesis = ""
        esc_turns = sum(1 for a in this_round if a.get("escalation"))
        session, since_fresh = "", 0
        scratch = Path(tempfile.mkdtemp(prefix=f"tdd-esc-{tid}-")).resolve()
        try:
            while esc_turns < self.cfg["escalation_iterations"]:
                logs = worker.copy_logs(log_dir, scratch)
                fresh = not session or since_fresh >= self.cfg["fresh_session_every"]
                prompt = (
                    worker.escalation_prompt(task, self.plan, self._test_command(task, wt), tail, digest, logs, note=note)
                    if fresh else worker.resume_prompt(tail)
                )
                outcome = self._attempt(
                    task, wt, env, log_dir, prompt, self.cfg["escalation_model"], "" if fresh else session,
                    escalation=True, add_dirs=[logs],
                )
                if outcome is None:
                    return
                turn, res = outcome
                esc_turns += 1
                session = turn.session_id or session
                since_fresh = 1 if fresh else since_fresh + 1
                hypothesis = turn.line("HYPOTHESIS") or hypothesis
                if turn.line("TRIED"):
                    digest.append(turn.line("TRIED"))
                if res.rc == 0:
                    rep.update_task(tid, status="green")
                    self._say(f"task {tid}: green after escalation")
                    return
                tail = runner.tail(res.output, self.cfg["log_tail_lines"])
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

        doubts = [a["test_doubt"] for a in rep.task(tid)["attempts"] if a.get("test_doubt")]
        rep.update_task(
            tid,
            status="stuck",
            hypothesis=hypothesis or "none given",
            detail=("test doubts: " + " | ".join(doubts)) if doubts else "",
            last_tail=tail,
        )
        self._say(f"task {tid}: STUCK — hypothesis: {hypothesis or 'none given'}")

    def _turn_with_backoff(self, task, cmd, prompt, cwd, env, log_dir, n, role, add_dirs):
        """Run one turn, waiting out rate limits. None if the task got paused."""
        rep = self.report
        tid = task.id
        waited, k = 0, 0
        while True:
            turn = worker.run_turn(cmd, prompt, cwd, env, self.cfg["worker_timeout"], role=role, add_dirs=add_dirs)
            if not turn.rate_limited:
                return turn
            backoff = self.cfg["rate_limit_backoff"] or [60]
            delay = backoff[min(k, len(backoff) - 1)]
            k += 1
            if waited + delay > self.cfg["rate_limit_max_wait"]:
                rep.update_task(tid, status="paused", detail=f"rate limited; waited {waited}s in total. Resume later with orchestrate.")
                self._say(f"task {tid}: paused — still rate limited after {waited}s")
                return None
            self._say(f"task {tid}: rate limited, waiting {delay}s (not counted as an attempt)")
            with (log_dir / "rate-limit.log").open("a", encoding="utf-8") as f:
                f.write(f"{_now()} {role} {n}: waiting {delay}s: {turn.result[:200]!r}\n")
            self.sleep(delay)
            waited += delay

    def _attempt(self, task, wt, env, log_dir, prompt, model, session, escalation, add_dirs=None):
        """One counted worker turn plus the test run after it.

        Returns (turn, test_result), or None if the task got paused by rate limits.
        """
        rep = self.report
        tid = task.id
        n = len(rep.task(tid)["attempts"]) + 1
        (log_dir / f"iter-{n:02d}.prompt.md").write_text(prompt, encoding="utf-8")
        cmd = worker.build_command(
            self.cfg,
            model=model,
            session=session,
            settings_path=self.settings_path,
            test_command=self._test_command(task, wt),
            add_dirs=add_dirs or [],
        )
        turn_env = dict(env, TDD_ITERATION=str(n), TDD_MODEL=model, TDD_SESSION=session, TDD_ESCALATION="1" if escalation else "0")
        turn = self._turn_with_backoff(
            task, cmd, prompt, wt, turn_env, log_dir, n, "escalation" if escalation else "worker", add_dirs or []
        )
        if turn is None:
            return None

        (log_dir / f"iter-{n:02d}.worker.json").write_text(turn.raw or turn.result, encoding="utf-8")
        if turn.stderr:
            (log_dir / f"iter-{n:02d}.worker.stderr").write_text(turn.stderr, encoding="utf-8")
        committed = self._commit_turn(wt, f"Task {tid}: iteration {n} ({model})")
        res = self._run_tests(task, wt, env)
        (log_dir / f"iter-{n:02d}.tests.log").write_text(res.output, encoding="utf-8")
        rep.add_attempt(
            tid,
            {
                "n": n,
                "round": rep.task(tid).get("round", 0),
                "model": model,
                "escalation": escalation,
                "session": session or "(fresh)",
                "worker_rc": turn.rc,
                "worker_error": turn.is_error,
                "timed_out": turn.timed_out,
                "committed": committed,
                "tests_rc": res.rc,
                "tried": turn.line("TRIED"),
                "test_doubt": turn.line("TEST-DOUBT"),
                "tokens": turn.tokens,
                "duration_s": round(turn.duration_s, 1),
            },
        )
        rep.update_task(tid, iterations=n)
        return turn, res

    # ----------------------------------------------------------------- merge

    def _regression_tests(self) -> list[str]:
        tests = [p for t in self.plan.tasks if t.wave == 0 for p in t.tests]
        tests += [p for t in self.plan.tasks if t.wave >= 1 and self.report.task(t.id)["status"] == "merged" for p in t.tests]
        tests += outside_plan_tests(self.root, self.cfg, self.plan)
        return list(dict.fromkeys(tests))

    def _scope_violations(self, task: Task) -> list[str]:
        main = self.cfg["main_branch"]
        raw = gitutil.out(self.root, "diff", "--name-only", f"{main}...task/{task.id}")
        bad = []
        for p in [x for x in raw.splitlines() if x]:
            if paths.matches_any(self.cfg["shared_files"], p):
                bad.append(f"{p} (shared file, wave 0 only)")
            elif not any(paths.covers(f, p) for f in task.files):
                bad.append(f"{p} (not in the task's files)")
        return bad

    def _merge_wave(self, wave: int, tasks: list[Task]) -> None:
        rep = self.report
        main = self.cfg["main_branch"]
        for task in tasks:  # plan order: deterministic, reproducible
            tid = task.id
            if rep.task(tid)["status"] != "green":
                continue
            self.check_pin(f"before merging task {tid}")
            rc, lines = lock.check_lock(self.root, f"task/{tid}")
            if rc != 0:
                rep.update_task(tid, status="tampered", detail="; ".join(l.strip() for l in lines[1:]))
                self._say(f"task {tid}: TAMPERED — " + "; ".join(l.strip() for l in lines[1:]))
                continue
            bad = self._scope_violations(task)
            if bad:
                rep.update_task(tid, status="out_of_scope", detail="; ".join(bad))
                self._say(f"task {tid}: OUT OF SCOPE — " + "; ".join(bad))
                continue
            with self.git_lock:
                m = gitutil.git(self.root, "merge", "--no-ff", "--no-edit", "-m", f"Merge task {tid}: {task.desc}", f"task/{tid}", check=False)
                if m.returncode != 0:
                    gitutil.git(self.root, "merge", "--abort", check=False)
                    rep.update_task(tid, status="conflict", detail=(m.stdout + m.stderr).decode(errors="replace").strip()[-500:])
                    self._say(f"task {tid}: CONFLICT merging into {main}; merge aborted")
                    continue
                # final_verify accepts a commit on main after the lock only if it is one of these.
                rep.update_task(tid, status="merged", merge_commit=gitutil.out(self.root, "rev-parse", "HEAD"))
                tests = self._regression_tests()
                cmd = runner.expand(self.cfg["test_cmd"], tests=tests, root=self.root, worktree=self.root, task_id="main")
                res = runner.run_shell(cmd, cwd=self.root, timeout=self.cfg["test_timeout"], env=self._main_env())
                log = self.root / rep.task(tid)["log_dir"] / "merge-tests.log"
                log.write_text(f"$ {cmd}\n{res.output}", encoding="utf-8")
                if res.rc != 0:
                    gitutil.git(self.root, "reset", "-q", "--hard", "ORIG_HEAD")
                    rep.update_task(tid, status="regression", merge_commit="", detail=f"tests on {main} failed after the merge, merge rolled back; see {log.relative_to(self.root)}")
                    self._say(f"task {tid}: REGRESSION after merge — rolled back")
                    continue
            self._say(f"task {tid}: merged into {main}")
            self._cleanup(task)

    # ------------------------------------------------------------ test fixes

    def _test_candidates(self, wave: int) -> list[Task]:
        out = []
        for t in self.plan.tasks_in(wave):
            st = self.report.task(t.id)
            if st["status"] != "stuck" or not st.get("hypothesis", "").strip().lower().startswith("test"):
                continue
            if st.get("test_fix_state") in ("declined", "rejected"):
                continue
            if st.get("test_fix_rounds", 0) >= self.cfg["max_test_fixes"]:
                if "limit" not in st.get("detail", ""):
                    self.report.update_task(t.id, detail=(
                        f"test fix limit reached ({self.cfg['max_test_fixes']} round(s), max_test_fixes); "
                        + st.get("detail", "")).strip("; "))
                continue
            out.append(t)
        return out

    def _fix_tests(self, wave: int) -> None:
        """Between waves, nothing else running: repair blamed tests, rerun their tasks.

        Each candidate gets an independent draft first. The test fixer is only
        asked when the test fails on the worker's code *and* on the draft —
        and even then the script, not the fixer, decides what is accepted.
        """
        while True:
            again = []
            for task in self._test_candidates(wave):
                self.check_pin(f"before the test-fix step of task {task.id}")
                if self._test_fix_round(task):
                    again.append(task)
                if self.report.task(task.id)["status"] == "fix_regression":
                    return
            if not again:
                return
            self._run_wave(wave, again)
            self._merge_wave(wave, again)

    def _test_fix_round(self, task: Task) -> bool:
        """One round for a stuck task. True if the task should run again."""
        rep = self.report
        tid = task.id
        st = rep.task(tid)
        rnd = st.get("test_fix_rounds", 0) + 1
        log_dir = self.root / st["log_dir"]
        implemented, reopened = prior_state(self.root, self.plan, self.plan_path)
        changes_code = task.fix or tid in reopened

        # 0. An independent draft of this task, on main as it is, against the locked tests.
        self._say(f"task {tid}: the strong model blames a test; checking it on an independent draft first")
        d = draft.draft_one(self.root, self.cfg, self.plan, task, log_dir / f"draft-{rnd}", changes_code,
                            log=self._say, sleep=self.sleep)
        rep.add_tokens(tid, d.tokens)
        check = {"round": rnd, "passed": d.ok, "failures": d.failures.get(tid, []), "errors": d.errors}
        rep.append(tid, "draft_checks", check)
        if d.errors or (not d.ok and not d.failures):
            rep.update_task(tid, test_fix_state="rejected", detail=(
                "the independent draft could not be made or run, so the test was not judged: "
                + "; ".join(d.errors + d.lines)[:500]))
            self._say(f"task {tid}: independent draft failed to run — left stuck")
            return False
        if d.ok:
            rep.update_task(
                tid, status="pending", round=st.get("round", 0) + 1, test_fix_rounds=rnd, round_note=NOTE_DRAFT_PASSED,
                detail="the test passes on an independent implementation — the error is in the worker's code; another worker round",
            )
            self._say(f"task {tid}: its tests pass on an independent draft — the code is at fault; another worker round")
            return True

        # 1-2. The fixer, in a worktree of main, with copies of the logs (drafts included).
        wt = self._testfix_worktree(task)
        scratch = Path(tempfile.mkdtemp(prefix=f"tdd-fix-{tid}-")).resolve()
        try:
            logs = worker.copy_logs(log_dir, scratch, include_drafts=True)
            text = testfix.prompt(
                task, self.plan, worker_tree=(self.wt_dir / f"task-{tid}").resolve(), logs_copy=logs,
                hypothesis=st.get("hypothesis", ""), worker_tail=st.get("last_tail", ""),
                draft_tail=runner.tail(d.output, self.cfg["log_tail_lines"]), earlier=st.get("test_fixes", []),
            )
            (log_dir / f"testfix-{rnd}.prompt.md").write_text(text, encoding="utf-8")
            task_wt = (self.wt_dir / f"task-{tid}").resolve()
            add = [logs, task_wt]
            # The worker's code is there to read, not to change: a repair of the
            # code by the fixer would reach the task branch untested by anyone.
            fix_settings = worker.worker_settings(self.root)
            fix_settings["permissions"]["deny"] += worker.deny_edit_rules([task_wt])
            settings = scratch / "fixer-settings.json"
            settings.write_text(json.dumps(fix_settings, indent=2) + "\n", encoding="utf-8")
            before = gitutil.git(task_wt, "status", "--porcelain", "-uall", check=False).stdout
            cmd = worker.build_command(self.cfg, model=self.cfg["test_fix_model"], session="", settings_path=settings,
                                       test_command=None, add_dirs=add)
            env = dict(self._main_env(wt), TDD_TASK_ID=tid, TDD_MODEL=self.cfg["test_fix_model"], TDD_ITERATION=str(rnd),
                       TDD_SESSION="", TDD_ESCALATION="0", TDD_SETTINGS=str(settings))
            turn = self._turn_with_backoff(task, cmd, text, wt, env, log_dir, rnd, "test_fix", add)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        if turn is None:
            return False  # paused
        rep.add_tokens(tid, turn.tokens)
        (log_dir / f"testfix-{rnd}.worker.json").write_text(turn.raw or turn.result, encoding="utf-8")
        ans = testfix.parse(turn)
        touched_worker = gitutil.git(task_wt, "status", "--porcelain", "-uall", check=False).stdout != before
        if touched_worker:
            gitutil.git(task_wt, "checkout", "-q", "--", ".", check=False)
            gitutil.git(task_wt, "clean", "-fdq", check=False)
        files = testfix.changed(wt)
        diff = gitutil.git(wt, "diff", "--cached").stdout.decode(errors="replace")
        (log_dir / f"testfix-{rnd}.diff").write_text(diff, encoding="utf-8")
        record = {"n": rnd, "kind": ans.kind, "what": ans.what, "why": ans.why, "spec": ans.spec,
                  "self_check": ans.self_check, "lesson": ans.lesson, "files": files}

        # 3. The script's checks.
        if not ans.blames_test:
            rep.update_task(tid, test_fix_rounds=rnd, test_fix_state="declined",
                            test_fix_verdict=f"{ans.verdict or 'missing'} — {ans.why or 'no reason given'}",
                            detail=f"the test fixer kept the test (VERDICT {ans.verdict or 'missing'}): {ans.why}"[:500])
            self._say(f"task {tid}: the test fixer says the test is right — left stuck")
            self._remove_testfix(task)
            return False
        bad = testfix.problems(ans, files, self.cfg, self.plan, self.plan_path)
        if touched_worker:
            bad.append("the fixer changed the worker's code in its worktree (undone) — a test fix changes tests only")
        vr = None
        if not bad:
            vr = verify_red(self.root, self.cfg, self.plan, implemented, reopened, cwd=wt, env=self._main_env(wt))
            others = {o: v for o, v in vr.owners.items() if o != tid}
            if others:
                lines = [x for v in others.values() for x in sorted(v)]
                record.update(rejected="regression: " + "; ".join(lines)[:800])
                rep.append(tid, "test_fixes", record)
                rep.update_task(tid, status="fix_regression", test_fix_rounds=rnd, test_fix_state="rejected", detail=(
                    "the test fix broke other tests (wave 0, merged tasks or tests outside the plan), so it was not "
                    f"applied; main and the lock are untouched. Its worktree: {wt}. " + "; ".join(lines)[:500]))
                self._say(f"task {tid}: FIX_REGRESSION — the test fix broke other tests; nothing applied")
                return False
            bad += sorted(vr.owners.get(tid, set()))
            locked = ((lock.locked_manifest(self.root) or {}).get("tests_per_task") or {}).get(tid, 0)
            if vr.tests_per_task.get(tid, 0) < locked:
                bad.append(f"the task now has {vr.tests_per_task.get(tid, 0)} test(s), the lock recorded {locked} — a fix doesn't remove tests")
        if bad:
            record.update(rejected="; ".join(bad)[:800])
            rep.append(tid, "test_fixes", record)
            rep.update_task(tid, test_fix_rounds=rnd, test_fix_state="rejected",
                            detail=f"test fix rejected by the script, nothing applied (worktree kept: {wt}): " + "; ".join(bad)[:500])
            self._say(f"task {tid}: test fix REJECTED — " + "; ".join(bad)[:300])
            return False

        # 4-5. Apply on main, add the lesson, relock, re-pin.
        with self.git_lock:
            gitutil.git(wt, "commit", "-q", "--no-verify", "-m",
                        f"Test: Task {tid}: test repaired by the pipeline (round {rnd}, {ans.kind}) — {ans.what[:120]}")
            gitutil.git(self.root, "merge", "-q", "--ff-only", f"testfix/{tid}")
            lessons.append(self.root, title=f"{', '.join(files)}: {ans.kind} repair", task=tid,
                           what=f"{ans.why} Repair: {ans.what}",
                           rule=ans.lesson, source=f"test fix round {rnd} by the orchestrator ({ans.kind})")
            gitutil.git(self.root, "add", "--", lessons.LESSONS_REL)
            gitutil.git(self.root, "commit", "-q", "--no-verify", "-m",
                        f"Docs: Task {tid}: lesson from the test fix (round {rnd})")
            fix_commit = gitutil.out(self.root, "rev-parse", "HEAD~1")
            old, new = lock.relock(self.root, self.cfg, self.plan, self.plan_path, vr.tests_per_task, {
                "kind": "test_fix", "task": tid, "round": rnd, "commit": fix_commit, "files": files,
                "what": ans.what, "why": ans.why, "spec": ans.spec, "self_check": ans.self_check, "fix_kind": ans.kind,
                "summary": f"a test fix in task {tid}",
            })
            self.lock_commit = new  # the barrier accepts this move, and only this one
            self.report.set(lock_commit=new)
            self.report.data.setdefault("relocks", []).append({"from": old, "to": new, "task": tid, "kind": "test_fix", "at": _now()})
            self.report.save()
        record.update(commit=fix_commit, lock_from=old, lock_to=new)
        rep.append(tid, "test_fixes", record)
        rep.update_task(
            tid, status="pending", round=st.get("round", 0) + 1, test_fix_rounds=rnd,
            round_note=f"The pipeline repaired this task's test ({ans.kind}): {ans.what} Why: {ans.why} "
                       "Your branch now has the repaired test; your code is kept.",
            detail=f"test repaired (round {rnd}): {ans.what}",
        )
        self._say(f"task {tid}: test repaired ({ans.kind}) and relocked {old[:10]} → {new[:10]}; running the task again")
        self._remove_testfix(task)
        return True

    def _testfix_worktree(self, task: Task) -> Path:
        wt = self.wt_dir / f"testfix-{task.id}"
        with self.git_lock:
            self._remove_testfix(task, locked=True)
            self.wt_dir.mkdir(parents=True, exist_ok=True)
            gitutil.git(self.root, "worktree", "add", "-q", "-B", f"testfix/{task.id}", str(wt), self.cfg["main_branch"])
        return wt

    def _remove_testfix(self, task: Task, locked: bool = False) -> None:
        wt = self.wt_dir / f"testfix-{task.id}"

        def go():
            if wt.exists():
                gitutil.git(self.root, "worktree", "remove", "--force", str(wt), check=False)
            gitutil.git(self.root, "worktree", "prune", check=False)
            gitutil.git(self.root, "branch", "-q", "-D", f"testfix/{task.id}", check=False)

        if locked:
            go()
        else:
            with self.git_lock:
                go()

    def _cleanup(self, task: Task) -> None:
        wt = self.wt_dir / f"task-{task.id}"
        with self.git_lock:
            r = gitutil.git(self.root, "worktree", "remove", str(wt), check=False)
            if r.returncode != 0:
                self.report.update_task(task.id, detail=f"merged, but its worktree was kept: {r.stderr.decode(errors='replace').strip()}")
                return
            gitutil.git(self.root, "branch", "-q", "-d", f"task/{task.id}", check=False)
            gitutil.git(self.root, "worktree", "prune", check=False)


def _now() -> str:
    from .report import now

    return now()
