"""Git-backed per-job compare-and-swap persistence for the private queue."""

from __future__ import annotations

import json
import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
from typing import Any, Callable
from uuid import UUID

from chatgpt_worker.queue import (
    FINAL_FILES, QueueConflict, complete, make_lock, mark_handed_off, parse_time, valid_candidate_slots,
    reconcile_sources, reserve_handoff, timestamp,
)


CURRENT_TODO = PurePosixPath("private_automation/queue/generation/current-todo/assignment.json")
IN_PROGRESS = PurePosixPath("private_automation/queue/generation/current-todo/in-progress.json")


def _customer_key(job: dict[str, Any]) -> str:
    row = job.get("row") if isinstance(job.get("row"), dict) else {}
    label = row.get("business") or row.get("company") or row.get("website") or job.get("result_slug", "")
    normalized = re.sub(r"[^a-z0-9]+", "-", str(label).casefold()).strip("-")
    return normalized or str(job.get("result_slug", ""))


def _is_explicit_retry(job: dict[str, Any], completed_by_id: dict[str, dict[str, Any]]) -> bool:
    """Allow a same-customer retry only when it names its completed predecessor."""
    predecessor_id = job.get("retry_of_job_id")
    reason = job.get("requeue_reason")
    if not isinstance(predecessor_id, str) or not predecessor_id.strip():
        return False
    if not isinstance(reason, str) or not reason.strip():
        return False
    predecessor = completed_by_id.get(predecessor_id)
    return bool(predecessor and _customer_key(predecessor) == _customer_key(job))


class GitStoreError(RuntimeError):
    """A private branch transaction failed for a reason other than contention."""


