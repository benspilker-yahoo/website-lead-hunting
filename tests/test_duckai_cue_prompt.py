import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from duckai_file_playwright_anonymous_ci import (
    DUCKAI_MAX_MESSAGE_CHARS,
    build_duckai_assessment_messages,
)


class DuckAICuePromptTests(unittest.TestCase):
    def test_compact_v28_rubric_keeps_core_cues_without_score_anchors(self):
        context = {
            "candidate_id": "cal-001-example_com",
            "business_name": "Example",
            "website_url": "https://example.com/",
            "screenshots": ["desktop_top", "desktop_mid", "mobile_top", "mobile_mid"],
            "audit": {"responsive_navigation_audit": {"status": "clear"}},
        }

        messages = build_duckai_assessment_messages(context)

        rubric = messages[0][1]
        self.assertEqual(len(messages), 3)
        self.assertIn("ACK 1/3", rubric)
        self.assertIn("rubric v28", rubric)
        self.assertIn("freshness—dated typography", rubric)
        self.assertIn("same text block appearing in desktop and mobile views is one area", rubric)
        self.assertIn("Affected areas:", rubric)
        self.assertIn("horizontal overflow", rubric)
        self.assertIn("source-backed failed assets", rubric)
        self.assertIn("Python calculates points and bands", rubric)
        self.assertNotIn("0/5/25/50", rubric)
        self.assertNotIn("Dated patterns: <distinct families>", messages[-1][1])
        self.assertNotIn("Several independent moderate factors can correctly reach High", messages[-1][1])
        self.assertIn("no score, band, or overall verdict", messages[-1][1])
        self.assertNotIn("NIM v9 inspired cue checklist", rubric)
        self.assertTrue(all(len(message) <= DUCKAI_MAX_MESSAGE_CHARS for _, message in messages))
        self.assertIn("Desktop top observations", messages[-1][1])


if __name__ == "__main__":
    unittest.main()
