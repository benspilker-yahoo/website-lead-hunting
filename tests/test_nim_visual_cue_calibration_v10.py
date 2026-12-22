import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nim_visual_cue_calibration_v10 as v10


class ImageEnabledFreshnessRubricTests(unittest.TestCase):
    def test_one_supported_visual_cue_is_minor(self):
        answers = {key: "no" for group in v10.CUE_QUESTIONS.values() for key, _ in group}
        answers["overall_visual_age_desktop"] = "yes"
        self.assertEqual(v10.freshness_severity(answers)[0], "minor")

    def test_two_independent_desktop_cues_are_moderate(self):
        answers = {key: "no" for group in v10.CUE_QUESTIONS.values() for key, _ in group}
        answers["overall_visual_age_desktop"] = "yes"
        answers["legacy_typography_branding_desktop"] = "yes"
        self.assertEqual(v10.freshness_severity(answers)[1], "moderate")

    def test_three_cues_across_multiple_areas_are_severe(self):
        answers = {key: "no" for group in v10.CUE_QUESTIONS.values() for key, _ in group}
        answers["overall_visual_age_desktop"] = "yes"
        answers["legacy_typography_branding_desktop"] = "yes"
        answers["legacy_section_presentation_desktop"] = "yes"
        answers["multiple_areas_dated_desktop"] = "yes"
        self.assertEqual(v10.freshness_severity(answers)[1], "severe")

    def test_multi_area_corroboration_does_not_count_as_a_second_dated_cue(self):
        answers = {key: "no" for group in v10.CUE_QUESTIONS.values() for key, _ in group}
        answers["overall_visual_age_desktop"] = "yes"
        answers["multiple_areas_dated_desktop"] = "yes"
        self.assertEqual(v10.freshness_severity(answers)[1], "minor")

    def test_prompt_requires_visual_evidence_and_preserves_not_visible(self):
        prompt = v10.make_cue_prompt("Lawson Flooring", "https://lawsonflooringin.com/", "not available")
        self.assertIn("actual desktop and mobile screenshot images", prompt)
        self.assertIn("NOT_VISIBLE", prompt)
        self.assertIn("overall_visual_age_desktop", prompt)


if __name__ == "__main__":
    unittest.main()
