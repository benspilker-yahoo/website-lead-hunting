#!/usr/bin/env python3
"""Build a private, human-friendly index of saved Duck.ai candidate results."""

from __future__ import annotations

import csv
import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
RESULTS_ROOT = ROOT / "results"
JOBS_ROOT = ROOT / "private_automation" / "queue" / "jobs"
OUTPUT_PATH = RESULTS_ROOT / "README.md"
SUCCESSFUL_CSV_PATH = RESULTS_ROOT / "successful.csv"
PIPELINE_CSV_FIELDS = (
    "pipeline_job_id",
    "pipeline_batch_id",
    "pipeline_workflow_run",
    "pipeline_successful_candidates",
    "pipeline_attempts",
    "pipeline_completed_at_utc",
)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def markdown_text(value: Any) -> str:
    text = " ".join(str(value or "").split())
    for character in ("\\", "|", "[", "]", "`"):
        text = text.replace(character, "\\" + character)
    return text


def load_jobs() -> dict[str, dict[str, Any]]:
    jobs: dict[str, dict[str, Any]] = {}
    if not JOBS_ROOT.is_dir():
        return jobs
    for path in JOBS_ROOT.glob("*.json"):
        record = read_json(path)
        if record and isinstance(record.get("job_id"), str):
            jobs[record["job_id"]] = record
    return jobs


def successful_html_links(run_dir: Path) -> tuple[int, str]:
    candidates_dir = run_dir / "candidates"
    successful_dir = run_dir / "successful-passes"
    links: list[str] = []
    for candidate_dir in sorted(candidates_dir.glob("*")):
        if not candidate_dir.is_dir():
            continue
        notes = read_json(candidate_dir / "run_notes.json") or {}
        if notes.get("automated_success") is not True:
            continue
        html_path = candidate_dir / "files" / "inlined" / "index.html"
        if not html_path.is_file():
            continue
        label = candidate_dir.name.rsplit("-candidate-", 1)[-1]
        successful_dir.mkdir(parents=True, exist_ok=True)
        output_path = successful_dir / f"candidate-{label}.html"
        shutil.copyfile(html_path, output_path)
        relative = output_path.relative_to(RESULTS_ROOT).as_posix()
        links.append(f"[Candidate {markdown_text(label)}](<./{relative}>)")
    return len(links), (", ".join(links) if links else "—")


def successful_csv_rows(provider: str) -> tuple[list[str], list[dict[str, Any]]]:
    jobs = load_jobs()
    jobs = {
        job_id: job for job_id, job in jobs.items()
        if str(job.get("provider", "duckai")).lower() == provider
    }
    latest_successful: dict[str, dict[str, Any]] = {}
    source_fields: set[str] = {
        str(field)
        for job in jobs.values()
        for field in (job.get("row", {}) if isinstance(job.get("row"), dict) else {})
    }
    for status_path in RESULTS_ROOT.glob("*/run-*/status.json"):
        status = read_json(status_path)
        if not status:
            continue
        job_id = str(status.get("job_id", ""))
        job = jobs.get(job_id)
        if not job:
            continue
        source_row = job.get("row", {}) if isinstance(job.get("row"), dict) else {}
        if status.get("status") != "passed":
            continue
        if int(status.get("successful_candidates", 0) or 0) < 3:
            continue
        run_id = int(status.get("public_workflow_run", 0) or 0)
        current = latest_successful.get(job_id)
        if current and int(current["pipeline_workflow_run"]) >= run_id:
            continue
        latest_successful[job_id] = {
            "row": source_row,
            "metadata": {
                "pipeline_job_id": job_id,
                "pipeline_batch_id": str(job.get("batch_id", "")),
                "pipeline_workflow_run": run_id,
                "pipeline_successful_candidates": int(status.get("successful_candidates", 0) or 0),
                "pipeline_attempts": int(status.get("attempts", 0) or 0),
                "pipeline_completed_at_utc": str(status.get("completed_at_utc", "")),
            }
        }
    metadata_fields: list[str] = []
    used_fields = set(source_fields)
    for field in PIPELINE_CSV_FIELDS:
        export_field = field
        while export_field in used_fields:
            export_field = "pipeline_" + export_field
        metadata_fields.append(export_field)
        used_fields.add(export_field)
    fieldnames = sorted(source_fields) + metadata_fields
    successful_records = sorted(
        latest_successful.values(),
        key=lambda record: int(record["metadata"]["pipeline_workflow_run"]),
        reverse=True,
    )
    rows: list[dict[str, Any]] = []
    for record in successful_records:
        row = dict(record["row"])
        row.update(zip(metadata_fields, record["metadata"].values(), strict=True))
        rows.append(row)
    return fieldnames, rows


