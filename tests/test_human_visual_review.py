import unittest

from human_visual_review import build_human_visual_review_template


class HumanVisualReviewTemplateTests(unittest.TestCase):
    def test_builds_review_rows_without_assigning_scores(self):
        packet = {
            "hero_visual_evidence": {"images": [
                {"viewport": "desktop", "capture_status": "complete", "crop_file": "hero.jpg",
                 "box": {"width": 1440, "height": 800}, "captions": [{"caption": "stone patio"}]},
            ]},
            "image_quality": {"assets": [
                {"evidence_id": "image_quality:a", "asset_id": "a", "review_eligible": True,
                 "local_file": "a.jpg", "technical_quality_screening": {"sharpness": 100}},
                {"evidence_id": "image_quality:b", "asset_id": "b", "review_eligible": False},
            ]},
            "design_freshness": {"dimensions": {
                "typography": {"observations": [
                    {"evidence_id": "design:typography:desktop:1", "viewport": "desktop",
                     "finding": "font_sample", "measurements": {"font_size": 16}},
                ]},
            }},
        }
        interactions = {"summary": {"same_origin_click_test_count": 3}, "viewports": [
            {"viewport": {"name": "desktop"}, "same_origin_click_tests": [
                {"name": "Contact", "href": "/contact", "status": "inconclusive_timeout",
                 "attempt_count": 3, "attempt_history": [{"attempt": 1}, {"attempt": 2}, {"attempt": 3}]},
            ]},
        ]}
        result = build_human_visual_review_template(packet, interactions)
        self.assertEqual(result["hero_imagery"]["review_count"], 2)
        self.assertEqual(result["hero_imagery"]["items"][0]["review"]["decision"]["visibility"], "unknown")
        self.assertEqual(result["image_quality"]["eligible_asset_count"], 1)
        self.assertEqual(result["design_freshness"]["dimension_observation_count"], 1)
        self.assertEqual(result["interactions"]["unresolved_count"], 1)
        self.assertEqual(result["interactions"]["unresolved_checks"][0]["attempt_count"], 3)
        self.assertTrue(all(item["severity"] is None for item in result["factor_decisions"].values()))
        self.assertFalse(result["scoring"]["score_assigned"])
        self.assertFalse(result["scoring"]["score_eligibility_changed"])

    def test_missing_hero_stays_an_explicit_review_gap(self):
        result = build_human_visual_review_template({}, {})
        self.assertEqual(result["hero_imagery"]["items"][0]["status"], "missing_capture")
        self.assertIsNone(result["hero_imagery"]["items"][0]["crop_file"])


if __name__ == "__main__":
    unittest.main()
