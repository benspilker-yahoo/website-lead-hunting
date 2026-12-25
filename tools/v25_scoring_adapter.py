"""Adapter from OCR/DOM factor assessments to the pinned fixed-factors-v25 scorer.

This module contains no independent weights or verdict thresholds. The pinned
visual_factor_scoring.normalize_and_score implementation remains authoritative.
"""
from __future__ import annotations

from copy import deepcopy

REQUIRED_FACTORS = (
    "hero_imagery", "design_freshness", "readability", "layout_mobile",
    "broken_images",
)
OPTIONAL_FACTORS = ("image_quality", "interactions")
VALID_SEVERITIES = {"none", "minor", "moderate", "severe"}
OPTIONAL_SOURCES = {"image_quality": "screenshots", "interactions": "script_audit"}


def score_with_v25_contract(replicate: dict, audit: dict, normalize_and_score) -> dict:
    """Score only evidence-eligible OCR/DOM factors using the exact v25 contract."""
    factors = deepcopy(replicate.get("factors") or {})
    coverage = replicate.get("evidence_coverage") or {}
    missing = [name for name in REQUIRED_FACTORS if name not in factors]
    invalid = [
        name for name in REQUIRED_FACTORS
        if name in factors and (
            factors[name].get("state") != "assessed"
            or factors[name].get("severity") not in VALID_SEVERITIES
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
            "reason": "A required core factor lacks valid current-run evidence; optional image-quality and interaction evidence cannot block scoring.",
        }

    # An explicit NOT_APPLICABLE interaction finding is only valid when the
    # evidence pipeline proves the site has no interactive inventory. Do not
    # silently downgrade an ineligible N/A claim to an omitted optional factor.
    invalid_optional_na = [
        name for name in OPTIONAL_FACTORS
        if isinstance(factors.get(name), dict)
        and factors[name].get("state") == "not_applicable"
        and not (
            name == "interactions"
            and name in (coverage.get("not_applicable_factors") or [])
            and factors[name].get("not_applicable_eligible") is True
        )
    ]
    if invalid_optional_na:
        return {
            "score": None,
            "verdict": "uncertain",
            "score_status": "withheld_insufficient_evidence",
            "scoring_contract": "fixed-factors-v25",
            "missing_factors": [],
            "blocked_factors": invalid_optional_na,
            "evidence_coverage": coverage,
            "reason": "An optional factor explicitly marked not-applicable lacks the required eligibility proof.",
        }

    # The pinned v25 implementation validates a complete seven-factor schema.
    # Internal placeholders satisfy that interface only; they are removed from
    # reported factors and contributions and never become clean findings.
    omitted_optional = []
    for name in OPTIONAL_FACTORS:
        item = factors.get(name)
        valid_assessment = (
            isinstance(item, dict) and item.get("state") == "assessed"
            and item.get("severity") in VALID_SEVERITIES
        )
        valid_not_applicable = (
            name == "interactions" and isinstance(item, dict)
            and item.get("state") == "not_applicable"
            and name in (coverage.get("not_applicable_factors") or [])
            and item.get("not_applicable_eligible") is True
        )
        if not valid_assessment and not valid_not_applicable:
            omitted_optional.append(name)
            reason = str((item or {}).get("evidence") or "No valid optional-factor evidence was available.")
            factors[name] = {
                "state": "assessed", "severity": "none",
                "evidence": "INTERNAL SCHEMA PLACEHOLDER — excluded from the reported score. " + reason,
                "source": OPTIONAL_SOURCES[name],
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
    factor_points = dict(result.get("factor_points") or {})
    contributions = list(result.get("score_contributions") or [])
    for name in omitted_optional:
        factor_points.pop(name, None)
    contributions = [item for item in contributions if item.get("cue") not in omitted_optional]
    clean_v25_result = dict(result)
    clean_v25_result["factor_points"] = factor_points
    clean_v25_result["score_contributions"] = contributions
    clean_v25_result["factors"] = {
        name: item for name, item in (result.get("factors") or {}).items()
        if name not in omitted_optional
    }
    optional_assessed = [
        name for name in OPTIONAL_FACTORS
        if name not in omitted_optional and factors.get(name, {}).get("state") == "assessed"
    ]
    optional_coverage = {
        "optional_factor_count": len(OPTIONAL_FACTORS),
        "assessed_and_scored": optional_assessed,
        "not_assessed_and_excluded": omitted_optional,
        "not_applicable": [
            name for name in OPTIONAL_FACTORS
            if name not in omitted_optional and factors.get(name, {}).get("state") == "not_applicable"
        ],
    }
    return {
        "score": result["score"],
        "verdict": result["verdict"],
        "score_status": "eligible",
        "scoring_contract": "fixed-factors-v25",
        "factor_points": factor_points,
        "score_contributions": contributions,
        "optional_factor_coverage": optional_coverage,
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
        "v25_result": clean_v25_result,
    }
