import unittest

from nested_navigation_diagnostic import compare_ocr_dom


class NavigationOcrDomComparisonTests(unittest.TestCase):
    def test_matching_labels_are_reported(self):
        ocr = {"words": [{"text": "Services"}, {"text": "About"}, {"text": "Us"}]}
        result = compare_ocr_dom(ocr, ["Services", "About Us"])
        self.assertEqual(result["matching_dom_labels"], ["Services", "About Us"])
        self.assertEqual(result["dom_only_labels"], [])

    def test_dom_only_and_ocr_only_are_separated(self):
        ocr = {"words": [{"text": "Contact"}, {"text": "Unexpected"}]}
        result = compare_ocr_dom(ocr, ["Services", "Contact"])
        self.assertEqual(result["matching_dom_labels"], ["Contact"])
        self.assertEqual(result["dom_only_labels"], ["Services"])
        self.assertIn("unexpected", result["ocr_only_tokens"])

    def test_empty_evidence_is_inconclusive(self):
        result = compare_ocr_dom({"words": []}, [])
        self.assertEqual(result["status"], "inconclusive")


if __name__ == "__main__":
    unittest.main()
