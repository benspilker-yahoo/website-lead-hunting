import unittest

from nested_navigation_diagnostic import compare_ocr_dom, classify_observation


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
        self.assertEqual(compare_ocr_dom({"words": []}, [])["status"], "inconclusive")


class SubmenuEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.before = {"related": True, "visible": False, "labels": []}
        self.after = {"related": True, "visible": True,
                      "labels": ["Residential", "Commercial"], "key": "id:services-panel"}

    def test_destination_url_change_is_rejected(self):
        result = classify_observation("https://site.test/", "https://site.test/about",
            "NAV#main", "NAV#main", self.before, self.after, set())
        self.assertEqual(result["status"], "rejected_navigation")

    def test_unrelated_page_content_does_not_count_as_expansion(self):
        unrelated = {"related": True, "visible": False, "labels": []}
        result = classify_observation("https://site.test/", "https://site.test/",
            "NAV#main", "NAV#main", self.before, unrelated, set())
        self.assertEqual(result["status"], "inconclusive")

    def test_control_must_resolve_to_associated_panel(self):
        unrelated = dict(self.after, related=False)
        result = classify_observation("https://site.test/", "https://site.test/",
            "NAV#main", "NAV#main", self.before, unrelated, set())
        self.assertEqual(result["status"], "inconclusive")

    def test_newly_visible_panel_labels_confirm_expansion(self):
        seen = set()
        result = classify_observation("https://site.test/", "https://site.test/",
            "NAV#main", "NAV#main", self.before, self.after, seen)
        self.assertEqual(result["status"], "expanded")
        self.assertEqual(result["newly_visible_panel_labels"], ["Commercial", "Residential"])

    def test_repeated_panel_is_deduplicated(self):
        seen = {"id:services-panel"}
        result = classify_observation("https://site.test/", "https://site.test/",
            "NAV#main", "NAV#main", self.before, self.after, seen)
        self.assertEqual(result["status"], "duplicate_panel_observation")


if __name__ == "__main__":
    unittest.main()
