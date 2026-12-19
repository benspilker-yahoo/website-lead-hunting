import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from visual_factor_scoring import (ASSESSMENT_VERSION, FACTOR_SOURCES, FACTORS, apply_mobile_content_overflow_evidence,
                                   enforce_script_audit_evidence,
                                   enforce_design_freshness_evidence, has_complete_response_scorecard,
                                   mobile_content_overflow_audit, normalize_and_score,
                                   parse_factor_assessments)
from build_human_review_benchmark import assessment_fields, assign_stratified_split, summarize
from validate_chatgpt_visual_review import main as validate_chatgpt_review


class VisualFactorScoringTests(unittest.TestCase):
    def factors(self, severity="none"):
        return {key: {"state": "assessed", "severity": severity,
                      "evidence": f"Evidence for {key}", "source": source}
                for key, source in FACTOR_SOURCES.items()}

    def test_fixed_factor_weights_and_verdict_bands(self):
        factors = self.factors()
        factors["hero_imagery"]["severity"] = "moderate"
        factors["readability"]["severity"] = "moderate"
        result = normalize_and_score(factors)
        self.assertEqual((result["score"], result["verdict"]), (50, "medium"))
        factors["layout_mobile"]["severity"] = "moderate"
        result = normalize_and_score(factors)
        self.assertEqual((result["score"], result["verdict"]), (75, "high"))

    def test_mobile_fixed_width_flow_uses_capture_viewport_and_detects_clipped_sections(self):
        audit = {
            "visual_page_flow": {"mobile": {
                # This is the expanded page width, not the 390px browser viewport.
                "viewport": {"width": 1101},
                "content_images": [
                    {"x": 358, "document_y": 1831, "width": 344, "height": 242, "alt": "Kitchen"},
                    {"x": 730, "document_y": 2371, "width": 344, "height": 242, "alt": "Fences"},
                ],
            }},
            "mobile_navigation_audit": {"viewport": {"width": 390}},
        }

        measured = mobile_content_overflow_audit(audit)
        factors = self.factors()
        apply_mobile_content_overflow_evidence(factors, audit)
        result = normalize_and_score(factors, audit)

        self.assertEqual(measured["viewport_width"], 390)
        self.assertTrue(measured["high_floor_qualified"])
        self.assertEqual(len(measured["page_areas"]), 2)
        self.assertEqual(result["score"], 75)
        self.assertEqual(result["verdict"], "high")
        self.assertEqual(result["factors"]["layout_mobile"]["severity"], "severe")

    def test_absent_hero_floor_adds_independent_factor_points_without_double_counting(self):
        factors = self.factors()
        factors["hero_imagery"]["severity"] = "minor"
        factors["readability"]["severity"] = "minor"
        result = normalize_and_score(factors, {"hero_media": {"status": "absent"}})
        self.assertEqual(result["factor_points"]["hero_imagery"], 45)
        self.assertEqual(result["score"], 50)
        self.assertEqual(result["verdict"], "medium")
        factors["hero_imagery"]["severity"] = "severe"
        result = normalize_and_score(factors, {"hero_media": {"status": "absent"}})
        self.assertEqual(result["factor_points"]["hero_imagery"], 50)

    def test_missing_factor_or_evidence_is_invalid(self):
        factors = self.factors()
        factors.pop("interactions")
        self.assertTrue(normalize_and_score(factors)["errors"])
        factors = self.factors()
        factors["broken_images"]["evidence"] = "  "
        self.assertTrue(normalize_and_score(factors)["errors"])

    def test_not_assessable_factor_returns_uncertain_without_score(self):
        factors = self.factors()
        factors["broken_images"].update(state="uncertain", severity=None)
        result = normalize_and_score(factors)
        self.assertEqual((result["score"], result["verdict"]), (None, "uncertain"))

    def test_confirmed_responsive_header_overlap_forces_layout_evidence_and_medium_floor(self):
        factors = self.factors()
        factors["layout_mobile"]["severity"] = "none"
        audit = {"responsive_navigation_audit": {
            "status": "confirmed_overlap", "confirmed_overlap_count": 1,
            "findings": [{"viewport_width": 900,
                "navigation_link": {"label": "Paint Correction"},
                "overlapping_control": {"label": "Instagram"},
                "navigation_link_occluded_percent": 44}],
        }}

        result = normalize_and_score(factors, audit)

        self.assertEqual(result["factors"]["layout_mobile"]["severity"], "moderate")
        self.assertEqual(result["factors"]["layout_mobile"]["source"], "screenshots_and_script_audit")
        self.assertIn("900px", result["factors"]["layout_mobile"]["evidence"])
        self.assertEqual(result["score"], 50)
        self.assertEqual(result["verdict"], "medium")
        self.assertTrue(result["responsive_navigation_audit_confirmed"])
        self.assertEqual(result["responsive_navigation_floor_points"], 25)

    def test_http_only_final_page_adds_55_points_but_http_redirected_to_https_does_not(self):
        factors = self.factors()
        http_only = normalize_and_score(factors, {"signals": {"no_https": True}})
        https_final = normalize_and_score(factors, {"signals": {"no_https": False}})

        self.assertEqual(http_only["http_only_points"], 55)
        self.assertEqual((http_only["score"], http_only["verdict"]), (55, "medium"))
        self.assertEqual(http_only["http_only_transport_status"], "http_only_observed")
        self.assertEqual(https_final["http_only_points"], 0)
        self.assertEqual(https_final["http_only_transport_status"], "https_observed")

    def test_old_copyright_adds_supporting_points_without_second_datedness_bonus(self):
        factors = self.factors()
        factors["design_freshness"]["severity"] = "moderate"
        factors["design_freshness"]["evidence"] = (
            "Dated patterns: rigid fixed-width content; traditional serif typography; "
            "Major areas: header/navigation; main content; Impact: the narrow column and dense text reduce scanability."
        )
        audit = {"copyright_footer_signal": {
            "current_year": 2026, "displayed_years": [2014],
        }}

        result = normalize_and_score(factors, audit)

        self.assertEqual(result["stale_copyright_points"], 15)
        self.assertEqual(result["dated_style_corroboration_points"], 0)
        self.assertEqual(result["score"], 65)
        self.assertEqual(result["verdict"], "medium")

    def test_unsupported_moderate_datedness_is_downgraded(self):
        factors = self.factors()
        factors["design_freshness"].update(
            severity="moderate",
            evidence=("Dated patterns: dark green panels; Major areas: hero; "
                      "Impact: the palette looks dated."),
        )

        result = normalize_and_score(factors)

        self.assertEqual(result["factors"]["design_freshness"]["severity"], "minor")
        self.assertEqual(result["factor_points"]["design_freshness"], 5)
        self.assertTrue(result["design_freshness_adjustment"]["applied"])

    def test_duckai_semantic_policy_keeps_impact_supported_datedness_without_phrase_gate(self):
        factors = self.factors()
        factors["design_freshness"].update(
            severity="moderate",
            evidence="The homepage uses a visibly dated visual style that makes the business appear less professional.",
        )

        result = normalize_and_score(factors, strict_design_freshness_evidence=False)

        self.assertEqual(result["factors"]["design_freshness"]["severity"], "moderate")
        self.assertEqual(result["factor_points"]["design_freshness"], 50)
        self.assertFalse(result["design_freshness_adjustment"]["applied"])
        self.assertEqual(result["design_freshness_adjustment"]["reason"],
                         "semantic_evidence_review; no phrase-count downgrade")

    def test_supported_moderate_datedness_requires_two_families_and_areas(self):
        factors = self.factors()
        factors["design_freshness"].update(
            severity="moderate",
            evidence=("Dated patterns: rigid fixed-width content; traditional serif typography; "
                      "Major areas: header/navigation; main content; "
                      "Impact: constrained copy and dense text slow scanning."),
        )

        result = normalize_and_score(factors)

        self.assertEqual(result["factors"]["design_freshness"]["severity"], "moderate")
        self.assertFalse(result["design_freshness_adjustment"]["applied"])

    def test_prompt_named_dated_families_and_areas_survive_freshness_safeguard(self):
        factors = self.factors()
        factors["design_freshness"].update(
            severity="moderate",
            evidence=("Dated patterns: beveled 3D logo; dated navigation controls; "
                      "rigid horizontal bands; Major areas: header/navigation; hero; main content; "
                      "Impact: mobile clipping and crowded bands reduce scanning and content access."),
        )
        factors["readability"].update(severity="moderate", evidence="Small navigation text is hard to read.")
        factors["layout_mobile"].update(severity="moderate", evidence="Mobile navigation and hero text are clipped.")

        result = normalize_and_score(factors)

        self.assertFalse(result["design_freshness_adjustment"]["applied"])
        self.assertEqual(result["factors"]["design_freshness"]["severity"], "moderate")
        self.assertEqual((result["score"], result["verdict"]), (100, "high"))

    def test_duckai_readability_moderate_needs_two_distinct_areas(self):
        factors = self.factors()
        factors["readability"].update(
            severity="moderate",
            evidence="Small low-contrast text is difficult to read in the desktop content and the same mobile text block.",
        )

        result = normalize_and_score(factors, strict_readability_evidence=True)

        self.assertEqual(result["factors"]["readability"]["severity"], "minor")
        self.assertEqual(result["factor_points"]["readability"], 5)
        self.assertEqual((result["score"], result["verdict"]), (5, "pass"))
        self.assertTrue(result["readability_adjustment"]["applied"])

    def test_duckai_readability_moderate_with_two_areas_and_impact_is_retained(self):
        factors = self.factors()
        factors["readability"].update(
            severity="moderate",
            evidence=("Affected areas: main content; footer/contact; "
                      "Impact: low contrast makes key service details difficult to scan."),
        )

        result = normalize_and_score(factors, strict_readability_evidence=True)

        self.assertEqual(result["factors"]["readability"]["severity"], "moderate")
        self.assertEqual(result["factor_points"]["readability"], 25)
        self.assertFalse(result["readability_adjustment"]["applied"])

    def test_duckai_readability_severe_requires_named_unreadable_key_text(self):
        factors = self.factors()
        factors["readability"].update(
            severity="severe",
            evidence=("Affected text: emergency phone number; "
                      "Impact: this key text is practically unreadable and blocks contact."),
        )

        result = normalize_and_score(factors, strict_readability_evidence=True)

        self.assertEqual(result["factors"]["readability"]["severity"], "severe")
        self.assertEqual(result["factor_points"]["readability"], 50)
        self.assertFalse(result["readability_adjustment"]["applied"])

    def test_mobile_navigation_probe_error_does_not_create_interaction_severity(self):
        factors = self.factors()
        factors["interactions"].update(severity="severe", evidence="Click timed out.")
        audit = {"mobile_navigation_audit": {
            "status": "inconclusive", "evidence": "The click probe timed out."
        }, "broken_images": {"status": "clear"}}

        normalized = enforce_script_audit_evidence(factors, audit)
        result = normalize_and_score(normalized)

        self.assertEqual(result["factors"]["interactions"]["state"], "not_applicable")
        self.assertEqual(result["factor_points"]["interactions"], 0)
        self.assertEqual((result["score"], result["verdict"]), (0, "pass"))

    def test_factor_source_is_canonicalized_to_its_evidence_type(self):
        factors = self.factors()
        factors["interactions"]["source"] = "screenshots"
        result = normalize_and_score(factors)
        self.assertFalse(result["errors"])
        self.assertEqual(result["factors"]["interactions"]["source"], "script_audit")
        self.assertEqual(result["factors"]["interactions"]["reported_source"], "screenshots")

    def test_visual_factors_accept_page_flow_as_supplementary_evidence(self):
        parsed = parse_factor_assessments(
            "Hero imagery: assessed (moderate) — The mid image follows the page scroll. "
            "Source=screenshots and page-flow measurements.",
            {},
        )
        self.assertEqual(parsed["hero_imagery"]["source"], "screenshots")
        self.assertIn("page scroll", parsed["hero_imagery"]["evidence"])
        parsed = parse_factor_assessments(
            "Layout and mobile use: assessed (minor) — Layout remains readable. "
            "Source=screenshots (all four views); supporting page-flow evidence=script_audit.",
            {},
        )
        self.assertEqual(parsed["layout_mobile"]["source"], "screenshots")

    def test_incomplete_script_checks_cannot_be_scored_as_clean(self):
        factors = self.factors()
        audit = {
            "broken_images": {"status": "partial"},
            "broken_links_and_interactions": {"status": "not_run"},
        }
        result = normalize_and_score(enforce_script_audit_evidence(factors, audit))
        self.assertEqual(result["verdict"], "uncertain")
        self.assertEqual(set(result["uncertain_factors"]), {"broken_images", "interactions"})

    def test_chatgpt_validator_returns_the_fixed_factor_score(self):
        self._assert_validator_uses_factor_score(validate_chatgpt_review)

    def _assert_validator_uses_factor_score(self, validator):
        screenshots = [
            {"viewport": "desktop", "view": "top", "filename": "desktop_top.jpg"},
            {"viewport": "desktop", "view": "mid", "filename": "desktop_mid.jpg"},
            {"viewport": "mobile", "view": "top", "filename": "mobile_top.jpg"},
            {"viewport": "mobile", "view": "mid", "filename": "mobile_mid.jpg"},
        ]
        factors = self.factors()
        factors["hero_imagery"]["severity"] = "minor"
        review = {
            "candidate_id": "candidate-1", "website_url": "https://example.com",
            "confidence": "high", "factor_assessments": factors,
            "desktop_top_observations": ["Desktop top checked"],
            "desktop_mid_observations": ["Desktop mid checked"],
            "mobile_top_observations": ["Mobile top checked"],
            "mobile_mid_observations": ["Mobile mid checked"],
            "desktop_observations": ["Desktop checked"],
            "mobile_observations": ["Mobile checked"],
            "major_issues": [], "moderate_issue_clusters": [], "severe_issue_clusters": [],
            "positive_signals": [], "recommended_redesign_focus": [], "limitations": [],
        }
        context = {
            "candidate_id": "candidate-1", "website_url": "https://example.com",
            "screenshots": screenshots,
            "capture_coverage": {
                "desktop": {"status": "mid_view_expected", "vertical_scroll_range_px": 900},
                "mobile": {"status": "mid_view_expected", "vertical_scroll_range_px": 1200},
            },
            "upload_images": [
                {"filename": "desktop_top.jpg", "covers": ["desktop_top.jpg"]},
                {"filename": "desktop_review_sheet.jpg", "covers": ["desktop_mid.jpg"]},
                {"filename": "mobile_review_sheet.jpg", "covers": ["mobile_top.jpg", "mobile_mid.jpg"]},
            ],
            "script_audit": {
                "hero_media": {"status": "present"},
                "broken_images": {"status": "clear"},
                "broken_links_and_interactions": {"status": "clear",
                    "interactions": {"status": "clear", "tested_count": 1, "findings": []}},
            },
        }
        uploaded = [{"filename": item["filename"], "status": "uploaded"}
                    for item in context["upload_images"]]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            response_path = root / "response.json"
            metadata_path = root / "metadata.json"
            context_path = root / "context.json"
            output_path = root / "result.json"
            response_path.write_text(json.dumps(review), encoding="utf-8")
            metadata_path.write_text(json.dumps({"image_attachments": uploaded}), encoding="utf-8")
            context_path.write_text(json.dumps(context), encoding="utf-8")
            args = ["validator", "--response", str(response_path), "--metadata", str(metadata_path),
                    "--context", str(context_path), "--output", str(output_path)]
            with patch("sys.argv", args), contextlib.redirect_stdout(io.StringIO()):
                result_code = validator()
            result = json.loads(output_path.read_text(encoding="utf-8"))
        self.assertEqual(result_code, 0, msg=result)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["review"]["visual_opportunity_score"], 5)
        self.assertEqual(result["review"]["visual_verdict"], "pass")

    def test_parse_fixed_labeled_factor_lines(self):
        text = "Hero imagery: moderate — no meaningful hero image; source=screenshots\n" \
               "Broken images: none — script audit reported zero failed images; source=script_audit"
        parsed = parse_factor_assessments(text, {})
        self.assertEqual(parsed["hero_imagery"]["severity"], "moderate")
        self.assertEqual(parsed["broken_images"]["source"], "script_audit")
        self.assertNotIn("source=", parsed["broken_images"]["evidence"])

    def test_parse_assessed_severity_without_parentheses(self):
        text = "\n".join((
            "Hero imagery: assessed none — The hero is clear; source=screenshots",
            "Image quality: assessed none — Images are sharp; source=screenshots",
            "Design freshness: assessed moderate — Dated lettering and graphics; source=screenshots",
            "Readability: assessed none — Text is readable; source=screenshots",
            "Layout and mobile use: assessed none — Layout fits; source=screenshots",
            "Broken images: assessed none — No broken image requests; source=script_audit",
            "Interactions: assessed none — Links work; source=script_audit",
        ))
        parsed = parse_factor_assessments(text, {})
        self.assertTrue(has_complete_response_scorecard(text))
        self.assertEqual(parsed["design_freshness"]["severity"], "moderate")
        self.assertEqual(parsed["hero_imagery"]["severity"], "none")

    def test_score_only_response_is_incomplete_until_all_factor_lines_exist(self):
        score_only = "Visual opportunity score: 62/100\nVerdict: medium"
        self.assertFalse(has_complete_response_scorecard(score_only))
        complete = "\n".join((
            "Hero imagery: assessed (minor) — text-only hero; source=screenshots",
            "Image quality: assessed (none) — photos are sharp; source=screenshots",
            "Design freshness: assessed (none) — visual language is cohesive; source=screenshots",
            "Readability: assessed (none) — heading is legible; source=screenshots",
            "Layout and mobile use: assessed (none) — controls fit the viewport; source=screenshots",
            "Broken images: assessed (none) — no failed images; source=script_audit",
            "Interactions: assessed (none) — controls responded; source=script_audit",
        ))
        self.assertTrue(has_complete_response_scorecard(complete))

    def test_flattened_factor_assessments_are_parsed_from_one_paragraph(self):
        flattened = (
            "Limitations: no script-audit evidence. Factor assessments: "
            "Hero imagery: assessed (minor) — text-only hero; source=screenshots "
            "Image quality: assessed (none) — photos are sharp; source=screenshots "
            "Design freshness: assessed (moderate) — dated typography and controls; source=screenshots "
            "Readability: assessed (moderate) — small dense text; source=screenshots "
            "Layout and mobile use: assessed (moderate) — tightly packed mobile layout; source=screenshots "
            "Broken images: uncertain — audit not provided; source=script_audit "
            "Interactions: uncertain — audit not provided; source=script_audit"
        )
        factors = parse_factor_assessments(flattened, {})
        self.assertEqual(set(factors), set(FACTORS))
        self.assertEqual(factors["readability"]["severity"], "moderate")
        self.assertTrue(has_complete_response_scorecard(flattened))
        partial_json = {"factor_assessments": {
            "hero_imagery": {"state": "assessed", "severity": "none", "evidence": "JSON value", "source": "screenshots"}
        }}
        merged = parse_factor_assessments(flattened, partial_json)
        self.assertEqual(len(merged), len(FACTORS))
        self.assertEqual(merged["hero_imagery"]["evidence"], "text-only hero")
        self.assertTrue(has_complete_response_scorecard(flattened, partial_json))

    def test_benchmark_splits_by_label_and_reports_misclassification(self):
        rows = [
            {"website": f"site-{i}.example", "decision": "High", "chatgpt_status": "passed",
             "chatgpt_verdict": "Pass", "chatgpt_score": 30,
             "duckai_status": "passed", "duckai_verdict": "High", "duckai_score": 80}
            for i in range(10)
        ]
        assign_stratified_split(rows)
        self.assertEqual(sum(row["benchmark_split"] == "holdout" for row in rows), 2)
        report = summarize(rows)
        metrics = report["providers"]["chatgpt"]["label_metrics"]["High"]
        self.assertEqual(metrics["false_negative"], 10)
        self.assertEqual(report["provider_score_agreement"]["within_10_points"], 0)

    def test_benchmark_excludes_legacy_scores_and_marks_factor_uncertainty(self):
        legacy = {"chatgpt_visual_review": {"status": "passed", "visual_opportunity_score": 30}}
        self.assertEqual(assessment_fields(legacy, "chatgpt")["chatgpt_status"], "not_assessed")
        self.assertEqual(assessment_fields(legacy, "chatgpt")["chatgpt_assessment_version"], "legacy_excluded")
        factor = {"chatgpt_visual_review": {
            "status": "passed", "visual_opportunity_score": None, "visual_verdict": "uncertain",
            "score_calibration": {"version": ASSESSMENT_VERSION}, "factor_assessments": {"hero_imagery": {"severity": "minor"}},
        }}
        fields = assessment_fields(factor, "chatgpt")
        self.assertEqual(fields["chatgpt_status"], "completed")
        self.assertEqual(fields["chatgpt_site_outcome"], "uncertain")
        self.assertEqual(fields["chatgpt_assessment_version"], ASSESSMENT_VERSION)
        self.assertEqual(fields["chatgpt_score"], None)


if __name__ == "__main__":
    unittest.main()
