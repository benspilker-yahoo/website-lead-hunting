"""Adapter from OCR/DOM factor assessments to the pinned fixed-factors-v25 scorer.

This module contains no independent weights or verdict thresholds. The pinned
visual_factor_scoring.normalize_and_score implementation remains authoritative.
"""
from __future__ import annotations

from copy import deepcopy

REQUIRED_FACTORS = (
    "hero_imagery", "image_quality", "design_freshness", "readability",
    "layout_mobile", "broken_images", "interactions",
)


def score_with_v25_contract(replicate: dict, audit: dict, normalize_and_score) -> dict:
    """Score only evidence-eligible OCR/DOM factors using the exact v25 contract."""
    factors = deepcopy(replicate.get("factors") or {})
    coverage = replicate.get("evidence_coverage") or {}
    missing = [name for name in REQUIRED_FACTORS if name not in factors]
    invalid = [
        name for name in REQUIRED_FACTORS
        if name in factors and (
            factors[name].get("state") == "uncertain"
            or (factors[name].get("state") == "not_applicable" and (
                name != "interactions"
                or name not in (coverage.get("not_applicable_factors") or [])
                or factors[name].get("not_applicable_eligible") is not True
            ))
        )
    ]
    if missing or invalid or not coverage.get("score_eligible", False):
        return {
            "score": None,
            "verdict": "uncertain",
            "score_status": "withheld_insufficient_evidence",
            "scoring_contract": "fixed-factors-v25",
            "missing_factors": missing,
            "blocked_factors": sorted(set(invalid + list(coverage.get("blocked_factors") or []))),
            "evidence_coverage": coverage,
            "reason": "The original v25 scorer requires all seven factors to be assessed; only explicitly not-applicable interactions may contribute zero.",
        }

    result = normalize_and_score(factors, deepcopy(audit or {}))
    if result.get("errors") or result.get("score") is None:
        return {
            "score": None,
            "verdict": result.get("verdict", "uncertain"),
            "score_status": "withheld_v25_validation",
            "scoring_contract": "fixed-factors-v25",
            "v25_errors": result.get("errors") or [],
            "v25_result": result,
            "evidence_coverage": coverage,
        }
    return {
        "score": result["score"],
        "verdict": result["verdict"],
        "score_status": "eligible",
        "scoring_contract": "fixed-factors-v25",
        "factor_points": result.get("factor_points") or {},
        "score_contributions": result.get("score_contributions") or [],
        "v25_adjustments": {
            key: result.get(key)
            for key in (
                "hero_media_absence_points", "hero_video_present",
                "stale_copyright_points", "dated_style_corroboration_points",
                "http_only_points", "mobile_layout_high_floor_points",
                "responsive_navigation_floor_points",
            )
        },
        "evidence_coverage": coverage,
        "v25_result": result,
    }
