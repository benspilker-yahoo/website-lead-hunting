import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS_DIR))

from prepare_chatgpt_visual_review import content_aware_mid_position
from validate_visual_review_captures import validate


class VisualReviewMidPositionTests(unittest.TestCase):
    def test_fallback_meets_validator_minimum_for_available_scroll_ranges(self):
        for available, expected in ((0, 0), (100, 100), (150, 150), (200, 150), (400, 150)):
            with self.subTest(available_scroll_px=available):
                top, note = content_aware_mid_position({}, available, crop_height=1000)
                self.assertEqual(top, expected)
                self.assertIn("fallback viewport crop", note)

    def test_200px_page_fallback_passes_screenshot_coverage_validator(self):
        offset, _ = content_aware_mid_position({}, max_scroll=200, crop_height=1000)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            entries = []
            for viewport in ("desktop", "mobile"):
                top_path = root / f"{viewport}-top.png"
                mid_path = root / f"{viewport}-mid.png"
                Image.new("RGB", (4, 4), "black").save(top_path)
                Image.new("RGB", (4, 4), "white").save(mid_path)
                entries.extend([
                    {"viewport": viewport, "view": "top", "path": str(top_path)},
                    {"viewport": viewport, "view": "mid", "path": str(mid_path),
                     "source_top_px": offset, "scrollable_height_px": 200},
                ])
            manifest = root / "input-manifest.json"
            manifest.write_text(json.dumps({"images": entries}), encoding="utf-8")

            self.assertEqual(validate(manifest), [])


if __name__ == "__main__":
    unittest.main()
