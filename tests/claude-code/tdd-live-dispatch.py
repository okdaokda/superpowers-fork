"""worker_cmd for the live test-fix test: fake workers, real drafts and fixer.

Usage (as pipeline.yaml worker_cmd): python3 tdd-live-dispatch.py SCENARIO.json

Workers and escalation (TDD_ROLE worker / escalation) are the scripted fake
(tdd-fake-worker.py), so the live test controls what code the "worker" wrote
and what the strong model blames. Drafts and the test fixer (TDD_ROLE draft /
test_fix) are real `claude -p`, built by the pipeline's own
worker.build_command with the settings the orchestrator wrote — the same
command a real run uses, only reached through this switch.

TDD_SETTINGS (set by the pipeline for these roles) names the settings file.
Needs LIVE_ROOT (the project's main checkout) and LIVE_SCRIPTS (the
plugin's skills/orchestrate/scripts) in the environment.
"""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    role = os.environ.get("TDD_ROLE", "worker")
    if role not in ("draft", "test_fix"):
        os.execvp(sys.executable, [sys.executable, str(HERE / "tdd-fake-worker.py"), *sys.argv[1:]])

    sys.path.insert(0, os.environ["LIVE_SCRIPTS"])
    from tdd_pipeline import config, worker

    root = Path(os.environ["LIVE_ROOT"])
    cfg = config.load(root)
    cfg.values["worker_cmd"] = None
    settings = Path(os.environ["TDD_SETTINGS"])  # what the orchestrator would have passed with --settings
    add_dirs = [Path(d) for d in os.environ.get("TDD_ADD_DIRS", "").split(os.pathsep) if d]
    cmd = worker.build_command(cfg, model=os.environ["TDD_MODEL"], session="", settings_path=settings,
                               test_command=None, add_dirs=add_dirs)
    proc = subprocess.run(cmd, input=sys.stdin.buffer.read(), capture_output=True)
    sys.stdout.buffer.write(proc.stdout)
    sys.stderr.buffer.write(proc.stderr)
    log = Path(sys.argv[1]).with_name("live-calls.log")
    with log.open("a") as f:
        f.write(f"{role} {os.environ.get('TDD_TASK_ID')} {os.environ['TDD_MODEL']} rc={proc.returncode} cwd={os.getcwd()}\n")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
