#!/usr/bin/env python3
"""Commit a private CSV batch and run targets through a provider's public Actions worker."""

from __future__ import annotations

import base64
import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.parse import urlparse
from uuid import uuid5

from nacl.encoding import Base64Encoder
from nacl.public import PublicKey, SealedBox

from continuation_policy import (ATTEMPT_LIMIT, MAX_CONTINUATION_DEPTH, MAX_TOTAL_ATTEMPTS,
                                 process_batch_jobs, queue_branch_for_provider, should_queue_continuation)


ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = ROOT / "source_urls.csv"
PUBLIC_REPOSITORY = "hometownredesign/git-content"
PUBLIC_BRANCH = "duckai"
RESULTS_BRANCH = "duckai"
WORKFLOW_NAME = "Duck.ai Private Queue"
ACTIVE_PROVIDER = "duckai"
API_ROOT = "https://api.github.com"
API_VERSION = "2022-11-28"
JOB_ID_SECRET = "DUCKAI_TARGET_JOB_ID"
ROW_SECRET = "DUCKAI_TARGET_ROW_JSON"
POLL_SECONDS = int(os.environ.get("GIT_CONTENT_POLL_SECONDS", "15"))
RUN_TIMEOUT_SECONDS = int(os.environ.get("GIT_CONTENT_RUN_TIMEOUT_SECONDS", "3600"))
MAX_TARGETS_PER_BATCH = 24
HEADER_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class GitHubAPIError(RuntimeError):
    pass


