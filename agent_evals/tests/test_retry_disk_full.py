import json
from pathlib import Path

import pytest

from scripts.retry_disk_full import select_trials


def _trial(job: Path, name: str, error_type: str, message: str) -> None:
    trial = job / name
    trial.mkdir()
    (trial / "result.json").write_text(
        json.dumps({"exception_info": {"exception_type": error_type, "exception_message": message}})
    )


def test_selects_only_disk_full_errors_in_a_bounded_batch(tmp_path: Path) -> None:
    (tmp_path / "result.json").write_text(
        json.dumps({"n_total_trials": 3, "stats": {"n_running_trials": 0}})
    )
    _trial(tmp_path, "a", "RuntimeError", "no space left on device")
    _trial(tmp_path, "b", "RuntimeError", "NO SPACE LEFT ON DEVICE")
    _trial(tmp_path, "c", "RuntimeError", "network failure")
    assert [p.name for p in select_trials(tmp_path, 1)] == ["a"]
    assert [p.name for p in select_trials(tmp_path, 5)] == ["a", "b"]


def test_refuses_to_resume_when_other_trials_are_missing(tmp_path: Path) -> None:
    (tmp_path / "result.json").write_text(json.dumps({"n_total_trials": 2, "stats": {}}))
    _trial(tmp_path, "a", "RuntimeError", "no space left on device")
    with pytest.raises(ValueError, match="missing or unfinished"):
        select_trials(tmp_path, 1)


def test_run_backs_up_failure_and_resumes_same_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    import sys

    from harbor.models.job.config import JobConfig

    from scripts import retry_disk_full

    job = tmp_path / "jobs" / "original"
    job.mkdir(parents=True)
    config = JobConfig(job_name="original", jobs_dir=job.parent)
    (job / "config.json").write_text(config.model_dump_json())
    (job / "result.json").write_text(
        json.dumps({"n_total_trials": 1, "stats": {"n_running_trials": 0}})
    )
    _trial(job, "failed", "RuntimeError", "no space left on device")
    calls = []

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(retry_disk_full.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["retry_disk_full.py", str(job), "--run"])
    assert retry_disk_full.main() == 0
    assert calls[0][0][1:] == ["job", "resume", "--job-path", str(job)]
    assert not (job / "failed").exists()
    backups = list((job.parent / ".retry-backups" / "original").glob("*/failed/result.json"))
    assert len(backups) == 1


@pytest.mark.parametrize("still_full", [False, True])
def test_loop_prunes_before_each_batch_and_stops_on_no_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, still_full: bool
) -> None:
    import subprocess
    import sys

    from harbor.models.job.config import JobConfig

    from scripts import retry_disk_full

    job = tmp_path / "jobs" / "original"
    job.mkdir(parents=True)
    (job / "config.json").write_text(
        JobConfig(job_name="original", jobs_dir=job.parent).model_dump_json()
    )
    (job / "result.json").write_text(
        json.dumps({"n_total_trials": 2, "stats": {"n_running_trials": 0}})
    )
    _trial(job, "a", "RuntimeError", "no space left on device")
    _trial(job, "b", "RuntimeError", "no space left on device")
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        if "resume" in args:
            missing = next(name for name in ("a", "b") if not (job / name).exists())
            _trial(job, missing, "RuntimeError" if still_full else "", "no space left on device")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(retry_disk_full.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sys, "argv", ["retry_disk_full.py", str(job), "--run", "--loop", "--prune-docker"]
    )
    assert retry_disk_full.main() == (1 if still_full else 0)
    assert len(calls) == (3 if still_full else 6)
    assert all(calls[i][:3] == ["docker", "system", "prune"] for i in range(0, len(calls), 3))
    assert all(calls[i][-2:] == ["--job-path", str(job)] for i in range(2, len(calls), 3))
