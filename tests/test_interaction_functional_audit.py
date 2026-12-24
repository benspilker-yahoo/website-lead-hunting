import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from interaction_functional_audit import (safe_same_origin_target, safe_disclosure_control,
    safe_anchor_click_candidate, summarize_functional_interaction_evidence)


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

    def test_outcomes_distinguish_verified_failure_from_inconclusive_timeout(self):
        audit = {"viewports": [
            {"viewport": {"name": "desktop"}, "control_inventory_count": 12,
             "same_origin_click_tests": [
                 {"name": "Services", "status": "click_navigation_verified"},
                 {"name": "Contact", "status": "click_did_not_reach_expected_destination"},
                 {"name": "Gallery", "status": "inconclusive_timeout", "error_type": "TimeoutError"},
                 {"name": "About", "status": "inconclusive_error", "error_type": "Error"},
             ],
             "disclosure_toggle_tests": [
                 {"name": "Menu", "status": "state_changed", "restored": True},
                 {"name": "FAQ", "status": "no_observed_state_change", "restored": False},
             ]},
        ]}
        result = summarize_functional_interaction_evidence(audit)
        self.assertEqual(result["verified_success_count"], 2)
        self.assertEqual(result["verified_failure_count"], 2)
        self.assertEqual(result["inconclusive_timeout_count"], 1)
        self.assertEqual(result["inconclusive_count"], 1)
        self.assertFalse(result["factor_severity_assigned"])

    def test_only_reversible_disclosures_are_activated(self):
        self.assertTrue(safe_disclosure_control("button", None, False, "button", "false", "menu", "Menu"))
        self.assertTrue(safe_disclosure_control("summary", None, False, None, None, None, "Details"))
        self.assertFalse(safe_disclosure_control("button", None, True, "button", "false", "menu", "Menu"))
        self.assertFalse(safe_disclosure_control("button", None, False, "submit", "false", "menu", "Submit"))
        self.assertFalse(safe_disclosure_control("button", None, False, "button", "false", "menu", "Delete account"))


if __name__ == "__main__":
    unittest.main()
