"""Build human-review evidence packets without assigning factor labels."""
from __future__ import annotations

from copy import deepcopy


def build_interaction_evidence(dom_snapshots: dict, functional_evidence: dict | None = None) -> dict:
    """A non-activating inventory can establish presence, never successful behavior."""
    dom_snapshots = dom_snapshots or {}
    functional_evidence = functional_evidence or {}
    by_viewport = {}
    for viewport in ("desktop", "mobile"):
        snapshot = dom_snapshots.get(viewport) or {}
        controls = []
        for item in snapshot.get("links") or []:
            tag = str(item.get("tag") or "").upper()
            if tag not in {"A", "BUTTON", "INPUT", "TEXTAREA", "SELECT", "SUMMARY"}:
                continue
            box = item.get("box") or item.get("rendered") or {}
            controls.append({
                "tag": tag,
                "name": str(item.get("ariaLabel") or item.get("text") or "").strip()[:120],
                "href": item.get("href"),
                "disabled": bool(item.get("disabled", False)),
                "box": {key: box.get(key) for key in ("x", "y", "width", "height")},
                "viewport": viewport,
            })
        by_viewport[viewport] = controls
    counts = {key: len(value) for key, value in by_viewport.items()}
    total = sum(counts.values())
    if total:
        return {
            "state": "uncertain",
            "severity": None,
            "source": "dom_inventory_plus_safe_functional_audit",
            "evidence": (
                f"Relevant controls are present ({counts['desktop']} desktop and {counts['mobile']} mobile DOM entries). "
                + (f"Safe functional audit outcomes: {functional_evidence.get('verified_success_count', 0)} verified successes, "
                   f"{functional_evidence.get('verified_failure_count', 0)} verified failures, "
                   f"{functional_evidence.get('inconclusive_timeout_count', 0)} inconclusive timeouts, and "
                   f"{functional_evidence.get('inconclusive_count', 0)} other inconclusive tests. "
                   "Untested controls remain unverified."
                   if functional_evidence.get("tested_outcome_count") else
                   "Functional behavior was not verified; controls remain unassessed.")
            ),
            "control_count_by_viewport": counts,
            "control_inventory": by_viewport,
            "functional_behavior_tested": bool(functional_evidence.get("tested_outcome_count")),
            "functional_outcomes": deepcopy(functional_evidence),
            "not_applicable_eligible": False,
        }
    return {
        "state": "not_applicable",
        "severity": None,
        "source": "dom_inventory_plus_safe_functional_audit",
        "evidence": "No relevant links, buttons, inputs, textareas, selects, or summary controls were found in either viewport.",
        "control_count_by_viewport": counts,
        "control_inventory": by_viewport,
        "functional_behavior_tested": bool(functional_evidence.get("tested_outcome_count")),
        "functional_outcomes": deepcopy(functional_evidence),
        "not_applicable_eligible": not bool(functional_evidence.get("tested_outcome_count")),
    }


