import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nim_hero_imagery_evidence as evidence
from nim_ocr_text_rubric_v1 import cue_factor_severities

class HeroEvidenceTests(unittest.TestCase):
    def test_caption_and_ocr_are_text_only_and_keep_view_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = Image.new("RGB", (1440, 900), "white")
            frame.paste(Image.new("RGB", (1000, 300), "#789abc"), (220, 102))
            frame.save(root / "desktop_top.jpg")
            packet = {"browser_dom_ground_truth": {"desktop": {
                "viewport": {"width": 1440, "height": 900},
                "images": [{"alt": "Business hero", "src": "https://example.test/hero.jpg",
                    "naturalWidth": 1000, "naturalHeight": 300,
                    "rendered": {"x": 220, "y": 102, "width": 1000, "height": 300}}]}}}
            calls = []
            def captioner(image):
                calls.append(image.size)
                return "a residential house with a garage door"
            result = evidence.collect_hero_visual_evidence(root, packet, "Garage Door Service", captioner)
            self.assertEqual(result["status"], "captioned")
            self.assertEqual(result["images"][0]["area_percent"], 23.15)
            self.assertEqual(result["images"][0]["captions"][0]["caption"], "a residential house with a garage door")
            self.assertFalse(result["captioner"]["image_bytes_sent_to_nim"])
            self.assertIn("garage door", result["text_evidence"])
            self.assertTrue((root / result["images"][0]["crop_file"]).is_file())
            self.assertEqual(len(calls), 3)

    def test_mobile_hero_uses_physical_capture_scale_and_active_slide(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = Image.new("RGB", (390, 844), "white")
            frame.paste(Image.new("RGB", (390, 268), "#789abc"), (0, 18))
            frame.save(root / "mobile_top.jpg")
            packet = {"browser_dom_ground_truth": {"mobile": {
                "viewport": {"width": 390, "height": 844},
                "layout_viewport": {"width": 1160, "height": 2511},
                "css_background_images": [
                    {"tag": "DIV", "className": "slideshow_bg",
                     "backgroundImage": 'url("https://example.test/slideshow_bg.png")',
                     "box": {"x": 0, "y": 53, "width": 1160, "height": 797}},
                    {"tag": "LI", "className": "cycle-slide cycle-slide-active",
                     "backgroundImage": 'url("https://example.test/slides_01.jpg")',
                     "box": {"x": 0, "y": 53, "width": 1160, "height": 797}},
                    {"tag": "DIV", "className": "below_fold",
                     "backgroundImage": 'url("https://example.test/below.jpg")',
                     "box": {"x": 0, "y": 1651, "width": 1160, "height": 1036}},
                ]}}}
            calls = []
            result = evidence.collect_hero_visual_evidence(
                root, packet, "Test Hardscape", lambda image: calls.append(image.size) or "a stone patio")
            mobile = next(x for x in result["images"] if x["viewport"] == "mobile")
            self.assertEqual(mobile["src"], "https://example.test/slides_01.jpg")
            self.assertEqual(mobile["box"], {"x": 0, "y": 18, "width": 390, "height": 268})
            self.assertEqual(mobile["capture_status"], "complete")
            self.assertEqual(mobile["rendered_crop_dimensions_px"], {"width": 390, "height": 268})
            self.assertAlmostEqual(mobile["area_percent"], 31.8, delta=1.0)
            self.assertIn((390, 268), calls)

    def test_focused_relevance_requires_exact_caption_from_canonical_collector_schema(self):
        packet = {
            "images": [
                {"viewport": "desktop", "captions": [
                    {"region": "whole", "caption": "a pool with a stone patio and stonework", "status": "complete"},
                    {"region": "left_panel", "caption": "a stone patio beside a pool", "status": "complete"},
                ]},
                {"viewport": "mobile", "captions": [
                    {"region": "whole", "caption": "an outdoor pool with a stone patio", "status": "complete"},
                ]},
            ]
        }
        self.assertTrue(evidence.has_quoted_caption_evidence(
            packet, 'The caption "a pool with a stone patio and stonework" matches the hardscape contractor services.'
        ))
        self.assertTrue(evidence.has_quoted_caption_evidence(
            packet, "an outdoor pool with a stone patio is relevant to this stonework contractor"
        ))
        self.assertFalse(evidence.has_quoted_caption_evidence(
            packet, "The images look relevant to the business."
        ))
        # Older evidence packets remain readable during transition.
        self.assertTrue(evidence.has_quoted_caption_evidence(
            {"images": [{"captions_by_region": [{"caption": "a stone patio"}]}]},
            "The caption a stone patio is relevant."
        ))

    def test_builds_assessable_hero_summary_from_desktop_mobile_local_evidence(self):
        visual = {"status": "captioned", "images": [
            {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
             "captions": [{"region": "whole", "caption": "a pool with a stone patio", "status": "complete"}]},
            {"viewport": "mobile", "capture_status": "complete", "caption_status": "complete",
             "captions": [{"region": "whole", "caption": "an outdoor pool with a stone patio", "status": "complete"}]},
        ]}
        review = {"hero_imagery": {"by_viewport": {
            "desktop": {"status": "observed", "ocr_status": "complete",
                        "rendered_area_percent_of_viewport": 79.7,
                        "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                       "matched_context_terms": ["stone"]}},
            "mobile": {"status": "observed", "ocr_status": "complete",
                       "rendered_area_percent_of_viewport": 32.35,
                       "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                      "matched_context_terms": ["stone", "outdoor"]}},
        }}}
        result = evidence.build_hero_factor_assessment(visual, review)
        self.assertEqual(result["status"], "assessed")
        self.assertEqual(result["severity"], "none")
        self.assertIn("a pool with a stone patio", result["evidence"])
        self.assertIn("an outdoor pool with a stone patio", result["evidence"])

    def test_hero_assessment_abstains_without_two_viewport_context_alignment(self):
        visual = {"status": "captioned", "images": [
            {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
             "captions": [{"region": "whole", "caption": "a pool with a stone patio", "status": "complete"}]},
        ]}
        result = evidence.build_hero_factor_assessment(visual, {"hero_imagery": {"by_viewport": {}}})
        self.assertEqual(result["status"], "insufficient")

    def test_landscape_hero_uses_overlapping_panel_captions(self):
        image = Image.new("RGB", (1440, 797), "white")
        regions = evidence._caption_regions(image)
        self.assertEqual([name for name, _ in regions],
                         ["whole", "left_panel", "right_panel"])
        self.assertEqual(regions[1][1].width, int(1440 * .62))
        self.assertEqual(regions[2][1].width, 1440 - int(1440 * .38))

    def test_missing_hero_media_is_explicit_not_a_caption_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = evidence.collect_hero_visual_evidence(Path(tmp), {"browser_dom_ground_truth": {}},
                "Test business", lambda image: "unused")
            self.assertEqual(result["status"], "no_hero_media_detected")
            self.assertEqual(result["candidate_count"], 0)

    def test_broken_hero_source_is_not_captioned_as_usable_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet = {"browser_dom_ground_truth": {"desktop": {
                "viewport": {"width": 1440, "height": 900},
                "images": [{"alt": "All Pro Septic", "src": "https://example.test/missing.jpg",
                    "naturalWidth": 0, "naturalHeight": 0,
                    "rendered": {"x": 100, "y": 100, "width": 500, "height": 250}}]}}}
            result = evidence.collect_hero_visual_evidence(
                Path(tmp), packet, "Example", lambda image: "must not be called")
            self.assertEqual(result["status"], "broken_hero_media")
            self.assertEqual(result["images"][0]["capture_status"], "source_not_loaded")
            self.assertEqual(result["images"][0]["caption_status"], "not_attempted_broken_source")
            self.assertEqual(len(result["broken_hero_media"]), 1)

    def test_hero_factor_severity_uses_new_evidence_cues(self):
        base = {"no_hero_image": "no", "generic_stock_photo": "no",
                "hero_promo_overlay": "no", "dated_nav_buttons": "no",
                "image_text_obstruction": "no", "hero_business_relevance_mismatch": "no",
                "hero_composition_fragmented": "no", "hero_embedded_text_dominant": "no"}
        self.assertEqual(cue_factor_severities(base)[0]["hero_imagery"], "none")
        one = dict(base, hero_composition_fragmented="yes")
        self.assertEqual(cue_factor_severities(one)[0]["hero_imagery"], "minor")
        two = dict(base, hero_business_relevance_mismatch="yes")
        self.assertEqual(cue_factor_severities(two)[0]["hero_imagery"], "moderate")
        three = dict(base, hero_composition_fragmented="yes", hero_embedded_text_dominant="yes",
                     generic_stock_photo="yes")
        self.assertEqual(cue_factor_severities(three)[0]["hero_imagery"], "severe")

if __name__ == "__main__":
    unittest.main()
