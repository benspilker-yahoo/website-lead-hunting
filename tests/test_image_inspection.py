import unittest
from unittest.mock import patch
from PIL import Image
from tools.inspect_image_assets import technical_features, inspect_inventory

class ImageInspectionTests(unittest.TestCase):
    def test_technical_features_are_textual_and_measured(self):
        image=Image.new("RGB",(1200,600),(180,90,30))
        features=technical_features(image)
        self.assertEqual(features["width_px"],1200)
        self.assertEqual(features["height_px"],600)
        self.assertEqual(features["aspect_ratio"],2.0)
        self.assertIsInstance(features["mean_saturation"],float)
        self.assertGreater(features["mean_saturation"],0)
        self.assertLessEqual(features["mean_saturation"],255)
        self.assertNotIn("bytes",features)
    def test_inventory_emits_privacy_contract_without_downloading_when_empty(self):
        result=inspect_inventory({"source_url":"https://example.com","assets":[]})
        self.assertEqual(result["assets_inspected"],0)
        self.assertFalse(result["privacy"]["image_bytes_sent_to_nim"])
        self.assertEqual(result["visual_semantics_status"],"not_assessed")
if __name__=="__main__":unittest.main()
