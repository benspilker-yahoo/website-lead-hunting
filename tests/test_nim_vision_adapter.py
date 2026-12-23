import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nim_text_evidence_adapter as adapter


class VisionPayloadTests(unittest.TestCase):
    def test_all_twelve_views_are_attached_in_production_order(self):
        names = adapter.NIM_VIEW_ORDER
        state = {"screenshots": {name: f"ref-{index}" for index, name in enumerate(names)}}
        assets = {f"ref-{index}": {"data_base64": f"encoded-{index}"}
                  for index, name in enumerate(names)}
        content, included = adapter._vision_content("inspect this site", state, assets)
        self.assertEqual(included, list(names))
        images = [item for item in content if item.get("type") == "image_url"]
        self.assertEqual(len(images), 12)
        self.assertEqual(images[0]["image_url"]["url"], "data:image/jpeg;base64,encoded-0")
        self.assertEqual(images[-1]["image_url"]["url"], "data:image/jpeg;base64,encoded-11")

    def test_missing_image_bytes_fail_closed(self):
        state = {"screenshots": {"desktop_top": "missing-ref"}}
        with self.assertRaisesRegex(ValueError, "missing screenshot bytes"):
            adapter._vision_content("inspect", state, {})

    def test_missing_views_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "no screenshot views"):
            adapter._vision_content("inspect", {"screenshots": {}}, {})


if __name__ == "__main__":
    unittest.main()