def clean(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def run_git(*args: str, capture: bool = False, preserve_whitespace: bool = False) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if result.returncode:
        details = (result.stderr or "").strip() if capture else ""
        raise RuntimeError(f"git {' '.join(args[:2])} failed" + (f": {details}" if details else "."))
    if not capture:
        return ""
    return result.stdout.rstrip("\r\n") if preserve_whitespace else result.stdout.strip()


def run_git_at(path: Path, *args: str, capture: bool = False) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=path,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if result.returncode:
        details = (result.stderr or "").strip() if capture else ""
        raise RuntimeError(f"git {' '.join(args[:2])} failed" + (f": {details}" if details else "."))
    return result.stdout.strip() if capture else ""


def fetch_origin_branches(*branches: str, path: Path | None = None) -> None:
    """Update origin/<branch> refs as well as FETCH_HEAD for retry-safe worktrees."""
    refspecs = [f"+refs/heads/{branch}:refs/remotes/origin/{branch}" for branch in branches]
    if path is None:
        run_git("fetch", "origin", *refspecs)
    else:
        run_git_at(path, "fetch", "origin", *refspecs)


def github_request(token: str, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(
        f"{API_ROOT}{path}",
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": API_VERSION,
            "Content-Type": "application/json",
            "User-Agent": "git-content-private-local-runner",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = response.read()
    except HTTPError as error:
        if method == "DELETE" and error.code == 404:
            return {}
        # Do not print request or response bodies; they may contain private values.
        raise GitHubAPIError(f"GitHub API request failed ({method} {path}, HTTP {error.code}).") from None
    except (URLError, TimeoutError, OSError):
        raise GitHubAPIError(f"GitHub API request failed ({method} {path}). Check network access.") from None
    if not payload:
        return {}
    try:
        value = json.loads(payload)
    except json.JSONDecodeError:
        raise GitHubAPIError(f"GitHub returned an unreadable response for {method} {path}.") from None
    return value if isinstance(value, dict) else {}


def read_csv_rows(csv_path: Path = CSV_PATH) -> list[dict[str, str]]:
    if not csv_path.is_file():
        raise RuntimeError("source_urls.csv was not found in the private repository root.")
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        raw_headers = reader.fieldnames or []
        headers = [clean(name).lower() for name in raw_headers]
        if not headers or any(not name for name in headers):
            raise RuntimeError("The CSV must have a header row with non-empty column names.")
        if len(headers) != len(set(headers)):
            raise RuntimeError("The CSV contains duplicate column names after normalization.")
        invalid = [name for name in headers if not HEADER_PATTERN.fullmatch(name)]
        if invalid:
            raise RuntimeError("CSV headers may contain only letters, digits, and underscores, and must start with a letter.")
        required = {"website", "business", "category"}
        if not required.issubset(headers):
            raise RuntimeError("The CSV must include website, business, and category columns.")
        rows: list[dict[str, str]] = []
        seen: set[str] = set()
        for row_number, raw in enumerate(reader, start=2):
            row = {headers[index]: clean(raw.get(raw_headers[index])) for index in range(len(headers))}
            if not any(row.values()):
                continue
            if not row.get("website") or not row.get("business") or not row.get("category"):
                raise RuntimeError(f"CSV row {row_number} needs website, business, and category values.")
            parsed = urlparse(row["website"])
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or any(char.isspace() for char in row["website"]):
                raise RuntimeError(f"CSV row {row_number} website must be an absolute HTTP or HTTPS URL.")
            if None in raw:
                raise RuntimeError(f"CSV row {row_number} contains more values than there are column headers.")
            key = row["website"].rstrip("/").lower()
            if key in seen:
                raise RuntimeError(f"CSV row {row_number} repeats a website URL.")
            seen.add(key)
            rows.append(row)
        if not rows:
            raise RuntimeError("The CSV contains no target rows to process.")
        return rows


def ensure_private_tree_is_safe() -> None:
    branch = run_git("branch", "--show-current", capture=True)
    if branch != "main":
        raise RuntimeError(f"Run this script from the private repository's main branch (current branch: {branch or 'detached'}).")
    # Preserve the leading status column; stripping it turns ` M file.csv` into
    # `M file.csv` and shifts the parsed path by one character.
    status = run_git("status", "--porcelain", "--untracked-files=all", capture=True, preserve_whitespace=True)
    unsafe = []
    for line in status.splitlines():
        state, path = line[:2], line[3:]
        if path.replace("\\", "/") == "source_urls.csv" and state in {" M", "??", "M "}:
            continue
        unsafe.append(path)
    if unsafe:
        raise RuntimeError("Commit or remove other local changes before running this script: " + ", ".join(unsafe))


def provider_queue_branch(provider: str) -> str:
    return queue_branch_for_provider(provider)


def commit_source_csv_to_main() -> None:
    """Keep the shared source CSV on main while provider queues stay isolated."""
    source_bytes = CSV_PATH.read_bytes()
    fetch_origin_branches("main")
    with tempfile.TemporaryDirectory(prefix="git-content-source-csv-") as temp_root:
        worktree = Path(temp_root) / "source"
        run_git("worktree", "add", "--detach", str(worktree), "origin/main")
        try:
            for attempt in range(5):
                if attempt:
                    fetch_origin_branches("main", path=worktree)
                    run_git_at(worktree, "reset", "--hard", "origin/main")
                target = worktree / "source_urls.csv"
                if target.read_bytes() == source_bytes:
                    return
                target.write_bytes(source_bytes)
                run_git_at(worktree, "add", "--", "source_urls.csv")
                run_git_at(worktree, "config", "user.name", "hometownredesign")
                run_git_at(worktree, "config", "user.email", "372119397+hometownredesign@users.noreply.github.com")
                run_git_at(worktree, "commit", "-m", "private: update source target CSV")
                try:
                    run_git_at(worktree, "push", "origin", "HEAD:refs/heads/main")
                    return
                except RuntimeError:
                    if attempt == 4:
                        raise
            raise RuntimeError("Could not update source_urls.csv on private main after five attempts.")
        finally:
            run_git("worktree", "remove", "--force", str(worktree))


def load_provider_slug_map(provider: str) -> dict[str, str]:
    branch = provider_queue_branch(provider)
    fetch_origin_branches(branch, "main")
    for ref in (f"origin/{branch}", "origin/main"):
        try:
            raw = run_git("show", f"{ref}:private_automation/queue/result-slugs.json", capture=True)
            value = json.loads(raw)
        except (RuntimeError, json.JSONDecodeError):
            continue
        if isinstance(value, dict):
            return {str(key): str(item) for key, item in value.items() if isinstance(item, str)}
    return {}


def load_provider_job_record(provider: str, job_id: str) -> dict[str, Any]:
    """Load a queued job from its provider branch, with legacy main fallback."""
    branch = provider_queue_branch(provider)
    fetch_origin_branches(branch, "main")
    path = f"private_automation/queue/jobs/{job_id}.json"
    for ref in (f"origin/{branch}", "origin/main"):
        try:
            raw = run_git("show", f"{ref}:{path}", capture=True)
            record = json.loads(raw)
        except (RuntimeError, json.JSONDecodeError):
            continue
        if (
            isinstance(record, dict)
            and record.get("job_id") == job_id
            and record.get("provider") == provider
        ):
            return record
    raise RuntimeError(f"Could not load the private {provider} job record {job_id} from its queue branch or legacy main.")


def commit_provider_queue_records(
    provider: str,
    jobs: list[dict[str, Any]],
    batch: dict[str, Any],
    slug_map: dict[str, str],
    message: str,
) -> None:
    """Write provider queue records on its companion branch with push-race retries."""
    branch = provider_queue_branch(provider)
    fetch_origin_branches(branch)
    with tempfile.TemporaryDirectory(prefix=f"git-content-{provider}-queue-") as temp_root:
        worktree = Path(temp_root) / "queue"
        run_git("worktree", "add", "--detach", str(worktree), f"origin/{branch}")
        try:
            for attempt in range(5):
                if attempt:
                    fetch_origin_branches(branch, path=worktree)
                    run_git_at(worktree, "reset", "--hard", f"origin/{branch}")
                jobs_root = worktree / "private_automation" / "queue" / "jobs"
                batches_root = worktree / "private_automation" / "queue" / "batches"
                jobs_root.mkdir(parents=True, exist_ok=True)
                batches_root.mkdir(parents=True, exist_ok=True)
                changed: list[str] = []
                for job in jobs:
                    job_path = jobs_root / f"{job['job_id']}.json"
                    if job_path.is_file():
                        existing_job = json.loads(job_path.read_text(encoding="utf-8"))
                        if existing_job != job:
                            raise RuntimeError("Refusing to overwrite a different private source job with the same ID.")
                    job_path.write_text(json.dumps(job, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    changed.append(job_path.relative_to(worktree).as_posix())
                batch_path = batches_root / f"{batch['batch_id']}.json"
                if batch_path.is_file():
                    existing_batch = json.loads(batch_path.read_text(encoding="utf-8"))
                    if existing_batch != batch:
                        raise RuntimeError("Refusing to overwrite a different private source batch with the same ID.")
                batch_path.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                changed.append(batch_path.relative_to(worktree).as_posix())
                slug_path = worktree / "private_automation" / "queue" / "result-slugs.json"
                slug_path.parent.mkdir(parents=True, exist_ok=True)
                slug_path.write_text(json.dumps(slug_map, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                changed.append(slug_path.relative_to(worktree).as_posix())
                run_git_at(worktree, "add", "--", *changed)
                staged = subprocess.run(
                    ["git", "diff", "--cached", "--quiet"], cwd=worktree, check=False,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                if staged.returncode == 0:
                    return
                if staged.returncode != 1:
                    raise RuntimeError("Could not inspect staged private queue changes.")
                run_git_at(worktree, "config", "user.name", "hometownredesign")
                run_git_at(worktree, "config", "user.email", "372119397+hometownredesign@users.noreply.github.com")
                run_git_at(worktree, "commit", "-m", message)
                try:
                    run_git_at(worktree, "push", "origin", f"HEAD:refs/heads/{branch}")
                    return
                except RuntimeError:
                    if attempt == 4:
                        raise
            raise RuntimeError(f"Could not save the private {provider} queue records after five attempts.")
        finally:
            run_git("worktree", "remove", "--force", str(worktree))


def save_private_batch(
    rows: list[dict[str, str]],
    batch_id: str,
    provider: str = "duckai",
    candidate_attempt_limit: int = ATTEMPT_LIMIT,
) -> list[str]:
    slug_map = load_provider_slug_map(provider)
    used_slugs = {value for value in slug_map.values() if isinstance(value, str)}
    job_ids: list[str] = []
    jobs: list[dict[str, Any]] = []
    for row in rows:
        if provider == "chatgpt-worker":
            identity = clean(row.get("website", "")).rstrip("/").lower()
            job_id = str(uuid5(uuid.UUID(batch_id), identity))
        else:
            job_id = str(uuid.uuid4())
        job_ids.append(job_id)
        host = (urlparse(row["website"]).hostname or "").lower().removeprefix("www.")
        slug = slug_map.get(host)
        if not isinstance(slug, str):
            base_slug = re.sub(r"[^a-z0-9]+", "-", host).strip("-") or "site"
            slug = base_slug
            if slug in used_slugs:
                suffix = hashlib.sha256(host.encode("utf-8")).hexdigest()[:6]
                slug = f"{base_slug}-{suffix}"
            slug_map[host] = slug
            used_slugs.add(slug)
        jobs.append({
            "job_id": job_id,
            "batch_id": batch_id,
            "provider": provider,
            "result_slug": slug,
            "candidate_attempt_limit": candidate_attempt_limit,
            "row": row,
        })
    slug_map = load_provider_slug_map(provider)
    batch_path = f"private_automation/queue/batches/{batch_id}.json"
    existing_batch: dict[str, Any] = {}
    try:
        existing_batch = json.loads(run_git("show", f"origin/{provider}:{batch_path}", capture=True))
    except (RuntimeError, json.JSONDecodeError):
        pass
    batch = {
        "schema_version": 1,
        "batch_id": batch_id,
        "created_at": existing_batch.get("created_at", datetime.now(timezone.utc).isoformat()),
        "source_commit_before_batch": existing_batch.get(
            "source_commit_before_batch", run_git("rev-parse", "origin/main", capture=True)
        ),
        "job_ids": job_ids,
        "target_count": len(rows),
    }
    commit_provider_queue_records(provider, jobs, batch, slug_map, f"private: save {provider} target batch {batch_id}")
    print(f"Committed {len(rows)} private {provider} target record(s) to git-content-private/{provider}.")
    return job_ids


def put_repository_secret(token: str, name: str, value: str, public_key: dict[str, Any]) -> None:
    try:
        from nacl.public import SealedBox
        encrypted = SealedBox(PublicKey(public_key["key"].encode("ascii"), Base64Encoder)).encrypt(value.encode("utf-8"))
    except Exception:
        raise RuntimeError("Could not encrypt a GitHub Actions secret. Confirm PyNaCl is installed.") from None
    github_request(
        token,
        "PUT",
        f"/repos/{PUBLIC_REPOSITORY}/actions/secrets/{name}",
        {"encrypted_value": base64.b64encode(encrypted).decode("ascii"), "key_id": public_key["key_id"]},
    )


def delete_repository_secret(token: str, name: str) -> None:
    github_request(token, "DELETE", f"/repos/{PUBLIC_REPOSITORY}/actions/secrets/{name}")


def commit_public_start_marker(token: str, job_id: str) -> str:
    path = f".private-queue/start/{job_id}.json"
    body = {
        "message": f"private: start site {job_id}",
        "content": base64.b64encode((json.dumps({"schema_version": 1, "job_id": job_id}, separators=(",", ":")) + "\n").encode()).decode(),
        "branch": PUBLIC_BRANCH,
    }
    response = github_request(token, "PUT", f"/repos/{PUBLIC_REPOSITORY}/contents/{path}", body)
    commit = response.get("commit")
    sha = commit.get("sha") if isinstance(commit, dict) else None
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise GitHubAPIError("GitHub accepted the marker request but did not return a valid commit SHA.")
    return sha


def read_provider_run_status(slug: str, run_id: int) -> dict[str, Any] | None:
    path = f"results/{slug}/run-{run_id}-1/status.json"
    try:
        fetch_origin_branches(RESULTS_BRANCH)
        raw = run_git("show", f"origin/{RESULTS_BRANCH}:{path}", capture=True)
        value = json.loads(raw)
    except (RuntimeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def save_continuation_job(parent_job: dict[str, Any], parent_job_id: str, parent_status: dict[str, Any], parent_run_id: int) -> str:
    """Persist the next bounded continuation record on the provider branch before dispatching it."""
    prior_passes = int(parent_status.get("successful_candidates", 0) or 0)
    prior_attempts = int(parent_status.get("attempts", 0) or 0)
    parent_continuation = parent_job.get("continuation", {})
    if not isinstance(parent_continuation, dict):
        parent_continuation = {}
    parent_depth = int(parent_continuation.get("depth", 0) or 0)
    expected_attempts = (parent_depth + 1) * ATTEMPT_LIMIT
    if (
        parent_depth >= MAX_CONTINUATION_DEPTH
        or prior_attempts != expected_attempts
        or prior_attempts >= MAX_TOTAL_ATTEMPTS
        or not 0 <= prior_passes < 3
    ):
        raise RuntimeError(f"The saved {ACTIVE_PROVIDER} status is outside the continuation limits.")
    continuation_id = str(uuid.uuid4())
    batch_id = str(uuid.uuid4())
    continuation = {
        "parent_job_id": parent_job_id,
        "parent_run_id": parent_run_id,
        "successful_candidates": prior_passes,
        "attempts": prior_attempts,
        "depth": parent_depth + 1,
    }
    record = {
        "job_id": continuation_id,
        "batch_id": batch_id,
        "provider": ACTIVE_PROVIDER,
        "result_slug": parent_job["result_slug"],
        "row": parent_job["row"],
        "continuation": continuation,
    }
    batch = {
        "schema_version": 1,
        "batch_id": batch_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_commit_before_batch": run_git("rev-parse", "origin/main", capture=True),
        "job_ids": [continuation_id],
        "target_count": 1,
        "continuation_of": parent_job_id,
    }
    slug_map = load_provider_slug_map(ACTIVE_PROVIDER)
    commit_provider_queue_records(
        ACTIVE_PROVIDER,
        [record],
        batch,
        slug_map,
        f"private: queue {ACTIVE_PROVIDER} continuation {continuation_id}",
    )
    print(f"Queued one {ACTIVE_PROVIDER} continuation job {continuation_id} for parent {parent_job_id}.")
    return continuation_id


def active_workflow_progress(token: str, run_id: int) -> str | None:
    """Return a sanitized active step label and elapsed time, if available."""
    try:
        response = github_request(token, "GET", f"/repos/{PUBLIC_REPOSITORY}/actions/runs/{run_id}/jobs?per_page=100")
        jobs = response.get("jobs", [])
        if not isinstance(jobs, list):
            return None
        for job in jobs:
            if not isinstance(job, dict) or job.get("status") != "in_progress":
                continue
            steps = job.get("steps", [])
            if not isinstance(steps, list):
                continue
            for step in steps:
                if not isinstance(step, dict) or step.get("status") != "in_progress":
                    continue
                label = clean(step.get("name")) or "Current workflow step"
                started_at = step.get("started_at")
                if isinstance(started_at, str):
                    try:
                        started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
                        elapsed = max(0, int((datetime.now(timezone.utc) - started).total_seconds()))
                        return f"{label} ({elapsed // 60}m {elapsed % 60:02d}s elapsed)"
                    except ValueError:
                        pass
                return label
        return None
    except Exception:
        # Progress detail is supplemental; continue waiting on the run if this
        # optional Jobs API request is temporarily unavailable.
        return None


def wait_for_workflow(token: str, commit_sha: str, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
    query = urlencode({"branch": PUBLIC_BRANCH, "event": "push", "head_sha": commit_sha, "per_page": 100})
    while time.monotonic() < deadline:
        response = github_request(token, "GET", f"/repos/{PUBLIC_REPOSITORY}/actions/runs?{query}")
        runs = response.get("workflow_runs", [])
        if isinstance(runs, list):
            matching = [run for run in runs if isinstance(run, dict) and run.get("name") == WORKFLOW_NAME and run.get("head_sha") == commit_sha]
            if matching:
                run = matching[0]
                status = run.get("status")
                if status == "completed":
                    return run
                run_id = run.get("id")
                progress = active_workflow_progress(token, run_id) if isinstance(run_id, int) else None
                detail = f" — {progress}" if progress else f" — run status: {status}"
                print(f"Waiting for private target {job_id} (workflow run {run_id}){detail}.")
        time.sleep(POLL_SECONDS)
    raise TimeoutError(f"Timed out waiting for the {ACTIVE_PROVIDER} workflow for private target {job_id}.")


def workflow_completion_time(token: str, workflow: dict[str, Any]) -> str:
    run_id = workflow.get("id")
    raw_timestamp = workflow.get("completed_at")
    if isinstance(run_id, int):
        try:
            jobs_response = github_request(token, "GET", f"/repos/{PUBLIC_REPOSITORY}/actions/runs/{run_id}/jobs?per_page=100")
            jobs = jobs_response.get("jobs", [])
            if isinstance(jobs, list):
                job_completion_times = [
                    job["completed_at"]
                    for job in jobs
                    if isinstance(job, dict) and job.get("status") == "completed" and isinstance(job.get("completed_at"), str)
                ]
                if job_completion_times:
                    raw_timestamp = max(job_completion_times)
        except GitHubAPIError:
            pass
    raw_timestamp = raw_timestamp or workflow.get("updated_at")
    if not isinstance(raw_timestamp, str):
        raise RuntimeError("GitHub did not return a completion timestamp for the finished workflow.")
    try:
        completed = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
    except ValueError:
        raise RuntimeError("GitHub returned an invalid completion timestamp for the finished workflow.") from None
    if completed.tzinfo is None:
        raise RuntimeError("GitHub returned a completion timestamp without a timezone.")
    return completed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def save_workflow_completion_times(completed_runs: list[dict[str, Any]]) -> None:
    if not completed_runs:
        return
    fetch_origin_branches(RESULTS_BRANCH)
    with tempfile.TemporaryDirectory(prefix="git-content-results-") as temp_root:
        worktree = Path(temp_root) / "results"
        run_git("worktree", "add", "--detach", str(worktree), f"origin/{RESULTS_BRANCH}")
        try:
            for attempt in range(5):
                if attempt:
                    fetch_origin_branches(RESULTS_BRANCH, path=worktree)
                    run_git_at(worktree, "reset", "--hard", f"origin/{RESULTS_BRANCH}")
                updated_paths: list[str] = []
                for record in completed_runs:
                    job_id = str(record["job_id"])
                    run_id = int(record["run_id"])
                    completed_at = str(record["completed_at_utc"])
                    for status_path in (worktree / "results").rglob("status.json"):
                        status = json.loads(status_path.read_text(encoding="utf-8"))
                        if status.get("job_id") != job_id or int(status.get("public_workflow_run", 0) or 0) != run_id:
                            continue
                        status["completed_at_utc"] = completed_at
                        status_path.write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
                        updated_paths.append(status_path.relative_to(worktree).as_posix())
                if not updated_paths:
                    raise RuntimeError(f"The private {ACTIVE_PROVIDER} results branch did not contain the completed run records.")
                subprocess.run(
                    [sys.executable, str(worktree / "private_automation" / "scripts" / "build_results_index.py"), "--provider", ACTIVE_PROVIDER],
                    cwd=worktree,
                    check=True,
                )
                files = updated_paths + ["results/README.md", "results/successful.csv"]
                run_git_at(worktree, "add", "--", *files)
                staged = run_git_at(worktree, "diff", "--cached", "--name-only", capture=True).splitlines()
                if not staged:
                    return
                run_git_at(worktree, "config", "user.name", "hometownredesign")
                run_git_at(worktree, "config", "user.email", "372119397+hometownredesign@users.noreply.github.com")
                run_git_at(worktree, "commit", "-m", f"private: record {ACTIVE_PROVIDER} completion times")
                try:
                    run_git_at(worktree, "push", "origin", f"HEAD:refs/heads/{RESULTS_BRANCH}")
                    print(f"Saved completed run timestamps to the private {RESULTS_BRANCH} results branch.")
                    return
                except RuntimeError:
                    if attempt == 4:
                        raise
            raise RuntimeError(f"Could not update the private {RESULTS_BRANCH} results branch after five attempts.")
        finally:
            run_git("worktree", "remove", "--force", str(worktree))


def process_job(token: str, public_key: dict[str, Any], job_id: str, row: dict[str, str], allow_continuation: bool = True) -> dict[str, Any]:
    row_json = json.dumps(row, separators=(",", ":"), ensure_ascii=False)
    if len(row_json.encode("utf-8")) > 40_000:
        raise RuntimeError(f"Private target {job_id} exceeds the safe GitHub secret size limit.")
    workflow: dict[str, Any] | None = None
    failure: Exception | None = None
    try:
        put_repository_secret(token, JOB_ID_SECRET, job_id, public_key)
        put_repository_secret(token, ROW_SECRET, row_json, public_key)
        commit_sha = commit_public_start_marker(token, job_id)
        print(f"Started private {ACTIVE_PROVIDER} target {job_id}; waiting for its public workflow run to finish.")
        workflow = wait_for_workflow(token, commit_sha, job_id)
    except Exception as error:
        failure = error
    finally:
        cleanup_errors = []
        for name in (ROW_SECRET, JOB_ID_SECRET):
            try:
                delete_repository_secret(token, name)
            except Exception:
                cleanup_errors.append(name)
        if cleanup_errors:
            message = "Could not remove temporary public Actions secret(s): " + ", ".join(cleanup_errors)
            if not failure:
                failure = RuntimeError(message)
            else:
                print("WARNING: " + message, file=sys.stderr)

    if workflow is None and failure is not None:
        raise failure
    assert workflow is not None
    conclusion = workflow.get("conclusion")
    run_id = workflow.get("id")
    if conclusion == "success" and failure is not None:
        raise failure
    if conclusion != "success":
        url = workflow.get("html_url", "")
        try:
            parent_record = load_provider_job_record(ACTIVE_PROVIDER, job_id)
        except RuntimeError as error:
            raise RuntimeError(f"Could not inspect the private parent record for retry eligibility: {error}") from error
        continuation = parent_record.get("continuation", {})
        continuation_depth = int(continuation.get("depth", 0) or 0) if isinstance(continuation, dict) else 0
        if allow_continuation and failure is None and ACTIVE_PROVIDER in {"chatgpt", "duckai"} and isinstance(run_id, int):
            parent_status = read_provider_run_status(str(parent_record.get("result_slug", "")), run_id)
            if should_queue_continuation(ACTIVE_PROVIDER, continuation_depth, conclusion, failure is not None, parent_status):
                child_id = save_continuation_job(parent_record, job_id, parent_status, run_id)
                return process_job(token, public_key, child_id, row, allow_continuation=True)
        if failure is not None:
            raise failure
        raise RuntimeError(f"{ACTIVE_PROVIDER} workflow {run_id} for private target {job_id} ended with {conclusion}. {url}")

    print(f"Private {ACTIVE_PROVIDER} target {job_id} completed successfully (workflow run {run_id}).")
    return {
        "job_id": job_id,
        "run_id": int(run_id),
        "completed_at_utc": workflow_completion_time(token, workflow),
    }


def main() -> int:
    global ACTIVE_PROVIDER, PUBLIC_BRANCH, RESULTS_BRANCH, WORKFLOW_NAME, JOB_ID_SECRET, ROW_SECRET
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("duckai", "chatgpt"), default="duckai")
    parser.add_argument("--website", help="Process only the exact website value from the private CSV.")
    parser.add_argument("--limit", type=int, help=f"Process at most this many rows (maximum {MAX_TARGETS_PER_BATCH}).")
    parser.add_argument("--candidate-attempt-limit", type=int, default=ATTEMPT_LIMIT, help="Maximum candidates per target in this run (1-12; default: 12).")
    args = parser.parse_args()
    ACTIVE_PROVIDER = args.provider
    if ACTIVE_PROVIDER == "chatgpt":
        PUBLIC_BRANCH = RESULTS_BRANCH = "chatgpt"
        WORKFLOW_NAME = "ChatGPT Private Queue"
        JOB_ID_SECRET = "CHATGPT_TARGET_JOB_ID"
        ROW_SECRET = "CHATGPT_TARGET_ROW_JSON"
    token = os.environ.get("GIT_CONTENT_GITHUB_TOKEN", "").strip()
    if not token:
        print("Set GIT_CONTENT_GITHUB_TOKEN in your local shell before running this script.", file=sys.stderr)
        return 2
    if POLL_SECONDS < 1 or RUN_TIMEOUT_SECONDS < 60:
        print("Polling interval or workflow timeout is too small.", file=sys.stderr)
        return 2
    try:
        if not 1 <= args.candidate_attempt_limit <= ATTEMPT_LIMIT:
            raise RuntimeError(f"--candidate-attempt-limit must be between 1 and {ATTEMPT_LIMIT}.")
        ensure_private_tree_is_safe()
        run_git("pull", "--rebase", "--autostash", "origin", "main")
        commit_source_csv_to_main()
        rows = read_csv_rows()
        if args.website:
            selected = [row for row in rows if row.get("website", "").rstrip("/").lower() == args.website.rstrip("/").lower()]
            if len(selected) != 1:
                raise RuntimeError("--website must match exactly one website in the private source CSV.")
            rows = selected
        if args.limit is not None:
            if args.limit < 1 or args.limit > MAX_TARGETS_PER_BATCH:
                raise RuntimeError(f"--limit must be between 1 and {MAX_TARGETS_PER_BATCH}.")
            rows = rows[:args.limit]
        submitted_target_count = len(rows)
        if submitted_target_count > MAX_TARGETS_PER_BATCH:
            skipped_count = submitted_target_count - MAX_TARGETS_PER_BATCH
            print(
                f"Validated {submitted_target_count} CSV target(s); processing only the first "
                f"{MAX_TARGETS_PER_BATCH}. The remaining {skipped_count} target(s) will not be processed."
            )
            rows = rows[:MAX_TARGETS_PER_BATCH]
        else:
            print(f"Validated {submitted_target_count} CSV target(s).")
        public_key = github_request(token, "GET", f"/repos/{PUBLIC_REPOSITORY}/actions/secrets/public-key")
        batch_id = str(uuid.uuid4())
        job_ids = save_private_batch(rows, batch_id, ACTIVE_PROVIDER, args.candidate_attempt_limit)
        completed_runs: list[dict[str, Any]] = []
        target_failures: list[tuple[str, Exception]] = []
        try:
            completed_runs, target_failures = process_batch_jobs(
                zip(job_ids, rows, strict=True),
                lambda job_id, row: process_job(token, public_key, job_id, row),
                lambda job_id, error: print(
                    f"Private target {job_id} failed; continuing with the next target: {error}",
                    file=sys.stderr,
                ),
            )
        finally:
            try:
                save_workflow_completion_times(completed_runs)
            except Exception:
                print(f"Could not update completion timestamps on the private {ACTIVE_PROVIDER} results branch; candidate evidence remains in the private repository.", file=sys.stderr)
        if target_failures:
            raise RuntimeError(
                f"{len(target_failures)} of {len(job_ids)} private target(s) failed; all batch targets were attempted."
            )
        print(f"Finished private batch {batch_id} ({len(rows)} target(s)).")
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Any temporary secrets for the active row were cleaned up.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Batch stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
