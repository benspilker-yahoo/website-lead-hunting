#!/usr/bin/env python3
"""Compare OCR/DOM/CV factor assessments with immutable historical factor-point targets."""
from __future__ import annotations
import argparse, hashlib, json, statistics, sys
from pathlib import Path
from urllib.parse import urlsplit

FACTORS=("broken_images","design_freshness","hero_imagery","image_quality","interactions","layout_mobile","readability")

def domain(value):
    host=(urlsplit(str(value or "")).hostname or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host

def load_jsonl(path):
    rows=[]
    for n,line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(),1):
        if not line.strip(): continue
        try: row=json.loads(line)
        except json.JSONDecodeError as exc: raise ValueError(f"Invalid JSONL line {n}: {exc}") from exc
        if not row.get("website_key") or not row.get("website_url") or not isinstance(row.get("replicates"),list):
            raise ValueError(f"Historical row {n} is missing site identity or replicate records")
        rows.append(row)
    return rows

def load_severity_points(evaluator_root):
    sys.path.insert(0,str(Path(evaluator_root).resolve()/"tools"))
    import visual_factor_scoring as scorer
    return {"default":scorer.SEVERITY_POINTS,"design_freshness":scorer.DESIGN_FRESHNESS_POINTS,
            "interactions":scorer.TECHNICAL_SEVERITY_POINTS,"evaluator_version":scorer.ASSESSMENT_VERSION}

def split_sites(rows,fraction=.25):
    sites=sorted({domain(r["website_url"]) for r in rows},
        key=lambda s:hashlib.sha256(("historical-factor-calibration-v1:"+s).encode()).hexdigest())
    count=min(max(1,round(len(sites)*fraction)),max(0,len(sites)-1))
    held=set(sites[:count])
    return sorted(set(sites)-held),sorted(held)

def score_prediction(factor,assessment,mappings):
    if not isinstance(assessment,dict) or assessment.get("state")!="assessed":
        return None,"factor_not_evidence_eligible"
    severity=assessment.get("severity")
    if severity not in {"none","minor","moderate","severe"}: return None,"severity_missing_or_invalid"
    table=mappings["design_freshness"] if factor=="design_freshness" else mappings["interactions"] if factor=="interactions" else mappings["default"]
    return table[severity],None

def supported_point_values(factor,mappings):
    table=mappings["design_freshness"] if factor=="design_freshness" else mappings["interactions"] if factor=="interactions" else mappings["default"]
    return set(table.values())

def summarize(pairs):
    if not pairs: return {"comparable_replicate_factor_pairs":0,"exact_point_agreement":None,"mean_absolute_point_error":None,"mean_signed_point_error":None}
    errors=[p["predicted_points"]-p["historical_points"] for p in pairs]
    return {"comparable_replicate_factor_pairs":len(pairs),"exact_point_agreement":round(sum(e==0 for e in errors)/len(errors),4),
        "mean_absolute_point_error":round(statistics.mean(abs(e) for e in errors),3),
        "mean_signed_point_error":round(statistics.mean(errors),3),"overprediction_count":sum(e>0 for e in errors),
        "underprediction_count":sum(e<0 for e in errors)}

