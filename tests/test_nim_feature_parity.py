import unittest
from tools.nim_feature_parity import build_question_parity

class FeatureParityTests(unittest.TestCase):
    def setUp(self):
        self.questions={"readability":[("small_text","Is body text small?"),("contrast","Is contrast low?")]}
        self.candidate={"replicates":[
            {"cue_answers":{"small_text":"yes","contrast":"no"},"cue_evidence":{"small_text":"mobile_top","contrast":"desktop_top"}},
            {"cue_answers":{"small_text":"yes","contrast":"no"},"cue_evidence":{"small_text":"mobile_top","contrast":"desktop_top"}},
            {"cue_answers":{"small_text":"no","contrast":"no"},"cue_evidence":{"small_text":"mobile_top","contrast":"desktop_top"}}]}
        self.reference={"replicates":[
            {"cue_answers":{"small_text":"yes","contrast":"no"}},
            {"cue_answers":{"small_text":"yes","contrast":"no"}},
            {"cue_answers":{"small_text":"yes","contrast":"no"}}]}
    def test_majority_comparison(self):
        result=build_question_parity(self.candidate,self.questions,reference_report=self.reference)
        self.assertEqual(result["comparison_status"],"compared")
        self.assertEqual(result["agreement_percent"],100.0)
        self.assertEqual([x["candidate_majority"] for x in result["questions"]],["yes","no"])
    def test_no_reference_never_invents_agreement(self):
        result=build_question_parity(self.candidate,self.questions)
        self.assertEqual(result["comparison_status"],"awaiting_reference")
        self.assertIsNone(result["agreement_percent"])
        self.assertTrue(all(x["agreement"] is None for x in result["questions"]))

if __name__=="__main__": unittest.main()
