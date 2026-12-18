import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from duckai_file_playwright_anonymous_ci import (
    DUCKAI_MAX_MESSAGE_CHARS,
    build_duckai_assessment_messages,
)


class DuckAICuePromptTests(unittest.TestCase):
    def test_nim_cue_checklist_is_sent_as_a_bounded_acknowledged_message(self):
        context = {
            "candidate_id": "cal-001-example_com",
            "business_name": "Example",
            "website_url": "https://example.com/",
            "screenshots": ["desktop_top", "desktop_mid", "mobile_top", "mobile_mid"],
            "audit": {"responsive_navigation_audit": {"status": "clear"}},
        }

        messages = build_duckai_assessment_messages(context)

        self.assertEqual(messages[1][0], "NIM inspired cue checklist")
        self.assertIn("ACK 2/4", messages[1][1])
        self.assertIn("Dated patterns:", messages[1][1])
        self.assertIn("bottom-detail crops", messages[1][1])
        self.assertIn("opened-menu", messages[1][1])
        self.assertTrue(all(len(message) <= DUCKAI_MAX_MESSAGE_CHARS for _, message in messages))
        self.assertIn("Cue audit:", messages[-1][1])


if __name__ == "__main__":
    unittest.main()
