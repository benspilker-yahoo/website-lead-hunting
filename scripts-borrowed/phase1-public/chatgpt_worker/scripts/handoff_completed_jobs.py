#!/usr/bin/env python3
"""Idempotently hand verified completed generation jobs to content-post."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import subprocess
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chatgpt_worker.git_store import GitJobStore, GitStoreError  # noqa: E402
from chatgpt_worker.queue import QueueConflict  # noqa: E402

PRIVATE_REPOSITORY = "https://github.com/hometownredesign/git-content-private.git"
PRIVATE_BRANCH = "chatgpt-worker"
SLOTS = (("forty", "1"), ("story", "2"))


def assignment_slots(artifacts: dict[str, bytes]) -> tuple[tuple[str, str], ...]:
    """Map the only supported Phase 1 candidates into content-post concepts."""
    if frozenset(artifacts) == frozenset({"forty", "story"}):
        return SLOTS
    raise QueueConflict("The completed job must contain exactly Forty and Story.")
SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
BATCH_RE = re.compile(r"[0-9]+-[0-9]+")


@contextmanager
def private_git_auth():
    """Apply the private-repository auth header only during private Git operations."""
    header = os.environ.get("PRIVATE_GIT_AUTH_HEADER")
    if not header:
        raise RuntimeError("Private repository Git credentials were not provided.")
    keys = ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0")
    previous = {key: os.environ.get(key) for key in keys}
    try:
        os.environ["GIT_CONFIG_COUNT"] = "1"
        os.environ["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        os.environ["GIT_CONFIG_VALUE_0"] = header
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["git", *args], cwd=repo, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode:
        detail = " ".join(result.stderr.split())[:800]
        # Commands never receive credentials as arguments; Git auth is supplied
        # through the environment, so stderr is safe to report for diagnosis.
        raise RuntimeError(f"Git command failed ({' '.join(args)}): {detail}")
    return result


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("A generation job record is missing or invalid.") from error
    if not isinstance(value, dict):
        raise ValueError("A generation job record must be an object.")
    return value


def slug_for(job: dict[str, Any]) -> str:
    row = job.get("row") if isinstance(job.get("row"), dict) else {}
    label = row.get("business") or row.get("company") or job.get("result_slug", "")
    slug = re.sub(r"[^a-z0-9]+", "-", str(label).casefold()).strip("-")
    if not SLUG_RE.fullmatch(slug):
        raise ValueError("The customer name cannot be converted to a safe content-post site slug.")
    return slug


def next_batch_id() -> str:
    return f"{int(time.time() * 1000)}-{secrets.randbelow(10**18):018d}"


def build_assignment(job: dict[str, Any], artifacts: dict[str, bytes], batch_id: str) -> tuple[dict, dict[str, bytes]]:
    result = job.get("result")
    row = job.get("row")
    if not isinstance(result, dict) or not isinstance(row, dict):
        raise ValueError("The completed job has no result or source row.")
    if result.get("qa_status") not in {"PASS", "PARTIAL"} or result.get("delivery_status") != "VERIFIED":
        raise QueueConflict("Only verified PASS or PARTIAL jobs may be handed off.")
    slots = assignment_slots(artifacts)
    company = str(row.get("business") or row.get("company") or "").strip()
    website = str(row.get("website") or "").strip()
    if not company or not website:
        raise ValueError("The source row is missing its business name or website.")
    slug = slug_for(job)
    source_job_id = str(job.get("source_job_id") or job["job_id"])
    source_commit = str(result.get("artifact_commit") or "")
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("The completed job has no valid private artifact commit.")
    run_path = PurePosixPath(str(result.get("run_path", "")))
    if run_path.is_absolute() or ".." in run_path.parts or len(run_path.parts) < 3:
        raise ValueError("The completed job has an unsafe candidate run path.")
    records = result.get("candidates")
    if not isinstance(records, dict):
        raise ValueError("The completed job has no candidate verification records.")
    if set(records) != set(artifacts):
        raise QueueConflict("Candidate verification records do not match the delivered candidate set.")
    candidates = {}
    files = {}
    for slot, number in slots:
        if slot not in artifacts:
            continue
        record = records.get(slot)
        if not isinstance(record, dict):
            raise ValueError("A candidate verification record is missing.")
        filename = str(record.get("filename", ""))
        expected_filename = {"forty": "candidate-forty.html", "story": "candidate-story.html"}[slot]
        payload = artifacts[slot]
        digest = hashlib.sha256(payload).hexdigest()
        if (filename != expected_filename or record.get("delivery_status") != "VERIFIED"
                or record.get("bytes") != len(payload) or record.get("sha256") != digest
                or not payload.lstrip().lower().startswith((b"<!doctype html", b"<html"))):
            raise QueueConflict("A candidate does not match its verified delivery record.")
        candidates[number] = {
            "template_id": slot,
            "input_file": f"concept-{number}.html",
            "source_candidate": (run_path / filename).as_posix(),
            "source_run": source_job_id,
            "source_commit": source_commit,
            "source_sha256": digest,
        }
        files[f"concept-{number}.html"] = payload
    assignment = {
        "schema_version": 1,
        "task_id": f"{slug}--{batch_id}",
        "site_slug": slug,
        "company": company,
        "website": website,
        "batch_id": batch_id,
        "source_run": source_job_id,
        "source_commit": source_commit,
        "queued_at_utc": str(job.get("handoff", {}).get("reserved_at_utc") or job.get("created_at_utc") or datetime.now(timezone.utc).isoformat()),
        "candidates": candidates,
    }
    return assignment, files


def ensure_content_post_batch(repo: Path, assignment: dict, files: dict[str, bytes]) -> None:
    if git(repo, "status", "--porcelain").stdout.strip():
        raise RuntimeError("The content-post checkout is not clean.")
    task_path = Path("sites") / assignment["site_slug"] / "queue" / assignment["batch_id"]
    assignment_rel = (task_path / "assignment.json").as_posix()
    for attempt in range(5):
        git(repo, "fetch", "origin", "+refs/heads/main:refs/remotes/origin/main")
        git(repo, "switch", "--force-create", "main", "origin/main")
        target = repo / task_path
        expected = {"assignment.json": (json.dumps(assignment, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), **files}
        if target.exists():
            for name, payload in expected.items():
                path = target / name
                if not path.is_file() or path.read_bytes() != payload:
                    raise QueueConflict("The reserved content-post batch path contains conflicting content.")
        else:
            target.mkdir(parents=True)
            for name, payload in expected.items():
                (target / name).write_bytes(payload)
            git(repo, "add", "--", task_path.as_posix())
            git(repo, "-c", "user.name=github-actions[bot]", "-c",
                "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                "commit", "-m", f"content-post: receive verified batch {assignment['batch_id']}")
            pushed = git(repo, "push", "origin", "HEAD:refs/heads/main", check=False)
            if pushed.returncode:
                git(repo, "reset", "--hard", "origin/main")
                if attempt == 4:
                    raise RuntimeError("The content-post batch could not be committed after concurrent updates.")
                continue
        for name, payload in expected.items():
            remote = git(repo, "show", f"origin/main:{(task_path / name).as_posix()}", check=False)
            if remote.returncode or remote.stdout.encode("utf-8") != payload:
                raise QueueConflict("The committed content-post batch failed exact-byte readback.")
        return
    raise RuntimeError("The content-post batch did not converge.")


def process_job(private_root: Path, content_post: Path, store: GitJobStore, job_id: str) -> str:
    with private_git_auth():
        job, _ = store.read_completed_artifacts(job_id)
    handoff = job.get("handoff", {})
    if handoff.get("status") == "handed_off":
        return "already_handed_off"
    if handoff.get("status") not in {"pending", "not_ready"}:
        raise QueueConflict("The completed job is not eligible for handoff.")
    batch_id = handoff.get("content_post_batch_id") or next_batch_id()
    if not BATCH_RE.fullmatch(str(batch_id)):
        raise QueueConflict("The reserved content-post batch ID is invalid.")
    with private_git_auth():
        store.reserve_content_post_handoff(job_id, str(batch_id))
        job, artifacts = store.read_completed_artifacts(job_id)
    assignment, files = build_assignment(job, artifacts, str(batch_id))
    ensure_content_post_batch(content_post, assignment, files)
    with private_git_auth():
        store.mark_content_post_handed_off(job_id, str(batch_id))
    return "handed_off"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root", type=Path, required=True)
    parser.add_argument("--content-post-dir", type=Path, required=True)
    args = parser.parse_args()
    private_root = args.private_root.resolve()
    content_post = args.content_post_dir.resolve()
    jobs_dir = private_root / "private_automation/queue/generation/jobs"
    store = GitJobStore(PRIVATE_REPOSITORY, PRIVATE_BRANCH)
    pending = []
    for path in sorted(jobs_dir.glob("*.json")):
        job = read_json(path)
        if job.get("status") == "completed" and job.get("handoff", {}).get("status") in {"pending", "not_ready"}:
            pending.append(str(job.get("job_id", "")))
    handed_off = already = failed = 0
    for job_id in pending:
        try:
            outcome = process_job(private_root, content_post, store, job_id)
            handed_off += outcome == "handed_off"
            already += outcome == "already_handed_off"
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, QueueConflict, GitStoreError) as error:
            failed += 1
            # Report actionable diagnostics without exposing credentials.
            message = " ".join(str(error).split())[:500]
            print(json.dumps({"job_id": job_id, "error_type": type(error).__name__,
                              "error": message}, sort_keys=True), file=sys.stderr)
    print(json.dumps({"pending_seen": len(pending), "handed_off": handed_off,
                      "already_handed_off": already, "failed": failed}, sort_keys=True))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