def write_successful_csv(provider: str) -> int:
    fieldnames, rows = successful_csv_rows(provider)
    with SUCCESSFUL_CSV_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def build_index(successful_target_count: int, generated_at: str, provider: str) -> str:
    jobs = load_jobs()
    provider_label = "ChatGPT" if provider == "chatgpt" else "Duck.ai"
    records: list[tuple[int, str, str]] = []
    for run_dir in RESULTS_ROOT.glob("*/run-*"):
        if not run_dir.is_dir():
            continue
        status = read_json(run_dir / "status.json")
        if not status:
            continue
        job_id = str(status.get("job_id", ""))
        job = jobs.get(job_id, {})
        if str(job.get("provider", "duckai")).lower() != provider:
            continue
        row = job.get("row", {}) if isinstance(job.get("row"), dict) else {}
        business = markdown_text(row.get("business")) or f"Target {job_id[:8]}"
        location = markdown_text(row.get("location"))
        category = markdown_text(row.get("category"))
        target_label = business
        if location:
            target_label += f" — {location}"
        if category:
            target_label += f" ({category})"
        batch_id = str(job.get("batch_id", ""))
        batch_label = batch_id[:8] if batch_id else "—"

        run_id = int(status.get("public_workflow_run", 0) or 0)
        status_label = markdown_text(status.get("status", "unknown")).capitalize()
        successful = int(status.get("successful_candidates", 0) or 0)
        attempts = int(status.get("attempts", 0) or 0)
        completed_at = markdown_text(status.get("completed_at_utc")) or "—"
        relative_run = run_dir.relative_to(RESULTS_ROOT).as_posix()
        run_link = f"[Run {run_id}](https://github.com/hometownredesign/git-content/actions/runs/{run_id})" if run_id else markdown_text(run_dir.name)
        pass_count, pass_links = successful_html_links(run_dir)
        row_markdown = (
            f"| [{target_label}](<./{run_dir.parent.name}/>) | {batch_label} | "
            f"{status_label} ({successful}/3; {attempts} attempts) | {completed_at} | {run_link} | "
            f"[All candidates](<./{relative_run}/candidates/>) · "
            f"[{pass_count} successful HTML file(s)](<./{relative_run}/successful-passes/>) · {pass_links} |"
        )
        records.append((run_id, job_id, row_markdown))

    # Surface result directories whose status record is absent or unreadable instead of
    # silently omitting them from the index. Match queued jobs by result slug.
    jobs_by_slug = {
        str(job.get("result_slug", "")): (job_id, job)
        for job_id, job in jobs.items()
        if str(job.get("provider", "duckai")).lower() == provider
    }
    recorded_dirs = {
        str((RESULTS_ROOT / item[1]).resolve())
        for item in records
    }
    for run_dir in RESULTS_ROOT.glob("*/run-*"):
        if not run_dir.is_dir() or read_json(run_dir / "status.json") is not None:
            continue
        if str(run_dir.resolve()) in recorded_dirs:
            continue
        matched = jobs_by_slug.get(run_dir.parent.name)
        if not matched:
            continue
        job_id, job = matched
        row = job.get("row", {}) if isinstance(job.get("row"), dict) else {}
        business = markdown_text(row.get("business")) or ("Target " + job_id[:8])
        location = markdown_text(row.get("location"))
        category = markdown_text(row.get("category"))
        target_label = business + ((" — " + location) if location else "") + ((" (" + category + ")") if category else "")
        batch_id = str(job.get("batch_id", ""))
        batch_label = batch_id[:8] if batch_id else "—"
        relative_run = run_dir.relative_to(RESULTS_ROOT).as_posix()
        label = "Missing or unreadable status.json"
        row_markdown = "| [" + target_label + "](<./" + run_dir.parent.name + "/>) | " + batch_label + " | " + label + " | — | " + run_dir.name + " | [Run folder](<./" + relative_run + "/>) |"
        records.append((0, job_id, row_markdown))
    records.sort(key=lambda item: (item[0], item[1]), reverse=True)
    archive_note = (
        "Earlier ChatGPT runs from before the private-output migration are archived under "
        "[`legacy-public-chatgpt-runs/`](legacy-public-chatgpt-runs/)."
        if provider == "chatgpt" and (RESULTS_ROOT / "legacy-public-chatgpt-runs").is_dir()
        else ""
    )
    lines = [
        "# Private results index",
        "",
        f"**Generated at:** {generated_at}",
        "",
        f"**Successful targets:** [{successful_target_count} row(s) in `successful.csv`](successful.csv). This export includes original CSV fields and pipeline run metadata; only runs with at least three automated passes are included.",
        "",
        f"One row per {provider_label} workflow run. Candidate links point to the saved, inlined HTML files; the automated pass status does not replace human visual and factual review.",
        "",
        *([archive_note, ""] if archive_note else []),
        "| Target | Batch | Result | Completed (UTC) | Public workflow | Successful passes |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lines.extend(record[2] for record in records)
    if not records:
        lines.append("| No results saved yet | — | — | — | — | — |")
    lines.extend(["", "## Attempt audit", "", "This audit includes every readable status record, including failed and partial runs. Continuation jobs link back to their parent job; failure detail is shown when the worker records it.", "", "| Job | Parent job | Status | Passes / attempts | Failure detail |", "| --- | --- | --- | --- | --- |"])
    audit_rows = []
    for status_path in RESULTS_ROOT.glob("*/run-*/status.json"):
        status = read_json(status_path)
        if not status:
            continue
        job_id = str(status.get("job_id", ""))
        job = jobs.get(job_id, {})
        if str(job.get("provider", "duckai")).lower() != provider:
            continue
        continuation = job.get("continuation", {}) if isinstance(job.get("continuation"), dict) else {}
        parent_id = markdown_text(continuation.get("parent_job_id")) or "—"
        status_label = markdown_text(status.get("status", "unknown"))
        detail = markdown_text(status.get("failure_reason") or status.get("error") or status.get("message")) or "—"
        counts = str(int(status.get("successful_candidates", 0) or 0)) + " / " + str(int(status.get("attempts", 0) or 0))
        audit_rows.append((int(status.get("public_workflow_run", 0) or 0), job_id, "| `" + markdown_text(job_id) + "` | `" + parent_id + "` | " + status_label + " | " + counts + " | " + detail + " |"))
    audit_rows.sort(key=lambda item: (item[0], item[1]), reverse=True)
    lines.extend(row[2] for row in audit_rows)
    if not audit_rows:
        lines.append("| No readable status records | — | — | — | — |")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("duckai", "chatgpt"), default="duckai")
    provider = parser.parse_args().provider
    RESULTS_ROOT.mkdir(parents=True, exist_ok=True)
    successful_target_count = write_successful_csv(provider)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    OUTPUT_PATH.write_text(build_index(successful_target_count, generated_at, provider), encoding="utf-8")


if __name__ == "__main__":
    main()
