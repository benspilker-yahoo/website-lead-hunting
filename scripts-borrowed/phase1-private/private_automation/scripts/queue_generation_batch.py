#!/usr/bin/env python3
"""Queue selected private CSV targets for external ChatGPT generation workers."""

from __future__ import annotations

import argparse
import sys
import tempfile
import uuid
from pathlib import Path

from run_private_batch import (
    MAX_TARGETS_PER_BATCH,
    fetch_origin_branches,
    read_csv_rows,
    run_git,
    save_private_batch,
)


def enqueue(rows: list[dict[str, str]], batch_id: str) -> list[str]:
    """Create source jobs on the private chatgpt-worker branch; safe to replay."""
    uuid.UUID(batch_id)
    unique_rows = []
    seen_websites = set()
    for row in rows:
        website = row.get("website", "").rstrip("/").lower()
        if not website:
            raise ValueError("Every queued customer row must have a website.")
        if website in seen_websites:
            continue
        seen_websites.add(website)
        unique_rows.append(row)
    rows = unique_rows
    if not rows:
        raise ValueError("No customer rows were selected for generation.")
    if len(rows) > MAX_TARGETS_PER_BATCH:
        raise ValueError(f"A generation batch is limited to {MAX_TARGETS_PER_BATCH} customers.")
    return save_private_batch(rows, batch_id, provider="chatgpt-worker")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--website", help="Select one exact website from source_urls.csv")
    parser.add_argument("--limit", type=int, help=f"Queue up to {MAX_TARGETS_PER_BATCH} rows")
    parser.add_argument("--batch-id", help="Stable UUID for retrying the same intake batch")
    args = parser.parse_args()
    try:
        branch = run_git("branch", "--show-current", capture=True)
        if branch != "chatgpt-worker":
            raise RuntimeError("Run generation intake from the private chatgpt-worker branch.")
        status = run_git("status", "--porcelain", "--untracked-files=all", capture=True)
        if status:
            raise RuntimeError("Commit or remove local changes before queueing generation work.")
        fetch_origin_branches("main", "chatgpt-worker")
        source_text = run_git("show", "origin/main:source_urls.csv", capture=True, preserve_whitespace=True)
        with tempfile.TemporaryDirectory(prefix="chatgpt-worker-source-") as temp_root:
            source_csv = Path(temp_root) / "source_urls.csv"
            source_csv.write_text(source_text, encoding="utf-8")
            rows = read_csv_rows(source_csv)
        if args.website:
            wanted = args.website.rstrip("/").lower()
            rows = [row for row in rows if row.get("website", "").rstrip("/").lower() == wanted]
            if len(rows) != 1:
                raise ValueError("--website must match exactly one website in the private source CSV.")
        if args.limit is not None:
            if not 1 <= args.limit <= MAX_TARGETS_PER_BATCH:
                raise ValueError(f"--limit must be between 1 and {MAX_TARGETS_PER_BATCH}.")
            rows = rows[:args.limit]
        if len(rows) > MAX_TARGETS_PER_BATCH:
            print(f"Queueing the first {MAX_TARGETS_PER_BATCH} of {len(rows)} selected customers.")
        rows = rows[:MAX_TARGETS_PER_BATCH]
        batch_id = args.batch_id or str(uuid.uuid4())
        print(f"Batch ID: {batch_id}")
        job_ids = enqueue(rows, batch_id)
        print(f"Queued {len(job_ids)} generation job(s) in private git-content-private/chatgpt-worker.")
        print("Reuse --batch-id with the same selected rows to retry this intake idempotently.")
        return 0
    except KeyboardInterrupt:
        print("Generation intake interrupted; no public workflow was started.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Generation intake stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
