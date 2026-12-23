#!/usr/bin/env python3
"""Run provenance-preserving source extraction and local image inspection on the fixed nine-site cohort."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.fetch_source_facts import fetch_source_facts
from tools.image_inventory import inventory_from_facts
from tools.inspect_image_assets import inspect_inventory

COHORT_PATH = ROOT / "config" / "nine_site_evidence_cohort.json"
OUTPUT_PATH = ROOT / "nine-site-evidence-assessment.json"
MAX_PAGES = 8
IMAGE_INSPECTION_LIMIT = 16


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def assess_site(site: dict) -> dict:
    started = time.monotonic()
    result = {
        "name": site["name"],
        "url": site["url"],
        "historical_classification": site["historical_classification"],
        "historical_score": site.get("historical_score"),
        "historical_record_note": site.get("historical_record_note"),
        "assessment_status": "started",
    }
    try:
        facts = fetch_source_facts(site["url"], max_pages=MAX_PAGES, timeout=25)
        inventory = inventory_from_facts(facts, probe_metadata=False)
        inspection = inspect_inventory(
            inventory, caption=False, limit=IMAGE_INSPECTION_LIMIT, timeout=20
        )
        pages = facts.get("page_records", [])
        pages_ok = sum(page.get("status") == "ok" for page in pages)
        result.update({
            "assessment_status": "completed" if pages_ok else "no_successful_html_pages",
            "crawl": {
                "pages_attempted": len(pages),
                "pages_successful": pages_ok,
                "pages_with_text": sum(bool(p.get("text_excerpt")) for p in pages),
                "page_limit": MAX_PAGES,
                "pages_reviewed": facts.get("pages_reviewed", []),
                "fetch_errors": facts.get("unsupported_or_missing", []),
            },
            "extraction_summary": {
                "structured_fact_count": len(facts.get("facts", [])),
                "contact": facts.get("contact", {}),
                "forms": facts.get("form_schema", []),
                "source_asset_count": len(facts.get("source_assets", [])),
                "facts_by_type": {
                    kind: sum(item.get("type") == kind for item in facts.get("facts", []))
                    for kind in sorted({item.get("type") for item in facts.get("facts", [])})
                },
            },
            "image_inventory_summary": {
                "asset_count": inventory.get("asset_count", 0),
                "assets_inspected_locally": inspection.get("assets_inspected", 0),
                "inspection_limit": IMAGE_INSPECTION_LIMIT,
                "visual_semantics_status": inspection.get("visual_semantics_status"),
                "privacy": inspection.get("privacy", {}),
            },
            # Full evidence retained for manual ground-truth comparison:
            # every page record, fact, asset URL, source page, and local image measurement.
            "source_facts": facts,
            "image_inventory": inventory,
            "image_inspection": inspection,
        })
    except Exception as exc:
        result.update({
            "assessment_status": "error",
            "error_type": type(exc).__name__,
            "error": str(exc)[:300],
        })
    result["elapsed_seconds"] = round(time.monotonic() - started, 2)
    return result


def main() -> int:
    cohort = json.loads(COHORT_PATH.read_text(encoding="utf-8"))
    started_at = utc_now()
    results = []
    for index, site in enumerate(cohort["sites"], 1):
        print(json.dumps({
            "event": "site_assessment_started",
            "index": index,
            "total": len(cohort["sites"]),
            "site": site["name"],
            "url": site["url"],
        }), flush=True)
        result = assess_site(site)
        results.append(result)
        print(json.dumps({
            "event": "site_assessment_finished",
            "site": site["name"],
            "status": result["assessment_status"],
            "pages_successful": result.get("crawl", {}).get("pages_successful", 0),
            "facts": result.get("extraction_summary", {}).get("structured_fact_count", 0),
            "images_discovered": result.get("image_inventory_summary", {}).get("asset_count", 0),
            "images_inspected": result.get("image_inventory_summary", {}).get("assets_inspected_locally", 0),
        }), flush=True)

    summary = {
        "benchmark": "independent-nine-site-source-and-image-evidence-v2",
        "cohort_id": cohort["cohort_id"],
        "cohort_source": cohort["source"],
        "purpose": cohort["purpose"],
        "started_at": started_at,
        "finished_at": utc_now(),
        "method": {
            "extractor": "tools.fetch_source_facts.fetch_source_facts",
            "extractor_schema_version": "1.2",
            "image_inventory": "tools.image_inventory.inventory_from_facts",
            "local_image_inspection": "tools.inspect_image_assets.inspect_inventory",
            "max_pages_per_site": MAX_PAGES,
            "max_images_inspected_per_site": IMAGE_INSPECTION_LIMIT,
            "image_captioning": False,
            "nim_assessment_performed": False,
            "historical_classifications_modified": False,
            "image_bytes_sent_to_nim": False,
            "image_bytes_persisted_in_output": False,
            "visible_text_filtering": True,
            "off_domain_redirect_policy": "reject_page_and_record_redirect",
            "contact_validation": "syntactic_email_and_NANP_phone_validation",
            "structured_metadata_separate_from_visible_text": True,
            "image_pipeline_independent_of_text_filtering": True,
        },
        "sites": results,
        "totals": {
            "sites": len(results),
            "sites_with_successful_html": sum(
                x.get("crawl", {}).get("pages_successful", 0) > 0 for x in results
            ),
            "sites_completed": sum(x.get("assessment_status") == "completed" for x in results),
            "off_domain_redirects_rejected": sum(len(x.get("source_facts", {}).get("redirects_rejected", [])) for x in results),
            "pages_attempted": sum(x.get("crawl", {}).get("pages_attempted", 0) for x in results),
            "pages_successful": sum(x.get("crawl", {}).get("pages_successful", 0) for x in results),
            "structured_facts": sum(x.get("extraction_summary", {}).get("structured_fact_count", 0) for x in results),
            "image_assets_discovered": sum(x.get("image_inventory_summary", {}).get("asset_count", 0) for x in results),
            "images_inspected_locally": sum(x.get("image_inventory_summary", {}).get("assets_inspected_locally", 0) for x in results),
        },
        "limitations": [
            "Static HTML extraction only; JavaScript-rendered and consent-gated content may be absent.",
            "Visible-text filtering removes script/style/template/SVG/canvas and explicitly hidden elements; CSS-hidden content controlled only by external stylesheets may still be present.",
            "Email and phone validation is syntactic and NANP-oriented; it cannot establish ownership, reachability, or business association.",
            "Off-domain redirect destinations are recorded and rejected rather than crawled; legitimate third-party booking/contact destinations are not followed as same-site content.",
            "Crawl is bounded to eight same-site pages per business; unvisited pages are not evidence of absence.",
            "Image inspection measures bytes, dimensions, and low-level visual properties; semantic subject relevance and actual hero placement are not established.",
            "No browser-rendered twelve-view OCR capture is included in this extraction-only assessment.",
            "No NIM request or scoring was performed. This run evaluates source evidence collection, not scoring accuracy.",
            "A successful fetch or non-empty extraction does not establish completeness or correctness without manual comparison to the live site.",
        ],
    }
    OUTPUT_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"event": "cohort_summary", "totals": summary["totals"]}, indent=2), flush=True)
    # Keep partial site failures visible in the artifact; fail the job only if no
    # target produced a readable HTML page at all.
    return 0 if summary["totals"]["sites_with_successful_html"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
