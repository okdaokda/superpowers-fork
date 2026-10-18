""".pipeline/report.json: the run's state, written after every change.

It is both the human-readable outcome and the resume point: a rerun skips
tasks already merged under the same lock. Writes are atomic (temp file +
rename) and serialized, since task threads update it concurrently.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
from pathlib import Path

REPORT_REL = ".pipeline/report.json"

# Terminal statuses that stop the pipeline after the current wave.
# fix_regression: a test fix broke other tasks' tests; nothing was changed.
PROBLEM_STATUSES = ("stuck", "tampered", "out_of_scope", "conflict", "regression", "fix_regression", "error", "paused")


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def empty_tokens() -> dict:
    return {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "cost_usd": 0.0}


class Report:
    def __init__(self, root: Path, data: dict):
        self.path = root / REPORT_REL
        self.data = data
        self._lock = threading.RLock()

    @classmethod
    def load_or_new(cls, root: Path, lock_commit: str, plan_path: str, plan, carry_over=None) -> tuple["Report", str]:
        """Resume the existing report if it belongs to the same lock, else start fresh.

        A fresh report after a relock (same plan, new lock) keeps the tasks that
        `carry_over(old_report)` returns — the orchestrator passes the merged
        tasks whose tests the relock didn't change — so they aren't redone.
        Returns (report, note) where note says which happened.
        """
        path = root / REPORT_REL
        old = None
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                old = None
        if old and old.get("lock_commit") == lock_commit and old.get("plan") == plan_path:
            rep = cls(root, old)
            rep.data["resumed_at"] = now()
            for t in plan.tasks:
                rep.data["tasks"].setdefault(t.id, cls._new_task(t))
            note = "resuming the previous run (same lock): merged tasks are skipped"
        else:
            if old:
                # Into logs/, which every pipeline_init'ed project ignores — a
                # stray file at .pipeline/ would make main look dirty.
                archived = root / ".pipeline" / "logs" / f"report-{old.get('started', 'old').replace(':', '')}.json"
                archived.parent.mkdir(parents=True, exist_ok=True)
                path.replace(archived)
                note = f"previous report was for another lock; archived to {archived.relative_to(root)}"
            else:
                note = "new run"
            rep = cls(
                root,
                {
                    "started": now(),
                    "lock_commit": lock_commit,
                    "plan": plan_path,
                    "status": "running",
                    "stop_reason": "",
                    "tasks": {t.id: cls._new_task(t) for t in plan.tasks},
                    "totals": empty_tokens(),
                },
            )
            kept = sorted(carry_over(old)) if (old and carry_over and old.get("plan") == plan_path) else []
            for tid in kept:
                prev = dict(old["tasks"][tid])
                prev["carried_from_lock"] = old.get("lock_commit", "")
                rep.data["tasks"][tid] = prev
            if kept:
                note += f"; kept as merged (tests unchanged by the relock): {', '.join(kept)}"
        rep.data["status"] = "running"
        rep.data["stop_reason"] = ""
        rep.save()
        return rep, note

    @staticmethod
    def _new_task(t) -> dict:
        return {
            "wave": t.wave,
            # Wave 0 is written whole by write-tests and is part of the lock commit.
            "status": "in_lock" if t.wave == 0 else "pending",
            "iterations": 0,
            "escalated": False,
            "hypothesis": "",
            "detail": "",
            "branch": f"task/{t.id}",
            "log_dir": f".pipeline/logs/{t.id}",
            "tokens": empty_tokens(),
            "attempts": [],
        }

    def task(self, task_id: str) -> dict:
        return self.data["tasks"][task_id]

    def update_task(self, task_id: str, **fields) -> None:
        with self._lock:
            self.data["tasks"][task_id].update(fields)
            self.save()

    def add_attempt(self, task_id: str, attempt: dict) -> None:
        with self._lock:
            t = self.data["tasks"][task_id]
            t["attempts"].append(attempt)
            for k in ("input", "output", "cache_read", "cache_creation", "cost_usd"):
                t["tokens"][k] += attempt["tokens"][k]
                self.data["totals"][k] += attempt["tokens"][k]
            self.save()

    def add_tokens(self, task_id: str, tokens: dict) -> None:
        """Spend outside worker attempts (drafts, the test fixer), counted all the same."""
        with self._lock:
            t = self.data["tasks"][task_id]
            for k in ("input", "output", "cache_read", "cache_creation", "cost_usd"):
                t["tokens"][k] += tokens.get(k, 0)
                self.data["totals"][k] += tokens.get(k, 0)
            self.save()

    def append(self, task_id: str, key: str, item: dict) -> None:
        with self._lock:
            self.data["tasks"][task_id].setdefault(key, []).append(item)
            self.save()

    def set(self, **fields) -> None:
        with self._lock:
            self.data.update(fields)
            self.save()

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
