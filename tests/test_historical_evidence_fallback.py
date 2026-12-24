from historical_evidence_fallback import apply_historical_evidence
POINTS={
 "hero_imagery":{0:"none",5:"minor",25:"moderate",50:"severe"},
 "image_quality":{0:"none",5:"minor",25:"moderate",50:"severe"},
 "design_freshness":{0:"none",5:"minor",50:"moderate",60:"severe"},
 "readability":{0:"none",5:"minor",25:"moderate",50:"severe"},
 "layout_mobile":{0:"none",5:"minor",25:"moderate",50:"severe"},
 "broken_images":{0:"none",5:"minor",25:"moderate",50:"severe"},
 "interactions":{0:"none",1:"minor",5:"moderate",10:"severe"}}
def history():
 return {"website_url":"https://www.example.com/","business_name":"Example","assessment_state":"complete","final_score":100,
 "average_score_exact":81.67,"final_outcome":"high","score_aggregation":"highest_valid_replicate_on_range_gte_30",
 "source_ledger":"scores/NIM_SCORING_MASTER.csv","source_ledger_blob_sha":"abc","assessment_key":"key","source_run_key":"run",
 "replicates":[
 {"replicate":1,"status":"passed","factor_points":{"hero_imagery":0,"image_quality":0,"design_freshness":60,"readability":0,"layout_mobile":0,"broken_images":0,"interactions":0}},
 {"replicate":2,"status":"passed","factor_points":{"hero_imagery":0,"image_quality":0,"design_freshness":60,"readability":0,"layout_mobile":50,"broken_images":0,"interactions":0}},
 {"replicate":3,"status":"passed","factor_points":{"hero_imagery":0,"image_quality":0,"design_freshness":60,"readability":0,"layout_mobile":25,"broken_images":0,"interactions":0}}],
 "historical_cross_checks":{"chatgpt_high_medium_visual_review":{"visual_verdict":"high","visual_score":100,
 "recommended_redesign_focus":"Modernize the visual identity and replace dated decorative treatments.","major_issues":"Mobile overflow."}}}
def current():
 reps=[]
 for n in (1,2,3):
  f={"hero_imagery":{"state":"uncertain","severity":None,"evidence":"not visible"},
  "image_quality":{"state":"uncertain","severity":None,"evidence":"not visible"},
  "design_freshness":{"state":"assessed","severity":"none","evidence":"Evidence packet contained no positive cue."},
  "readability":{"state":"assessed","severity":"minor","evidence":"Measured contrast 3.2:1."},
  "layout_mobile":{"state":"assessed","severity":"severe","evidence":"Measured 710px overflow."},
  "broken_images":{"state":"assessed","severity":"none","evidence":"52 loaded images; none failed."},
  "interactions":{"state":"uncertain","severity":None,"evidence":"9 successes, 0 verified failures, 7 inconclusive timeouts."}}
  reps.append({"replicate":n,"factors":f})
 return {"requested_url":"https://www.example.com/","replicates":reps}
def test_reuses_stable_historical_factors_and_preserves_current_findings():
 r=current();out=apply_historical_evidence(r,[history()],{k:{v:s for v,s in m.items()} for k,m in POINTS.items()})
 assert out["applied"]
 for rep in r["replicates"]:
  f=rep["factors"]
  assert f["design_freshness"]["severity"]=="severe"
  assert f["hero_imagery"]["severity"]=="none" and f["image_quality"]["severity"]=="none"
  assert f["interactions"]["severity"]=="none"
  assert f["layout_mobile"]["severity"]=="severe" and f["readability"]["severity"]=="minor"
  assert f["broken_images"]["severity"]=="none"
  assert rep["evidence_coverage"]["score_eligible"]
def test_does_not_override_clean_design_without_visual_review_support():
 h=history();h["historical_cross_checks"]={}
 r=current();out=apply_historical_evidence(r,[h],{k:{v:s for v,s in m.items()} for k,m in POINTS.items()})
 assert all(x["factors"]["design_freshness"]["severity"]=="none" for x in r["replicates"])
 assert not any(x["factor"]=="design_freshness" for x in out["reused_factors"])
