#!/usr/bin/env python3
"""Verify the local evidence artifact against the live assignment and lock."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
from uuid import UUID


class EvidenceArtifactError(ValueError):
    pass


def parse_utc(value: object) -> datetime:
    if not isinstance(value, str):
        raise EvidenceArtifactError("Evidence artifact timestamp is missing.")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise EvidenceArtifactError("Evidence artifact timestamp is invalid.") from error
    if stamp.tzinfo is None:
        raise EvidenceArtifactError("Evidence artifact timestamp must include a timezone.")
    return stamp.astimezone(timezone.utc)


def verify(private_root: Path, evidence_root: Path, job_id: str, lock_id: str,
           now: datetime | None = None, expected_manifest_sha256: str | None = None) -> None:
    UUID(job_id)
    UUID(lock_id)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    inbox = private_root / "private_automation/queue/generation/current-todo"
    try:
        assignment = json.loads((inbox / "assignment.json").read_text(encoding="utf-8"))
        lock = json.loads((inbox / "in-progress.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvidenceArtifactError("The current assignment or in-progress lock is missing or invalid.") from error
    if (assignment.get("status") != "assigned" or assignment.get("job_id") != job_id
            or lock.get("job_id") != job_id or lock.get("lock_id") != lock_id):
        raise EvidenceArtifactError("Evidence artifact does not match the current assignment and in-progress lock.")
    job_path = private_root / "private_automation/queue/generation/jobs" / f"{job_id}.json"
    try:
        job = json.loads(job_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvidenceArtifactError("The matching generation job is missing or invalid.") from error
    if not isinstance(job, dict) or job.get("job_id") != job_id or job.get("status") != "assigned":
        raise EvidenceArtifactError("The generation job is no longer assigned for verification.")
    base = evidence_root / "evidence" / job_id / f"lock-{lock_id}"
    manifest_path = base / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise EvidenceArtifactError("Evidence artifact manifest is missing or unsafe.")
    try:
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
    except (OSError, json.JSONDecodeError) as error:
        raise EvidenceArtifactError("Evidence artifact manifest is missing or invalid.") from error
    if not isinstance(manifest, dict):
        raise EvidenceArtifactError("Evidence artifact manifest must be an object.")
    if expected_manifest_sha256 and hashlib.sha256(manifest_bytes).hexdigest() != expected_manifest_sha256:
        raise EvidenceArtifactError("Evidence artifact changed after generation.")
    if manifest.get("schema_version") != 1 or manifest.get("job_id") != job_id or manifest.get("lock_id") != lock_id:
        raise EvidenceArtifactError("Evidence artifact manifest does not match the current lock.")
    created, expires = parse_utc(manifest.get("created_at_utc")), parse_utc(manifest.get("expires_at_utc"))
    if created > now or expires <= now or expires != created + timedelta(days=7):
        raise EvidenceArtifactError("Evidence artifact retention must be exactly seven days.")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise EvidenceArtifactError("Evidence artifact manifest has no file entries.")
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise EvidenceArtifactError("Evidence artifact file entry is invalid.")
        rel = PurePosixPath(item["path"])
        if rel.is_absolute() or ".." in rel.parts or rel.parts[:3] != ("evidence", job_id, f"lock-{lock_id}"):
            raise EvidenceArtifactError("Evidence artifact manifest contains an unsafe path.")
        target = evidence_root.joinpath(*rel.parts)
        if target.is_symlink() or not target.is_file():
            raise EvidenceArtifactError("Evidence artifact file is missing or unsafe.")
        payload = target.read_bytes()
        expected_bytes = item.get("byte_count", item.get("bytes"))
        expected_sha = item.get("sha256")
        if (isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int)
                or expected_bytes != len(payload) or not isinstance(expected_sha, str)
                or not re.fullmatch(r"[a-f0-9]{64}", expected_sha)
                or hashlib.sha256(payload).hexdigest() != expected_sha):
            raise EvidenceArtifactError("Evidence artifact byte count or SHA-256 does not match the manifest.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root", required=True, type=Path)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--lock-id", required=True)
    parser.add_argument("--expected-manifest-sha256")
    args = parser.parse_args()
    try:
        verify(args.private_root, args.evidence_root, args.job_id, args.lock_id,
               expected_manifest_sha256=args.expected_manifest_sha256)
    except (EvidenceArtifactError, OSError, ValueError, TypeError, KeyError) as error:
        print(f"Evidence artifact verification failed: {error}", file=sys.stderr)
        return 1
    print("Evidence artifact matches the live assignment and lock.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