class GitJobStore:
    """Persist one-job mutations using remote fast-forward push as CAS.

    Each update gets its own temporary clone. If another writer advances the
    branch after this clone's read, Git rejects the non-fast-forward push; the
    store then rereads and recomputes the transition. Credentials come from the
    configured Git credential helper/environment, never from job records.
    """

    def __init__(self, remote_url: str, branch: str = "chatgpt-worker", retries: int = 5):
        if not remote_url or not branch or retries < 1:
            raise ValueError("remote_url, branch, and positive retry count are required")
        self.remote_url = remote_url
        self.branch = branch
        self.retries = retries

    @staticmethod
    def _git(cwd: Path | None, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        environment = dict(os.environ)
        environment["GIT_TERMINAL_PROMPT"] = "0"
        try:
            result = subprocess.run(
                ["git", *args], cwd=cwd, text=True, encoding="utf-8",
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
                timeout=120, env=environment,
            )
        except subprocess.TimeoutExpired as error:
            raise GitStoreError("Private queue Git operation exceeded its time limit.") from error
        if check and result.returncode:
            raise GitStoreError("Private queue Git operation failed; command output is withheld.")
        return result

    @staticmethod
    def _git_bytes(cwd: Path, input_bytes: bytes, *args: str) -> subprocess.CompletedProcess[bytes]:
        environment = dict(os.environ)
        environment["GIT_TERMINAL_PROMPT"] = "0"
        try:
            result = subprocess.run(
                ["git", *args], cwd=cwd, input=input_bytes,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
                timeout=120, env=environment,
            )
        except subprocess.TimeoutExpired as error:
            raise GitStoreError("Private artifact Git operation exceeded its time limit.") from error
        if result.returncode:
            raise GitStoreError("Private artifact Git operation failed; command output is withheld.")
        return result

    @staticmethod
    def _job_path(job_id: str) -> PurePosixPath:
        UUID(job_id)
        return PurePosixPath("private_automation/queue/generation/jobs") / f"{job_id}.json"

    def _clone(self, parent: Path, name: str) -> Path:
        checkout = parent / name
        self._git(None, "clone", "-c", "core.autocrlf=false", "--quiet", "--single-branch", "--branch", self.branch,
                  self.remote_url, str(checkout))
        # Candidate and evidence blobs are digest-bound; autocrlf is disabled
        # during clone so checkout and subsequent staging preserve exact bytes.
        return checkout

    def _push(self, checkout: Path, base: str, paths: list[PurePosixPath], message: str) -> bool:
        for relative in paths:
            self._git(checkout, "add", "--", relative.as_posix())
        self._git(checkout, "-c", "user.name=ChatGPT Worker Queue", "-c",
                  "user.email=chatgpt-worker-queue@users.noreply.github.com",
                  "commit", "--quiet", "-m", message)
        pushed = self._git(checkout, "push", "origin", f"HEAD:refs/heads/{self.branch}", check=False)
        if pushed.returncode == 0:
            return True
        remote = self._git(checkout, "ls-remote", "origin", f"refs/heads/{self.branch}", check=False)
        if remote.returncode:
            raise GitStoreError("Could not verify private queue branch after a rejected push.")
        remote_head = remote.stdout.split()[0] if remote.stdout.strip() else ""
        if remote_head == base:
            raise GitStoreError("Private queue push failed without a concurrent branch update.")
        return False

    def read_job(self, job_id: str) -> dict[str, Any]:
        relative = self._job_path(job_id)
        with tempfile.TemporaryDirectory(prefix="chatgpt-worker-read-") as temp:
            checkout = self._clone(Path(temp), "repo")
            path = checkout.joinpath(*relative.parts)
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise GitStoreError("Private generation job is missing or invalid.") from error
            if not isinstance(value, dict) or value.get("job_id") != job_id:
                raise GitStoreError("Private generation job identity did not match its path.")
            return value

    @staticmethod
    def _assert_live_lock(checkout: Path, job_id: str, lock_id: str, now: datetime,
                          *, allow_expired: bool = False) -> dict[str, Any]:
        try:
            lock = json.loads(checkout.joinpath(*IN_PROGRESS.parts).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise QueueConflict("The current in-progress lock is missing or invalid.") from error
        if (not isinstance(lock, dict) or lock.get("job_id") != job_id or lock.get("lock_id") != lock_id
                or (not allow_expired and parse_time(lock.get("expires_at_utc")) <= now)):
            raise QueueConflict("The current in-progress lock does not match this worker or has expired.")
        return lock

    def _read_lock_for_job(self, job_id: str, lock_id: str,
                           now: datetime | None = None, *, allow_expired: bool = False) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="chatgpt-worker-lock-read-") as temp:
            checkout = self._clone(Path(temp), "repo")
            return self._assert_live_lock(checkout, job_id, lock_id, now or datetime.now(timezone.utc),
                                          allow_expired=allow_expired)

    def acquire_lock(self, job_id: str, worker_id: str, now: datetime | None = None,
                     lock_id: str | None = None, worker_display_name: str | None = None,
                     worker_email: str | None = None) -> dict[str, Any]:
        """Acquire or atomically reclaim the single global lock on the existing branch."""
        now = now or datetime.now(timezone.utc)
        # The customer key is copied from the dispatcher-owned assignment.
        for _ in range(self.retries):
            with tempfile.TemporaryDirectory(prefix="chatgpt-worker-lock-acquire-") as temp:
                checkout = self._clone(Path(temp), "repo")
                base = self._git(checkout, "rev-parse", "HEAD").stdout.strip()
                assignment_path = checkout.joinpath(*CURRENT_TODO.parts)
                try:
                    assignment = json.loads(assignment_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as error:
                    raise QueueConflict("There is no valid current-todo assignment to lock.") from error
                if assignment.get("status") != "assigned" or assignment.get("job_id") != job_id:
                    raise QueueConflict("The current assignment does not match this job.")
                try:
                    job = json.loads(checkout.joinpath(*self._job_path(job_id).parts).read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as error:
                    raise QueueConflict("The assigned job record is missing or invalid.") from error
                if job.get("job_id") != job_id or job.get("status") != "assigned":
                    raise QueueConflict("The assigned job record is no longer available.")
                lock_path = checkout.joinpath(*IN_PROGRESS.parts)
                reclaiming_expired = False
                requested_lock_id = lock_id
                if lock_path.exists():
                    existing = json.loads(lock_path.read_text(encoding="utf-8"))
                    if not isinstance(existing, dict):
                        raise QueueConflict("The current in-progress lock is invalid.")
                    try:
                        expires = parse_time(existing.get("expires_at_utc"))
                    except (AttributeError, TypeError, ValueError) as error:
                        raise QueueConflict("The current in-progress lock has an invalid expiry.") from error
                    if expires > now:
                        existing_email = existing.get("worker_email")
                        same_account = bool(
                            (worker_email and isinstance(existing_email, str)
                             and existing_email.casefold() == worker_email.casefold())
                            or (not existing_email and worker_display_name
                                and isinstance(existing.get("worker_display_name"), str)
                                and existing["worker_display_name"].casefold() == worker_display_name.casefold())
                        )
                        if (existing.get("job_id") == job_id and lock_id
                                and existing.get("lock_id") == lock_id
                                and (existing.get("worker_id") == worker_id or same_account)):
                            return existing
                        raise QueueConflict("Another worker already owns the global in-progress lock.")
                    if existing.get("job_id") != job_id:
                        raise QueueConflict("The expired global lock does not match the current assigned job.")
                    reclaiming_expired = True
                    # A new owner gets a new fencing token, never the expired ID.
                    if requested_lock_id == existing.get("lock_id"):
                        requested_lock_id = None
                customer_key = assignment.get("customer_key")
                if not isinstance(customer_key, str) or not customer_key:
                    raise QueueConflict("Current assignment has no customer key.")
                assigned_job = assignment.get("job") if isinstance(assignment.get("job"), dict) else job
                assigned_row = assigned_job.get("row") if isinstance(assigned_job.get("row"), dict) else {}
                customer_name = (assigned_row.get("business") or assigned_row.get("company")
                                 or assigned_row.get("name") or customer_key)
                if not isinstance(customer_name, str) or not customer_name.strip():
                    customer_name = customer_key
                lock = make_lock(job_id, customer_key, customer_name.strip(), worker_id, now, requested_lock_id,
                                 worker_display_name, worker_email)
                lock_path.parent.mkdir(parents=True, exist_ok=True)
                lock_path.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
                action = "reclaim expired lock" if reclaiming_expired else "start"
                if self._push(checkout, base, [IN_PROGRESS], f"generation queue: {action} {job_id}"):
                    return lock
                # Re-clone after a lost non-forced update and inspect the winner.
        raise QueueConflict("Another worker advanced the queue before this lock could be acquired.")

    def read_completed_artifacts(self, job_id: str) -> tuple[dict[str, Any], dict[str, bytes]]:
        """Read and reverify a completed result for an idempotent downstream handoff."""
        relative = self._job_path(job_id)
        with tempfile.TemporaryDirectory(prefix="chatgpt-worker-result-read-") as temp:
            checkout = self._clone(Path(temp), "repo")
            try:
                job = json.loads(checkout.joinpath(*relative.parts).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise GitStoreError("Private generation job is missing or invalid.") from error
            if not isinstance(job, dict) or job.get("job_id") != job_id:
                raise GitStoreError("Private generation job identity did not match its path.")
            result = job.get("result")
            if (job.get("status") != "completed" or not isinstance(result, dict)
                    or result.get("qa_status") not in {"PASS", "PARTIAL"}):
                raise QueueConflict("Only a completed PASS or PARTIAL result can be handed to content-post")
            self._verify_result_files(checkout, job, result)
            artifact_commit = result.get("artifact_commit")
            if not isinstance(artifact_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", artifact_commit):
                raise QueueConflict("Completed result has no valid private artifact commit")
            ancestor = self._git(checkout, "merge-base", "--is-ancestor", artifact_commit, "HEAD", check=False)
            if ancestor.returncode != 0:
                raise QueueConflict("Recorded artifact commit is not present in the current private branch history")
            run_path = PurePosixPath(result["run_path"])
            artifacts = {}
            for slot, candidate in result["candidates"].items():
                relative_candidate = run_path / candidate["filename"]
                artifacts[slot] = checkout.joinpath(*relative_candidate.parts).read_bytes()
            return job, artifacts

    def update_job(self, job_id: str, transition: Callable[[dict[str, Any]], dict[str, Any]],
                   validate: Callable[[Path, dict[str, Any], dict[str, Any]], None] | None = None,
                   expected_lock_id: str | None = None, *, allow_expired_lock: bool = False) -> dict[str, Any]:
        """Apply a deterministic transition and commit it only if the read head wins CAS."""
        relative = self._job_path(job_id)
        last_error = ""
        for attempt in range(self.retries):
            with tempfile.TemporaryDirectory(prefix="chatgpt-worker-update-") as temp:
                checkout = self._clone(Path(temp), "repo")
                base = self._git(checkout, "rev-parse", "HEAD").stdout.strip()
                path = checkout.joinpath(*relative.parts)
                try:
                    current = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as error:
                    raise GitStoreError("Private generation job is missing or invalid.") from error
                if not isinstance(current, dict) or current.get("job_id") != job_id:
                    raise GitStoreError("Private generation job identity did not match its path.")
                updated = transition(current)
                if not isinstance(updated, dict) or updated.get("job_id") != job_id:
                    raise GitStoreError("Queue transition returned an invalid job record.")
                if updated == current:
                    return current
                if validate is not None:
                    validate(checkout, current, updated)
                changed_paths = [relative]
                lock_path = checkout.joinpath(*IN_PROGRESS.parts)
                assignment_path = checkout.joinpath(*CURRENT_TODO.parts)
                if expected_lock_id is not None:
                    now = datetime.now(timezone.utc)
                    lock = self._assert_live_lock(checkout, job_id, expected_lock_id, now,
                                                  allow_expired=allow_expired_lock)
                    if updated.get("status") == "completed":
                        try:
                            assignment = json.loads(assignment_path.read_text(encoding="utf-8"))
                        except (OSError, json.JSONDecodeError) as error:
                            raise QueueConflict("The current assignment is missing or invalid.") from error
                        if assignment.get("status") != "assigned" or assignment.get("job_id") != job_id:
                            raise QueueConflict("The current assignment no longer matches this job.")
                        lock_path.unlink()
                        assignment_path.unlink()
                        changed_paths.extend((IN_PROGRESS, CURRENT_TODO))
                path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                if self._push(checkout, base, changed_paths, f"generation queue: update job {job_id}"):
                    return updated
                last_error = "Private queue branch advanced concurrently."
            # The temporary checkout is removed before retrying from a fresh remote snapshot.
        raise GitStoreError(f"Private queue update did not converge after {self.retries} attempts. {last_error}")

    def dispatch_next(self, now: datetime | None = None) -> dict[str, Any]:
        """Publish one queued job, or report an existing active/reclaimable lock."""
        now = now or datetime.now(timezone.utc)
        last_error = ""
        jobs_dir = PurePosixPath("private_automation/queue/generation/jobs")
        for _ in range(self.retries):
            with tempfile.TemporaryDirectory(prefix="chatgpt-worker-dispatch-") as temp:
                checkout = self._clone(Path(temp), "repo")
                base = self._git(checkout, "rev-parse", "HEAD").stdout.strip()
                assignment_path = checkout.joinpath(*CURRENT_TODO.parts)
                lock_path = checkout.joinpath(*IN_PROGRESS.parts)
                if lock_path.is_file():
                    try:
                        lock = json.loads(lock_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as error:
                        raise GitStoreError("The in-progress lock is invalid; refusing dispatch.") from error
                    if not isinstance(lock, dict):
                        raise GitStoreError("The in-progress lock is invalid; refusing dispatch.")
                    try:
                        expires = parse_time(lock.get("expires_at_utc"))
                    except (AttributeError, TypeError, ValueError) as error:
                        raise GitStoreError("The in-progress lock expiry is invalid; refusing dispatch.") from error
                    if expires > now:
                        return {"status": "busy", "job_id": lock.get("job_id"),
                                "expires_at_utc": lock.get("expires_at_utc")}
                    return {"status": "expired_reclaimable", "job_id": lock.get("job_id"),
                            "expires_at_utc": lock.get("expires_at_utc")}
                if assignment_path.exists():
                    try:
                        assignment = json.loads(assignment_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as error:
                        raise GitStoreError("The current-todo assignment is invalid; refusing to dispatch.") from error
                    if not isinstance(assignment, dict):
                        raise GitStoreError("The current-todo assignment must be an object.")
                    if assignment.get("status") == "assigned":
                        return {"status": "assigned", "assignment": assignment}

                directory = checkout.joinpath(*jobs_dir.parts)
                jobs: list[dict[str, Any]] = []
                if directory.exists():
                    for path in sorted(directory.glob("*.json")):
                        try:
                            job = json.loads(path.read_text(encoding="utf-8"))
                        except (OSError, json.JSONDecodeError) as error:
                            raise GitStoreError("A generation queue record is invalid; refusing to dispatch.") from error
                        if not isinstance(job, dict) or job.get("job_id") != path.stem:
                            raise GitStoreError("A generation job does not match its record path.")
                        jobs.append(job)

                completed_by_id = {job.get("job_id"): job for job in jobs
                                   if job.get("status") == "completed" and isinstance(job.get("job_id"), str)}
                processed_customers = {_customer_key(job) for job in completed_by_id.values()}
                candidates = [job for job in jobs if job.get("status") in {"queued", "assigned"}
                              and job.get("result") is None
                              and (_customer_key(job) not in processed_customers
                                   or _is_explicit_retry(job, completed_by_id))]
                candidates.sort(key=lambda job: (job.get("created_at_utc", ""), job.get("job_id", "")))
                if not candidates:
                    return {"status": "empty", "queued": sum(job.get("status") == "queued" for job in jobs)}

                selected = candidates[0]
                assigned = dict(selected)
                assigned["status"] = "assigned"
                assigned["updated_at_utc"] = timestamp(now)
                job_path = jobs_dir / f"{assigned['job_id']}.json"
                checkout.joinpath(*job_path.parts).write_text(json.dumps(assigned, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                assignment = {
                    "schema_version": 1,
                    "status": "assigned",
                    "job_id": assigned["job_id"],
                    "customer_key": _customer_key(assigned),
                    "assigned_at_utc": timestamp(now),
                    "job": assigned,
                }
                assignment_path.parent.mkdir(parents=True, exist_ok=True)
                assignment_path.write_text(json.dumps(assignment, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                if self._push(checkout, base, [job_path, CURRENT_TODO], f"generation queue: assign {assigned['job_id']}"):
                    return {"status": "assigned", "assignment": assignment}
                last_error = "Private queue advanced concurrently; assignment was recomputed from the latest head."
        raise GitStoreError(f"Queue dispatch did not converge after {self.retries} attempts. {last_error}")

    def list_jobs(self) -> list[dict[str, Any]]:
        folder = PurePosixPath("private_automation/queue/generation/jobs")
        with tempfile.TemporaryDirectory(prefix="chatgpt-worker-list-") as temp:
            checkout = self._clone(Path(temp), "repo")
            directory = checkout.joinpath(*folder.parts)
            jobs = []
            if not directory.exists():
                return jobs
            for path in sorted(directory.glob("*.json")):
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as error:
                    raise GitStoreError("A private generation job record is invalid.") from error
                if not isinstance(record, dict) or record.get("job_id") != path.stem:
                    raise GitStoreError("Private generation job identity did not match its path.")
                self._job_path(record["job_id"])
                jobs.append(record)
            return jobs

    def reconcile_intake(self, now: datetime | None = None) -> dict[str, int]:
        """Import opted-in source jobs and commit all new ledger records atomically."""
        now = now or datetime.now(timezone.utc)
        source_dir = PurePosixPath("private_automation/queue/jobs")
        generation_dir = PurePosixPath("private_automation/queue/generation/jobs")
        last_error = ""
        for _ in range(self.retries):
            with tempfile.TemporaryDirectory(prefix="chatgpt-worker-reconcile-") as temp:
                checkout = self._clone(Path(temp), "repo")
                base = self._git(checkout, "rev-parse", "HEAD").stdout.strip()
                source_jobs = []
                for path in sorted(checkout.joinpath(*source_dir.parts).glob("*.json")):
                    try:
                        value = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as error:
                        raise GitStoreError("A private source job record is invalid.") from error
                    if isinstance(value, dict):
                        source_jobs.append(value)
                existing = {}
                directory = checkout.joinpath(*generation_dir.parts)
                if directory.exists():
                    for path in sorted(directory.glob("*.json")):
                        value = json.loads(path.read_text(encoding="utf-8"))
                        if isinstance(value, dict) and isinstance(value.get("job_id"), str):
                            existing[value["job_id"]] = value
                updated, stats = reconcile_sources(source_jobs, existing, now)
                created = sorted(set(updated) - set(existing))
                if not created:
                    return stats
                directory.mkdir(parents=True, exist_ok=True)
                paths = []
                for job_id in created:
                    self._job_path(job_id)
                    path = directory / f"{job_id}.json"
                    path.write_text(json.dumps(updated[job_id], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    paths.append(generation_dir / path.name)
                if self._push(checkout, base, paths, f"generation queue: reconcile {len(created)} intake job(s)"):
                    return stats
                last_error = "Private queue branch advanced during reconciliation."
        raise GitStoreError(f"Private queue reconciliation did not converge. {last_error}")

    def complete_job(self, job_id: str, lock_id: str, result_record: dict[str, Any],
                     now: datetime | None = None) -> dict[str, Any]:
        def verify(checkout: Path, _current: dict[str, Any], updated: dict[str, Any]) -> None:
            self._verify_result_files(checkout, updated, result_record)

        def transition(current: dict[str, Any]) -> dict[str, Any]:
            if current.get("status") == "completed" and current.get("result") == result_record:
                return current
            # An expired lock may still finalize already-published work only while
            # this exact lock remains current. update_job checks that identity in
            # the same branch snapshot used for its non-force CAS push.
            lock = self._read_lock_for_job(job_id, lock_id, now, allow_expired=True)
            return complete(current, lock, now or datetime.now(timezone.utc), result_record,
                            allow_expired_lock=True)

        return self.update_job(
            job_id,
            transition,
            verify,
            expected_lock_id=lock_id,
            allow_expired_lock=True,
        )

    def publish_artifacts(self, job_id: str, lock_id: str, run_path: str,
                          files: dict[str, bytes]) -> str:
        """Persist exact output bytes while the same global in-progress lock is current.

        Artifact paths are immutable: a retry may confirm identical bytes but
        cannot replace a path already committed with different content.
        """
        relative_run = PurePosixPath(run_path)
        if (relative_run.is_absolute() or ".." in relative_run.parts
                or len(relative_run.parts) < 3 or relative_run.parts[0] != "results"):
            raise QueueConflict("Result run_path is not a safe private results path")
        if not files:
            raise QueueConflict("No result artifacts were supplied")
        checked: dict[PurePosixPath, bytes] = {}
        for name, content in files.items():
            relative_file = PurePosixPath(name)
            if relative_file.is_absolute() or not name or ".." in relative_file.parts:
                raise QueueConflict("Result artifact path is unsafe")
            if not isinstance(content, bytes):
                raise TypeError("Result artifacts must be bytes")
            checked[relative_run / relative_file] = content
        job_relative = self._job_path(job_id)
        last_error = ""
        for _ in range(self.retries):
            with tempfile.TemporaryDirectory(prefix="chatgpt-worker-publish-") as temp:
                checkout = self._clone(Path(temp), "repo")
                base = self._git(checkout, "rev-parse", "HEAD").stdout.strip()
                record_path = checkout.joinpath(*job_relative.parts)
                try:
                    job = json.loads(record_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as error:
                    raise GitStoreError("Private generation job is missing or invalid.") from error
                if not isinstance(job, dict) or job.get("job_id") != job_id:
                    raise GitStoreError("Private generation job identity did not match its path.")
                if (len(relative_run.parts) != 3
                        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", relative_run.parts[1])
                        or relative_run.parts[2] != f"run-{job_id}-lock-{lock_id}"):
                    raise QueueConflict("Result path does not match the current job and lock.")
                attempt_now = datetime.now(timezone.utc)
                self._assert_live_lock(checkout, job_id, lock_id, attempt_now)
                results_root = (checkout / "results").resolve()
                site_dir = checkout / "results" / relative_run.parts[1]
                if (checkout / "results").is_symlink() or site_dir.is_symlink():
                    raise QueueConflict("Private result folders cannot use symbolic links")
                site_root = site_dir.resolve()
                if not site_root.is_relative_to(results_root):
                    raise QueueConflict("Private site results folder resolves outside the results tree")
                changed_paths: list[PurePosixPath] = []
                for relative, content in checked.items():
                    target = checkout.joinpath(*relative.parts)
                    resolved = target.resolve()
                    if not resolved.is_relative_to(site_root):
                        raise QueueConflict("Result artifact path escaped this job's private results folder")
                    cursor = target
                    while cursor != checkout and cursor != site_root:
                        if cursor.is_symlink():
                            raise QueueConflict("Result artifact paths cannot use symbolic links")
                        cursor = cursor.parent
                    if target.exists():
                        if not target.is_file() or target.read_bytes() != content:
                            raise QueueConflict("An immutable result artifact path already has different bytes")
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                    changed_paths.append(relative)
                if not changed_paths:
                    return base
                for relative in changed_paths:
                    content = checked[relative]
                    blob = self._git_bytes(checkout, content, "hash-object", "-w", "--no-filters", "--stdin").stdout.decode().strip()
                    self._git(checkout, "update-index", "--add", "--cacheinfo", "100644", blob,
                              relative.as_posix())
                self._git(checkout, "-c", "user.name=ChatGPT Worker Publisher", "-c",
                          "user.email=chatgpt-worker-publisher@users.noreply.github.com",
                          "commit", "--quiet", "-m", f"generation artifacts: publish {job_id} lock {lock_id}")
                published_commit = self._git(checkout, "rev-parse", "HEAD").stdout.strip()
                self._assert_live_lock(checkout, job_id, lock_id, datetime.now(timezone.utc))
                pushed = self._git(checkout, "push", "origin", f"HEAD:refs/heads/{self.branch}", check=False)
                if pushed.returncode == 0:
                    return published_commit
                remote = self._git(checkout, "ls-remote", "origin", f"refs/heads/{self.branch}", check=False)
                if remote.returncode:
                    raise GitStoreError("Could not verify private branch after an artifact push was rejected.")
                remote_head = remote.stdout.split()[0] if remote.stdout.strip() else ""
                if remote_head == base:
                    raise GitStoreError("Private artifact push failed without a concurrent branch update.")
                last_error = "Private worker branch advanced while publishing artifacts."
        raise GitStoreError(f"Private artifact publication did not converge. {last_error}")

    def reserve_content_post_handoff(self, job_id: str, batch_id: str,
                                     now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        return self.update_job(job_id, lambda current: reserve_handoff(current, batch_id, now))

    def mark_content_post_handed_off(self, job_id: str, batch_id: str,
                                     now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        return self.update_job(job_id, lambda current: mark_handed_off(current, batch_id, now))

    @staticmethod
    def _verify_result_files(checkout: Path, job: dict[str, Any], result_record: dict[str, Any]) -> None:
        if not isinstance(result_record, dict):
            raise QueueConflict("Result record must be an object")
        run_path = PurePosixPath(str(result_record.get("run_path", "")))
        lock_id = result_record.get("lock_id")
        try:
            UUID(lock_id)
        except (TypeError, ValueError) as error:
            raise QueueConflict("Result lock ID is invalid") from error
        if run_path.is_absolute() or ".." in run_path.parts or len(run_path.parts) < 3:
            raise QueueConflict("Result run_path is not a safe private results path")
        if (run_path.parts[0] != "results" or len(run_path.parts) != 3
                or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", run_path.parts[1])
                or run_path.parts[2] != f"run-{job.get('job_id')}-lock-{lock_id}"):
            raise QueueConflict("Result path does not match the completed job and lock")
        results_root = (checkout / "results").resolve()
        result_root = (checkout / "results" / run_path.parts[1]).resolve()
        if ((checkout / "results").is_symlink()
                or not results_root.is_relative_to(checkout.resolve())
                or not result_root.is_relative_to(results_root)):
            raise QueueConflict("Private site results folder resolves outside the results tree")
        if (result_record.get("qa_status") not in {"PASS", "PARTIAL"}
                or result_record.get("delivery_status") != "VERIFIED"):
            raise QueueConflict("Completed result has no verified candidate delivery status")
        candidates = result_record.get("candidates")
        if not valid_candidate_slots(candidates):
            raise QueueConflict("Result must contain Forty and Story, with Landed optional")
        for slot, candidate in candidates.items():
            if (not isinstance(candidate, dict) or candidate.get("filename") != FINAL_FILES[slot]
                    or candidate.get("delivery_status") != "VERIFIED"
                    or candidate.get("qa_status") not in {"PASS", "PARTIAL"}):
                raise QueueConflict(f"Candidate delivery metadata for {slot} is invalid")
            if result_record.get("qa_status") == "PASS" and candidate.get("qa_status") != "PASS":
                raise QueueConflict(f"Candidate quality status for {slot} conflicts with overall PASS")
            relative = run_path / candidate["filename"]
            raw_candidate_path = checkout.joinpath(*relative.parts)
            if raw_candidate_path.is_symlink():
                raise QueueConflict(f"Candidate file for {slot} cannot be a symbolic link")
            candidate_path = raw_candidate_path.resolve()
            if not candidate_path.is_relative_to(result_root):
                raise QueueConflict("Candidate file path escaped this job's private results folder")
            try:
                content = candidate_path.read_bytes()
            except OSError as error:
                raise QueueConflict(f"Candidate file for {slot} is missing from the private branch") from error
            if len(content) != candidate["bytes"]:
                raise QueueConflict(f"Candidate byte count for {slot} does not match the private file")
            if hashlib.sha256(content).hexdigest() != candidate["sha256"]:
                raise QueueConflict(f"Candidate SHA-256 for {slot} does not match the private file")
        evidence = result_record.get("qa_evidence")
        evidence_policy = result_record.get("evidence_policy")
        if evidence_policy == "private_temp_branch_7d":
            temp = result_record.get("evidence_temp")
            if not isinstance(evidence, dict) or evidence.get("filename") != "evidence/native-qa.json":
                raise QueueConflict("Temporary evidence metadata must identify native-qa.json")
            if (isinstance(evidence.get("bytes"), bool) or not isinstance(evidence.get("bytes"), int)
                    or evidence["bytes"] < 1 or not isinstance(evidence.get("sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", evidence["sha256"])):
                raise QueueConflict("Temporary QA evidence digest metadata is invalid")
            if not isinstance(temp, dict) or temp.get("branch") != "temp":
                raise QueueConflict("Completed result has no private temp evidence reference")
            expected_path = f"evidence/{job.get('job_id')}/lock-{temp.get('lock_id')}"
            if temp.get("lock_id") != lock_id or temp.get("path") != expected_path:
                raise QueueConflict("Temporary evidence path does not match the completed job lock")
            if (not isinstance(temp.get("manifest_sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", temp["manifest_sha256"])):
                raise QueueConflict("Temporary evidence manifest digest is invalid")
            if (isinstance(temp.get("file_count"), bool) or not isinstance(temp.get("file_count"), int)
                    or temp["file_count"] < 1 or isinstance(temp.get("total_bytes"), bool)
                    or not isinstance(temp.get("total_bytes"), int) or temp["total_bytes"] < 1):
                raise QueueConflict("Temporary evidence size metadata is invalid")
            try:
                created = datetime.fromisoformat(str(temp["created_at_utc"]).replace("Z", "+00:00"))
                expires = datetime.fromisoformat(str(temp["expires_at_utc"]).replace("Z", "+00:00"))
            except (KeyError, ValueError) as error:
                raise QueueConflict("Temporary evidence retention timestamps are invalid") from error
            if (created.tzinfo is None or expires.tzinfo is None
                    or expires.astimezone(timezone.utc) != created.astimezone(timezone.utc) + timedelta(days=7)):
                raise QueueConflict("Temporary evidence must expire exactly seven days after creation")
        elif evidence_policy == "github_actions_artifact_7d":
            if not isinstance(evidence, dict):
                raise QueueConflict("GitHub Actions evidence metadata is missing")
            expected_evidence_path = f"evidence/{job.get('job_id')}/lock-{lock_id}/native-qa.json"
            if evidence.get("filename") != expected_evidence_path:
                raise QueueConflict("GitHub Actions QA evidence path does not match the job and lock")
            if (isinstance(evidence.get("bytes"), bool) or not isinstance(evidence.get("bytes"), int)
                    or evidence["bytes"] < 1 or not isinstance(evidence.get("sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", evidence["sha256"])):
                raise QueueConflict("GitHub Actions QA evidence digest metadata is invalid")
            artifact = result_record.get("evidence_artifact")
            if not isinstance(artifact, dict) or artifact.get("provider") != "github_actions":
                raise QueueConflict("Completed result has no GitHub Actions artifact reference")
            if (not isinstance(artifact.get("name"), str) or not artifact["name"].strip()
                    or not isinstance(artifact.get("id"), (str, int))
                    or not str(artifact["id"]).strip()
                    or not isinstance(artifact.get("url"), str)
                    or not artifact["url"].startswith("https://github.com/")):
                raise QueueConflict("GitHub Actions artifact identity or URL is invalid")
            expected_artifact_path = f"evidence/{job.get('job_id')}/lock-{lock_id}"
            if (artifact.get("retention_days") != 7 or artifact.get("lock_id") != lock_id
                    or artifact.get("path") != expected_artifact_path):
                raise QueueConflict("GitHub Actions artifact retention, path, or lock metadata is invalid")
            if (not isinstance(artifact.get("manifest_sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", artifact["manifest_sha256"])):
                raise QueueConflict("GitHub Actions manifest digest metadata is invalid")
            if (isinstance(artifact.get("file_count"), bool) or not isinstance(artifact.get("file_count"), int)
                    or artifact["file_count"] < 1 or isinstance(artifact.get("total_bytes"), bool)
                    or not isinstance(artifact.get("total_bytes"), int) or artifact["total_bytes"] < 1):
                raise QueueConflict("GitHub Actions artifact size metadata is invalid")
            try:
                created = datetime.fromisoformat(str(artifact["created_at_utc"]).replace("Z", "+00:00"))
                expires = datetime.fromisoformat(str(artifact["expires_at_utc"]).replace("Z", "+00:00"))
            except (KeyError, ValueError) as error:
                raise QueueConflict("GitHub Actions artifact retention timestamps are invalid") from error
            if created.tzinfo is None or expires.tzinfo is None:
                raise QueueConflict("GitHub Actions artifact timestamps must include timezones")
            actual_retention = expires.astimezone(timezone.utc) - created.astimezone(timezone.utc)
            # GitHub owns the authoritative expiry timestamp. Validate that
            # it is consistent with a seven-day retention setting without
            # requiring exact timestamp arithmetic.
            if actual_retention.total_seconds() <= 0 or not (
                timedelta(days=6) <= actual_retention <= timedelta(days=8)
            ):
                raise QueueConflict("GitHub Actions artifact expiry is inconsistent with seven-day retention")
        elif evidence is not None:
            if not isinstance(evidence, dict):
                raise QueueConflict("QA evidence metadata must be an object")
            evidence_path = run_path / str(evidence.get("filename", ""))
            if evidence_path.is_absolute() or ".." in evidence_path.parts or not evidence_path.parts:
                raise QueueConflict("QA evidence path is unsafe")
            target = checkout.joinpath(*evidence_path.parts).resolve()
            if not target.is_relative_to(result_root):
                raise QueueConflict("QA evidence path escaped this job's private results folder")
            try:
                content = target.read_bytes()
            except OSError as error:
                raise QueueConflict("QA evidence file is missing from the private branch") from error
            expected_bytes = evidence.get("bytes")
            expected_sha = evidence.get("sha256")
            if (isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int)
                    or expected_bytes != len(content) or not isinstance(expected_sha, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", expected_sha)
                    or hashlib.sha256(content).hexdigest() != expected_sha):
                raise QueueConflict("QA evidence digest does not match the private file")
        elif evidence_policy is not None:
            raise QueueConflict("Completed result uses an unsupported evidence policy")
