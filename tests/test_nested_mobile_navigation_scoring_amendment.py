import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from v25_scoring_adapter import (
    NAVIGATION_AMENDMENT_VERSION,
    assess_nested_mobile_navigation,
    score_with_v25_nav5_contract,
)


def creative_stone_factors():
    return {
        "hero_imagery": {"state": "assessed", "severity": "none", "evidence": "Hero assessed.", "source": "screenshots_and_script_audit"},
        "image_quality": {"state": "uncertain", "severity": None, "evidence": "Optional image quality not assessed.", "source": "screenshots"},
        "design_freshness": {"state": "assessed", "severity": "severe", "evidence": "Dated desktop visual treatment.", "source": "screenshots"},
        "readability": {"state": "assessed", "severity": "minor", "evidence": "Low contrast text.", "source": "screenshots"},
        "layout_mobile": {"state": "assessed", "severity": "minor", "evidence": "Separate undersized mobile touch targets.", "source": "screenshots"},
        "broken_images": {"state": "assessed", "severity": "none", "evidence": "No confirmed broken images.", "source": "script_audit"},
        "interactions": {"state": "uncertain", "severity": None, "evidence": "Optional interaction score excluded.", "source": "script_audit"},
    }


def creative_stone_audit():
    return {
        "navigation_quality_evidence": {
            "mobile_nested_navigation": {
                "state": "yes",
                "maximum_depth": 4,
                "nested_menu_item_count": 68,
                # The fresh Run #99 probe was inconclusive. Historical touch
                # evidence is admitted only through the separate human review below.
                "interaction_verification": {"status": "inconclusive"},
            }
        },
        "nested_mobile_navigation_assessment": {
            "status": "confirmed",
            "reviewer_type": "human",
            "issue_id": "mobile-nav:services:pavers:pavers",
            "menu_path": ["SERVICES", "PAVERS", "PAVERS"],
            "impact_evidence": (
                "The visitor must open SERVICES, then PAVERS, then a second PAVERS "
                "level to reach the child destinations. The repeated parent and child "
                "label makes the extra navigation step unnecessarily confusing."
            ),
            "additional_navigation_effort_confirmed": True,
            "historical_interaction_verification": {
                "status": "verified",
                "activation_method": "playwright_touchscreen_tap",
                "touch_activation_verified": True,
                "nested_expansion_verified": True,
                "verified_nested_paths": [
                    {"path": ["SERVICES", "PAVERS", "PAVERS"], "child_count": 7}
                ],
                "replicate_consistency": {
                    "status": "consistent",
                    "independent_capture_fingerprints": 2,
                },
            },
            "independent_evidence": [
                {
                    "type": "touch_interaction",
                    "run_id": "run-37",
                    "ref": "Run 37: touchscreen SERVICES then PAVERS expansion",
                },
                {
                    "type": "panel_screenshot_dom_evidence",
                    "run_id": "run-38",
                    "ref": "Run 38: nested PAVERS child panel screenshot and 25/25 hit-test grid",
                },
                {
                    "type": "human_visual_confirmation",
                    "run_id": "human-review-2026-12-26",
                    "ref": "User visual confirmation: nested PAVERS inside PAVERS",
                },
            ],
            "distinct_root_cause": True,
            "not_viewport_scaling_only": True,
            "not_same_as_touch_target_defect": True,
            "deduplication_review": {
                "status": "passed",
                "existing_layout_issue_id": "mobile-touch-target-sizing",
                "nested_navigation_issue_id": "mobile-nav:services:pavers:pavers",
                "same_root_cause": False,
                "excluded_separate_issue_ids": [
                    "mobile-viewport-scaling-1160",
                    "mobile-touch-target-sizing",
                ],
            },
        },
    }


def fake_pinned_v25_scorer(factors, audit):
    # Creative Stone Run #99 baseline: 60 design + 5 readability + 5
    # undersized-touch-target layout points = 70 before the amendment.
    points = {
        "hero_imagery": 0,
        "image_quality": 0,
        "design_freshness": 60,
        "readability": 5,
        "layout_mobile": 5,
        "broken_images": 0,
        "interactions": 0,
    }
    return {
        "errors": [],
        "score": 70,
        "verdict": "medium",
        "factor_points": points,
        "score_contributions": [
            {"cue": key, "points": value} for key, value in points.items()
        ],
        "factors": factors,
    }


def eligible_replicate():
    return {
        "factors": creative_stone_factors(),
        "evidence_coverage": {"score_eligible": True, "blocked_factors": []},
    }


