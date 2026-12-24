import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from factor_review_packet import build_factor_review_packet, build_interaction_evidence


def test_interaction_controls_present_are_uncertain_not_not_applicable():
    dom = {
        "desktop": {"links": [{"tag": "A", "text": "Home", "href": "#home"}]},
        "mobile": {"links": [{"tag": "BUTTON", "text": "Toggle navigation"}]},
    }
    result = build_interaction_evidence(dom)
    assert result["state"] == "uncertain"
    assert result["not_applicable_eligible"] is False
    assert result["control_count_by_viewport"] == {"desktop": 1, "mobile": 1}
    assert result["functional_behavior_tested"] is False


def test_interactions_not_applicable_only_when_no_controls_exist():
    result = build_interaction_evidence({"desktop": {"links": []}, "mobile": {"links": []}})
    assert result["state"] == "not_applicable"
    assert result["not_applicable_eligible"] is True


def test_interaction_evidence_retains_functional_outcomes():
    dom = {"desktop": {"links": [{"tag": "A", "text": "Contact", "href": "/contact"}]},
           "mobile": {"links": []}}
    outcomes = {"tested_outcome_count": 2, "verified_success_count": 1,
                "verified_failure_count": 0, "inconclusive_timeout_count": 1}
    result = build_interaction_evidence(dom, outcomes)
    assert result["functional_behavior_tested"] is True
    assert result["functional_outcomes"]["inconclusive_timeout_count"] == 1
    assert result["not_applicable_eligible"] is False


def test_missing_canonical_image_review_row_fails_closed():
    assets = {"assets": [{"asset_id": "orphan", "rendered_dimensions_px": {"width": 300, "height": 200}}]}
    packet = build_factor_review_packet(assets, {}, ["desktop_top"], image_evidence_review={"image_quality": {"assets": []}})
    assert packet["image_quality"]["assets"][0]["review_eligible"] is False
    assert packet["image_quality"]["eligibility_reconciliation"]["status"] == "mismatch"


def test_review_packet_separates_content_images_from_small_ui_glyphs():
    assets = {"assets": [
        {"asset_id": "photo", "sha256": "abc", "local_file": "photo.jpg",
         "rendered_dimensions_px": {"width": 240, "height": 160},
         "technical_quality_screening": {"laplacian_variance_sharpness_proxy": 123}},
        {"asset_id": "icon", "sha256": "def", "local_file": "icon.jpg",
         "alt": "", "rendered_dimensions_px": {"width": 42, "height": 60}},
    ]}
    design = {"calibration": {"status": "not_calibrated"}, "dimensions": {
        "typography": {"status": "evidence_available", "observations": [
            {"viewport": "desktop", "finding": "font_inventory", "measurements": {"sample_count": 10}}
        ]}
    }}
    review = {"image_quality": {"assets": [
        {"asset_id": "photo", "review_eligible": True, "role": "content_image_candidate"},
        {"asset_id": "icon", "review_eligible": False, "role": "utility_or_decorative_candidate",
         "exclusion_reason": "small_rendered_utility_or_decorative_asset"},
    ]}}
    packet = build_factor_review_packet(assets, design, ["desktop_top"], image_evidence_review=review)
    assert packet["image_quality"]["human_review_eligible_asset_count"] == 1
    assert packet["image_quality"]["assets"][1]["exclusion_reason"] == "small_rendered_utility_or_decorative_asset"
    assert packet["image_quality"]["eligibility_reconciliation"]["status"] == "reconciled"
    assert packet["image_quality"]["eligibility_reconciliation"]["single_source_of_truth"].startswith("image_evidence_review")
    assert packet["design_freshness"]["dimensions"]["typography"]["observations"][0]["evidence_id"].startswith("design_freshness:")
    assert packet["production_scoring_changed"] is False
    assert packet["score_eligibility_changed"] is False
