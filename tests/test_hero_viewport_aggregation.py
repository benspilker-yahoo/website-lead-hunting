import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from prepare_chatgpt_visual_review import summarize_hero_media_status


class HeroViewportAggregationTests(unittest.TestCase):
    def test_one_present_view_prevents_global_absence_floor(self):
        self.assertEqual(summarize_hero_media_status(["absent", "present"]), "present")

    def test_absence_requires_all_inspected_views_to_confirm_absence(self):
        self.assertEqual(summarize_hero_media_status(["absent", "absent"]), "absent")
        self.assertEqual(summarize_hero_media_status(["absent", "uncertain"]), "uncertain")


if __name__ == "__main__":
    unittest.main()
