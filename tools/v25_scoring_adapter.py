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


NAVIGATION_AMENDMENT_VERSION = "fixed-factors-v25-nav5"
NESTED_MOBILE_NAVIGATION_POINTS = 5
LAYOUT_MOBILE_FACTOR_CAP = 50


def assess_nested_mobile_navigation(audit: dict | None) -> dict:
    """Require touch proof, independent corroboration, human impact review, and deduplication."""
    audit = audit if isinstance(audit, dict) else {}
    navigation = audit.get("navigation_quality_evidence") or {}
    nested = navigation.get("mobile_nested_navigation") or {}
    review = audit.get("nested_mobile_navigation_assessment") or {}
    # A current probe may be inconclusive even when a separately reviewed,
    # historical investigation established the same interaction. The review
    # must explicitly bind that prior evidence to this same menu issue.
    interaction = (
        review.get("historical_interaction_verification")
        or nested.get("interaction_verification") or {}
    )
    consistency = interaction.get("replicate_consistency") or {}

    try:
        depth = int(nested.get("maximum_depth") or 0)
        nested_items = int(nested.get("nested_menu_item_count") or 0)
        independent_fingerprints = int(consistency.get("independent_capture_fingerprints") or 0)
    except (TypeError, ValueError):
        depth, nested_items, independent_fingerprints = 0, 0, 0

    evidence = review.get("independent_evidence") or []
    evidence_types = {
        str(item.get("type") or "").strip().casefold()
        for item in evidence if isinstance(item, dict)
    }
    run_ids = {
        str(item.get("run_id") or "").strip()
        for item in evidence if isinstance(item, dict) and str(item.get("run_id") or "").strip()
    }
    evidence_refs = [
        str(item.get("ref") or "").strip()
        for item in evidence if isinstance(item, dict) and str(item.get("ref") or "").strip()
    ]
    required_types = {
        "touch_interaction", "panel_screenshot_dom_evidence", "human_visual_confirmation"
    }
    issue_id = str(review.get("issue_id") or "").strip()
    expected_path = [str(label).strip().casefold() for label in (review.get("menu_path") or [])]
    observed_paths = [
        [str(label).strip().casefold() for label in (item.get("path") or [])]
        for item in (interaction.get("verified_nested_paths") or []) if isinstance(item, dict)
    ]
    impact = str(review.get("impact_evidence") or "").strip()
    dedup = review.get("deduplication_review") or {}

    checks = {
        "dom_nested_path": (
            str(nested.get("state") or "").casefold() == "yes"
            and depth >= 2 and nested_items > 0
        ),
        "reviewed_menu_path_matches_touch_capture": (
            len(expected_path) >= 3 and expected_path in observed_paths
        ),
        "same_session_touch_expansion": (
            str(interaction.get("status") or "").casefold() == "verified"
            and interaction.get("activation_method") == "playwright_touchscreen_tap"
            and interaction.get("touch_activation_verified") is True
            and interaction.get("nested_expansion_verified") is True
            and bool(interaction.get("verified_nested_paths"))
        ),
        "independent_capture_consistency": (
            str(consistency.get("status") or "").casefold() == "consistent"
            and independent_fingerprints >= 2
        ),
        "independent_evidence_channels": required_types.issubset(evidence_types)
            and len(run_ids) >= 2 and len(evidence_refs) >= 3,
        "human_impact_review": (
            str(review.get("status") or "").casefold() == "confirmed"
            and str(review.get("reviewer_type") or "").casefold() == "human"
            and bool(issue_id) and len(impact) >= 40
            and review.get("additional_navigation_effort_confirmed") is True
        ),
        "root_cause_deduplication": (
            review.get("distinct_root_cause") is True
            and review.get("not_viewport_scaling_only") is True
            and review.get("not_same_as_touch_target_defect") is True
            and str(dedup.get("status") or "").casefold() == "passed"
            and bool(dedup.get("existing_layout_issue_id"))
            and str(dedup.get("nested_navigation_issue_id") or "") == issue_id
            and str(dedup.get("existing_layout_issue_id") or "") != issue_id
            and dedup.get("same_root_cause") is False
        ),
    }
    confirmed = all(checks.values())
    return {
        "confirmed": confirmed,
        "points": NESTED_MOBILE_NAVIGATION_POINTS if confirmed else 0,
        "issue_id": issue_id or None,
        "maximum_depth": depth,
        "nested_menu_item_count": nested_items,
        "evidence_refs": evidence_refs,
        "checks": checks,
        "reason": (
            "All independent touch, screenshot/DOM, human-impact, and root-cause checks passed."
            if confirmed else "Nested-navigation deduction withheld; one or more independent evidence or deduplication checks failed."
        ),
        "deduplication": "At most one five-point contribution per issue_id; viewport scaling and touch-target sizing must be independently identified root causes.",
    }


