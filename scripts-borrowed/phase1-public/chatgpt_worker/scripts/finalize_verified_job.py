#!/usr/bin/env python3
"""Verify uploaded candidates and evidence, then complete the fenced job."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

import html5lib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from chatgpt_worker.git_store import GitJobStore, GitStoreError  # noqa: E402
from chatgpt_worker.queue import FINAL_FILES, QueueConflict  # noqa: E402
from chatgpt_worker.run_paths import resolve_run_path  # noqa: E402
from chatgpt_worker.qa_compat import normalize_current_report  # noqa: E402
from chatgpt_worker.scripts.verify_evidence_artifact import (  # noqa: E402
    EvidenceArtifactError,
    verify as verify_evidence,
)

def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise QueueConflict("Uploaded native QA evidence is missing or invalid.") from error
    if not isinstance(value, dict):
        raise QueueConflict("Uploaded native QA evidence must be an object.")
    return value


def validate_candidate_html(payload: bytes, filename: str) -> None:
    """Require UTF-8 HTML5 with normal parser recovery, independent of worker hashes."""
    try:
        source = payload.decode("utf-8")
    except UnicodeDecodeError as error:
        raise QueueConflict(f"Uploaded candidate {filename} is not valid UTF-8.") from error

    document_start = source.lstrip("\ufeff \t\r\n")
    if not re.match(r"<!doctype\s+html\s*>", document_start, re.IGNORECASE):
        raise QueueConflict(f"Uploaded candidate {filename} is missing the HTML5 doctype.")

    try:
        # HTML5 parsers recover from common markup errors by design. Certification
        # checks the delivered document's encoding and document type/root; it
        # does not reject browser-recoverable parse errors or rely on worker hashes.
        parser = html5lib.HTMLParser(strict=False)
        document = parser.parse(source)
    except html5lib.html5parser.ParseError as error:
        raise QueueConflict(f"Uploaded candidate {filename} cannot be parsed as HTML5.") from error
    if document.tag.rsplit("}", 1)[-1].lower() != "html":
        raise QueueConflict(f"Uploaded candidate {filename} has no HTML document root.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root", required=True, type=Path)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--lock-id", required=True)
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--artifact-name", required=True)
    parser.add_argument("--artifact-id", required=True)
    parser.add_argument("--artifact-url", required=True)
    parser.add_argument("--artifact-created-at", required=True)
    parser.add_argument("--artifact-expires-at", required=True)
    parser.add_argument("--repository-url", default="https://github.com/hometownredesign/git-content-private.git")
    parser.add_argument("--branch", default="chatgpt-worker")
    args = parser.parse_args()
    try:
        if not args.artifact_name.strip() or not args.artifact_id.strip() or not args.artifact_url.strip():
            raise QueueConflict("GitHub Actions evidence artifact metadata is incomplete.")
        verify_evidence(args.private_root, args.evidence_root, args.job_id, args.lock_id,
                        expected_manifest_sha256=args.expected_manifest_sha256)
        private_job_path = args.private_root / "private_automation/queue/generation/jobs" / f"{args.job_id}.json"
        job = read_json(private_job_path)
        qa_path = args.evidence_root / "evidence" / args.job_id / f"lock-{args.lock_id}" / "native-qa.json"
        qa_bytes = qa_path.read_bytes()
        qa = read_json(qa_path)
        normalize_current_report(qa)
        qa_status = qa.get("native_qa_status")
        if qa_status not in {"PASS", "PARTIAL"} or qa.get("delivery_status") != "VERIFIED":
            raise QueueConflict("QA report does not authorize verified candidate delivery.")
        qa_candidates = {item.get("slot_id"): item for item in qa.get("candidate_results", [])
                         if isinstance(item, dict)}
        if frozenset(qa_candidates) not in {frozenset({"forty", "story"}), frozenset(FINAL_FILES)}:
            raise QueueConflict("QA report must describe Forty and Story, with Landed optional.")

        result_slug = job.get("result_slug")
        if not isinstance(result_slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", result_slug):
            raise QueueConflict("The queued result slug is invalid.")
        resolved_run_path = resolve_run_path(args.private_root, args.job_id, args.lock_id)
        run_path = resolved_run_path.relative_to(args.private_root).as_posix()
        candidate_records = {}
        present_slots = {slot for slot, filename in FINAL_FILES.items()
                         if (resolved_run_path / filename).is_file()}
        if present_slots != set(qa_candidates):
            raise QueueConflict("The candidate files on the private branch do not match the QA report candidate set.")
        for slot, filename in FINAL_FILES.items():
            if slot not in qa_candidates:
                continue
            target = resolved_run_path / filename
            if target.is_symlink() or not target.is_file():
                raise QueueConflict(f"Uploaded candidate {filename} is missing or unsafe.")
            payload = target.read_bytes()
            validate_candidate_html(payload, filename)
            digest = hashlib.sha256(payload).hexdigest()
            qa_candidate = qa_candidates[slot]
            if (qa_candidate.get("filename") != filename or qa_candidate.get("byte_count") != len(payload)
                    or qa_candidate.get("sha256") != digest or qa_candidate.get("delivery_status") != "VERIFIED"):
                raise QueueConflict(f"QA report delivery metadata does not match {filename}.")
            candidate_records[slot] = {"filename": filename, "bytes": len(payload), "sha256": digest,
                                       "delivery_status": "VERIFIED",
                                       "qa_status": qa_candidate.get("status")}

        evidence_base = args.evidence_root / "evidence" / args.job_id / f"lock-{args.lock_id}"
        manifest_bytes = (evidence_base / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes)
        created = args.artifact_created_at
        expires = args.artifact_expires_at
        files = manifest.get("files")
        if not isinstance(files, list):
            raise QueueConflict("Evidence manifest file list is invalid.")
        evidence_total_bytes = 0
        for item in files:
            rel = PurePosixPath(str(item.get("path", ""))) if isinstance(item, dict) else PurePosixPath("")
            target = args.evidence_root.joinpath(*rel.parts)
            if target.is_symlink() or not target.is_file():
                raise QueueConflict("A manifest-listed evidence file is missing or unsafe.")
            evidence_total_bytes += target.stat().st_size
        store = GitJobStore(args.repository_url, args.branch)
        commit = subprocess.run(["git", "-C", str(args.private_root), "rev-parse", "HEAD"],
                                check=True, capture_output=True, text=True).stdout.strip()
        result = {
            "run_path": run_path,
            "lock_id": args.lock_id,
            "qa_status": qa_status,
            "delivery_status": "VERIFIED",
            "evidence_policy": "github_actions_artifact_7d",
            "artifact_commit": commit,
            "qa_evidence": {"filename": f"evidence/{args.job_id}/lock-{args.lock_id}/native-qa.json", "bytes": len(qa_bytes),
                            "sha256": hashlib.sha256(qa_bytes).hexdigest()},
            "evidence_artifact": {
                "provider": "github_actions",
                "name": args.artifact_name,
                "id": args.artifact_id,
                "url": args.artifact_url,
                "retention_days": 7,
                "path": f"evidence/{args.job_id}/lock-{args.lock_id}",
                "lock_id": args.lock_id,
                "created_at_utc": created,
                "expires_at_utc": expires,
                "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "file_count": len(files),
                "total_bytes": evidence_total_bytes,
            },
            "candidates": candidate_records,
        }
        completed = store.complete_job(args.job_id, args.lock_id, result, datetime.now(timezone.utc))
        print(json.dumps({"status": "completed", "job_id": args.job_id,
                          "lock_id": args.lock_id, "qa_status": qa_status,
                          "delivery_status": "VERIFIED",
                          "handoff": completed["handoff"]["status"]}, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError,
            QueueConflict, EvidenceArtifactError, GitStoreError) as error:
        print(f"Verified-result finalization failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
