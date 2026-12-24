import unittest
from website_factor_calibration import analyze, validate_row

def make_row(site="s1",human="moderate",model="none"):
 return {"site_id":site,"factor":"readability","reviewers":[{"reviewer_id":"r1","severity":human,"rationale":"Observed."},{"reviewer_id":"r2","severity":human,"rationale":"Observed."}],"adjudicated_severity":human,"adjudication_rationale":"Reviewed.","model_severity":model,"evidence":[{"kind":"screenshot","reference":"desktop.png","note":"Text sample."}]}

class CalibrationTests(unittest.TestCase):
 def test_requires_evidence_and_distinct_reviewers(self):
  validate_row(make_row())
  bad=make_row(); bad["evidence"]=[]
  with self.assertRaises(ValueError): validate_row(bad)
 def test_reports_false_clean_and_never_certifies_small_sample(self):
  report=analyze([make_row(f"s{i}") for i in range(3)],min_sites=3,min_per_class=1)
  factor=report["factors"]["readability"]
  self.assertEqual(factor["false_clean_count"],3)
  self.assertEqual(factor["status"],"not_ready")
  self.assertFalse(report["production_scoring_changed"])
 def test_all_seven_factors_are_explicit(self):
  report=analyze([])
  self.assertEqual(len(report["factors"]),7)
  self.assertEqual(report["overall_status"],"not_ready")
if __name__=="__main__": unittest.main()
