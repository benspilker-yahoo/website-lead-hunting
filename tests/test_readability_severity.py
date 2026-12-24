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

    def test_duplicate_footer_views_do_not_count_as_recurring_prominent_sections(self):
        answers = self.answers()
        answers["recurring_readability_problem"] = "yes"
        evidence = {"recurring_readability_problem":
                    "Affected sections: footer; legal links; desktop and mobile footer crops show the same text. Impact: localized."}
        self.assertEqual(classify_readability_severity(answers, evidence), "minor")

    def test_two_distinct_prominent_sections_are_moderate(self):
        answers = self.answers()
        answers["recurring_readability_problem"] = "yes"
        evidence = {"recurring_readability_problem":
                    "Affected sections: hero; services; Impact: repeated contrast problems slow reading."}
        self.assertEqual(classify_readability_severity(answers, evidence), "moderate")

    def test_one_material_prominent_section_is_moderate(self):
        answers = self.answers()
        answers["prominent_content_readability_problem"] = "yes"
        evidence = {"prominent_content_readability_problem":
                    "Affected section: main_contact; Impact: key phone and inquiry instructions are difficult to read."}
        self.assertEqual(classify_readability_severity(answers, evidence), "moderate")

    def test_severe_requires_primary_content_and_impact_tags(self):
        answers = self.answers()
        answers["primary_content_substantially_unreadable"] = "yes"
        evidence = {"primary_content_substantially_unreadable":
                    "Primary content: main heading and service description. Impact: users cannot understand the main offer."}
        self.assertEqual(classify_readability_severity(answers, evidence), "severe")

    def test_unscoped_primary_claim_does_not_escalate_to_severe(self):
        answers = self.answers()
        answers["primary_content_substantially_unreadable"] = "yes"
        evidence = {"primary_content_substantially_unreadable": "Some text is hard to read."}
        self.assertEqual(classify_readability_severity(answers, evidence), "minor")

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
