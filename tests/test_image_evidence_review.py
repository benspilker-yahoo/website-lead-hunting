import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from image_evidence_review import build_image_evidence_review


class ImageEvidenceReviewTests(unittest.TestCase):
    def test_hero_is_reported_per_viewport_with_caption_consistency(self):
        hero = {"status": "captioned", "candidate_count": 2, "images": [
            {"viewport": "desktop", "capture_status": "complete", "kind": "css_background",
             "area_percent": 80, "box": {"x": 0, "y": 50, "width": 1440, "height": 800},
             "captions": [{"status": "complete", "caption": "a stone patio with a pool"}],
             "ocr": {"status": "complete", "text": "Outdoor living", "word_box_area_percent": 1.2}},
            {"viewport": "mobile", "capture_status": "complete", "kind": "img",
             "area_percent": 70, "captions": [{"status": "complete", "caption": "a stone patio with a pool"}],
             "ocr": {"status": "complete", "text": "", "word_box_area_percent": 0}},
        ]}
        result = build_image_evidence_review(hero, {"assets": []}, business_context={"service_terms":["stone patio","pool installation"]})
        self.assertEqual(result["hero_imagery"]["by_viewport"]["desktop"]["status"], "observed")
        self.assertEqual(result["hero_imagery"]["cross_viewport"]["desktop_mobile_caption_token_overlap"], 1.0)
        self.assertFalse(result["privacy"]["image_bytes_sent_to_nim"])
        self.assertFalse(result["scoring"]["factor_severities_assigned"])
        self.assertEqual(result["hero_imagery"]["by_viewport"]["desktop"]["service_relevance_evidence"]["state"], "service_context_alignment_detected")

    def test_dimension_mismatch_and_near_blank_are_review_flags_not_severities(self):
        asset = {"asset_id":"mismatch", "alt":"service photo",
                 "natural_dimensions_px":{"width":320,"height":180},
                 "file_dimensions_px":{"width":320,"height":180},
                 "dom_natural_dimensions_px":{"width":12,"height":8},
                 "dimension_reconciliation":{"dom_dimension_discrepancy":True},
                 "rendered_dimensions_px":{"width":640,"height":360},
                 "upscale_ratio":{"width":2.0,"height":2.0},
                 "technical_quality_screening":{
                     "laplacian_variance_sharpness_proxy":0.1,
                     "grayscale_standard_deviation":0.5,
                     "dominant_quantized_color_share":0.999}}
        result=build_image_evidence_review({}, {"assets":[asset]})
        reviewed=result["image_quality"]["assets"][0]
        self.assertIn("dom_vs_downloaded_file_dimensions_mismatch", reviewed["technical_review_flags"])
        self.assertIn("near_blank_or_placeholder_candidate", reviewed["technical_review_flags"])
        self.assertIsNone(reviewed["factor_severity"])
        self.assertEqual(reviewed["file_dimensions_px"], {"width":320,"height":180})

    def test_semantically_identified_logo_is_not_treated_as_portfolio_photography(self):
        asset = {"asset_id": "brand", "alt": "Company mark",
                 "natural_dimensions_px": {"width": 508, "height": 200},
                 "rendered_dimensions_px": {"width": 508, "height": 200},
                 "upscale_ratio": {"width": 1.0, "height": 1.0},
                 "technical_quality_screening": {"laplacian_variance_sharpness_proxy": 100},
                 "semantic_subject_evidence": {"caption": "the logo for the company"}}
        result = build_image_evidence_review({}, {"assets": [asset]})
        self.assertFalse(result["image_quality"]["assets"][0]["review_eligible"])
        self.assertEqual(result["image_quality"]["assets"][0]["role"], "utility_or_decorative_candidate")

    def test_service_icon_filename_is_excluded_from_content_photography(self):
        asset = {"asset_id":"service-icon", "alt":"Pavers",
                 "source_url":"https://example.test/images/icon_pavers.png",
                 "natural_dimensions_px":{"width":114,"height":114},
                 "rendered_dimensions_px":{"width":114,"height":114},
                 "upscale_ratio":{"width":1.0,"height":1.0},
                 "technical_quality_screening":{"laplacian_variance_sharpness_proxy":5000},
                 "semantic_subject_evidence":{"caption":"a red circle with a white paving pattern"}}
        result = build_image_evidence_review({}, {"assets":[asset]})
        row = result["image_quality"]["assets"][0]
        self.assertFalse(row["review_eligible"])
        self.assertEqual(row["role"], "utility_or_decorative_candidate")

    def test_slideshow_logo_filename_is_excluded_without_logo_alt_or_caption(self):
        asset = {"asset_id": "brand-file", "alt": "S.M.B. Creative Carpentry",
                 "source_url": "https://example.test/images/slideshow_logo.png",
                 "natural_dimensions_px": {"width": 508, "height": 200},
                 "rendered_dimensions_px": {"width": 107, "height": 38},
                 "upscale_ratio": {"width": 0.211, "height": 0.19},
                 "technical_quality_screening": {"laplacian_variance_sharpness_proxy": 100},
                 "semantic_subject_evidence": {"caption": "", "caption_status": "empty"}}
        result = build_image_evidence_review({}, {"assets": [asset]})
        row = result["image_quality"]["assets"][0]
        self.assertFalse(row["review_eligible"])
        self.assertEqual(row["role"], "utility_or_decorative_candidate")
        self.assertEqual(row["exclusion_reason"], "brand_or_utility_filename_or_semantics")

    def test_asset_evidence_readiness_keeps_aesthetics_separate(self):
        asset = {"asset_id": "photo", "alt": "patio",
                 "natural_dimensions_px": {"width": 800, "height": 600},
                 "rendered_dimensions_px": {"width": 800, "height": 600},
                 "upscale_ratio": {"width": 1.0, "height": 1.0},
                 "technical_quality_screening": {"laplacian_variance_sharpness_proxy": 100},
                 "semantic_subject_evidence": {"caption": "a stone patio", "caption_status": "complete"}}
        result = build_image_evidence_review({}, {"assets": [asset]})
        readiness = result["image_quality"]["assets"][0]["evidence_readiness"]
        self.assertEqual(readiness["technical"], "measured")
        self.assertEqual(readiness["semantic"], "caption_available")
        self.assertEqual(readiness["aesthetic"], "not_assessed_by_technical_proxies")
        self.assertEqual(result["image_quality"]["technical_evidence_ready_asset_count"], 1)

    def test_cover_cropping_is_not_mislabeled_as_geometric_distortion(self):
        asset = {"asset_id": "crop", "alt": "project photo",
                 "natural_dimensions_px": {"width": 400, "height": 200},
                 "rendered_dimensions_px": {"width": 300, "height": 300},
                 "upscale_ratio": {"width": 0.75, "height": 1.5},
                 "object_fit": "cover",
                 "technical_quality_screening": {"laplacian_variance_sharpness_proxy": 20}}
        result = build_image_evidence_review({}, {"assets": [asset]})
        criteria = result["image_quality"]["assets"][0]["technical_criteria"]
        self.assertEqual(criteria["aspect_ratio_assessment"], "cropping_expected_not_distortion")
        self.assertEqual(criteria["object_fit"], "cover")
        self.assertIsNone(result["image_quality"]["assets"][0]["factor_severity"])

    def test_image_quality_flags_are_descriptive_not_scored(self):
        asset = {"asset_id": "abc", "alt": "service photo", "local_file": "assets/a.jpg",
                 "natural_dimensions_px": {"width": 200, "height": 100},
                 "rendered_dimensions_px": {"width": 500, "height": 250},
                 "upscale_ratio": {"width": 2.5, "height": 2.5},
                 "technical_quality_screening": {"laplacian_variance_sharpness_proxy": 2.0},
                 "semantic_subject_evidence": {"caption": "a house"}}
        result = build_image_evidence_review({}, {"assets": [asset]})
        row = result["image_quality"]["assets"][0]
        self.assertIn("rendered_upscale_over_1_8x", row["technical_review_flags"])
        self.assertIsNone(row["factor_severity"])
        self.assertEqual(result["image_quality"]["assets"][0]["technical_criteria"]["source_resolution_state"], "large_upscale_over_1_80x")
        self.assertEqual(result["image_quality"]["technical_criteria_version"], "image-technical-screen-v1")
        self.assertIn("human_reference_validation", result["image_quality"]["calibration_status"])
        self.assertFalse(result["scoring"]["weights_or_thresholds_changed"])


if __name__ == "__main__":
    unittest.main()
