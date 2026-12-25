import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from v25_scoring_adapter import score_with_v25_contract


def factors():
    return {
        name: {"state": "assessed", "severity": "none", "evidence": f"Checked {name}", "source": "screenshots"}
        for name in (
            "hero_imagery", "image_quality", "design_freshness", "readability",
            "layout_mobile", "broken_images", "interactions",
        )
    }


def test_adapter_uses_pinned_v25_score_and_verdict():
    def scorer(values, audit):
        assert values["hero_imagery"]["severity"] == "moderate"
        return {"errors": [], "score": 50, "verdict": "medium",
                "factor_points": {"hero_imagery": 25},
                "score_contributions": [{"cue": "hero_imagery", "points": 25}]}
    replicate = {"factors": factors(), "evidence_coverage": {"score_eligible": True, "blocked_factors": []}}
    replicate["factors"]["hero_imagery"]["severity"] = "moderate"
    result = score_with_v25_contract(replicate, {"signals": {"no_https": False}}, scorer)
    assert result["score"] == 50
    assert result["verdict"] == "medium"
    assert result["scoring_contract"] == "fixed-factors-v25"
    assert result["factor_points"]["hero_imagery"] == 25


def test_adapter_withholds_score_when_a_required_factor_is_uncertain():
    values = factors()
    values["design_freshness"] = {"state": "uncertain", "severity": None, "evidence": "not calibrated"}
    replicate = {"factors": values, "evidence_coverage": {
        "score_eligible": False, "blocked_factors": ["design_freshness"]
    }}
    result = score_with_v25_contract(replicate, {}, lambda *_: (_ for _ in ()).throw(AssertionError()))
    assert result["score"] is None
    assert result["score_status"] == "withheld_insufficient_evidence"
    assert "design_freshness" in result["blocked_factors"]


def test_explicitly_not_applicable_interactions_can_be_zero_contribution():
    values = factors()
    values["interactions"] = {"state": "not_applicable", "severity": None, "evidence": "No controls exist"}
    values["interactions"]["not_applicable_eligible"] = True
    replicate = {"factors": values, "evidence_coverage": {
        "score_eligible": True, "blocked_factors": [],
        "not_applicable_factors": ["interactions"]
    }}
    result = score_with_v25_contract(replicate, {}, lambda *_: {
        "errors": [], "score": 0, "verdict": "pass", "factor_points": {"interactions": 0}
    })
    assert result["score"] == 0


def test_adapter_rejects_interaction_na_without_empty_inventory_proof():
    values = factors()
    values["interactions"] = {"state": "not_applicable", "severity": None,
                              "not_applicable_eligible": False}
    replicate = {"factors": values, "evidence_coverage": {
        "score_eligible": True, "blocked_factors": [], "not_applicable_factors": []
    }}
    result = score_with_v25_contract(replicate, {}, lambda *_: (_ for _ in ()).throw(AssertionError()))
    assert result["score"] is None
    assert "interactions" in result["blocked_factors"]


def test_optional_factor_presence_combinations_never_block_v25_score():
    # Both present, either one absent, and both absent.
    for image_present, interactions_present in (
        (True, True), (False, True), (True, False), (False, False)
    ):
        values = factors()
        omitted = []
        if not image_present:
            values["image_quality"] = {"state": "uncertain", "severity": None,
                                       "evidence": "Not calibrated; excluded."}
            omitted.append("image_quality")
        if not interactions_present:
            values["interactions"] = {"state": "uncertain", "severity": None,
                                      "evidence": "Insufficient click evidence; excluded."}
            omitted.append("interactions")
        replicate = {"factors": values, "evidence_coverage": {
            "score_eligible": True, "blocked_factors": [],
            "optional_unassessed_factors": omitted,
        }}
        def scorer(scored, audit):
            assert set(scored) == set((
                "hero_imagery", "image_quality", "design_freshness", "readability",
                "layout_mobile", "broken_images", "interactions",
            ))
            return {
                "errors": [], "score": 62, "verdict": "medium",
                "factor_points": {name: 0 for name in scored},
                "score_contributions": [{"cue": name, "points": 0} for name in scored],
                "factors": {name: dict(item) for name, item in scored.items()},
            }
        result = score_with_v25_contract(replicate, {}, scorer)
        assert result["score"] == 62
        assert result["score_status"] == "eligible"
        assert set(result["optional_factor_coverage"]["not_assessed_and_excluded"]) == set(omitted)
        assert not (set(omitted) & set(result["factor_points"]))
        assert not (set(omitted) & {item["cue"] for item in result["score_contributions"]})
        assert not (set(omitted) & set(result["v25_result"]["factors"]))


def test_required_core_factor_still_blocks_v25_score():
    values = factors()
    values["layout_mobile"] = {"state": "uncertain", "severity": None, "evidence": "Missing"}
    replicate = {"factors": values, "evidence_coverage": {
        "score_eligible": False, "blocked_factors": ["layout_mobile"],
    }}
    result = score_with_v25_contract(replicate, {}, lambda *_: (_ for _ in ()).throw(AssertionError()))
    assert result["score"] is None
    assert "layout_mobile" in result["blocked_factors"]
