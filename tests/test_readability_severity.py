import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from readability_severity import READABILITY_CUES, classify_readability_severity
from evidence_aware_scoring import apply_evidence_gates

class ReadabilitySeverityTests(unittest.TestCase):
    def answers(self, default="no"):
        return {key: default for key in READABILITY_CUES}

    def test_isolated_footer_contrast_is_minor_not_severe(self):
        answers = self.answers()
        answers["low_contrast_text"] = "yes"
        answers["bottom_dark_text_legibility"] = "yes"
        self.assertEqual(classify_readability_severity(answers), "minor")

    def test_recurring_prominent_sections_are_moderate(self):
        answers = self.answers()
        answers["low_contrast_text"] = "yes"
        answers["recurring_readability_problem"] = "yes"
        self.assertEqual(classify_readability_severity(answers), "moderate")

    def test_primary_content_substantially_unreadable_is_severe(self):
        answers = self.answers()
        answers["primary_content_substantially_unreadable"] = "yes"
        self.assertEqual(classify_readability_severity(answers), "severe")

    def test_unknown_only_evidence_remains_uncertain(self):
        answers = self.answers("not_visible")
        self.assertEqual(classify_readability_severity(answers), "uncertain")

    def test_observed_clean_evidence_can_be_none(self):
        self.assertEqual(classify_readability_severity(self.answers()), "none")

    def test_gate_reconciles_model_severity_to_scope_evidence(self):
        answers = self.answers()
        answers["low_contrast_text"] = "yes"
        replicate = {"replicate": 1, "cue_answers": answers,
                     "cue_evidence": {"low_contrast_text": "Footer policy links are low contrast."},
                     "factors": {"readability": {"state": "assessed", "severity": "severe",
                                                   "evidence": "Footer policy links are difficult to read."}}}
        apply_evidence_gates([replicate], {})
        self.assertEqual(replicate["factors"]["readability"]["severity"], "minor")
        self.assertEqual(replicate["factors"]["readability"]["evidence_gate"]["status"], "passed")

    def test_positive_readability_without_cue_evidence_is_withheld(self):
        answers = self.answers()
        answers["low_contrast_text"] = "yes"
        replicate = {"replicate": 1, "cue_answers": answers, "cue_evidence": {},
                     "factors": {"readability": {"state": "assessed", "severity": "minor",
                                                   "evidence": "Some text is hard to read."}}}
        apply_evidence_gates([replicate], {})
        self.assertEqual(replicate["factors"]["readability"]["state"], "uncertain")

if __name__ == "__main__":
    unittest.main()
