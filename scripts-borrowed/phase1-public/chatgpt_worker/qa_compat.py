"""Compatibility normalization for published worker native-QA reports."""
from __future__ import annotations
from datetime import datetime, timezone
import re

DELIVERY_SAFETY_CHECKS = {
    "truthful_source_grounded_content", "safe_core_contact_actions",
    "no_unsafe_forms_or_file_uploads", "standalone_html_document_integrity",
}
SLOT_NAMES = {"Forty": "forty", "Story": "story"}
VIEWPORT_SPECS = {
    "desktop": ("1440x900", 1440, 900, "browser_desktop_1440x900"),
    "tablet": ("768x900", 768, 900, "browser_tablet_contact_768x900"),
    "mobile": ("390x844", 390, 844, "browser_mobile_390x844"),
}
CHECK_ALIASES = {
    "rendered_template_credits_absent": "template_attribution_comments",
    "no_unsafe_forms_or_file_uploads": "no_file_upload_controls",
    "no_unsupported_forms_or_file_uploads": "no_file_upload_controls",
    "standalone_html_document_integrity": "standalone_dependency_free_html",
    "standalone_html5_and_dependency_policy": "standalone_dependency_free_html",
    "browser_matrix_desktop_1440x900": "browser_desktop_1440x900",
    "browser_matrix_tablet_768x900": "browser_tablet_contact_768x900",
    "browser_matrix_mobile_390x844": "browser_mobile_390x844",
}
ALLOWED_CHECK_STATUSES = {"PASS", "PARTIAL", "FAIL", "BLOCKED", "UNVERIFIED", "NOT_REQUIRED"}


def validate_worker_report_created_at(qa: dict[str, object]) -> str:
    """Accept either timestamp key; reject malformed or conflicting aliases."""
    fields = [field for field in ("created_at", "created_at_utc") if field in qa]
    if not fields:
        raise ValueError("native-qa.json must include created_at or created_at_utc")
    parsed_values: list[tuple[str, datetime]] = []
    for field in fields:
        value = qa.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"native-qa.json {field} must be a non-empty string")
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"native-qa.json {field} must be a timezone-aware ISO-8601 date-time") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"native-qa.json {field} must be a timezone-aware ISO-8601 date-time")
        parsed_values.append((field, parsed.astimezone(timezone.utc)))
    if len(parsed_values) == 2 and parsed_values[0][1] != parsed_values[1][1]:
        raise ValueError("native-qa.json created_at and created_at_utc must represent the same instant")
    return str(qa.get("created_at") if "created_at" in qa else qa["created_at_utc"])


