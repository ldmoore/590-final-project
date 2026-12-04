"""Retry a small batch of disk-full trials in an existing Harbor job."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from harbor.models.job.config import JobConfig


def select_trials(job: Path, limit: int | None = None) -> list[Path]:
    job_result = json.loads((job / "result.json").read_text())
    trials = [path for path in job.iterdir() if path.is_dir()]
    if len(trials) != job_result["n_total_trials"] or any(
        not (trial / "result.json").is_file() for trial in trials
    ):
        raise ValueError("Job has missing or unfinished trials; resume it normally first.")
    if job_result["stats"].get("n_running_trials", 0):
        raise ValueError("Job reports running trials; stop the job before retrying.")
    selected = []
    for trial in sorted(trials):
        result = json.loads((trial / "result.json").read_text())
        error = result.get("exception_info") or {}
        if (
            error.get("exception_type") == "RuntimeError"
            and "no space left on device" in (error.get("exception_message") or "").lower()
        ):
            selected.append(trial)
    return selected[:limit]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path, help="Path to the existing job directory")
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--run", action="store_true", help="Move selected failures and resume")
    parser.add_argument("--loop", action="store_true", help="Retry batches until none remain")
    parser.add_argument(
        "--prune-docker",
        action="store_true",
        help="Prune unused Docker resources before each batch (affects all Docker projects)",
    )
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    if (args.loop or args.prune_docker) and not args.run:
        parser.error("--loop and --prune-docker require --run")
    job = args.job.resolve()
    config = JobConfig.model_validate_json((job / "config.json").read_text())
    expected = (config.jobs_dir / config.job_name).resolve()
    if expected != job:
        parser.error(f"Run from the original working directory: config points to {expected}")
    print(f"Existing job: {job}")
    env = os.environ.copy()
    env.setdefault("DOCKER_DEFAULT_PLATFORM", "linux/amd64")
    while True:
        remaining = select_trials(job)
        if not remaining:
            print("No disk-full RuntimeError trials found.")
            return 0
        trials = remaining[: args.batch_size]
        print(f"Disk-full failures remaining: {len(remaining)}. Selected:", flush=True)
        for trial in trials:
            print(f"  {trial.name}", flush=True)
        if not args.run:
            print("Preview only. Add --run to retry these trials in this job.")
            return 0
        if args.prune_docker:
            for command in (
                ["docker", "system", "prune", "-af"],
                ["docker", "builder", "prune", "-af"],
            ):
                print(f"Running {' '.join(command)}", flush=True)
                result = subprocess.run(command, env=env, check=False)
                if result.returncode:
                    print("Docker cleanup failed; no trials were moved.", file=sys.stderr)
                    return result.returncode
        backup = (
            job.parent / ".retry-backups" / job.name / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        )
        backup.mkdir(parents=True)
        for trial in trials:
            shutil.move(str(trial), str(backup / trial.name))
        print(f"Previous trial records saved at {backup}", flush=True)
        result = subprocess.run(
            [str(Path(sys.executable).parent / "harbor"), "job", "resume", "--job-path", str(job)],
            env=env,
            check=False,
        )
        if result.returncode or not args.loop:
            return result.returncode
        if len(select_trials(job)) >= len(remaining):
            print(
                "Disk-full failures did not decrease; stopping to avoid an infinite loop.",
                file=sys.stderr,
            )
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
