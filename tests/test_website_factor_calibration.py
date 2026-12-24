import unittest
from website_factor_calibration import analyze, validate_row, site_heldout_split

def make_row(site="s1",human="moderate",model="none"):
 return {"site_id":site,"factor":"readability","reviewers":[{"reviewer_id":"r1","severity":human,"rationale":"Observed."},{"reviewer_id":"r2","severity":human,"rationale":"Observed."}],"adjudicated_severity":human,"adjudication_rationale":"Reviewed.","model_severity":model,"evidence":[{"kind":"screenshot","reference":"desktop.png","note":"Text sample."}]}

class CalibrationTests(unittest.TestCase):
 def test_requires_evidence_and_distinct_reviewers(self):
  validate_row(make_row())
  bad=make_row(); bad["evidence"]=[]
  with self.assertRaises(ValueError): validate_row(bad)
 def test_reports_false_clean_and_never_certifies_small_sample(self):
  report=analyze([make_row(f"s{i}") for i in range(3)],min_sites=3,min_per_class=1,min_holdout_sites=1)
  factor=report["factors"]["readability"]
  self.assertEqual(factor["false_clean_count"],3)
  self.assertEqual(factor["status"],"not_ready")
  self.assertFalse(report["production_scoring_changed"])
 def test_all_seven_factors_are_explicit(self):
  report=analyze([])
  self.assertEqual(len(report["factors"]),7)
  self.assertEqual(report["overall_status"],"not_ready")
 def test_site_heldout_split_never_leaks_a_site(self):
  rows=[make_row(f"site-{i}") for i in range(12)]
  train,test,train_sites,test_sites=site_heldout_split(rows,.25)
  self.assertEqual(len(test_sites),3)
  self.assertFalse(set(train_sites)&set(test_sites))
  self.assertEqual({r["site_id"] for r in train},set(train_sites))
  self.assertEqual({r["site_id"] for r in test},set(test_sites))
 def test_site_heldout_split_is_deterministic(self):
  rows=[make_row(f"site-{i}") for i in range(12)]
  first=site_heldout_split(rows,.25)
  second=site_heldout_split(list(reversed(rows)),.25)
  self.assertEqual(first[3],second[3])
 def test_candidate_readiness_uses_heldout_metrics(self):
  rows=[]
  for i in range(32):
   severity=("none","minor","moderate","severe")[i%4]
   rows.append(make_row(f"site-{i}",severity,severity))
  report=analyze(rows,min_sites=20,min_per_class=5,min_exact=.75,min_adjacent=.9,
                 max_false_clean=.05,min_reviewer_agreement=.8,min_holdout_sites=5)
  factor=report["factors"]["readability"]
  self.assertEqual(factor["heldout_metrics"]["model_exact_agreement"],1.0)
  self.assertEqual(factor["status"],"candidate_ready_for_human_approval")
if __name__=="__main__": unittest.main()
