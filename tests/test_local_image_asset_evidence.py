import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from local_image_asset_evidence import collect_local_image_asset_evidence, _fetch_image


def png_bytes():
    image = Image.new("RGB", (320, 180), (80, 120, 160))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class LocalImageAssetEvidenceTests(unittest.TestCase):
    def dom(self):
        return {
            "desktop": {"images": [
                {"src": "https://cdn.example.test/photo.png?size=large", "alt": "service photo",
                 "naturalWidth": 320, "naturalHeight": 180,
                 "rendered": {"width": 640, "height": 360}},
                {"src": "https://cdn.example.test/photo.png?size=large", "alt": "same photo",
                 "naturalWidth": 320, "naturalHeight": 180,
                 "rendered": {"width": 320, "height": 180}},
            ]},
            "mobile": {"images": [
                {"src": "https://cdn.example.test/copy.png", "alt": "mobile duplicate",
                 "naturalWidth": 320, "naturalHeight": 180,
                 "rendered": {"width": 300, "height": 169}},
            ]},
        }

    @patch("local_image_asset_evidence._public_url", side_effect=lambda value: value)
    @patch("local_image_asset_evidence._fetch_image")
    def test_fetches_full_asset_deduplicates_content_and_records_upscale(self, fetch, public_url):
        payload = png_bytes()
        fetch.return_value = (payload, "image/png", "https://cdn.example.test/photo.png")
        with tempfile.TemporaryDirectory() as temp:
            result = collect_local_image_asset_evidence(
                self.dom(), Path(temp) / "assets", "Example Services", "Indianapolis",
                captioner=lambda image: "a technician repairing equipment")
            self.assertEqual(result["unique_asset_count"], 1)
            self.assertEqual(result["duplicate_content_count"], 1)
            asset = result["assets"][0]
            self.assertEqual(asset["natural_dimensions_px"], {"width": 320, "height": 180})
            self.assertEqual(asset["file_dimensions_px"], {"width": 320, "height": 180})
            self.assertEqual(asset["dimension_reconciliation"]["authoritative_source"], "decoded_downloaded_file")
            self.assertFalse(asset["dimension_reconciliation"]["dom_dimension_discrepancy"])
            self.assertEqual(asset["upscale_ratio"]["width"], 2.0)
            self.assertEqual(asset["semantic_subject_evidence"]["caption_status"], "complete")
            self.assertEqual(result["captioner"]["image_bytes_sent_to_nim"], False)
            self.assertTrue((Path(temp) / asset["local_file"]).is_file())

    @patch("local_image_asset_evidence._public_url", side_effect=lambda value: value)
    @patch("local_image_asset_evidence._fetch_image")
    def test_logo_assets_are_retained_and_explicitly_classified(self, fetch, public_url):
        fetch.return_value = (png_bytes(), "image/png", "https://cdn.example.test/logo.png")
        dom = {"desktop": {"images": [
            {"src": "https://cdn.example.test/logo.png", "alt": "Company logo",
             "naturalWidth": 320, "naturalHeight": 180,
             "rendered": {"width": 180, "height": 100}}
        ]}}
        with tempfile.TemporaryDirectory() as temp:
            result = collect_local_image_asset_evidence(
                dom, Path(temp) / "assets", captioner=lambda image: "company logo")
            self.assertEqual(result["candidate_count"], 1)
            self.assertEqual(result["unique_asset_count"], 1)
            self.assertEqual(result["assets"][0]["asset_role"], "logo_or_branding")

    @patch("local_image_asset_evidence._public_url", side_effect=lambda value: value)
    @patch("local_image_asset_evidence._fetch_image")
    def test_css_background_images_are_included_in_inventory(self, fetch, public_url):
        fetch.return_value = (png_bytes(), "image/png", "https://cdn.example.test/hero.png")
        dom = {"desktop": {"css_background_images": [
            {"url": "https://cdn.example.test/hero.png",
             "box": {"x": 0, "y": 0, "width": 1440, "height": 500}}
        ]}}
        with tempfile.TemporaryDirectory() as temp:
            result = collect_local_image_asset_evidence(
                dom, Path(temp) / "assets", captioner=lambda image: "service truck")
            self.assertEqual(result["candidate_count"], 1)
            self.assertEqual(result["unique_asset_count"], 1)
            self.assertEqual(result["assets"][0]["source_kind"], "css_background")
            self.assertEqual(result["assets"][0]["asset_role"], "background_image")

    @patch("local_image_asset_evidence._public_url", side_effect=lambda value: value)
    @patch("local_image_asset_evidence._fetch_image")
    def test_retrieval_failure_is_an_evidence_gap_not_a_clean_result(self, fetch, public_url):
        fetch.side_effect = TimeoutError("test timeout")
        with tempfile.TemporaryDirectory() as temp:
            result = collect_local_image_asset_evidence(
                self.dom(), Path(temp) / "assets", captioner=lambda image: "photo")
            self.assertEqual(result["unique_asset_count"], 0)
            self.assertEqual(result["status"], "no_assets_retrieved")
            self.assertGreater(result["retrieval_error_count"], 0)

    @patch("local_image_asset_evidence._public_url", side_effect=lambda value: value)
    @patch("local_image_asset_evidence._fetch_image")
    def test_downloaded_dimensions_override_stale_dom_dimensions(self, fetch, public_url):
        fetch.return_value = (png_bytes(), "image/png", "https://cdn.example.test/photo.png")
        dom = {"desktop": {"images": [
            {"src": "https://cdn.example.test/photo.png", "alt": "service photo",
             "naturalWidth": 12, "naturalHeight": 8,
             "rendered": {"width": 640, "height": 360}}
        ]}}
        with tempfile.TemporaryDirectory() as temp:
            result = collect_local_image_asset_evidence(
                dom, Path(temp) / "assets", captioner=lambda image: "service truck")
        asset = result["assets"][0]
        self.assertEqual(asset["natural_dimensions_px"], {"width": 320, "height": 180})
        self.assertEqual(asset["dom_natural_dimensions_px"], {"width": 12, "height": 8})
        self.assertTrue(asset["dimension_reconciliation"]["dom_dimension_discrepancy"])

    def test_transient_http_500_is_retried_but_successful_image_is_returned(self):
        from urllib.error import HTTPError
        from unittest.mock import Mock

        class Response:
            headers = {"Content-Type": "image/png"}
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def geturl(self): return "https://cdn.example.test/photo.png"
            def read(self, limit): return png_bytes()

        opener = Mock()
        opener.open.side_effect = [
            HTTPError("https://cdn.example.test/photo.png", 500, "server error", {}, io.BytesIO()),
            Response(),
        ]
        with patch("local_image_asset_evidence._public_url", side_effect=lambda value: value), patch("local_image_asset_evidence.urllib.request.build_opener", return_value=opener), patch("local_image_asset_evidence.time.sleep"):
            payload, content_type, final_url = _fetch_image("https://cdn.example.test/photo.png")
        self.assertEqual(content_type, "image/png")
        self.assertEqual(final_url, "https://cdn.example.test/photo.png")
        self.assertTrue(payload)
        self.assertEqual(opener.open.call_count, 2)

    @patch("local_image_asset_evidence._public_url", side_effect=lambda value: value)
    @patch("local_image_asset_evidence._fetch_image")
    def test_semantic_and_aesthetic_paths_are_separate(self, fetch, public_url):
        fetch.return_value = (png_bytes(), "image/png", "https://cdn.example.test/photo.png")
        with tempfile.TemporaryDirectory() as temp:
            result = collect_local_image_asset_evidence(
                self.dom(), Path(temp) / "assets", "Roofing contractor",
                captioner=lambda image: "a house with a roof")
            asset = result["assets"][0]
            self.assertIn("caption", asset["semantic_subject_evidence"])
            self.assertEqual(asset["aesthetic_screening"]["status"], "descriptive_metrics_only")
            self.assertIn("do not establish aesthetic quality",
                          asset["aesthetic_screening"]["note"])


if __name__ == "__main__":
    unittest.main()
