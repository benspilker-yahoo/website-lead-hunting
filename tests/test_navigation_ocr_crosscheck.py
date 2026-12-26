from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from nine_site_twelve_view_adapter import _crosscheck_mobile_navigation_ocr


class MobileNavigationOcrCrosscheckTests(unittest.TestCase):
    def test_expanded_submenu_ocr_is_compared_with_dom_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mobile-navigation").mkdir()
            Image.new("RGB", (390, 844), "white").save(
                root / "mobile-navigation" / "services.png"
            )
            fake = {
                "text": ["Services", "Pavers", "Hardscape", "Stone"],
                "conf": ["96", "91", "88", "87"],
                "block_num": [1, 1, 1, 1], "par_num": [1, 1, 1, 1],
                "line_num": [1, 2, 3, 4],
                "left": [10, 10, 10, 10], "top": [20, 70, 120, 170],
                "width": [80, 60, 75, 50], "height": [20, 20, 20, 20],
            }
            audit = {
                "viewport": {
                    "width": 390, "height": 844,
                    "visual_viewport": {"scale": 1, "offsetLeft": 0, "offsetTop": 0},
                },
                "submenu_states": [{
                    "label": "Services", "depth": 1, "parent_path": [],
                    "status": "expanded", "screenshot": "services.png",
                    "visible_navigation_labels": ["Services", "Pavers", "Hardscape", "Retaining Walls"],
                    "controlled_panel": {"bounds": {"x": 0, "y": 0, "width": 390, "height": 844}},
                }],
                "screenshots": [{"file": "services.png", "sha256": "fixture"}],
            }
            with patch("nine_site_twelve_view_adapter.pytesseract.image_to_data",
                       return_value=fake):
                result = _crosscheck_mobile_navigation_ocr(audit, root, "fingerprint-123")
            self.assertEqual(result["status"], "observed")
            self.assertEqual(result["capture_fingerprint"], "fingerprint-123")
            record = result["screenshots"][0]
            self.assertEqual(record["status"], "partial_match")
            classes = {x["label"]: x["classification"] for x in record["label_crosscheck"]}
            self.assertEqual(classes["Pavers"], "matching")
            self.assertEqual(classes["Retaining Walls"], "dom_only")
            self.assertEqual(record["ocr_mean_confidence"], 90.5)
            self.assertEqual(result["scoring_eligibility"], "diagnostic_only")

    def test_no_expanded_screenshot_is_reported_as_unavailable_not_negative(self):
        result = _crosscheck_mobile_navigation_ocr(
            {"submenu_states": [], "screenshots": []}, Path("."), "fp"
        )
        self.assertEqual(result["status"], "not_available")
        self.assertEqual(result["screenshots"], [])
        self.assertEqual(result["scoring_eligibility"], "diagnostic_only")


if __name__ == "__main__":
    unittest.main()
