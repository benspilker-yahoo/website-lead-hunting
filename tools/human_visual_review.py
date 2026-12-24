"""Create an actionable human-review template from evidence-only assessment artifacts.

This module never assigns factor severities or scores. It turns existing crops,
local asset measurements, design observations, and interaction outcomes into
review rows with explicit decision fields and evidence references.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


HERO_CHOICES = {
    "visibility": ["unknown", "visible", "not_visible"],
    "business_relevance": ["unknown", "strong", "partial", "irrelevant"],
    "composition": ["unknown", "clear", "cluttered", "fragmented", "poor_crop"],
    "text_legibility": ["unknown", "clear", "overlap", "illegible", "not_applicable"],
}
IMAGE_CHOICES = {
    "technical_quality": ["unknown", "good", "minor_issue", "material_issue"],
    "semantic_relevance": ["unknown", "relevant", "partially_relevant", "irrelevant"],
    "aesthetic_quality": ["unknown", "strong", "adequate", "poor"],
}
DESIGN_CHOICES = ["unknown", "contemporary", "traditional_maintained", "dated", "inconsistent"]


def _review_fields(choices: dict[str, list[str]]) -> dict[str, Any]:
    return {
        "reviewer_id": "",
        "decision": {key: "unknown" for key in choices},
        "evidence_note": "",
        "evidence_ids": [],
        "reviewed_at_utc": None,
        "choices": choices,
    }


def build_human_visual_review_template(packet: dict, interaction_audit: dict | None = None) -> dict:
    packet = packet or {}
    hero_root = packet.get("hero_visual_evidence") or {}
    hero_items = hero_root.get("images") or []
    hero = []
    for viewport in ("desktop", "mobile"):
        item = next((x for x in hero_items if x.get("viewport") == viewport), None)
        if not item:
            hero.append({
                "evidence_id": f"hero_imagery:{viewport}",
                "viewport": viewport,
                "status": "missing_capture",
                "crop_file": None,
                "review": _review_fields(HERO_CHOICES),
            })
            continue
        hero.append({
            "evidence_id": f"hero_imagery:{viewport}",
            "viewport": viewport,
            "status": item.get("capture_status", "unknown"),
            "candidate_kind": item.get("kind"),
            "candidate_index": item.get("index"),
            "rendered_box_px": item.get("box"),
            "rendered_area_percent": item.get("area_percent"),
            "crop_file": item.get("crop_file"),
            "captions": item.get("captions") or [],
            "ocr": item.get("ocr") or {},
            "review": _review_fields(HERO_CHOICES),
        })

    quality = packet.get("image_quality") or {}
    image_rows = []
    for item in quality.get("assets") or []:
        if item.get("review_eligible") is not True:
            continue
        image_rows.append({
            "evidence_id": item.get("evidence_id"),
            "asset_id": item.get("asset_id"),
            "local_file": item.get("local_file"),
            "source_url": item.get("source_url"),
            "alt_text": item.get("alt_text"),
            "original_dimensions_px": item.get("original_dimensions_px"),
            "rendered_dimensions_px": item.get("rendered_dimensions_px"),
            "upscale_ratio": item.get("upscale_ratio"),
            "technical_measurements": item.get("technical_quality_screening") or {},
            "technical_flags": item.get("technical_criteria") or {},
            "caption_evidence": item.get("semantic_subject_evidence") or {},
            "review": _review_fields(IMAGE_CHOICES),
        })

    design_root = packet.get("design_freshness") or {}
    dimensions = []
    for name, dimension in (design_root.get("dimensions") or {}).items():
        for observation in dimension.get("observations") or []:
            dimensions.append({
                "evidence_id": observation.get("evidence_id"),
                "dimension": name,
                "viewport": observation.get("viewport"),
                "finding": observation.get("finding"),
                "evidence": observation.get("evidence"),
                "measurements": observation.get("measurements") or {},
                "review": {
                    "reviewer_id": "",
                    "decision": "unknown",
                    "choices": DESIGN_CHOICES,
                    "independent_pattern": None,
                    "named_page_area": "",
                    "evidence_note": "",
                    "reviewed_at_utc": None,
                },
            })

    interactions = interaction_audit or {}
    unresolved = []
    for view in interactions.get("viewports") or []:
        viewport = (view.get("viewport") or {}).get("name", "unknown")
        for result in view.get("same_origin_click_tests") or []:
            if result.get("status") in {"inconclusive_timeout", "inconclusive_error"}:
                unresolved.append({
                    "viewport": viewport,
                    "name": result.get("name"),
                    "target": result.get("href"),
                    "status": result.get("status"),
                    "attempt_count": result.get("attempt_count", 1),
                    "attempt_history": result.get("attempt_history") or [],
                })

    return {
        "schema_version": "human_visual_review_template_v1",
        "assessment": "review_template_only_no_factor_labels_or_scores",
        "instructions": [
            "Review the referenced local crop or image asset; do not infer visual quality from captions or numeric proxies alone.",
            "Keep technical rendering quality, business relevance, and aesthetic quality as separate decisions.",
            "For design freshness, distinguish traditional-but-maintained from dated; cite a concrete pattern and named page area.",
            "For interactions, timeouts and untested controls are unknown, not failures or clean results.",
            "Do not enter an overall score. This template is not automatically consumed by the production scorer.",
        ],
        "hero_imagery": {"review_count": len(hero), "items": hero},
        "image_quality": {
            "eligible_asset_count": len(image_rows),
            "items": image_rows,
            "technical_metrics_are_calibrated": False,
        },
        "design_freshness": {
            "dimension_observation_count": len(dimensions),
            "items": dimensions,
            "calibrated": False,
        },
        "interactions": {
            "audit_summary": interactions.get("summary") or {},
            "unresolved_checks": unresolved,
            "unresolved_count": len(unresolved),
            "untested_controls_remain_unknown": True,
        },
        "factor_decisions": {
            name: {"severity": None, "evidence_ids": [], "reviewer_id": "", "evidence_note": ""}
            for name in ("hero_imagery", "image_quality", "design_freshness", "interactions")
        },
        "scoring": {
            "score_assigned": False,
            "score_eligibility_changed": False,
            "v25_weights_or_thresholds_changed": False,
        },
    }


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--factor-review-packet", type=Path, required=True)
    parser.add_argument("--interaction-audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    packet = json.loads(args.factor_review_packet.read_text(encoding="utf-8"))
    interactions = json.loads(args.interaction_audit.read_text(encoding="utf-8"))
    result = build_human_visual_review_template(packet, interactions)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


if __name__ == "__main__":
    main()
