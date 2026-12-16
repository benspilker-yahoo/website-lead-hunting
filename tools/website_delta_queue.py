#!/usr/bin/env python3
"""Dispatch and checkpoint a private, sequential direct-URL assessment queue."""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime, timezone
from pathlib import Path


KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_queue(path: Path) -> list[dict[str, str]]:
    if path.suffix == ".b64":
        decoded = gzip.decompress(base64.b64decode(path.read_text(encoding="ascii")))
        stream = io.StringIO(decoded.decode("utf-8-sig"), newline="")
    else:
        stream = path.open("r", encoding="utf-8-sig", newline="")
    with stream:
        reader = csv.DictReader(stream)
        required = {"queue_index", "Business", "Website"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(f"{path} must contain columns: {', '.join(sorted(required))}")
        rows = list(reader)
    if not rows:
        raise ValueError(f"{path} has no website rows")
    seen: set[str] = set()
    for expected, row in enumerate(rows, 1):
        if row.get("queue_index") != str(expected):
            raise ValueError(f"Queue indexes must be consecutive and one-based; row {expected} is invalid")
        parsed = urlsplit(row["Website"])
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if parsed.scheme not in {"http", "https"} or not host:
            raise ValueError(f"Queue row {expected} has an invalid public website URL")
        if host in seen:
            raise ValueError(f"Queue contains duplicate website host {host!r}")
        seen.add(host)
    return rows


def persist(workspace: Path, private_repo: Path, queue_key: str, message: str) -> None:
    subprocess.run([
        sys.executable, "tools/private_results.py", "commit-run",
        "--private-repo", str(private_repo), "--run-key", queue_key,
        "--message", message,
    ], cwd=workspace, check=True)


def dispatch(row: dict[str, str], queue_key: str, index: int, repo: str, ref: str,
             token: str) -> None:
    category = (row.get("Categories") or "").split(";", 1)[0].strip()
    if ":" in category:
        category = category.split(":", 1)[1].strip()
    payload = {
        "ref": ref,
        "inputs": {
            "business_name": row["Business"].strip(),
            "website_url": row["Website"].strip(),
            "category": category,
            "city": "",
            "assessment_queue_key": queue_key,
            "assessment_queue_index": str(index),
            "startup_delay_minutes": "30",
            "chrome_xvfb_fallback": "true",
        },
    }
    url = f"https://api.github.com/repos/{repo}/actions/workflows/direct-url-visual-assessment.yml/dispatches"
    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status not in {201, 204}:
                raise RuntimeError(f"Direct assessment dispatch returned HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        details = exc.read(1000).decode("utf-8", "replace")
        raise RuntimeError(f"Could not dispatch queue item {index}: HTTP {exc.code}: {details}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("start", "next", "resume"))
    parser.add_argument("--queue-key", required=True)
    parser.add_argument("--completed-index", default="")
    parser.add_argument("--completed-run-id", default="")
    parser.add_argument("--completed-result", default="")
    parser.add_argument("--ref", default=os.environ.get("GITHUB_REF_NAME", ""))
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--token", default=os.environ.get("GH_TOKEN", ""))
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--private-repo", type=Path, required=True)
    args = parser.parse_args()
    if not KEY_RE.fullmatch(args.queue_key):
        raise ValueError("queue_key must contain only letters, digits, dot, underscore, and hyphen")
    if not args.ref or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo) or not args.token:
        raise ValueError("GITHUB_REF_NAME, GITHUB_REPOSITORY, and GH_TOKEN are required")

    queue_dir = args.workspace / "runs" / args.queue_key
    queue_path = queue_dir / "SITE_QUEUE.csv.gz.b64"
    state_path = queue_dir / "QUEUE_STATE.json"
    rows = load_queue(queue_path)

    if args.mode == "start":
        if state_path.exists():
            raise ValueError(f"Queue state already exists for {args.queue_key!r}; use resume if needed")
        state = {"queue_key": args.queue_key, "status": "active", "total": len(rows),
                 "current_index": 1, "in_flight": True, "completed": [], "created_at": now_iso()}
    else:
        if not state_path.is_file():
            raise ValueError(f"No queue state exists for {args.queue_key!r}")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("status") != "active":
            print(f"Queue is {state.get('status')}; no site dispatched.")
            return 0
        if args.mode == "next":
            if not args.completed_index.isdigit() or not args.completed_run_id.isdigit():
                raise ValueError("next mode requires numeric completed_index and completed_run_id")
            completed_index = int(args.completed_index)
            if completed_index != int(state.get("current_index", 0)) or not state.get("in_flight"):
                print(f"Ignoring duplicate or out-of-order callback for index {completed_index}.")
                return 0
            state.setdefault("completed", []).append({
                "index": completed_index, "run_id": args.completed_run_id,
                "result": args.completed_result or "completed", "completed_at": now_iso(),
            })
            if completed_index >= len(rows):
                state["status"] = "complete"
                state["in_flight"] = False
                state["completed_at"] = now_iso()
                state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                persist(args.workspace, args.private_repo, args.queue_key,
                        f"Complete website assessment queue: {args.queue_key}")
                print(f"Queue complete: {len(rows)} sites processed.")
                return 0
            state["current_index"] = completed_index + 1
            state["in_flight"] = True

    state["updated_at"] = now_iso()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    persist(args.workspace, args.private_repo, args.queue_key,
            f"Checkpoint website assessment queue: {args.queue_key} item {state['current_index']}")
    current = int(state["current_index"])
    dispatch(rows[current - 1], args.queue_key, current, args.repo, args.ref, args.token)
    print(f"Dispatched queue item {current}/{len(rows)}: {rows[current - 1]['Business']} — {rows[current - 1]['Website']} (30-minute startup delay).")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError, RuntimeError) as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
