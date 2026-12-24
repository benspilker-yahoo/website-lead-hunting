import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from interaction_functional_audit import safe_same_origin_target, safe_disclosure_control, safe_anchor_click_candidate


class FunctionalInteractionSafetyTests(unittest.TestCase):
    def test_only_same_origin_http_targets_are_probed(self):
        base = "https://example.com/"
        self.assertEqual(safe_same_origin_target(base, "/contact"), "https://example.com/contact")
        self.assertIsNone(safe_same_origin_target(base, "https://example.org/"))
        self.assertIsNone(safe_same_origin_target(base, "javascript:;"))
        self.assertIsNone(safe_same_origin_target(base, "mailto:test@example.com"))

    def test_anchor_clicks_are_limited_to_low_risk_same_origin_navigation(self):
        base = "https://example.com/"
        self.assertEqual(safe_anchor_click_candidate({"tag":"a","href":"/services","name":"Services"}, base), "https://example.com/services")
        self.assertIsNone(safe_anchor_click_candidate({"tag":"a","href":"https://example.org/","name":"External"}, base))
        self.assertIsNone(safe_anchor_click_candidate({"tag":"a","href":"/checkout","name":"Checkout"}, base))
        self.assertIsNone(safe_anchor_click_candidate({"tag":"a","href":"/download","name":"Brochure","download":True}, base))
        self.assertIsNone(safe_anchor_click_candidate({"tag":"button","href":"/services","name":"Services"}, base))

    def test_only_reversible_disclosures_are_activated(self):
        self.assertTrue(safe_disclosure_control("button", None, False, "button", "false", "menu", "Menu"))
        self.assertTrue(safe_disclosure_control("summary", None, False, None, None, None, "Details"))
        self.assertFalse(safe_disclosure_control("button", None, True, "button", "false", "menu", "Menu"))
        self.assertFalse(safe_disclosure_control("button", None, False, "submit", "false", "menu", "Submit"))
        self.assertFalse(safe_disclosure_control("button", None, False, "button", "false", "menu", "Delete account"))


if __name__ == "__main__":
    unittest.main()
