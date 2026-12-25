import unittest
from historical_factor_calibration import analyze, split_sites, prefer_authoritative_rows, build_design_freshness_reconciliation
M={"default":{"none":0,"minor":5,"moderate":25,"severe":50},
"design_freshness":{"none":0,"minor":5,"moderate":50,"severe":60},
"interactions":{"none":0,"minor":1,"moderate":5,"severe":10},"evaluator_version":"fixed-factors-v25"}
def history_row(site="sample.test"):
 return {"website_key":site,"business_name":"Sample","website_url":"https://"+site+"/","final_score":80,
 "final_outcome":"high","score_aggregation":"arithmetic_mean_rounded_half_up","average_score_exact":80,
 "source_ledger_commit":"abc","replicates":[{"replicate":n,"factor_points":{"hero_imagery":25,"image_quality":5,
 "design_freshness":50,"readability":0,"layout_mobile":5,"broken_images":25,"interactions":0}} for n in (1,2,3)]}
class HistoricalCalibrationTests(unittest.TestCase):
 def test_complete_nim_master_row_wins_over_incomplete_legacy_duplicate(self):
  legacy=history_row("same.test")
  legacy["source_ledger"]="scores/SCORING_MASTER.csv"
  legacy["source_ledger_blob_sha"]="legacy-sha"
  legacy["assessment_state"]="retry-needed"
  legacy["replicates"][2]["status"]="retry-needed"
  nim=history_row("same.test")
  nim["source_ledger"]="scores/NIM_SCORING_MASTER.csv"
  nim["source_ledger_blob_sha"]="nim-sha"
  nim["assessment_state"]="complete"
  for replicate in nim["replicates"]: replicate["status"]="passed"
  selected=prefer_authoritative_rows([legacy,nim])
  self.assertEqual(len(selected),1)
  self.assertEqual(selected[0]["source_ledger_blob_sha"],"nim-sha")
 def test_direct_factor_mapping_uses_v25_points(self):
  report={"requested_url":"https://sample.test/","replicates":[{"replicate":1,"factors":{
   "hero_imagery":{"state":"assessed","severity":"moderate","evidence":"Hero is flat."},
   "design_freshness":{"state":"assessed","severity":"moderate","evidence":"Dated design."},
   "interactions":{"state":"assessed","severity":"minor","evidence":"One small defect."}}}]}
  result=analyze(report,[history_row()],M); by={x["factor"]:x for x in result["site_factor_comparisons"]}
  self.assertEqual(by["hero_imagery"]["predicted_points"],25);self.assertEqual(by["design_freshness"]["predicted_points"],50)
  self.assertEqual(by["interactions"]["predicted_points"],1)
 def test_unknown_factor_is_withheld_not_zero(self):
  report={"requested_url":"https://sample.test/","replicates":[{"replicate":1,"factors":{
   "image_quality":{"state":"uncertain","severity":None,"evidence":"Insufficient evidence."}}}]}
  result=analyze(report,[history_row()],M); row=result["site_factor_comparisons"][0]
  self.assertEqual(result["site_factor_summary"]["image_quality"]["replicate_comparisons"],0)
  row=next(x for x in result["site_factor_comparisons"] if x["factor"]=="image_quality")
  self.assertIsNone(row["predicted_points"]);self.assertEqual(row["blocked_reason"],"factor_not_evidence_eligible")
 def test_historical_points_outside_pinned_mapping_are_not_force_fit(self):
  row=history_row()
  row["replicates"][0]["factor_points"]["design_freshness"]=40
  report={"requested_url":"https://sample.test/","replicates":[{"replicate":1,"factors":{
   "design_freshness":{"state":"assessed","severity":"moderate","evidence":"Design cues."}}}]}
  result=analyze(report,[row],M)
  self.assertEqual(result["historical_mapping_compatibility"]["design_freshness"]["status"],"partial_compatibility")
  self.assertEqual(result["site_factor_summary"]["design_freshness"]["replicate_comparisons"],0)
  comparison=next(x for x in result["site_factor_comparisons"] if x["factor"]=="design_freshness")
  self.assertEqual(comparison["blocked_reason"],"historical_target_outside_pinned_v25_factor_map")
 def test_missing_historical_site_is_not_fabricated(self):
  result=analyze({"requested_url":"https://new.test/","replicates":[]},[history_row()],M)
  self.assertFalse(result["site"]["historical_match"]);self.assertIsNone(result["site"]["historical_score"])
 def test_site_split_is_disjoint_and_deterministic(self):
  rows=[history_row(f"s{i}.test") for i in range(20)]
  ref1,hold1=split_sites(rows);ref2,hold2=split_sites(list(reversed(rows)))
  self.assertEqual(hold1,hold2);self.assertFalse(set(ref1)&set(hold1))
 def test_design_freshness_reconciliation_separates_mobile_layout_from_visual_age(self):
  history=history_row("creative.test")
  history["historical_cross_checks"]={"chatgpt_high_medium_visual_review":{
   "visual_verdict":"high","visual_score":100,
   "major_issues":"Mobile horizontal overflow and content clipping.",
   "recommended_redesign_focus":"Modernize visual identity and replace dated decorative treatments."}}
  report={"requested_url":"https://creative.test/","mobile_layout_geometry":{
   "status":"measured","capture_viewport_width":390,"layout_viewport_width":1160,
   "document_width":1160,"visual_viewport_scale":0.3362,"desktop_width_scaled_to_mobile":True},
   "design_freshness_evidence":{"dimensions":{"typography":{"status":"evidence_available",
    "observations":[{"viewport":"desktop","finding":"computed_typography_sample",
     "evidence":"16px median","measurements":{"median_font_size":16}}]}}},
   "replicates":[{"replicate":1,"factors":{"design_freshness":{"state":"uncertain","severity":None,
    "evidence_gate":{"reason":"mobile_responsiveness_is_not_design_age"}}},
    "cue_answers":{"modern_layout_responsive":"no","legacy_typography_branding_desktop":"no"}}]}
  result=build_design_freshness_reconciliation(report,history)
  self.assertEqual(result["historical_design_freshness"]["mean_points"],50)
  self.assertTrue(result["interpretation"]["mobile_responsiveness_is_separate_from_design_age"])
  self.assertTrue(result["interpretation"]["desktop_width_scaled_to_mobile"])
  self.assertEqual(result["current_text_only_evidence"]["replicates"][0]["evidence_gate"]["reason"],
   "mobile_responsiveness_is_not_design_age")
  self.assertFalse(result["production_scoring_changed"])

 def test_historical_aggregation_metadata_is_preserved(self):
  result=analyze({"requested_url":"https://sample.test/","replicates":[]},[history_row()],M)
  self.assertEqual(result["site"]["historical_score_aggregation"],"arithmetic_mean_rounded_half_up")
  self.assertFalse(result["production_scoring_changed"])
  self.assertFalse(result["historical_evidence_used_for_scoring"])
if __name__=="__main__":unittest.main()

# CI rerun after correcting PYTHONPATH in the isolated workflow.

# Re-run CI against the finalized ledger provenance and site-scoped report schema.

# Confirm the final provenance-only updates remain covered by the isolated CI job.

# Final CI coverage includes the source-blob provenance and single-site metric scope.