def build_factor_review_packet(local_image_asset_evidence: dict,
                               design_freshness_evidence: dict,
                               captured_views: list[str],
                               hero_visual_evidence: dict | None = None,
                               image_evidence_review: dict | None = None) -> dict:
    """Package evidence references for human labels; never infer severity."""
    assets = (local_image_asset_evidence or {}).get("assets") or []
    review_assets = ((image_evidence_review or {}).get("image_quality") or {}).get("assets") or []
    review_by_id = {str(item.get("asset_id")): item for item in review_assets if item.get("asset_id") is not None}
    image_reviews = []
    for asset in assets:
        asset_id = str(asset.get("asset_id") or "")
        reviewed = review_by_id.get(asset_id)
        rendered = asset.get("rendered_dimensions_px") or {}
        width, height = int(rendered.get("width") or 0), int(rendered.get("height") or 0)
        eligible = bool(reviewed and reviewed.get("review_eligible") is True)
        image_reviews.append({
            "evidence_id": "image_quality:" + str(asset.get("asset_id") or asset.get("sha256", "")[:16]),
            "asset_id": asset.get("asset_id"),
            "sha256": asset.get("sha256"),
            "local_file": asset.get("local_file"),
            "review_eligible": eligible,
            "role": (reviewed or {}).get("role"),
            "exclusion_reason": (reviewed or {}).get("exclusion_reason") if reviewed else "missing_from_canonical_image_evidence_review",
            "alt_text": asset.get("alt") or "",
            "original_dimensions_px": deepcopy(asset.get("natural_dimensions_px") or {}),
            "rendered_dimensions_px": {"width": width, "height": height},
            "upscale_ratio": deepcopy(asset.get("upscale_ratio") or {}),
            "technical_quality_screening": deepcopy(asset.get("technical_quality_screening") or {}),
            "technical_criteria": deepcopy((reviewed or {}).get("technical_criteria") or {}),
            "semantic_subject_evidence": deepcopy(asset.get("semantic_subject_evidence") or {}),
            "aesthetic_screening": deepcopy(asset.get("aesthetic_screening") or {}),
            "required_human_review": [
                "technical_rendering_quality",
                "semantic_relevance_separately",
                "aesthetic_quality_separately",
            ],
        })
    canonical_ids = set(review_by_id)
    local_ids = {str(item.get("asset_id")) for item in assets if item.get("asset_id") is not None}
    eligibility_reconciliation = {
        "status": "reconciled" if canonical_ids == local_ids else "mismatch",
        "canonical_asset_count": len(review_assets),
        "local_asset_count": len(assets),
        "missing_from_canonical_review": sorted(local_ids - canonical_ids),
        "missing_from_local_inventory": sorted(canonical_ids - local_ids),
        "eligible_asset_ids": sorted(str(item["asset_id"]) for item in image_reviews if item["review_eligible"] and item.get("asset_id") is not None),
        "ineligible_asset_ids": sorted(str(item["asset_id"]) for item in image_reviews if not item["review_eligible"] and item.get("asset_id") is not None),
        "single_source_of_truth": "image_evidence_review.image_quality.assets.review_eligible",
    }

    design = design_freshness_evidence or {}
    dimensions = {}
    for name, item in (design.get("dimensions") or {}).items():
        observations = []
        for index, observation in enumerate(item.get("observations") or []):
            viewport = observation.get("viewport") or "unknown"
            observations.append({
                "evidence_id": f"design_freshness:{name}:{viewport}:{index + 1}",
                **deepcopy(observation),
            })
        dimensions[name] = {
            "status": item.get("status", "insufficient_evidence"),
            "observation_count": len(observations),
            "observations": observations,
        }

    return {
        "schema_version": "website_factor_human_review_packet_v1",
        "assessment": "evidence_only_no_labels_or_scores",
        "calibration_status": {
            "image_quality": "not_calibrated",
            "design_freshness": (design.get("calibration") or {}).get("status", "not_calibrated"),
        },
        "captured_views": list(captured_views or []),
        "hero_visual_evidence": deepcopy(hero_visual_evidence or {}),
        "image_evidence_review": deepcopy(image_evidence_review or {}),
        "image_quality": {
            "candidate_asset_count": len(image_reviews),
            "human_review_eligible_asset_count": sum(1 for item in image_reviews if item["review_eligible"]),
            "assets": image_reviews,
            "eligibility_reconciliation": eligibility_reconciliation,
            "note": "Eligibility is copied from image_evidence_review; missing canonical rows fail closed. Review technical quality separately from relevance and aesthetics.",
        },
        "design_freshness": {
            "dimension_count": len(dimensions),
            "dimensions_with_evidence": sum(1 for item in dimensions.values() if item["status"] == "evidence_available"),
            "dimensions": dimensions,
            "note": "Measurements are contextual evidence only; reviewers must assign labels from the rubric. No dimension or factor severity is inferred.",
        },
        "required_human_decisions": {
            "hero_imagery": "Review desktop/mobile hero geometry, local captions, OCR, and cross-viewport consistency; captions are fallible evidence.",
            "image_quality": "Review eligible full-resolution assets and technical flags; separately record relevance and aesthetics. Flags are not factor severities.",
            "interactions": "Review the observed browser click/disclosure outcomes; distinguish verified failures from inconclusive timeouts and leave untested controls unverified.",
            "design_freshness": "Review desktop/mobile evidence across independent dimensions and assign a factor label with evidence references.",
        },
        "production_scoring_changed": False,
        "score_eligibility_changed": False,
    }
