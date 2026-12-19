import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tools.prepare_shared_provider_evidence import prepare_upload_set


class SharedProviderEvidenceTests(unittest.TestCase):
    def test_provider_workflow_allowlists_accept_the_combined_scroll_sheet(self):
        workflow = Path(__file__).parents[1] / ".github/workflows/chatgpt-visual-review-batch.yml"
        text = workflow.read_text(encoding="utf-8")
        self.assertEqual(text.count("mobile_review_sheet.jpg|combined_scroll_views.jpg)"), 2)

    def test_three_uploads_keep_both_top_views_standalone_and_cover_every_capture(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            review_dir = Path(temp_dir)
            screenshots = []
            for viewport in ("desktop", "mobile"):
                for view in ("top", "mid", "lower", "bottom"):
                    filename = f"{viewport}_{view}.jpg"
                    Image.new("RGB", (900, 600), "white").save(review_dir / filename)
                    screenshots.append({"viewport": viewport, "view": view, "filename": filename})
            (review_dir / "candidate-context.json").write_text(
                json.dumps({"screenshots": screenshots}), encoding="utf-8"
            )
            (review_dir / "instructions.txt").write_text("rubric", encoding="utf-8")
            (review_dir / "prompt.txt").write_text("prompt", encoding="utf-8")
            (review_dir / "input-manifest.json").write_text("{}", encoding="utf-8")

            uploads = prepare_upload_set(review_dir)
            covered = [name for item in uploads for name in item["covers"]]

            self.assertEqual(len(uploads), 3)
            self.assertEqual(set(covered), {item["filename"] for item in screenshots})
            self.assertEqual(len(covered), len(set(covered)))
            self.assertTrue((review_dir / "desktop_review_sheet.jpg").is_file())
            self.assertTrue((review_dir / "mobile_review_sheet.jpg").is_file())
            self.assertTrue((review_dir / "combined_scroll_views.jpg").is_file())
            self.assertEqual(uploads[0]["filename"], "desktop_top.jpg")
            self.assertEqual(uploads[1]["filename"], "mobile_top.jpg")
            self.assertEqual(uploads[2]["filename"], "combined_scroll_views.jpg")
            context = json.loads((review_dir / "candidate-context.json").read_text(encoding="utf-8"))
            self.assertEqual(context["upload_images"], uploads)

    def test_short_page_omits_missing_mid_views_without_inventing_them(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            review_dir = Path(temp_dir)
            screenshots = []
            for viewport in ("desktop", "mobile"):
                filename = f"{viewport}_top.jpg"
                Image.new("RGB", (900, 600), "white").save(review_dir / filename)
                screenshots.append({"viewport": viewport, "view": "top", "filename": filename})
            (review_dir / "candidate-context.json").write_text(
                json.dumps({"screenshots": screenshots}), encoding="utf-8"
            )
            (review_dir / "instructions.txt").write_text("rubric", encoding="utf-8")
            (review_dir / "prompt.txt").write_text("prompt", encoding="utf-8")

            uploads = prepare_upload_set(review_dir)
            covered = [name for item in uploads for name in item["covers"]]

            self.assertEqual(set(covered), {item["filename"] for item in screenshots})
            self.assertEqual(len(uploads), 2)


if __name__ == "__main__":
    unittest.main()
