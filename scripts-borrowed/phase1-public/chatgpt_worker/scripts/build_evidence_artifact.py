#!/usr/bin/env python3
"""Validate worker QA, then build the deterministic local evidence artifact."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
from uuid import UUID

from chatgpt_worker.run_paths import resolve_run_path
from chatgpt_worker.qa_compat import normalize_current_report, validate_worker_report_created_at

FINAL_FILES = {
    "forty": "candidate-forty.html",
    "story": "candidate-story.html",
}
TEMPLATES = {"forty": "Forty", "story": "Story"}
VIEWPORTS = {"desktop", "tablet", "mobile"}
REQUIRED_CHECKS = {
    "exact_saved_bytes_and_static_requirements",
    "browser_desktop_1440x900",
    "browser_mobile_390x844",
    "browser_tablet_contact_768x900",
    "template_attribution_comments",
}
DELIVERY_SAFETY_CHECKS = {
    "truthful_source_grounded_content",
    "safe_core_contact_actions",
    "no_unsafe_forms_or_file_uploads",
    "standalone_html_document_integrity",
}
ALLOWED_QA_STATUSES = {"PASS", "PARTIAL"}
ALLOWED_CHECK_STATUSES = {"PASS", "PARTIAL", "FAIL", "BLOCKED", "UNVERIFIED", "NOT_REQUIRED"}


class EvidenceError(ValueError):
    pass


def prepare_utf8_blob_payload(path: Path) -> tuple[str, dict[str, object]]:
    """Read exact file bytes and prepare a GitHub UTF-8 blob argument.

    The returned string is the complete content value to pass unchanged to
    create_blob(encoding="utf-8"). All integrity measurements are calculated
    from the original bytes, never from Python character counts.
    """
    if path.is_symlink() or not path.is_file():
        raise EvidenceError(f"blob source is missing or unsafe: {path}")
    raw = path.read_bytes()
    try:
        content = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise EvidenceError(f"blob source is not valid UTF-8: {error}") from error
    if content.encode("utf-8", errors="strict") != raw:
        raise EvidenceError("UTF-8 payload round-trip did not reproduce the exact source bytes")
    metadata = {
        "byte_count": len(raw),
        "character_count": len(content),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "expected_git_blob_sha": hashlib.sha1(
            b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw
        ).hexdigest(),
        "encoding": "utf-8",
    }
    return content, metadata


def verify_utf8_blob_readback(content: str, expected_raw_bytes: bytes) -> dict[str, object]:
    """Verify fetch_blob text against the exact original source bytes."""
    if not isinstance(content, str):
        raise EvidenceError("GitHub blob read-back did not return UTF-8 text")
    actual_bytes = content.encode("utf-8", errors="strict")
    if actual_bytes != expected_raw_bytes:
        raise EvidenceError("GitHub blob read-back differs from the exact source bytes")
    return {
        "byte_count": len(actual_bytes),
        "sha256": hashlib.sha256(actual_bytes).hexdigest(),
        "verified": True,
    }


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        if key in value:
            raise EvidenceError(f"duplicate JSON object key: {key}")
        value[key] = item
    return value


def _read_json(path: Path, label: str) -> tuple[bytes, dict[str, object]]:
    if path.is_symlink() or not path.is_file():
        raise EvidenceError(f"{label} is missing or unsafe: {path}")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
        value = json.loads(text, object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise EvidenceError(f"{label} is not valid UTF-8 JSON: {error}") from error
    if not isinstance(value, dict):
        raise EvidenceError(f"{label} must be a JSON object")
    return raw, value


def _live_context(
    private_root: Path,
    job_id: str,
    lock_id: str,
    now: datetime | None = None,
    *,
    allow_expired_lock: bool = False,
) -> tuple[dict[str, object], str]:
    inbox = private_root / "private_automation/queue/generation/current-todo"
    assignment_raw, assignment = _read_json(inbox / "assignment.json", "assignment")
    lock_raw, lock = _read_json(inbox / "in-progress.json", "in-progress lock")
    del assignment_raw, lock_raw
    if assignment.get("status") != "assigned" or assignment.get("job_id") != job_id:
        raise EvidenceError("live assignment does not match the requested job")
    if lock.get("job_id") != job_id or lock.get("lock_id") != lock_id:
        raise EvidenceError("live lock does not match the requested job and lock")
    try:
        expires_at = datetime.fromisoformat(str(lock.get("expires_at_utc", "")).replace("Z", "+00:00"))
    except ValueError as error:
        raise EvidenceError("live lock has an invalid expires_at_utc timestamp") from error
    if expires_at.tzinfo is None:
        raise EvidenceError("live lock expires_at_utc must include a timezone")
    current_time = now or datetime.now(timezone.utc)
    if expires_at <= current_time and not allow_expired_lock:
        raise EvidenceError("live lock has expired; publication is fenced")
    job_path = private_root / "private_automation/queue/generation/jobs" / f"{job_id}.json"
    _, job = _read_json(job_path, "job record")
    if job.get("job_id") != job_id or job.get("status") != "assigned":
        raise EvidenceError("job record is not assigned to the requested job")
    try:
        UUID(job_id)
        UUID(lock_id)
    except (TypeError, ValueError) as error:
        raise EvidenceError("job_id or lock_id is not a UUID") from error
    website = job.get("row")
    website_url = website.get("website") if isinstance(website, dict) else None
    if not isinstance(website_url, str) or not urlsplit(website_url).hostname:
        raise EvidenceError("queued job does not contain a valid row.website URL")
    return job, website_url



def _validate_runtime_profile(qa: dict[str, object]) -> str:
    """Require the exact execution-environment enum before evidence validation."""
    allowed = {"chatgpt_native", "browser_github_limited"}
    profile = qa.get("runtime_profile")
    if not isinstance(profile, str) or profile not in allowed:
        raise EvidenceError(
            "native-qa.json runtime_profile must be one of: "
            + ", ".join(sorted(allowed))
        )
    return str(profile)


def _validate_candidate_assignment(record: dict[str, object], slot: str) -> None:
    """Reject template or filename values that do not belong to the normalized slot."""
    if slot not in FINAL_FILES:
        raise EvidenceError(f"candidate has an unknown normalized slot: {slot!r}")
    if record.get("template") != TEMPLATES[slot] or record.get("filename") != FINAL_FILES[slot]:
        raise EvidenceError(f"{slot} template/filename does not match its assigned slot")



IMAGE_LEDGER_MARKER = "IMAGE-ASSET-LEDGER:"
IMAGE_SOURCE_TYPES = {"business_source", "pexels", "unsplash", "fixed_category_pool"}


def _canonical_photo_url(value: str) -> str:
    value = (value or "").strip()
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    path = re.sub(r"/+", "/", parsed.path)
    wix = re.search(r"/media/([^/]+)", path, re.IGNORECASE)
    if wix:
        return "wix-media:" + wix.group(1)
    return parsed.netloc.lower() + path.rstrip("/")


def _tag_attribute(tag: str, name: str) -> str:
    match = re.search(
        r"\b" + re.escape(name) + r"\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))",
        tag, re.IGNORECASE
    )
    if not match:
        return ""
    return html.unescape(next((value for value in match.groups() if value is not None), "")).strip()


def _inspect_candidate_image_contract(html_source: str, slot: str) -> dict[str, object]:
    comments = re.findall(
        r"<!--\s*" + re.escape(IMAGE_LEDGER_MARKER) + r"\s*(\{[\s\S]*?\})\s*-->",
        html_source, re.IGNORECASE
    )
    if len(comments) != 1:
        raise EvidenceError(f"{slot} must contain exactly one machine-readable IMAGE-ASSET-LEDGER comment")
    try:
        ledger = json.loads(comments[0])
    except (TypeError, ValueError) as error:
        raise EvidenceError(f"{slot} IMAGE-ASSET-LEDGER is not valid JSON") from error
    entries = ledger.get("images") if isinstance(ledger, dict) else None
    if not isinstance(entries, list) or len(entries) < 6:
        raise EvidenceError(f"{slot} image ledger must contain at least six photographs")
    ids = [str(item.get("image_id", "")).strip() for item in entries if isinstance(item, dict)]
    if len(ids) != len(entries) or any(not value for value in ids) or len(set(ids)) != len(ids):
        raise EvidenceError(f"{slot} image ledger must have one unique, non-empty stable image_id per photograph")
    urls = [_canonical_photo_url(str(item.get("url", ""))) for item in entries if isinstance(item, dict)]
    if len(urls) != len(entries) or any(not value for value in urls) or len(set(urls)) != len(urls):
        raise EvidenceError(f"{slot} image ledger contains invalid or duplicate canonical photo URLs")

    image_tags = re.findall(r"<img\b[^>]*>", html_source, re.IGNORECASE)
    elements: dict[str, list[dict[str, str]]] = {}
    heroes = []
    for tag in image_tags:
        image_id = _tag_attribute(tag, "data-image-id")
        src = _canonical_photo_url(_tag_attribute(tag, "src"))
        role = _tag_attribute(tag, "data-image-role").lower()
        if image_id:
            elements.setdefault(image_id, []).append({"src": src, "role": role})
        if role == "hero":
            heroes.append(image_id)
    for item in entries:
        if not isinstance(item, dict):
            continue
        image_id = str(item.get("image_id", "")).strip()
        url = _canonical_photo_url(str(item.get("url", "")))
        if not image_id or image_id not in elements or not any(el["src"] == url for el in elements[image_id]):
            raise EvidenceError(f"{slot} ledger image {image_id!r} is not rendered by a matching <img data-image-id> and src")
        for field in ("section", "source_type", "source_page", "creator", "rights_basis", "alt"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise EvidenceError(f"{slot} image {image_id} is missing required provenance field {field}")
        source_type = item.get("source_type")
        if source_type not in IMAGE_SOURCE_TYPES:
            raise EvidenceError(f"{slot} image {image_id} has unsupported source_type {source_type!r}")
        if source_type in {"pexels", "unsplash", "fixed_category_pool"}:
            for field in ("photo_page", "terms_url", "license_summary"):
                if not isinstance(item.get(field), str) or not item[field].strip():
                    raise EvidenceError(f"{slot} stock image {image_id} is missing reviewed {field}")
        if item.get("attribution_required") is True and not str(item.get("attribution_text", "")).strip():
            raise EvidenceError(f"{slot} image {image_id} requires attribution_text")
    if len(heroes) != 1 or not heroes[0] or heroes[0] not in ids:
        raise EvidenceError(f"{slot} must mark exactly one rendered ledger image with data-image-role=hero")
    hero_entry = next(item for item in entries if item["image_id"] == heroes[0])
    return {"slot": slot, "entries": entries, "hero_id": heroes[0],
            "hero_url": _canonical_photo_url(str(hero_entry["url"]))}


def _validate_candidate_image_set(image_sets: dict[str, dict[str, object]]) -> None:
    if set(image_sets) != {"forty", "story"}:
        raise EvidenceError("image contract requires exactly the Forty + Story candidate set")
    values = list(image_sets.values())
    hero_ids = [str(item["hero_id"]) for item in values]
    hero_urls = [str(item["hero_url"]) for item in values]
    if len(set(hero_ids)) != len(hero_ids) or len(set(hero_urls)) != len(hero_urls):
        raise EvidenceError("each candidate must use a different hero photograph")
    for candidate in values:
        peers = [peer for peer in values if peer is not candidate]
        exclusive = 0
        for entry in candidate["entries"]:
            image_id = str(entry["image_id"]).strip()
            photo_url = _canonical_photo_url(str(entry["url"]))
            shared = any(
                image_id == str(other["image_id"]).strip()
                or photo_url == _canonical_photo_url(str(other["url"]))
                for peer in peers for other in peer["entries"]
            )
            if not shared:
                exclusive += 1
        if exclusive < 3:
            raise EvidenceError(
                f"{candidate['slot']} needs at least three candidate-exclusive photos including its hero; found {exclusive}"
            )


def _validate_qa(qa: dict[str, object], job_id: str, lock_id: str,
                 website_url: str, run_path: Path) -> None:
    normalize_current_report(qa)
    if qa.get("schema_version") != 1:
        raise EvidenceError("native-qa.json schema_version must be 1")
    if not isinstance(qa.get("run_id"), str) or not qa["run_id"].strip():
        raise EvidenceError("native-qa.json run_id must be a non-empty string")
    try:
        created_at_value = validate_worker_report_created_at(qa)
    except ValueError as error:
        raise EvidenceError(str(error)) from error
    # Both full native browser QA and the explicitly supported limited-GitHub
    # browser runtime produce independently checkable viewport evidence. Keep
    # the original profile value intact; do not relabel the execution mode.
    _validate_runtime_profile(qa)
    try:
        created_at = datetime.fromisoformat(created_at_value.strip().replace("Z", "+00:00"))
    except ValueError as error:
        raise EvidenceError("native-qa.json timestamp must be an ISO-8601 timestamp") from error
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise EvidenceError("native-qa.json timestamp must include a timezone")
    # finished_checks means the report is finalized, not that every quality
    # check passed. Candidate delivery has its own explicit safety gate.
    if qa.get("finished_checks") is not True:
        raise EvidenceError("native-qa.json finished_checks must be true")
    if qa.get("job_id") != job_id or qa.get("lock_id") != lock_id:
        raise EvidenceError("native-qa.json job_id/lock_id does not match the live assignment")
    qa_status = qa.get("native_qa_status")
    if qa_status not in ALLOWED_QA_STATUSES:
        raise EvidenceError("native_qa_status must be PASS or PARTIAL for candidate delivery")
    if qa.get("delivery_status") != "VERIFIED":
        details = qa.get("delivery_status_errors")
        if isinstance(details, list) and details:
            concise = "; ".join(str(item) for item in details[:12])
            suffix = f"; additional failures: {len(details) - 12}" if len(details) > 12 else ""
            raise EvidenceError(
                "delivery_status must be VERIFIED before evidence publication; "
                f"normalizer findings: {concise}{suffix}"
            )
        raise EvidenceError("delivery_status must be VERIFIED before evidence publication; see normalized delivery-safety checks")
    source_url = qa.get("source_url")
    if not isinstance(source_url, str) or urlsplit(source_url).hostname != urlsplit(website_url).hostname:
        raise EvidenceError("native-qa.json source_url host does not match the queued website")
    improvement_log = qa.get("improvement_log")
    if not isinstance(improvement_log, list):
        raise EvidenceError("improvement_log must be an array, including when empty")
    logged_slots: set[str] = set()
    for index, item in enumerate(improvement_log):
        if not isinstance(item, dict):
            raise EvidenceError(f"improvement_log[{index}] must be an object")
        slot = item.get("candidate_slot")
        if slot not in FINAL_FILES:
            raise EvidenceError(f"improvement_log[{index}] has an invalid candidate_slot")
        if item.get("status") not in ALLOWED_CHECK_STATUSES - {"PASS", "NOT_REQUIRED"}:
            raise EvidenceError(f"improvement_log[{index}] must describe a non-passing finding")
        for field in ("category", "severity", "check", "finding", "recommended_adjustment"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise EvidenceError(f"improvement_log[{index}].{field} must be a nonempty string")
        logged_slots.add(slot)
    if qa_status == "PARTIAL" and not improvement_log:
        raise EvidenceError("PARTIAL requires a non-empty improvement_log")
    records = qa.get("candidate_results")
    if not isinstance(records, list) or len(records) != 2:
        raise EvidenceError("candidate_results must contain exactly Forty and Story")
    seen: set[str] = set()
    image_sets: dict[str, dict[str, object]] = {}
    for record in records:
        if not isinstance(record, dict):
            raise EvidenceError("each candidate_results entry must be an object")
        slot = record.get("slot_id")
        if not isinstance(slot, str) or slot not in FINAL_FILES or slot in seen:
            raise EvidenceError(f"candidate_results has an invalid or duplicate slot_id: {slot!r}")
        seen.add(slot)
        filename = FINAL_FILES[slot]
        _validate_candidate_assignment(record, slot)
        if record.get("delivery_status") != "VERIFIED":
            raise EvidenceError(f"{slot} delivery_status must be VERIFIED")
        delivery_checks = record.get("delivery_checks")
        if not isinstance(delivery_checks, list):
            raise EvidenceError(f"{slot} delivery_checks must be an array")
        delivered: set[str] = set()
        for check in delivery_checks:
            if not isinstance(check, dict) or not isinstance(check.get("name"), str):
                raise EvidenceError(f"{slot} contains an invalid delivery-safety check")
            name = check["name"]
            if name in delivered:
                raise EvidenceError(f"{slot} contains a duplicate delivery-safety check: {name}")
            if check.get("status") != "PASS" or not isinstance(check.get("finding"), str) or not check["finding"].strip():
                raise EvidenceError(f"{slot} delivery-safety check {name} must PASS with a concise finding")
            delivered.add(name)
        if not DELIVERY_SAFETY_CHECKS.issubset(delivered):
            raise EvidenceError(f"{slot} is missing required passing delivery-safety checks")
        if not isinstance(record.get("failures", []), list) or not isinstance(record.get("static_errors", []), list):
            raise EvidenceError(f"{slot} failures and static_errors must be arrays")
        candidate_status = record.get("status")
        static_status = record.get("static_check_status")
        if candidate_status not in ALLOWED_QA_STATUSES:
            raise EvidenceError(f"{slot} status must be PASS or PARTIAL")
        if static_status not in ALLOWED_CHECK_STATUSES:
            raise EvidenceError(f"{slot} static_check_status is invalid")
        candidate_path = run_path / filename
        if candidate_path.is_symlink() or not candidate_path.is_file():
            raise EvidenceError(f"candidate file is missing or unsafe: {candidate_path}")
        payload = candidate_path.read_bytes()
        try:
            html_source = payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise EvidenceError(f"{slot} candidate is not valid UTF-8") from error
        image_sets[slot] = _inspect_candidate_image_contract(html_source, slot)
        if not re.match(r"<!doctype\s+html\s*>", html_source.lstrip("\ufeff \t\r\n"), re.IGNORECASE):
            raise EvidenceError(f"{slot} candidate is missing the HTML5 doctype")
        if not re.search(r"<html(?:\s|>)", html_source, re.IGNORECASE):
            raise EvidenceError(f"{slot} candidate has no HTML document root")
        if isinstance(record.get("byte_count"), bool) or record.get("byte_count") != len(payload):
            raise EvidenceError(f"{slot} byte_count does not match its published HTML bytes")
        if record.get("sha256") != hashlib.sha256(payload).hexdigest():
            raise EvidenceError(f"{slot} sha256 does not match its published HTML bytes")
        # Independently inspect the committed HTML for template attribution,
        # standalone dependency policy, and file-upload controls. These checks
        # use the actual bytes, not a worker-supplied status label.
        checks = record.get("checks", [])
        if not isinstance(checks, list):
            raise EvidenceError(f"{slot} checks must be an array when present")

        def update_check(name: str, actual_status: str, summary: str) -> None:
            existing = next((item for item in checks
                             if isinstance(item, dict) and item.get("name") == name), None)
            if existing is None:
                checks.append({"name": name, "status": actual_status, "summary": summary})
            else:
                if existing.get("status") == "PASS" and actual_status != "PASS":
                    existing["status"] = actual_status
                if not existing.get("summary"):
                    existing["summary"] = summary

        template_name = TEMPLATES[slot]
        attribution_ok = bool(re.search(
            r"<!--\s*Template attribution:\s*HTML5 UP,\s*"
            + re.escape(template_name)
            + r"\b[\s\S]*?Creative Commons Attribution 3\.0 Unported"
              r"[\s\S]*?https://creativecommons\.org/licenses/by/3\.0/"
              r"[\s\S]*?No endorsement implied\.\s*-->",
            html_source,
            re.IGNORECASE,
        ))
        update_check(
            "template_attribution_comments",
            "PASS" if attribution_ok else "FAIL",
            "Committed HTML contains the assigned HTML5 UP attribution and CC BY 3.0 notice."
            if attribution_ok else "Assigned template attribution comment or license notice is missing.",
        )

        has_file_input = bool(re.search(
            r"<input\b(?=[^>]*\btype\s*=\s*(?:['\"]\s*file\s*['\"]|file(?:\s|/?>)))[^>]*>",
            html_source,
            re.IGNORECASE,
        ))
        update_check(
            "no_file_upload_controls",
            "FAIL" if has_file_input else "PASS",
            "Committed HTML contains no file-upload input."
            if not has_file_input else "Committed HTML contains a file-upload input.",
        )

        style_count = len(re.findall(r"<style(?:\s|>)", html_source, re.IGNORECASE))
        external_stylesheet = any(
            re.search(r"\brel\s*=\s*['\"][^'\"]*\bstylesheet\b", tag, re.IGNORECASE)
            and re.search(r"\bhref\s*=", tag, re.IGNORECASE)
            for tag in re.findall(r"<link\b[^>]*>", html_source, re.IGNORECASE)
        )
        external_script = any(
            re.search(r"\bsrc\s*=", tag, re.IGNORECASE)
            for tag in re.findall(r"<script\b[^>]*>", html_source, re.IGNORECASE)
        )
        standalone_ok = style_count == 1 and not external_stylesheet and not external_script
        update_check(
            "standalone_dependency_free_html",
            "PASS" if standalone_ok else "FAIL",
            "Committed HTML has one embedded stylesheet and no external stylesheet or script."
            if standalone_ok else "Committed HTML does not meet the standalone stylesheet/script policy.",
        )
        record["checks"] = checks
        static_ids = {
            "exact_saved_bytes_and_static_requirements",
            "no_file_upload_controls",
            "standalone_dependency_free_html",
        }
        check_statuses = {
            item.get("name"): item.get("status")
            for item in checks if isinstance(item, dict)
        }
        static_pass = all(check_statuses.get(name) == "PASS" for name in static_ids)
        record["static_check_status"] = "PASS" if static_pass else "FAIL"
        if static_pass:
            record["static_errors"] = []
        elif not record.get("static_errors"):
            record["static_errors"] = ["One or more independently checked static requirements failed."]
        viewports = record.get("viewports", [])
        if not isinstance(viewports, list):
            raise EvidenceError(f"{slot} viewports must be an array when present")
        viewport_names: set[str] = set()
        for viewport in viewports:
            if not isinstance(viewport, dict):
                raise EvidenceError(f"{slot} viewport entries must be objects")
            name = viewport.get("name")
            if not isinstance(name, str) or name not in VIEWPORTS or name in viewport_names:
                raise EvidenceError(f"{slot} has an invalid or duplicate viewport: {name!r}")
            viewport_names.add(name)
            if viewport.get("status") not in ALLOWED_CHECK_STATUSES or not isinstance(viewport.get("errors", []), list):
                raise EvidenceError(f"{slot} {name} viewport status/errors are invalid")
        checks = record.get("checks", [])
        if not isinstance(checks, list):
            raise EvidenceError(f"{slot} checks must be an array when present")
        for check in checks:
            if (not isinstance(check, dict) or not isinstance(check.get("name"), str)
                    or check.get("status") not in ALLOWED_CHECK_STATUSES):
                raise EvidenceError(f"{slot} contains an invalid QA check entry")
        passed_checks = {item.get("name") for item in checks if item.get("status") == "PASS"}
        dimensions = record.get("quality_dimensions")
        if not isinstance(dimensions, dict):
            raise EvidenceError(f"{slot} quality_dimensions must report functional, visual, and experience")
        for dimension_name in ("functional", "visual", "experience"):
            dimension = dimensions.get(dimension_name)
            if (not isinstance(dimension, dict)
                    or dimension.get("status") not in ALLOWED_CHECK_STATUSES
                    or not isinstance(dimension.get("evidence"), str)
                    or not dimension["evidence"].strip()):
                raise EvidenceError(f"{slot} {dimension_name} quality dimension needs an actual status and concise evidence")
        if qa_status == "PASS":
            if candidate_status != "PASS" or static_status != "PASS":
                raise EvidenceError(f"{slot} must pass candidate and static checks for an overall PASS")
            if record.get("failures") != [] or record.get("static_errors") != []:
                raise EvidenceError(f"{slot} failures and static_errors must be empty for an overall PASS")
            if viewport_names != VIEWPORTS:
                raise EvidenceError(f"{slot} PASS report must include desktop, tablet, and mobile")
            if any(v.get("status") != "PASS" or v.get("errors") != [] for v in viewports):
                raise EvidenceError(f"{slot} PASS report contains a failed viewport")
            if not REQUIRED_CHECKS.issubset(passed_checks):
                raise EvidenceError(f"{slot} checks are missing required passing check names")
            if any(dimensions[name].get("status") != "PASS"
                   for name in ("functional", "visual", "experience")):
                raise EvidenceError(f"{slot} overall PASS requires all three quality dimensions to pass")
    _validate_candidate_image_set(image_sets)
    for record in records:
        slot = record["slot_id"]
        dimensions = record.get("quality_dimensions", {})
        has_shortcoming = (
            record.get("status") != "PASS"
            or record.get("static_check_status") != "PASS"
            or bool(record.get("failures"))
            or bool(record.get("static_errors"))
            or any(v.get("status") != "PASS" or v.get("errors")
                   for v in record.get("viewports", []) if isinstance(v, dict))
            or any(c.get("status") not in {"PASS", "NOT_REQUIRED"}
                   for c in record.get("checks", []) if isinstance(c, dict))
            or any(isinstance(dimensions.get(name), dict)
                   and dimensions[name].get("status") != "PASS"
                   for name in ("functional", "visual", "experience"))
        )
        if has_shortcoming and slot not in logged_slots:
            raise EvidenceError(f"{slot} has QA shortcomings but no improvement_log entry")
        # Every explicitly failed/blocked/unverified named check must have its
        # own actionable log entry; a different finding for the same slot is
        # not sufficient evidence that this check was reported.
        for failed_check in record.get("checks", []):
            if failed_check.get("status") not in {"PASS", "NOT_REQUIRED"}:
                check_name = failed_check["name"]
                if not any(item.get("candidate_slot") == slot
                           and item.get("check") == check_name
                           for item in improvement_log):
                    raise EvidenceError(
                        f"{slot} failed check {check_name} has no matching improvement_log entry"
                    )
        if any(v.get("status") != "PASS" or v.get("errors")
               for v in record.get("viewports", []) if isinstance(v, dict)):
            if not any(item.get("candidate_slot") == slot
                       and item.get("check") == "browser_viewport_and_interaction_matrix"
                       for item in improvement_log):
                raise EvidenceError(
                    f"{slot} has a failed viewport without a browser QA improvement_log entry"
                )
    allowed_sets = {frozenset({"forty", "story"})}
    if frozenset(seen) not in allowed_sets:
        raise EvidenceError("candidate_results must contain exactly Forty and Story, once each")
    if qa_status == "PASS" and any(record.get("status") != "PASS" for record in records):
        raise EvidenceError("overall PASS requires every submitted candidate result to pass")

def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def publish(private_root: Path, evidence_root: Path, job_id: str, lock_id: str,
            expected_qa_sha256: str) -> tuple[str, bool]:
    # This stage only validates already-committed customer files and creates
    # a temporary Actions evidence package. Finalization separately confirms
    # the same assignment/lock is still current using the private branch CAS.
    job, website_url = _live_context(
        private_root, job_id, lock_id, allow_expired_lock=True
    )
    slug = job.get("result_slug")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise EvidenceError("queued result_slug is invalid")
    run_path = resolve_run_path(private_root, job_id, lock_id)
    run_relative = run_path.relative_to(private_root)
    qa_path = run_path / "native-qa.json"
    qa_bytes, qa = _read_json(qa_path, "worker native-qa.json")
    qa_sha256 = hashlib.sha256(qa_bytes).hexdigest()
    if qa_sha256 != expected_qa_sha256:
        raise EvidenceError("native-qa.json SHA-256 differs from the discovered private commit")
    _validate_qa(qa, job_id, lock_id, website_url, run_path)

    evidence_base = evidence_root / "evidence" / job_id / f"lock-{lock_id}"
    for directory in (evidence_root / "evidence", evidence_root / "evidence" / job_id, evidence_base):
        if directory.is_symlink():
            raise EvidenceError(f"evidence directory is a symlink: {directory}")
    evidence_base.mkdir(parents=True, exist_ok=True)
    target_qa = evidence_base / "native-qa.json"
    manifest_path = evidence_base / "manifest.json"
    if target_qa.is_symlink() or manifest_path.is_symlink():
        raise EvidenceError("existing evidence artifact path is a symlink")
    if target_qa.exists():
        if target_qa.is_symlink() or target_qa.read_bytes() != qa_bytes:
            raise EvidenceError("existing temp native-qa.json differs; refusing to overwrite")
    else:
        target_qa.write_bytes(qa_bytes)

    refresh_manifest = not manifest_path.exists()
    if manifest_path.exists():
        _, manifest = _read_json(manifest_path, "existing manifest")
        entries = manifest.get("files")
        if (manifest.get("job_id") != job_id or manifest.get("lock_id") != lock_id
                or not isinstance(entries, list) or len(entries) != 1
                or entries[0] != {"path": f"evidence/{job_id}/lock-{lock_id}/native-qa.json",
                                  "byte_count": len(qa_bytes), "sha256": qa_sha256}):
            raise EvidenceError("existing manifest does not describe the exact QA report")
        created = datetime.fromisoformat(str(manifest.get("created_at_utc", "")).replace("Z", "+00:00"))
        expires = datetime.fromisoformat(str(manifest.get("expires_at_utc", "")).replace("Z", "+00:00"))
        if expires - created != timedelta(days=7):
            raise EvidenceError("existing manifest retention period is not exactly seven days")
        if created > datetime.now(timezone.utc) or expires <= datetime.now(timezone.utc):
            refresh_manifest = True
    if refresh_manifest:
        created = datetime.now(timezone.utc).replace(microsecond=0)
        expires = created + timedelta(days=7)
        manifest = {
            "schema_version": 1,
            "job_id": job_id,
            "lock_id": lock_id,
            "created_at_utc": _iso_utc(created),
            "expires_at_utc": _iso_utc(expires),
            "files": [{"path": f"evidence/{job_id}/lock-{lock_id}/native-qa.json",
                       "byte_count": len(qa_bytes), "sha256": qa_sha256}],
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8", newline="\n")
    manifest_bytes = manifest_path.read_bytes()
    _read_json(manifest_path, "generated manifest")
    return hashlib.sha256(manifest_bytes).hexdigest(), target_qa.exists()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root", required=True, type=Path)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--lock-id", required=True)
    parser.add_argument("--expected-qa-sha256", required=True)
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args()
    try:
        manifest_sha256, _ = publish(args.private_root, args.evidence_root, args.job_id,
                                     args.lock_id, args.expected_qa_sha256)
        if args.github_output:
            with args.github_output.open("a", encoding="utf-8", newline="\n") as output:
                output.write(f"manifest_sha256={manifest_sha256}\n")
        print(json.dumps({"status": "ready", "job_id": args.job_id,
                          "lock_id": args.lock_id, "manifest_sha256": manifest_sha256},
                         sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, EvidenceError) as error:
        print(f"Evidence artifact publication failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
