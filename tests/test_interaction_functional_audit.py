import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from interaction_functional_audit import (safe_same_origin_target, safe_disclosure_control,
    safe_anchor_click_candidate, summarize_functional_interaction_evidence,
    validate_interaction_assessment)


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

    def test_legacy_menu_anchor_requires_disclosure_evidence_and_safe_label(self):
        self.assertTrue(safe_disclosure_control("a", None, False, None, None, "#submenu", "More services"))
        self.assertFalse(safe_disclosure_control("a", None, False, None, None, "/services", "Services"))
        self.assertFalse(safe_disclosure_control("a", None, False, None, None, "#delete", "Delete account"))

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

    def test_interaction_severity_guard_does_not_treat_timeout_as_failure_or_clean(self):
        timeouts = {"control_inventory_count": 10, "tested_outcome_count": 2,
                    "verified_success_count": 1, "verified_failure_count": 0,
                    "inconclusive_timeout_count": 1, "inconclusive_count": 0}
        result = validate_interaction_assessment({"choice": "none", "evidence": "One click worked."}, timeouts)
        self.assertEqual(result["choice"], "uncertain")
        self.assertIn("timeout", result["validation"]["reason"])

    def test_interaction_severity_guard_rejects_clean_result_when_click_failure_verified(self):
        outcomes = {"control_inventory_count": 10, "tested_outcome_count": 3,
                    "verified_success_count": 2, "verified_failure_count": 1,
                    "inconclusive_timeout_count": 0, "inconclusive_count": 0}
        result = validate_interaction_assessment({"choice": "none", "evidence": "Everything works."}, outcomes)
        self.assertEqual(result["choice"], "uncertain")
        self.assertIn("1 verified interaction failure", result["validation"]["reason"])

    def test_interaction_severity_guard_allows_none_only_for_fully_successful_sample(self):
        outcomes = {"control_inventory_count": 10, "tested_outcome_count": 3,
                    "verified_success_count": 3, "verified_failure_count": 0,
                    "inconclusive_timeout_count": 0, "inconclusive_count": 0}
        result = validate_interaction_assessment({"choice": "none", "evidence": "All tested links worked."}, outcomes)
        self.assertEqual(result["choice"], "none")
        self.assertEqual(result["validation"]["status"], "supported_by_observed_outcomes")

    def test_interaction_severity_guard_allows_not_applicable_only_without_controls(self):
        outcomes = {"control_inventory_count": 0, "tested_outcome_count": 0}
        result = validate_interaction_assessment({"choice": "uncertain", "evidence": "No interactions."}, outcomes)
        self.assertEqual(result["choice"], "not_applicable")

    def test_mobile_functional_audit_uses_mobile_emulation_and_touch(self):
        source = (Path(__file__).resolve().parents[1] / "tools" / "interaction_functional_audit.py").read_text(encoding="utf-8")
        self.assertIn('is_mobile=(viewport_name == "mobile")', source)
        self.assertIn('has_touch=(viewport_name == "mobile")', source)

    def test_anchor_navigation_verifies_url_without_waiting_for_full_page_load(self):
        source = (Path(__file__).resolve().parents[1] / "tools" / "interaction_functional_audit.py").read_text(encoding="utf-8")
        self.assertIn("anchor.click(position=click_position, timeout=8000, no_wait_after=True)", source)
        self.assertIn("anchor.scroll_into_view_if_needed(timeout=3000)", source)
        self.assertIn("document.elementFromPoint", source)
        self.assertIn("inconclusive_obstructed", source)
        self.assertIn("page.wait_for_url(reached_expected, timeout=5000, wait_until=\"domcontentloaded\")", source)
        self.assertIn('"inconclusive_timeout" if navigation_wait_timed_out', source)

    def test_audit_collects_at_least_ten_safe_clicks_and_retries_transient_page_5xx(self):
        source = (Path(__file__).resolve().parents[1] / "tools" / "interaction_functional_audit.py").read_text(encoding="utf-8")
        self.assertIn("if len(click_results) >= 12:", source)
        self.assertIn("for load_attempt in range(1, 4):", source)
        self.assertIn("initial.status < 500", source)

    def test_only_reversible_disclosures_are_activated(self):
        self.assertTrue(safe_disclosure_control("button", None, False, "button", "false", "menu", "Menu"))
        self.assertTrue(safe_disclosure_control("summary", None, False, None, None, None, "Details"))
        self.assertFalse(safe_disclosure_control("button", None, True, "button", "false", "menu", "Menu"))
        self.assertFalse(safe_disclosure_control("button", None, False, "submit", "false", "menu", "Submit"))
        self.assertFalse(safe_disclosure_control("button", None, False, "button", "false", "menu", "Delete account"))


    def test_anchor_click_audit_uses_bounded_timeout_retries_and_preserves_attempt_history(self):
        source = (Path(__file__).resolve().parents[1] / "tools" / "interaction_functional_audit.py").read_text(encoding="utf-8")
        self.assertIn("for attempt in range(1, 4):", source)
        self.assertIn('"attempt_count": len(attempt_history)', source)
        self.assertIn('"attempt_history": attempt_history', source)
        self.assertIn('if final_status in {"click_navigation_verified", "click_did_not_reach_expected_destination"}:', source)


if __name__ == "__main__":
    unittest.main()