def _browser_matrix_result(name: str, item: dict[str, object]) -> dict[str, object]:
    """Validate only geometry explicitly recorded by the worker's browser matrix."""
    viewport, width, height, _ = VIEWPORT_SPECS[name]
    errors: list[str] = []
    if item.get("status") != "PASS":
        errors.append(f"browser matrix status was {item.get('status')!r}, not PASS")
    recorded_viewport = item.get("viewport")
    viewport_matches = recorded_viewport == viewport
    if isinstance(recorded_viewport, dict):
        viewport_matches = (
            recorded_viewport.get("width") == width
            and recorded_viewport.get("height") == height
            and not isinstance(recorded_viewport.get("width"), bool)
            and not isinstance(recorded_viewport.get("height"), bool)
        )
    if not viewport_matches:
        errors.append(f"viewport must be {viewport} or an exact width/height object")
    if item.get("horizontal_overflow") is not False:
        errors.append("horizontal_overflow must be false")
    if item.get("h1_visible") is not True:
        errors.append("h1_visible must be true")
    if item.get("primary_cta_visible") is not True:
        errors.append("primary_cta_visible must be true")
    cta_bottom = item.get("primary_cta_bottom_px")
    if not isinstance(cta_bottom, (int, float)) or isinstance(cta_bottom, bool) or not 0 < cta_bottom <= height:
        errors.append(f"primary_cta_bottom_px must be within the {height}px viewport")
    for field in ("contact_width_px", "form_width_px"):
        value = item.get(field)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 < value <= width:
            errors.append(f"{field} must be positive and no wider than {width}px")
    count = item.get("field_count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        errors.append("field_count must be a positive integer")
    source_status = item.get("status")
    status = "PASS" if not errors else (
        source_status if source_status in ALLOWED_CHECK_STATUSES and source_status != "PASS" else "FAIL"
    )
    return {**item, "name": name, "status": status, "errors": errors}


def _legacy_viewport_result(name: str, item: dict[str, object], browser_status: object) -> dict[str, object]:
    errors = list(item.get("errors", [])) if isinstance(item.get("errors"), list) else []
    if item.get("horizontal_overflow") is not False:
        errors.append("horizontal_overflow must be false")
    if item.get("h1_visible") is not True:
        errors.append("h1_visible must be true")
    if item.get("hero_primary_cta_visible", item.get("primary_cta_visible")) is not True:
        errors.append("primary CTA visibility must be true")
    if browser_status not in (None, "PASS"):
        errors.append("browser QA status did not PASS")
    status = item.get("status", "UNVERIFIED")
    if status not in ALLOWED_CHECK_STATUSES:
        status = "UNVERIFIED"
    if errors and status == "PASS":
        status = "FAIL"
    return {**item, "name": name, "status": status, "errors": errors}


def _top_safety_checks(qa: dict[str, object]) -> dict[str, dict[str, object]]:
    safety = qa.get("delivery_safety")
    if not isinstance(safety, dict) or safety.get("status") != "PASS":
        return {}
    raw = safety.get("checks")
    if not isinstance(raw, list):
        return {}
    # Worker reports have historically used both "id" and "name" for
    # top-level delivery-safety check identifiers. Accept either field while
    # retaining fail-closed behavior when neither is a non-empty string.
    indexed: dict[str, dict[str, object]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            identifier = item.get("name")
        if isinstance(identifier, str) and identifier.strip():
            indexed[identifier.strip()] = item
    return indexed


def _normalize_improvement_log(qa: dict[str, object]) -> None:
    raw = qa.get("improvement_log")
    if not isinstance(raw, list):
        return
    normalized = []
    for item in raw:
        if not isinstance(item, dict):
            normalized.append(item)
            continue
        entry = dict(item)
        slot = entry.get("candidate_slot")
        if isinstance(slot, str):
            entry["candidate_slot"] = SLOT_NAMES.get(slot, slot.lower())
        check = entry.get("check")
        if isinstance(check, str) and not entry.get("category"):
            entry["category"] = check
        if not entry.get("severity") and isinstance(entry.get("blocking"), bool):
            entry["severity"] = "blocking" if entry["blocking"] else "advisory"
        if not entry.get("recommended_adjustment") and isinstance(entry.get("recommended_action"), str):
            entry["recommended_adjustment"] = entry["recommended_action"]
        normalized.append(entry)
    qa["improvement_log"] = normalized



def _standalone_evidence_supported(check: object) -> bool:
    """Accept structured dependency evidence and compatible legacy summaries.

    Structured booleans are preferred. Legacy prose remains supported, but
    equivalent negative phrasing must not fail merely because of word order.
    """
    if not isinstance(check, dict) or check.get("status") != "PASS":
        return False
    evidence = check.get("evidence")
    if isinstance(evidence, dict):
        required = ("embedded_stylesheet", "external_stylesheet", "external_script")
        if all(key in evidence and isinstance(evidence[key], bool) for key in required):
            return (
                evidence["embedded_stylesheet"] is True
                and evidence["external_stylesheet"] is False
                and evidence["external_script"] is False
            )

    summary = check.get("summary", "")
    if not isinstance(summary, str):
        return False
    lower = re.sub(r"\s+", " ", summary.lower()).strip()
    embedded = bool(re.search(r"\bembedded\s+stylesheets?\b", lower))
    no_stylesheet = bool(re.search(
        r"\bno\s+external\s+stylesheets?\b|"
        r"\bwithout\s+external\s+stylesheets?\b|"
        r"\bexternal\s+stylesheets?\s+(?:are\s+)?(?:absent|not\s+present)\b",
        lower,
    ))
    no_script = bool(re.search(
        r"\bno\s+external\s+scripts?\b|"
        r"\bno\s+external\s+stylesheet\s+or\s+external\s+scripts?\b|"
        r"\bno\s+external\s+stylesheet\s+or\s+scripts?\b|"
        r"\bwithout\s+external\s+scripts?\b|"
        r"\bexternal\s+scripts?\s+(?:are\s+)?(?:absent|not\s+present|not\s+loaded)\b",
        lower,
    ))
    return embedded and no_stylesheet and no_script

def normalize_current_report(qa: dict[str, object]) -> None:
    """Normalize supported worker layouts; missing evidence remains UNVERIFIED."""
    if qa.get("schema_version") == "1.0":
        qa["schema_version"] = 1
    records = qa.get("candidate_results")
    if not isinstance(records, list):
        records = qa.get("candidates")
        if isinstance(records, list):
            qa["candidate_results"] = records
    if not isinstance(records, list):
        return

    top_safety = _top_safety_checks(qa)
    safety_aliases = {
        "truthful_source_grounded_content": ("truthful_source_grounded_content",),
        "safe_core_contact_actions": ("safe_core_contact_actions",),
        "no_unsafe_forms_or_file_uploads": (
            "no_unsafe_forms_or_file_uploads", "no_unsupported_forms_or_file_uploads"),
        "standalone_html_document_integrity": ("standalone_html_document_integrity",),
    }
    all_safe = len(records) in (2, 3) and isinstance(qa.get("delivery_safety"), dict) and qa["delivery_safety"].get("status") == "PASS"
    delivery_errors: list[str] = []

    for record in records:
        if not isinstance(record, dict):
            all_safe = False
            continue
        slot = record.get("slot_id", record.get("slot"))
        if isinstance(slot, str):
            record["slot_id"] = SLOT_NAMES.get(slot, slot.lower())
        template = record.get("template")
        if isinstance(template, dict) and isinstance(template.get("name"), str) and template["name"].strip():
            record["template"] = template["name"]
        elif not isinstance(template, str) or not template.strip():
            # Current native-QA reports publish the semantic template as
            # template_name; older reports may use a nested template object.
            template_name = record.get("template_name")
            if isinstance(template_name, str) and template_name.strip():
                record["template"] = template_name.strip()
        if "byte_count" not in record and "bytes" in record:
            record["byte_count"] = record["bytes"]

        raw_checks = record.get("checks")
        checks: list[dict[str, object]] = []
        by_name: dict[str, dict[str, object]] = {}
        if isinstance(raw_checks, list):
            for raw in raw_checks:
                if not isinstance(raw, dict):
                    continue
                item = dict(raw)
                raw_name = item.get("name", item.get("id"))
                if not isinstance(raw_name, str):
                    continue
                item["name"] = CHECK_ALIASES.get(raw_name, raw_name)
                checks.append(item)
                by_name.setdefault(item["name"], item)

        safety_summary = by_name.get("delivery_safety", {}).get("summary", "")
        if not isinstance(safety_summary, str):
            safety_summary = ""
        standalone = by_name.get("standalone_dependency_free_html", {})
        standalone_summary = standalone.get("summary", "")
        if not isinstance(standalone_summary, str):
            standalone_summary = ""
        # Structured evidence is authoritative when all three dependency
        # facts are explicitly present. Generate a factual finding for the
        # downstream delivery attestation instead of rejecting the report
        # merely because the worker omitted a redundant prose summary.
        if not standalone_summary and _standalone_evidence_supported(standalone):
            evidence = standalone.get("evidence")
            if isinstance(evidence, dict):
                standalone_summary = (
                    "Embedded CSS is present; no external stylesheets or scripts are used."
                )
                standalone["summary"] = standalone_summary

        delivery_checks = []
        candidate_safe = record.get("delivery_status") == "VERIFIED"
        slot_label = str(record.get("slot_id", record.get("slot", "unknown")))
        if not candidate_safe:
            delivery_errors.append(f"{slot_label}: original candidate delivery_status is not VERIFIED")
        for name, ids in safety_aliases.items():
            top = next((top_safety[key] for key in ids if key in top_safety), None)
            top_pass = isinstance(top, dict) and top.get("status") == "PASS"
            if name == "standalone_html_document_integrity":
                evidence = standalone_summary
                supported = _standalone_evidence_supported(standalone)
            else:
                evidence = safety_summary
                lower = evidence.lower()
                if name == "truthful_source_grounded_content":
                    supported = "truthful" in lower
                elif name == "safe_core_contact_actions":
                    supported = "safe contact" in lower
                else:
                    supported = "no upload" in lower or "no file upload" in lower
            if top_pass and supported:
                delivery_checks.append({"name": name, "status": "PASS", "finding": evidence})
            else:
                candidate_safe = False
                reasons = []
                if not top_pass:
                    reasons.append("top-level attestation missing or not PASS")
                if not supported:
                    reasons.append("candidate evidence missing or does not support the required claim")
                delivery_errors.append(f"{slot_label}: {name}: {', '.join(reasons)}")
        record["delivery_checks"] = delivery_checks
        record["delivery_status"] = "VERIFIED" if candidate_safe and len(delivery_checks) == 4 else "UNVERIFIED"
        all_safe = all_safe and candidate_safe and len(delivery_checks) == 4

        def append_check(name: str, status: str, summary: str) -> None:
            existing = by_name.get(name)
            if existing is not None:
                if existing.get("status") == "PASS" and status != "PASS":
                    existing["status"] = status
                if not existing.get("summary") and summary:
                    existing["summary"] = summary
                return
            item = {"name": name, "status": status, "summary": summary}
            checks.append(item)
            by_name[name] = item

        viewports = []
        statuses: dict[str, str] = {}
        matrix = record.get("browser_matrix")
        if isinstance(matrix, dict):
            for name, (_, _, _, check_name) in VIEWPORT_SPECS.items():
                raw = matrix.get(name)
                if isinstance(raw, dict):
                    result = _browser_matrix_result(name, raw)
                    viewports.append(result)
                    statuses[name] = str(result["status"])
                    summary = f"Validated explicit {name} browser_matrix geometry and viewport dimensions."
                else:
                    statuses[name] = "UNVERIFIED"
                    summary = f"Missing {name} browser_matrix evidence."
                append_check(check_name, statuses[name], summary)
        else:
            raw_viewports = record.get("viewports")
            if isinstance(raw_viewports, dict):
                for raw_name, raw in raw_viewports.items():
                    name = {"1440x900": "desktop", "768x900": "tablet",
                            "390x844": "mobile"}.get(raw_name, raw_name)
                    if name in VIEWPORT_SPECS and isinstance(raw, dict):
                        result = _legacy_viewport_result(name, raw, record.get("browser_qa_status"))
                        viewports.append(result)
                        statuses[name] = str(result["status"])
            elif isinstance(raw_viewports, list):
                for raw in raw_viewports:
                    if isinstance(raw, dict) and raw.get("name") in VIEWPORT_SPECS:
                        name = str(raw["name"])
                        result = _legacy_viewport_result(name, raw, record.get("browser_qa_status"))
                        viewports.append(result)
                        statuses[name] = str(result["status"])
            for name, (_, _, _, check_name) in VIEWPORT_SPECS.items():
                append_check(check_name, statuses.get(name, "UNVERIFIED"),
                             f"Normalized {name} viewport evidence.")
        record["viewports"] = viewports
        if set(statuses) == set(VIEWPORT_SPECS) and all(value == "PASS" for value in statuses.values()):
            record["browser_qa_status"] = "PASS"
        elif "FAIL" in statuses.values():
            record["browser_qa_status"] = "FAIL"
        elif "BLOCKED" in statuses.values():
            record["browser_qa_status"] = "BLOCKED"
        elif "PARTIAL" in statuses.values():
            record["browser_qa_status"] = "PARTIAL"
        else:
            record["browser_qa_status"] = "UNVERIFIED"

        no_upload = next((top_safety[key] for key in safety_aliases["no_unsafe_forms_or_file_uploads"]
                          if key in top_safety), None)
        no_upload_valid = (isinstance(no_upload, dict) and no_upload.get("status") == "PASS"
                           and ("no upload" in safety_summary.lower()
                                or "no file upload" in safety_summary.lower()))
        append_check("no_file_upload_controls",
                     "PASS" if no_upload_valid else "UNVERIFIED",
                     safety_summary if no_upload_valid else "No explicit no-upload evidence was available.")
        standalone_valid = _standalone_evidence_supported(standalone)
        append_check("standalone_dependency_free_html",
                     "PASS" if standalone_valid else "UNVERIFIED",
                     standalone_summary if standalone_valid else "No explicit standalone HTML evidence was available.")
        exact = by_name.get("exact_saved_bytes_and_static_requirements", {})
        static_statuses = [
            exact.get("status", "UNVERIFIED"),
            by_name["no_file_upload_controls"].get("status", "UNVERIFIED"),
            by_name["standalone_dependency_free_html"].get("status", "UNVERIFIED"),
        ]
        record["static_check_status"] = (
            "PASS" if all(value == "PASS" for value in static_statuses)
            else "FAIL" if "FAIL" in static_statuses else "UNVERIFIED"
        )
        record.setdefault("static_errors", [])
        record.setdefault("failures", [])
        record["checks"] = checks

    qa["delivery_status"] = "VERIFIED" if all_safe else "UNVERIFIED"
    qa["delivery_status_errors"] = delivery_errors
    _normalize_improvement_log(qa)
