import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import interaction_behavior_audit as audit

class InteractionBehaviorAuditTests(unittest.TestCase):
    def test_contract_is_explicitly_non_activating(self):
        source = Path(audit.__file__).read_text(encoding="utf-8")
        self.assertIn('page.keyboard.press("Tab")', source)
        self.assertNotIn('locator.click(', source)
        self.assertNotIn('page.mouse.click(', source)
        self.assertIn('"behavioral_functionality": "unverified"', source)

    def test_accessibility_inventory_covers_names_targets_and_focus(self):
        source = Path(audit.__file__).read_text(encoding="utf-8")
        for token in ("accessible_name_present", "associated_label_count",
                      "target_below_44px", "focus_visible", "keyboard_focus_sequence"):
            self.assertIn(token, source)

    def test_two_viewports_are_audited(self):
        source = Path(audit.__file__).read_text(encoding="utf-8")
        self.assertIn('"desktop", 1440, 900', source)
        self.assertIn('"mobile", 390, 844', source)

if __name__ == "__main__":
    unittest.main()
