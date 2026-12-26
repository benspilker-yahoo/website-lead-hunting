#!/usr/bin/env python3
"""Prepare and finalize a separate, non-scoring Duck.ai visual gap analysis."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image

PAGES = (("Home", "home"), ("Services", "services"), ("Portfolio", "portfolio"), ("Estimate", "estimate"))
VIEWPORTS = ("desktop_1440", "mobile_390")
CAPTURES = ("viewport", "full_page")
FACTORS = (
    "Design freshness", "Readability", "Layout and mobile use",
    "Hero imagery", "Image quality", "Broken images", "Interactions",
)
FORMAL = {
    "Hero imagery": {"severity": "none", "deduction_points": 0},
    "Image quality": {"state": "unassessed", "excluded_from_score": True},
    "Design freshness": {"severity": "severe", "deduction_points": 60},
    "Readability": {"severity": "minor", "deduction_points": 5},
    "Layout and mobile use": {"severity": "minor", "deduction_points": 5},
    "Broken images": {"severity": "none", "deduction_points": 0},
    "Interactions": {"state": "unassessed", "excluded_from_score": True},
}
INDEPENDENT_KEYS = {
    "Hero imagery": "hero_imagery",
    "Image quality": "image_quality",
    "Design freshness": "design_freshness",
    "Readability": "readability",
    "Layout and mobile use": "layout_mobile",
    "Broken images": "broken_images",
    "Interactions": "interactions",
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def prepare(args: argparse.Namespace) -> int:
    source = Path(args.source_dir)
    audit_path = Path(args.audit_file)
    out = Path(args.output_dir)
    inspection_path = next(source.rglob("inspection.json"), None)
    if inspection_path is None:
        raise SystemExit(f"inspection.json not found under {source}")
    inspection = read_json(inspection_path)
    audit = read_json(audit_path)
    if inspection.get("no_forms_submitted") is not True or inspection.get("no_score_computed") is not True:
        raise SystemExit("Source inspection is not marked read-only and non-scoring.")
    if inspection.get("run_type") != "non_scoring_read_only_browser_inspection":
        raise SystemExit("Unexpected source inspection run type.")

    screenshot_root = inspection_path.parent / "screenshots"
    image_dir = out / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    upload_images, screenshots = [], []
    for page, page_key in PAGES:
        if page_key not in inspection.get("pages", {}):
            raise SystemExit(f"Missing inspected page: {page_key}")
        for viewport in VIEWPORTS:
            entry = inspection["pages"][page_key].get(viewport)
            if not entry or entry.get("status") != "captured":
                raise SystemExit(f"Missing successful capture: {page}/{viewport}")
            for capture in CAPTURES:
                suffix = "viewport" if capture == "viewport" else "full"
                source_filename = f"{page}_{viewport}_{suffix}.png"
                filename = f"{page}_{viewport}_{suffix}.jpg"
                relative = entry["metrics"].get("screenshots", {}).get(capture)
                source_file = inspection_path.parent / relative if relative else screenshot_root / filename
                if not source_file.is_file():
                    raise SystemExit(f"Screenshot missing: {source_file}")
                target = image_dir / filename
                with Image.open(source_file) as screenshot:
                    screenshot.convert("RGB").save(target, format="JPEG", quality=90, optimize=True, progressive=True)
                upload_images.append({"filename": filename, "covers": [filename]})
                screenshots.append({
                    "page": page,
                    "viewport": "desktop 1440x1000" if viewport == "desktop_1440" else "Android mobile 390x844",
                    "view": "hero/initial viewport" if capture == "viewport" else "full-page capture",
                    "filename": filename,
                    "source_png_filename": source_filename,
                    "source_capture_view": capture,
                    "capture_status": "captured",
                })

    responsive = audit.get("responsive_visual_inspection", {}).get("aligned_mobile_followup", {})
    geometry = responsive.get("measured_geometry", {})
    mobile = geometry.get("mobile", {})
    desktop = geometry.get("desktop", {})
    image_summary = {}
    for page, page_key in PAGES:
        for viewport in VIEWPORTS:
            entry = inspection["pages"][page_key][viewport]
            image_summary[f"{page}/{viewport}"] = entry["metrics"].get("imageSummary", {})
    failed = sum(int(v.get("failed", 0)) for v in image_summary.values())
    loaded = sum(int(v.get("loaded", 0)) for v in image_summary.values())

    score_ref = audit.get("score_handling", {}).get("automated_run_reference", {})
    observations = audit.get("independent_observations", {})
    context_note = (
        "INDEPENDENT COMPARISON CONTEXT — do not calculate, estimate, or output a score. "
        f"Formal run #{score_ref.get('run_number')} is read-only reference: "
        f"{score_ref.get('fixed_factors_v25_score')}/100, {score_ref.get('verdict')}. "
        "Formal factor evidence: Design freshness severe (-60); Readability minor (-5); "
        "Layout and mobile use minor (-5); Hero imagery none (0); Broken images none (0); "
        "Image quality and Interactions were unassessed and excluded. "
        "The original report, v25 weights, thresholds, and historical score must not be changed. "
        "Independent review observations: "
        + "; ".join(
            f"{name}={value.get('finding')} (confidence {value.get('confidence')})"
            for name, value in observations.items() if isinstance(value, dict)
        )
        + ". Latest reconciliation: aligned Android 390px mobile layout has no horizontal overflow; "
        "the original scored mobile finding enumerated 12 interactive targets below 44x44 CSS px; "
        "the broader DOM inventory is not a direct failure count. The 768px overflow was a separate "
        "non-mobile-UA diagnostic, not a verified tablet profile. All screenshot claims must cite "
        "the exact attached filename and page area. Treat interaction functionality as untested."
    )
    context = {
        "candidate_id": "creative-stone-2026-12-25",
        "business_name": "Creative Stone and Woodwork",
        "website_url": "https://www.creativestoneandwoodwork.com/",
        "site_title": "Creative Stone and Woodwork",
        "upload_images": upload_images,
        "screenshots": screenshots,
        "capture_limitations": [
            "Screenshots cover Home, Services, Portfolio, and Estimate at desktop 1440x1000 and aligned Android mobile 390x844.",
            "Each page/viewport includes initial viewport (hero/top) and full-page capture.",
            "Tablet screenshots are intentionally excluded; tablet is not a separate criterion in the active rubric.",
            "Screenshots do not establish form submission, keyboard operation, link destinations, or interaction success.",
            "The existing 768px non-mobile-UA diagnostic is not a verified tablet-device capture.",
        ],
        "user_reported_observation": context_note,
        "script_audit": {
            "site_availability": {
                "status": "captured",
                "source": "inspection.json",
                "evidence": "All four pages returned HTTP 200 in the aligned inspection.",
            },
            "hero_media": {
                "status": "visual_evidence_attached",
                "desktop": {"status": "captured", "headline": "See attached desktop Home hero screenshots."},
                "mobile": {"status": "captured", "headline": "See attached Android mobile Home hero screenshots."},
            },
            "broken_images": {
                "status": "inspection_image_load_inventory",
                "failed_image_count": failed,
                "reported_failed_image_count": failed,
                "loaded_image_count": loaded,
                "evidence": "Read-only browser inspection imageSummary values; formal run 89 separately reported 53 visible images loaded and no failed visible image elements per selected replicate.",
            },
            "broken_links_and_interactions": {
                "status": "not_fully_tested",
                "interactions": {
                    "status": "not_tested",
                    "available_count": None,
                    "tested_count": 0,
                    "findings": ["Screenshots can support visible affordance observations only; no form was submitted and no interaction functionality is claimed."],
                },
            },
            "responsive_geometry": {
                "desktop_viewport_width": desktop.get("viewport_width_px"),
                "desktop_document_width": desktop.get("document_width_px"),
                "mobile_viewport_width": mobile.get("viewport_width_px"),
                "mobile_document_width": mobile.get("document_width_px"),
                "mobile_horizontal_overflow_px": mobile.get("horizontal_overflow_px"),
                "mobile_profile": "Android 14 mobile UA, touch enabled, assessment-aligned",
            },
        },
    }
    write_json(out / "candidate-context.json", context)
    (out / "prompt.txt").write_text(
        "Evaluate the attached Creative Stone and Woodwork screenshots using the supplied factor rubric. "
        "Do not score the business or output numeric points. Cite exact screenshot filenames, page areas, "
        "visible evidence, confidence, and missing evidence for every factor. Distinguish visual observations "
        "from supplied audit facts. Compare your observations with the formal and independent-review context "
        "without adopting their conclusions automatically. Interactions may be uncertain when screenshots "
        "cannot establish behavior.\n",
        encoding="utf-8",
    )
    (out / "instructions.txt").write_text(
        "This is a separate, diagnostic visual gap analysis. Do not alter or calculate the formal score.\n",
        encoding="utf-8",
    )
    manifest = {
        "source_inspection_run_id": args.source_run_id,
        "source_artifact_name": args.source_artifact_name,
        "source_inspection_path": str(inspection_path),
        "image_count": len(upload_images),
        "images": [{"filename": item["filename"], "bytes": (image_dir / item["filename"]).stat().st_size} for item in upload_images],
        "capture_scope": {"pages": [label for label, _ in PAGES], "viewports": list(VIEWPORTS), "capture_types": list(CAPTURES)},
        "formal_score_reference": score_ref,
    }
    write_json(out / "input-manifest.json", manifest)
    print(json.dumps({"prepared": True, "image_count": len(upload_images), "output": str(out)}, indent=2))
    return 0


def parse_factors(response: str) -> dict:
    found = {}
    severity_rank = {"none": 0, "minor": 1, "moderate": 2, "severe": 3}
    for factor in FACTORS:
            rf"(?im)^{re.escape(factor)}:\s*(assessed\s*\((none|minor|moderate|severe)\)|uncertain|not_applicable)(.*)$"
            rf"(?im)^{re.escape(factor)}:\\s*(assessed\\s*\\((none|minor|moderate|severe)\\)|uncertain|not_applicable)(.*)$"
        )
        matches = list(pattern.finditer(response))
        if not matches:
            continue
        severities = [m.group(2) for m in matches if m.group(2)]
        strongest = max(severities, key=lambda item: severity_rank[item]) if severities else None
        states = [m.group(1).strip() for m in matches]
        found[factor] = {
            "line": " | ".join(m.group(0).strip() for m in matches),
            "severity": strongest,
            "state": "assessed" if severities else ("uncertain" if "uncertain" in states else "not_applicable"),
            "conversation_findings": len(matches),
        }
    return found

def finalize(args: argparse.Namespace) -> int:
    root = Path(args.output_dir)
    audit = read_json(Path(args.audit_file))
    manifest = read_json(root / "input-manifest.json")
    metadata_path, response_path = root / "metadata.json", root / "response.md"
    metadata = read_json(metadata_path) if metadata_path.is_file() else {}
    response = response_path.read_text(encoding="utf-8") if response_path.is_file() else ""
    attachments = metadata.get("image_attachments") or []
    expected = int(manifest.get("image_count", 0))
    ui_confirmed = sum(1 for item in attachments if item.get("status") == "uploaded" and item.get("confirmation") == "duckai-image-root")
    transport_confirmed = sum(1 for item in attachments if item.get("transport_status") == "confirmed")
    network_path = root / "duckai" / "network.log"
    network_text = network_path.read_text(encoding="utf-8", errors="replace") if network_path.is_file() else ""
    chat_requests = []
    current_request = None
    for line in network_text.splitlines():
        if "REQ POST " in line and "/duckchat/v1/chat" in line:
            if current_request:
                chat_requests.append(current_request)
            current_request = {"body_bytes": 0, "markers": {}, "response_status": None, "finished": False, "failed": False}
        elif current_request is not None and "CHAT_REQUEST_BODY_BYTES " in line:
            try:
                current_request["body_bytes"] = int(line.rsplit(" ", 1)[1])
            except Exception:
                pass
        elif current_request is not None and "CHAT_REQUEST_ATTACHMENT_MARKERS " in line:
            try:
                current_request["markers"] = json.loads(line.split("CHAT_REQUEST_ATTACHMENT_MARKERS ", 1)[1])
            except Exception:
                pass
        elif current_request is not None and "RES " in line and "POST " in line and "/duckchat/v1/chat" in line:
            match = re.search(r"RES (\d+) POST ", line)
            if match:
                current_request["response_status"] = int(match.group(1))
        elif current_request is not None and "FINISHED POST " in line and "/duckchat/v1/chat" in line:
            current_request["finished"] = True
            chat_requests.append(current_request)
            current_request = None
        elif current_request is not None and "FAILED POST " in line and "/duckchat/v1/chat" in line:
            current_request["failed"] = True
            chat_requests.append(current_request)
            current_request = None
    if current_request:
        chat_requests.append(current_request)
    successful_image_chat_requests = []
    for item in chat_requests:
        marker_count = max(
            (item.get("markers") or {}).get("image", 0),
            (item.get("markers") or {}).get("attachment", 0),
            (item.get("markers") or {}).get("file_id", 0),
            (item.get("markers") or {}).get("fileid", 0),
            (item.get("markers") or {}).get("data_image", 0),
        )
        if (item.get("finished") and item.get("response_status") is not None
                and 200 <= item["response_status"] < 300
                and item.get("body_bytes", 0) > 0 and marker_count > 0):
            successful_image_chat_requests.append(marker_count)
    # Duck.ai accepts at most three images per message. Verify the complete
    # screenshot set across the expected number of successful batch submissions.
    chat_submission_with_images_confirmed = (
        len(successful_image_chat_requests) >= (expected + 2) // 3
        and sum(successful_image_chat_requests) >= expected
    )
    factors = parse_factors(response)
    refs = sorted(set(re.findall(r"[A-Za-z]+_(?:desktop_1440|mobile_390)_(?:viewport|full)\.jpg", response)))
    limitations_match = re.search(r"(?is)Limitations:\s*(.*?)(?:\n[A-Z][^\n]{0,60}:|$)", response)
    limitations = limitations_match.group(1).strip() if limitations_match else None
    score_ref = audit.get("score_handling", {}).get("automated_run_reference", {})
    independent = audit.get("independent_observations", {})
    comparison = {}
    for factor in FACTORS:
        key = INDEPENDENT_KEYS[factor]
        comparison[factor] = {
            "formal_run_89": FORMAL[factor],
            "independent_review": independent.get(key, {}),
            "duckai": factors.get(factor),
        }
    conversation_groups = metadata.get("conversation_groups") or []
    group_valid = (
        len(conversation_groups) == 4
        and len({item.get("conversation_key") for item in conversation_groups if item.get("conversation_id")}) == 4
        and all(item.get("image_count") == 4 and item.get("status") == "completed" for item in conversation_groups)
        and sum(int(item.get("image_count", 0)) for item in conversation_groups) == expected
    )
    complete = (
        group_valid and len(attachments) == expected and ui_confirmed == expected
        and (transport_confirmed == expected or chat_submission_with_images_confirmed)
        and len(factors) == len(FACTORS) and len(refs) >= 4
    )
    record = {
        "record_type": "independent_visual_gap_analysis",
        "schema_version": "1.0",
        "assessment_id": "creative-stone-duckai-visual-gap-analysis-2026-12-25",
        "assessment_date": "2026-12-25",
        "status": "completed_transport_verified" if complete else "partial_or_transport_unverified",
        "provider": "Duck.ai",
        "method": "Read-only visual review of actual desktop and aligned Android mobile screenshots; no scoring or site interaction.",
        "subject": {"business": "Creative Stone and Woodwork", "url": "https://www.creativestoneandwoodwork.com/"},
        "source": {
            "inspection_run_id": manifest.get("source_inspection_run_id"),
            "inspection_artifact_name": manifest.get("source_artifact_name"),
            "capture_scope": manifest.get("capture_scope"),
            "image_manifest": manifest.get("images"),
        },
        "image_transport_verification": {
            "expected_image_count": expected,
            "attachment_metadata_count": len(attachments),
            "ui_attachment_confirmed_count": ui_confirmed,
            "successful_upload_transport_count": transport_confirmed,
            "chat_submission_with_images_confirmed": chat_submission_with_images_confirmed,
            "conversation_group_count": len(conversation_groups),
            "conversation_groups": conversation_groups,
            "four_distinct_conversations_verified": group_valid,
            "chat_submission_requests": chat_requests,
            "transport_definition": "Four distinct isolated guest browser profiles were used, one per page group, with exactly four images per conversation (below Duck.ai’s five-image conversation cap). Each group received the same v28 rubric and shared candidate/formal-review context. Every attachment required UI confirmation; network evidence was retained per isolated session. Request bodies and credentials are not retained.",
            "attachments": attachments,
        },
        "duckai_review": {
            "confidence": (re.search(r"(?im)^Confidence:\s*(low|medium|high)", response) or [None, None])[1],
            "factor_count": len(factors),
            "factors": factors,
            "screenshot_references": refs,
            "missing_evidence_or_limitations": limitations,
            "response": response,
            "metadata": metadata,
        },
        "factor_comparison": comparison,
        "formal_assessment_reference": {
            "run_number": score_ref.get("run_number"),
            "run_url": score_ref.get("run_url"),
            "assessment_status": score_ref.get("assessment_status"),
            "score": score_ref.get("fixed_factors_v25_score"),
            "verdict": score_ref.get("verdict"),
            "read_only": True,
            "score_changed": False,
        },
        "safety_and_scope": {
            "numeric_score_computed": False,
            "scoring_engine_changed": False,
            "v25_weights_or_thresholds_changed": False,
            "nim_called": False,
            "forms_submitted": False,
            "interactions_tested": False,
            "tablet_viewport_included": False,
        },
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(Path(args.record_file), record)
    print(json.dumps({
        "status": record["status"],
        "expected_images": expected,
        "ui_confirmed": ui_confirmed,
        "transport_confirmed": transport_confirmed,
        "chat_submission_with_images_confirmed": chat_submission_with_images_confirmed,
        "factors": len(factors),
        "screenshot_references": len(refs),
        "record_file": args.record_file,
    }, indent=2))
    return 0 if complete else 2


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--source-dir", required=True)
    prep.add_argument("--audit-file", required=True)
    prep.add_argument("--output-dir", required=True)
    prep.add_argument("--source-run-id", required=True)
    prep.add_argument("--source-artifact-name", required=True)
    prep.set_defaults(func=prepare)
    done = sub.add_parser("finalize")
    done.add_argument("--audit-file", required=True)
    done.add_argument("--output-dir", required=True)
    done.add_argument("--record-file", required=True)
    done.set_defaults(func=finalize)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
