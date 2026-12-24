"""Analyze human annotations against model factor outputs; never changes scoring gates."""
from __future__ import annotations
import argparse, json
from collections import Counter
from pathlib import Path

FACTORS=("hero_imagery","image_quality","design_freshness","readability","layout_mobile","broken_images","interactions")
ORDER=("none","minor","moderate","severe")
VALID=set(ORDER)|{"unassessable","not_applicable"}

def validate_row(row,line_no=0):
    prefix=f"line {line_no}: " if line_no else ""
    for key in ("site_id","factor","reviewers","adjudicated_severity","evidence","adjudication_rationale"):
        if key not in row: raise ValueError(prefix+f"missing required field {key}")
    if row["factor"] not in FACTORS: raise ValueError(prefix+"unknown factor")
    if row["adjudicated_severity"] not in VALID: raise ValueError(prefix+"invalid adjudicated severity")
    if not row["evidence"]: raise ValueError(prefix+"at least one evidence reference is required")
    ids=set()
    for reviewer in row["reviewers"]:
        rid=reviewer.get("reviewer_id")
        if reviewer.get("severity") not in VALID or not rid or rid in ids: raise ValueError(prefix+"reviewer IDs must be unique and labels valid")
        ids.add(rid)
    if row.get("model_severity") not in (None,*VALID): raise ValueError(prefix+"invalid model severity")

def load_jsonl(path):
    rows=[]
    for n,line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(),1):
        if line.strip():
            try: row=json.loads(line)
            except json.JSONDecodeError as exc: raise ValueError(f"Invalid JSON on line {n}: {exc}") from exc
            validate_row(row,n); rows.append(row)
    return rows

def metrics(rows):
    comparable=[r for r in rows if r.get("model_severity") in ORDER and r["adjudicated_severity"] in ORDER]
    exact=sum(r["model_severity"]==r["adjudicated_severity"] for r in comparable)
    adjacent=sum(abs(ORDER.index(r["model_severity"])-ORDER.index(r["adjudicated_severity"]))<=1 for r in comparable)
    false_clean=sum(r["model_severity"]=="none" and r["adjudicated_severity"]!="none" for r in comparable)
    nonclean=sum(r["adjudicated_severity"]!="none" for r in comparable)
    matrix={h:{m:0 for m in ORDER} for h in ORDER}
    for r in comparable: matrix[r["adjudicated_severity"]][r["model_severity"]]+=1
    reviewed=[r for r in rows if len(r["reviewers"])>=2]
    unanimous=sum(len({x["severity"] for x in r["reviewers"]})==1 for r in reviewed)
    return {"labeled_items":len(rows),"model_comparable_items":len(comparable),
      "distinct_sites":len({r["site_id"] for r in rows}),
      "class_counts":dict(Counter(r["adjudicated_severity"] for r in rows)),
      "model_exact_agreement":round(exact/len(comparable),3) if comparable else None,
      "model_adjacent_agreement":round(adjacent/len(comparable),3) if comparable else None,
      "false_clean_count":false_clean,"false_clean_rate":round(false_clean/nonclean,3) if nonclean else None,
      "reviewed_by_two_or_more":len(reviewed),
      "reviewer_unanimity_rate":round(unanimous/len(reviewed),3) if reviewed else None,
      "confusion_matrix_human_rows_model_columns":matrix}

def analyze(rows,min_sites=20,min_per_class=5,min_exact=.75,min_adjacent=.90,max_false_clean=.05,min_reviewer_agreement=.80):
    out={"schema_version":"website_factor_calibration_report_v1","production_scoring_changed":False,
      "thresholds":{"min_distinct_sites":min_sites,"min_examples_per_observed_severity_class":min_per_class,
      "min_model_exact_agreement":min_exact,"min_model_adjacent_agreement":min_adjacent,
      "max_false_clean_rate":max_false_clean,"min_reviewer_unanimity_rate":min_reviewer_agreement},"factors":{}}
    for factor in FACTORS:
        subset=[r for r in rows if r["factor"]==factor]; m=metrics(subset); issues=[]
        if m["distinct_sites"]<min_sites: issues.append("insufficient_distinct_sites")
        if any(m["class_counts"].get(c,0)<min_per_class for c in ORDER if m["class_counts"].get(c,0)): issues.append("insufficient_examples_in_observed_severity_class")
        if m["reviewed_by_two_or_more"]<len(subset): issues.append("some_items_lack_two_reviewers")
        if m["reviewer_unanimity_rate"] is None or m["reviewer_unanimity_rate"]<min_reviewer_agreement: issues.append("reviewer_agreement_below_threshold")
        if m["model_exact_agreement"] is None or m["model_exact_agreement"]<min_exact: issues.append("model_exact_agreement_below_threshold")
        if m["model_adjacent_agreement"] is None or m["model_adjacent_agreement"]<min_adjacent: issues.append("model_adjacent_agreement_below_threshold")
        if m["false_clean_rate"] is None or m["false_clean_rate"]>max_false_clean: issues.append("false_clean_rate_above_threshold_or_unmeasurable")
        out["factors"][factor]={**m,"status":"candidate_ready_for_human_approval" if not issues else "not_ready","blocking_reasons":issues}
    out["overall_status"]="candidate_ready_for_human_approval" if all(v["status"]=="candidate_ready_for_human_approval" for v in out["factors"].values()) else "not_ready"
    out["notice"]="Calibration diagnostic only. It does not alter evidence gates, weights, or score eligibility."
    return out

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--annotations",required=True); p.add_argument("--output",required=True)
    p.add_argument("--min-sites",type=int,default=20); p.add_argument("--min-per-class",type=int,default=5)
    a=p.parse_args(); report=analyze(load_jsonl(a.annotations),a.min_sites,a.min_per_class)
    Path(a.output).write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"overall_status":report["overall_status"],"factor_statuses":{k:v["status"] for k,v in report["factors"].items()},"production_scoring_changed":False},indent=2))
if __name__=="__main__": main()