def analyze(report,history,mappings,holdout_fraction=.25):
    site=domain(report.get("requested_url") or report.get("website") or "")
    historical=next((r for r in history if domain(r.get("website_url"))==site),None)
    reference_sites,heldout_sites=split_sites(history,holdout_fraction)
    reps=report.get("replicates") or []
    factor_pairs={f:[] for f in FACTORS}; diagnostics=[]
    historical_points={f:set() for f in FACTORS}
    for row in history:
        for rep in row.get("replicates",[]):
            for factor,value in (rep.get("factor_points") or {}).items():
                if factor in historical_points and isinstance(value,(int,float)): historical_points[factor].add(value)
    mapping_compatibility={}
    for factor in FACTORS:
        supported=supported_point_values(factor,mappings)
        observed=historical_points[factor]
        unmatched=sorted(observed-supported)
        mapping_compatibility[factor]={"status":"compatible" if not unmatched else "partial_compatibility" if observed&supported else "incompatible",
            "observed_historical_point_values":sorted(observed),"supported_pinned_v25_severity_points":sorted(supported),
            "historical_values_outside_pinned_map":unmatched}
    for rep in reps:
        rid=int(rep.get("replicate") or 0); factors=rep.get("factors") or {}
        hrep=next((x for x in (historical or {}).get("replicates",[]) if int(x.get("replicate") or 0)==rid),None)
        for factor in FACTORS:
            assessment=factors.get(factor) or {}; predicted,blocked=score_prediction(factor,assessment,mappings)
            target=(hrep or {}).get("factor_points",{}).get(factor)
            rec={"site":site,"replicate":rid,"factor":factor,"assessment_state":assessment.get("state"),
                "severity":assessment.get("severity"),"predicted_points":predicted,"historical_points":target,
                "evidence":str(assessment.get("evidence") or "")[:700],"blocked_reason":blocked}
            if isinstance(target,(int,float)) and target not in supported_point_values(factor,mappings):
                rec["blocked_reason"]="historical_target_outside_pinned_v25_factor_map"
            if predicted is not None and isinstance(target,(int,float)) and target in supported_point_values(factor,mappings):
                factor_pairs[factor].append(rec)
            if site and historical and (predicted is not None or target is not None): diagnostics.append(rec)
    summary={}
    for factor,pairs in factor_pairs.items():
        summary[factor]={"all_sites":summarize(pairs),
            "heldout_sites":summarize([p for p in pairs if p["site"] in heldout_sites]),
            "reference_sites":summarize([p for p in pairs if p["site"] in reference_sites])}
    return {"schema_version":"historical_factor_calibration_comparison_v1","production_scoring_changed":False,
        "scoring_contract":"fixed-factors-v25","evaluator_version":mappings["evaluator_version"],
        "method":"direct evidence severity to pinned v25 factor-points comparison; no fitted parameters",
        "site":{"domain":site,"historical_match":bool(historical),"business_name":(historical or {}).get("business_name"),
            "historical_score":(historical or {}).get("final_score"),"historical_outcome":(historical or {}).get("final_outcome"),
            "historical_score_aggregation":(historical or {}).get("score_aggregation"),
            "historical_average_score_exact":(historical or {}).get("average_score_exact"),
            "historical_replicate_count":len((historical or {}).get("replicates",[]))},
        "historical_dataset":{"site_count":len(history),"reference_site_count":len(reference_sites),"heldout_site_count":len(heldout_sites),
            "site_split":"deterministic SHA-256 by normalized domain","reference_sites":reference_sites,"heldout_sites":heldout_sites,
            "source_ledger_commit":next((r.get("source_ledger_commit") for r in history if r.get("source_ledger_commit")),None)},
        "factor_metrics":summary,"historical_mapping_compatibility":mapping_compatibility,"site_factor_comparisons":diagnostics,
        "limitations":["Historical point labels are preserved as targets; zero is a real target, not missing data.",
            "Unknown or evidence-ineligible new factors are withheld and excluded from point-agreement metrics.",
            "Historical replicate scores, adjustments, and aggregation policy are preserved but are not recomputed here.",
            "Held-out metrics are descriptive until an authorized evidence-layer change is evaluated on held-out sites.",
            "Historical labels reproduce the prior methodology; they are not independent proof of objective quality."],
        "aggregation_policy":"Do not replace per-site score_aggregation with a universal mean."}

def main():
    p=argparse.ArgumentParser();p.add_argument("--ledger",required=True);p.add_argument("--report",required=True)
    p.add_argument("--output",required=True);p.add_argument("--evaluator-root",required=True);p.add_argument("--holdout-fraction",type=float,default=.25)
    a=p.parse_args()
    if not .1<=a.holdout_fraction<=.5: raise SystemExit("--holdout-fraction must be between .10 and .50")
    history=load_jsonl(a.ledger);report=json.loads(Path(a.report).read_text(encoding="utf-8"))
    result=analyze(report,history,load_severity_points(a.evaluator_root),a.holdout_fraction)
    Path(a.output).parent.mkdir(parents=True,exist_ok=True);Path(a.output).write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"site":result["site"],"historical_sites":result["historical_dataset"]["site_count"],
        "factor_metrics":{k:v["all_sites"] for k,v in result["factor_metrics"].items()},"production_scoring_changed":False},indent=2))
if __name__=="__main__": main()