def score_with_v25_nav5_contract(replicate: dict, audit: dict, normalize_and_score) -> dict:
    """Apply the separately versioned five-point nested-navigation amendment over pinned v25."""
    result = score_with_v25_contract(replicate, audit, normalize_and_score)
    result["scoring_contract"] = NAVIGATION_AMENDMENT_VERSION
    result["nested_mobile_navigation_points"] = 0
    result["nested_mobile_navigation_applied_points"] = 0
    result["nested_mobile_navigation"] = assess_nested_mobile_navigation(audit)
    assessment = result["nested_mobile_navigation"]
    result["nested_mobile_navigation_confirmed_points"] = (
        int(assessment.get("points") or 0) if assessment.get("confirmed") else 0
    )
    if result.get("score") is None or not result.get("factor_points"):
        return result
    if not assessment.get("confirmed"):
        return result

    factor_points = dict(result.get("factor_points") or {})
    current_layout_points = int(factor_points.get("layout_mobile", 0) or 0)
    addition = min(
        NESTED_MOBILE_NAVIGATION_POINTS,
        max(0, LAYOUT_MOBILE_FACTOR_CAP - current_layout_points),
    )
    if addition <= 0:
        return result

    base_score = int(result["score"])
    base_verdict = str(result.get("verdict") or (
        "high" if base_score >= 75 else "medium" if base_score >= 50 else "pass"
    )).casefold()
    factor_points["layout_mobile"] = current_layout_points + addition
    score = min(100, base_score + addition)
    score_verdict = "high" if score >= 75 else "medium" if score >= 50 else "pass"
    rank = {"pass": 0, "medium": 1, "high": 2}
    qualification_verdict = (
        base_verdict if base_verdict in rank and rank[base_verdict] < rank[score_verdict]
        else score_verdict
    )
    contributions = list(result.get("score_contributions") or [])
    contributions.append({
        "cue": "nested_mobile_navigation",
        "source": "independent_touch_screenshot_dom_human_review",
        "severity": "moderate",
        "state": "confirmed_defect",
        "issue_id": assessment.get("issue_id"),
        "evidence": "Independent mobile touch, panel OCR/DOM reconciliation, and human impact review confirm unnecessary nested navigation effort.",
        "evidence_refs": assessment.get("evidence_refs"),
        "points": addition,
    })
    result.update({
        "score": score,
        "verdict": qualification_verdict,
        "score_verdict": score_verdict,
        "qualification_verdict": qualification_verdict,
        "promotion_review_required": qualification_verdict != score_verdict,
        "factor_points": factor_points,
        "score_contributions": contributions,
        "nested_mobile_navigation_points": addition,
        "nested_mobile_navigation_applied_points": addition,
        "nested_mobile_navigation_confirmed_points": int(assessment.get("points") or 0),
        "base_v25_score": base_score,
    })
    result["v25_adjustments"] = dict(result.get("v25_adjustments") or {})
    result["v25_adjustments"]["nested_mobile_navigation_points"] = addition
    return result
