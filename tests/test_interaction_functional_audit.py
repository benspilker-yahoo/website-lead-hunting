import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from interaction_functional_audit import safe_same_origin_target, safe_disclosure_control


class FunctionalInteractionSafetyTests(unittest.TestCase):
    def test_only_same_origin_http_targets_are_probed(self):
        base = "https://example.test/"
        self.assertEqual(safe_same_origin_target(base, "/contact"), "https://example.test/contact")
        self.assertIsNone(safe_same_origin_target(base, "https://external.test/"))
        self.assertIsNone(safe_same_origin_target(base, "javascript:;"))
        self.assertIsNone(safe_same_origin_target(base, "mailto:test@example.test"))

    def test_only_reversible_disclosures_are_activated(self):
        self.assertTrue(safe_disclosure_control("button", None, False, "button", "false", "menu", "Menu"))
        self.assertTrue(safe_disclosure_control("summary", None, False, None, None, None, "Details"))
        self.assertFalse(safe_disclosure_control("button", None, True, "button", "false", "menu", "Menu"))
        self.assertFalse(safe_disclosure_control("button", None, False, "submit", "false", "menu", "Submit"))
        self.assertFalse(safe_disclosure_control("button", None, False, "button", "false", "menu", "Delete account"))


if __name__ == "__main__":
    unittest.main()
