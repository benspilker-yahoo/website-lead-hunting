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

    def test_unseen_evidence_is_not_counted_as_clean(self):
        answers = {key: "not_visible" for group in v10.CUE_QUESTIONS.values() for key, _ in group}
        self.assertEqual(v10.freshness_severity(answers)[0], "none")
        self.assertTrue(all(value == "not_visible" for key, value in answers.items()
                            if key.startswith("overall_visual_age_")))


if __name__ == "__main__":
    unittest.main()
