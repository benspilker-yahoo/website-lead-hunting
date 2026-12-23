#!/usr/bin/env python3
"""Network-enabled smoke validation against representative public websites.

This is an integration smoke test, not a claim of complete site coverage. It
exercises the real HTTP crawl, structured extraction, image inventory, local
image download/decode, and evidence serialization without sending image bytes
to any model or external assessment service.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.fetch_source_facts import fetch_source_facts
from tools.image_inventory import inventory_from_facts
from tools.inspect_image_assets import inspect_inventory

TARGETS = [
    {"name": "python.org", "url": "https://www.python.org/"},
    {"name": "w3.org", "url": "https://www.w3.org/"},
    {"name": "nps.gov", "url": "https://www.nps.gov/"},
]


def run_target(target: dict) -> dict:
    started = time.monotonic()
    facts = fetch_source_facts(target["url"], max_pages=4, timeout=25)
    inventory = inventory_from_facts(facts, probe_metadata=False)
    inspection = inspect_inventory(inventory, caption=False, limit=12, timeout=20)

    pages_ok = sum(p.get("status") == "ok" for p in facts.get("page_records", []))
    text_pages = sum(bool(p.get("text_excerpt")) for p in facts.get("page_records", []))
    asset_count = inventory.get("asset_count", 0)
    inspected = inspection.get("assets_inspected", 0)
    facts_count = len(facts.get("facts", []))
    result = {
        "name": target["name"],
        "url": target["url"],
        "status": "pass" if pages_ok >= 1 and text_pages >= 1 else "fail",
        "pages_attempted": len(facts.get("page_records", [])),
        "pages_successful": pages_ok,
        "pages_with_text": text_pages,
        "structured_fact_count": facts_count,
        "contact_categories": sorted(facts.get("contact", {}).keys()),
        "forms_detected": sum(len(x.get("forms", [])) for x in facts.get("page_records", [])),
        "image_assets_discovered": asset_count,
        "images_inspected_locally": inspected,
        "image_inspection_privacy": inspection.get("privacy", {}),
        "fetch_errors": facts.get("unsupported_or_missing", []),
        "elapsed_seconds": round(time.monotonic() - started, 2),
    }
    # At least one real image must successfully download and decode across
    # the whole test matrix; per-site absence is reported, not misclassified.
    return result


def main() -> int:
    results = []
    for target in TARGETS:
        try:
            results.append(run_target(target))
        except Exception as exc:
            results.append({
                "name": target["name"], "url": target["url"], "status": "fail",
                "error_type": type(exc).__name__, "error": str(exc)[:240],
            })

    summary = {
        "test_type": "live_public_website_integration_smoke",
        "targets": results,
        "totals": {
            "targets": len(results),
            "targets_passed": sum(x.get("status") == "pass" for x in results),
            "pages_successful": sum(x.get("pages_successful", 0) for x in results),
            "structured_facts": sum(x.get("structured_fact_count", 0) for x in results),
            "image_assets_discovered": sum(x.get("image_assets_discovered", 0) for x in results),
            "images_inspected_locally": sum(x.get("images_inspected_locally", 0) for x in results),
        },
        "limitations": [
            "A passing smoke test proves successful live retrieval and pipeline execution, not completeness.",
            "The crawl is static-HTML only and bounded to four pages per target.",
            "JavaScript-rendered content, consent-gated content, and runtime image selection are not covered.",
            "Image measurements do not establish semantic relevance, hero placement, or aesthetic quality.",
        ],
    }
    out = ROOT / "live-site-validation-results.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    # Hard gates: at least two sites return readable HTML, and at least one
    # real image is downloaded and decoded locally.
    passed = summary["totals"]["targets_passed"] >= 2
    image_passed = summary["totals"]["images_inspected_locally"] >= 1
    print(f"\nLIVE_SITE_GATE: {'PASS' if passed and image_passed else 'FAIL'}")
    print(f"READABLE_SITE_GATE: {'PASS' if passed else 'FAIL'}")
    print(f"LOCAL_IMAGE_GATE: {'PASS' if image_passed else 'FAIL'}")
    return 0 if passed and image_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
