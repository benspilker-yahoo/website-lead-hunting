import json, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from build_evidence_gap_matrix import build_matrix

class EvidenceGapMatrixTests(unittest.TestCase):
    def test_matrix_distinguishes_answer_coverage_from_reference_validation(self):
        parity={"questions":[{"factor_group":"interactions","cue_id":"non_functional_buttons",
          "candidate_answers":["no","no","no"],"candidate_evidence":["e1","e2","e3"],
          "evidence_capability":"needs_browser_interaction_audit","status":"awaiting_reference",
          "reference_answers":[]}],"candidate_answer_coverage_percent":100,
          "comparison_status":"awaiting_reference","compared_question_count":0}
        matrix=build_matrix(parity,{"views":{"desktop_top":{}}, "browser_dom_ground_truth":{}},
          {"site":"Example","website":"https://example.test"})
        row=matrix["questions"][0]
        self.assertEqual(matrix["question_count"],1)
        self.assertEqual(row["candidate_replicates_answered"],3)
        self.assertEqual(row["reference_status"],"awaiting_reference")
        self.assertIn("read-only",row["gap_recommendation"])
        self.assertIn("never auto-submit",row["gap_recommendation"])
        self.assertTrue(row["evidence_coverage_is_not_validation"])

    def test_semantic_vision_gap_is_not_claimed_as_solved(self):
        from build_evidence_gap_matrix import recommendation
        self.assertIn("local semantic image analysis",recommendation("requires_local_semantic_vision","hero_subject"))

if __name__=="__main__": unittest.main()
