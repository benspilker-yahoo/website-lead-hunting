"""Build human-review evidence packets without assigning factor labels."""
from __future__ import annotations

from copy import deepcopy


def build_interaction_evidence(dom_snapshots: dict) -> dict:
    """A non-activating inventory can establish presence, never successful behavior."""
    dom_snapshots = dom_snapshots or {}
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
            "source": "non_activating_dom_inventory",
            "evidence": (
                f"Relevant controls are present ({counts['desktop']} desktop and "
                f"{counts['mobile']} mobile DOM entries). Their behavior was not activated "
                "or verified; functional interaction severity remains unassessed."
            ),
            "control_count_by_viewport": counts,
            "control_inventory": by_viewport,
            "functional_behavior_tested": False,
            "not_applicable_eligible": False,
        }
    return {
        "state": "not_applicable",
        "severity": None,
        "source": "non_activating_dom_inventory",
        "evidence": "No relevant links, buttons, inputs, textareas, selects, or summary controls were found in either viewport.",
        "control_count_by_viewport": counts,
        "control_inventory": by_viewport,
        "functional_behavior_tested": False,
        "not_applicable_eligible": True,
    }


def build_factor_review_packet(local_image_asset_evidence: dict,
                               design_freshness_evidence: dict,
                               captured_views: list[str],
                               hero_visual_evidence: dict | None = None,
                               image_evidence_review: dict | None = None) -> dict:
    """Package evidence references for human labels; never infer severity."""
    assets = (local_image_asset_evidence or {}).get("assets") or []
    image_reviews = []
    for asset in assets:
        rendered = asset.get("rendered_dimensions_px") or {}
        width, height = int(rendered.get("width") or 0), int(rendered.get("height") or 0)
        alt = str(asset.get("alt") or "").strip()
        # Small unlabeled utility glyphs are retained in the evidence but not
        # treated as content-image quality examples.
        eligible = width >= 80 and height >= 80
        image_reviews.append({
            "evidence_id": "image_quality:" + str(asset.get("asset_id") or asset.get("sha256", "")[:16]),
            "asset_id": asset.get("asset_id"),
            "sha256": asset.get("sha256"),
            "local_file": asset.get("local_file"),
            "review_eligible": eligible,
            "exclusion_reason": None if eligible else "small_rendered_utility_or_decorative_asset",
            "alt_text": alt,
            "original_dimensions_px": deepcopy(asset.get("natural_dimensions_px") or {}),
            "rendered_dimensions_px": {"width": width, "height": height},
            "upscale_ratio": deepcopy(asset.get("upscale_ratio") or {}),
            "technical_quality_screening": deepcopy(asset.get("technical_quality_screening") or {}),
            "semantic_subject_evidence": deepcopy(asset.get("semantic_subject_evidence") or {}),
            "aesthetic_screening": deepcopy(asset.get("aesthetic_screening") or {}),
            "required_human_review": [
                "technical_rendering_quality",
                "semantic_relevance_separately",
                "aesthetic_quality_separately",
            ],
        })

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
            "note": "Full-resolution local measurements are screening proxies. Review technical quality separately from relevance and aesthetics.",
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
            "design_freshness": "Review desktop/mobile evidence across independent dimensions and assign a factor label with evidence references.",
        },
        "production_scoring_changed": False,
        "score_eligibility_changed": False,
    }
