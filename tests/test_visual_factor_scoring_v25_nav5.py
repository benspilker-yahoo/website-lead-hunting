import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from visual_factor_scoring_v25_nav5 import (
    ASSESSMENT_VERSION, FACTOR_SOURCES, FACTORS, normalize_and_score,
)


class NestedMobileNavigationAmendmentTests(unittest.TestCase):
    def factors(self):
        return {
            key: {"state": "assessed", "severity": "none",
                  "evidence": f"Verified evidence for {key}", "source": source}
            for key, source in FACTOR_SOURCES.items()
        }

    def qualifying_audit(self):
        return {
            "navigation_quality_evidence": {
                "mobile_nested_navigation": {
                    "state": "yes", "maximum_depth": 2,
                    "nested_menu_item_count": 3,
                }
            },
            "nested_mobile_navigation_assessment": {
                "status": "confirmed",
                "issue_id": "mobile-nav:primary:services",
                "impact_evidence": (
                    "Visitors must drill through multiple unclear levels to find service destinations, "
                    "and the expanded hierarchy obscures sibling destinations."
                ),
                "evidence_refs": ["mobile-menu-dom.json#primary", "mobile-menu-expanded.png"],
            },
        }

    def test_version_is_distinct_from_unmodified_v25(self):
        self.assertEqual(ASSESSMENT_VERSION, "fixed-factors-v25-nav5")

    def test_confirmed_nested_navigation_adds_exactly_five_points_once(self):
        factors = self.factors()
        result = normalize_and_score(factors, self.qualifying_audit())
        self.assertFalse(result["errors"])
        self.assertEqual(result["score"], 5)
        self.assertEqual(result["factor_points"]["layout_mobile"], 5)
        self.assertEqual(result["nested_mobile_navigation_points"], 5)
        self.assertEqual(
            [x["cue"] for x in result["score_contributions"]].count("nested_mobile_navigation"), 1
        )

    def test_single_submenu_does_not_qualify(self):
        factors = self.factors()
        audit = self.qualifying_audit()
        audit["navigation_quality_evidence"]["mobile_nested_navigation"].update(
            maximum_depth=1, nested_menu_item_count=1
        )
        result = normalize_and_score(factors, audit)
        self.assertEqual(result["nested_mobile_navigation_points"], 0)
        self.assertEqual(result["score"], 0)

    def test_missing_or_inconclusive_impact_evidence_does_not_score(self):
        factors = self.factors()
        audit = self.qualifying_audit()
        audit["nested_mobile_navigation_assessment"]["status"] = "inconclusive"
        result = normalize_and_score(factors, audit)
        self.assertEqual(result["nested_mobile_navigation_points"], 0)
        self.assertEqual(result["score"], 0)

        audit = self.qualifying_audit()
        audit["nested_mobile_navigation_assessment"]["impact_evidence"] = "Nested menu exists."
        result = normalize_and_score(factors, audit)
        self.assertEqual(result["nested_mobile_navigation_points"], 0)
        self.assertEqual(result["score"], 0)

    def test_repeated_observations_of_same_issue_do_not_multiply_points(self):
        factors = self.factors()
        audit = self.qualifying_audit()
        audit["nested_mobile_navigation_assessment"]["observations"] = [
            {"issue_id": "mobile-nav:primary:services", "viewport": "390x844"},
            {"issue_id": "mobile-nav:primary:services", "viewport": "412x915"},
            {"issue_id": "mobile-nav:primary:services", "viewport": "360x800"},
        ]
        result = normalize_and_score(factors, audit)
        self.assertEqual(result["nested_mobile_navigation_points"], 5)
        self.assertEqual(result["factor_points"]["layout_mobile"], 5)

    def test_addition_is_capped_at_existing_layout_mobile_ceiling(self):
        factors = self.factors()
        factors["layout_mobile"].update(severity="severe", evidence="Severe independently evidenced mobile defect.")
        result = normalize_and_score(factors, self.qualifying_audit())
        self.assertEqual(result["factor_points"]["layout_mobile"], 50)
        self.assertEqual(result["nested_mobile_navigation_points"], 0)
        self.assertEqual(result["score"], 50)

    def test_independent_mobile_defect_and_nested_navigation_can_coexist(self):
        factors = self.factors()
        factors["layout_mobile"].update(severity="minor", evidence="Separate undersized mobile controls.")
        result = normalize_and_score(factors, self.qualifying_audit())
        self.assertEqual(result["factor_points"]["layout_mobile"], 10)
        self.assertEqual(result["nested_mobile_navigation_points"], 5)
        self.assertEqual(result["score"], 10)

    def test_medium_lead_crossing_numeric_threshold_is_flagged_not_silently_promoted(self):
        factors = self.factors()
        factors["hero_imagery"]["severity"] = "severe"
        factors["layout_mobile"]["severity"] = "minor"
        factors["readability"]["severity"] = "minor"
        factors["image_quality"]["severity"] = "minor"
        factors["broken_images"]["severity"] = "minor"
        result = normalize_and_score(
            factors, self.qualifying_audit(), prior_qualification_verdict="medium"
        )
        self.assertEqual(result["score"], 75)
        self.assertEqual(result["score_verdict"], "high")
        self.assertEqual(result["verdict"], "medium")
        self.assertEqual(result["qualification_verdict"], "medium")
        self.assertTrue(result["promotion_review_required"])

    def test_clean_or_missing_detector_does_not_add_points(self):
        factors = self.factors()
        baseline = normalize_and_score(factors)
        no_detector = normalize_and_score(factors, {"navigation_quality_evidence": {}})
        self.assertEqual(no_detector["score"], baseline["score"])
        self.assertEqual(no_detector["nested_mobile_navigation_points"], 0)


if __name__ == "__main__":
    unittest.main()