def test_creative_stone_historical_evidence_adds_five_layout_points_once():
    result = score_with_v25_nav5_contract(
        eligible_replicate(), creative_stone_audit(), fake_pinned_v25_scorer
    )
    assert result["scoring_contract"] == NAVIGATION_AMENDMENT_VERSION
    assert result["score"] == 75
    assert result["base_v25_score"] == 70
    assert result["factor_points"]["layout_mobile"] == 10
    assert result["nested_mobile_navigation_points"] == 5
    assert result["nested_mobile_navigation_applied_points"] == 5
    assert result["nested_mobile_navigation_confirmed_points"] == 5
    assert result["score_verdict"] == "high"
    # Do not silently promote a previously Medium lead across the threshold.
    assert result["qualification_verdict"] == "medium"
    assert result["verdict"] == "medium"
    assert result["promotion_review_required"] is True
    assert sum(item.get("cue") == "nested_mobile_navigation"
               for item in result["score_contributions"]) == 1


def test_confirmed_review_points_are_reported_when_score_is_withheld():
    replicate = eligible_replicate()
    replicate["factors"]["hero_imagery"] = {
        "state": "uncertain", "severity": None, "evidence": "Hero evidence was not resolved."
    }
    replicate["evidence_coverage"] = {
        "score_eligible": False, "blocked_factors": ["hero_imagery"]
    }
    result = score_with_v25_nav5_contract(
        replicate, creative_stone_audit(),
        lambda *_: (_ for _ in ()).throw(AssertionError("withheld replicate must not reach scorer"))
    )
    assert result["score"] is None
    assert result["nested_mobile_navigation"]["confirmed"] is True
    assert result["nested_mobile_navigation_confirmed_points"] == 5
    assert result["nested_mobile_navigation_applied_points"] == 0
    assert result["nested_mobile_navigation_points"] == 0


def test_fresh_inconclusive_probe_without_historical_independent_review_does_not_score():
    audit = creative_stone_audit()
    audit["nested_mobile_navigation_assessment"].pop("historical_interaction_verification")
    result = score_with_v25_nav5_contract(
        eligible_replicate(), audit, fake_pinned_v25_scorer
    )
    assert result["score"] == 70
    assert result["factor_points"]["layout_mobile"] == 5
    assert result["nested_mobile_navigation_points"] == 0


def test_dom_depth_alone_never_scores():
    audit = creative_stone_audit()
    audit["nested_mobile_navigation_assessment"]["status"] = "inconclusive"
    result = score_with_v25_nav5_contract(
        eligible_replicate(), audit, fake_pinned_v25_scorer
    )
    assert result["score"] == 70
    assert result["nested_mobile_navigation_points"] == 0


def test_viewport_scaling_or_same_touch_target_root_cause_blocks_addition():
    for key in ("not_viewport_scaling_only", "not_same_as_touch_target_defect"):
        audit = creative_stone_audit()
        audit["nested_mobile_navigation_assessment"][key] = False
        result = score_with_v25_nav5_contract(
            eligible_replicate(), audit, fake_pinned_v25_scorer
        )
        assert result["score"] == 70
        assert result["nested_mobile_navigation_points"] == 0


def test_historical_touch_path_must_match_reviewed_menu_path():
    audit = creative_stone_audit()
    audit["nested_mobile_navigation_assessment"]["menu_path"] = ["SERVICES", "ABOUT US", "SERVICE AREAS"]
    result = score_with_v25_nav5_contract(
        eligible_replicate(), audit, fake_pinned_v25_scorer
    )
    assert result["score"] == 70
    assert result["nested_mobile_navigation_points"] == 0


def test_missing_evidence_channel_or_second_capture_blocks_addition():
    audit = creative_stone_audit()
    audit["nested_mobile_navigation_assessment"]["independent_evidence"] = [
        item for item in audit["nested_mobile_navigation_assessment"]["independent_evidence"]
        if item["type"] != "panel_screenshot_dom_evidence"
    ]
    result = score_with_v25_nav5_contract(
        eligible_replicate(), audit, fake_pinned_v25_scorer
    )
    assert result["score"] == 70
    assert result["nested_mobile_navigation_points"] == 0


def test_layout_mobile_factor_ceiling_prevents_overflow():
    replicate = eligible_replicate()
    replicate["factors"]["layout_mobile"]["severity"] = "severe"
    def scorer(factors, audit):
        result = fake_pinned_v25_scorer(factors, audit)
        result["score"] = 100
        result["verdict"] = "high"
        result["factor_points"]["layout_mobile"] = 50
        return result
    result = score_with_v25_nav5_contract(replicate, creative_stone_audit(), scorer)
    assert result["factor_points"]["layout_mobile"] == 50
    assert result["nested_mobile_navigation_points"] == 0
