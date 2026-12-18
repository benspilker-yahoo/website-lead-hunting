import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from duckai_file_playwright_anonymous_ci import (
    DUCKAI_MAX_MESSAGE_CHARS,
    build_duckai_assessment_messages,
)


class DuckAICuePromptTests(unittest.TestCase):
    def test_nim_cues_are_deduplicated_inside_the_bounded_rubric_message(self):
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
        self.assertIn("Dated patterns:", rubric)
        self.assertIn("Major areas: <named areas>; Impact:", rubric)
        self.assertIn("bottom-detail views", rubric)
        self.assertIn("opened-menu", rubric)
        self.assertIn("scroll-sequence jumps", rubric)
        self.assertIn("Floating accessibility/chat controls covering headline or CTA text are real obstructions", rubric)
        self.assertIn("flat-color text banner is not an image-led hero", rubric)
        self.assertIn("Several independent moderate factors can correctly reach High", messages[-1][1])
        self.assertIn("material obstacle to a key task", messages[-1][1])
        self.assertNotIn("NIM v9 inspired cue checklist", rubric)
        self.assertTrue(all(len(message) <= DUCKAI_MAX_MESSAGE_CHARS for _, message in messages))
        self.assertIn("Desktop top observations", messages[-1][1])


if __name__ == "__main__":
    unittest.main()
