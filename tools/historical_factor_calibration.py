#!/usr/bin/env python3
"""Compare OCR/DOM/CV factor assessments with immutable historical factor-point targets.

Historical ledger provenance is recorded as a source blob SHA, not a commit SHA.
"""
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

def prefer_authoritative_rows(rows):
    """Keep one calibration target per domain, preferring complete NIM master evidence."""
    grouped={}
    for row in rows:
        site=domain(row.get("website_url"))
        if not site:
            continue
        reps=row.get("replicates") or []
        complete=(row.get("assessment_state")=="complete" and len(reps)==3
                  and {int(x.get("replicate") or 0) for x in reps}=={1,2,3}
                  and all(x.get("status")=="passed" for x in reps)
                  and bool(row.get("source_ledger_blob_sha")))
        source=str(row.get("source_ledger") or "")
        authoritative=("NIM_SCORING_MASTER.csv" in source)
        excluded=(row.get("used_for_scoring") is False)
        rank=(4 if authoritative and complete else 3 if complete else 1 if authoritative else 0)
        if excluded:
            rank=-1
        previous=grouped.get(site)
        if previous is None or rank>previous[0]:
            grouped[site]=(rank,row)
    return [item[1] for _,item in sorted(grouped.items()) if item[0]>=0]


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

def build_design_freshness_reconciliation(report, historical):
    """Compare legacy design-age labels with current measured evidence without scoring."""
    historical = historical or {}
    old_points = [
        (item.get("factor_points") or {}).get("design_freshness")
        for item in historical.get("replicates") or []
    ]
    old_points = [value for value in old_points if isinstance(value, (int, float))]
    old_review = ((historical.get("historical_cross_checks") or {}).get(
        "chatgpt_high_medium_visual_review") or {})
    current_inventory = report.get("design_freshness_evidence") or {}
    dimensions = {}
    for name, item in (current_inventory.get("dimensions") or {}).items():
        observations = []
        for observation in item.get("observations") or []:
            observations.append({
                "viewport": observation.get("viewport"),
                "finding": observation.get("finding"),
                "evidence": observation.get("evidence"),
                "measurements": observation.get("measurements") or {},
            })
        dimensions[name] = {
            "status": item.get("status"),
            "observation_count": len(observations),
            "observations": observations,
        }
    current_replicates = []
    for item in report.get("replicates") or []:
        factors = item.get("factors") or {}
        design = factors.get("design_freshness") or {}
        cues = item.get("cue_answers") or {}
        current_replicates.append({
            "replicate": item.get("replicate"),
            "design_freshness_state": design.get("state"),
            "design_freshness_severity": design.get("severity"),
            "evidence_gate": design.get("evidence_gate") or {},
            "dated_design_cues_yes": sorted(
                key for key, value in cues.items()
                if value == "yes" and ("legacy_" in key or "dated_" in key
                    or "visual_inconsistency" in key or "multiple_areas_dated" in key)
            ),
            "modern_design_cues": {
                key: cues.get(key) for key in (
                    "modern_hierarchy_coherent", "modern_typography_coherent",
                    "modern_component_system_consistent", "modern_layout_responsive",
                    "modern_color_system_coherent", "modern_presentation_coherent")
                if key in cues
            },
        })
    geometry = report.get("mobile_layout_geometry") or {}
    scaled_mobile = bool(geometry.get("desktop_width_scaled_to_mobile"))
    all_current_withheld = bool(current_replicates) and all(
        item["design_freshness_state"] != "assessed"
        for item in current_replicates
    )
    return {
        "status": "historical_current_discrepancy" if old_points and all_current_withheld
                  else "comparison_available",
        "production_scoring_changed": False,
        "historical_design_freshness": {
            "replicate_points": old_points,
            "mean_points": round(statistics.mean(old_points), 3) if old_points else None,
            "visual_review_verdict": old_review.get("visual_verdict"),
            "visual_review_score": old_review.get("visual_score"),
            "major_issues": old_review.get("major_issues"),
            "recommended_redesign_focus": old_review.get("recommended_redesign_focus"),
        },
        "current_text_only_evidence": {
            "dimensions": dimensions,
            "replicates": current_replicates,
            "mobile_layout_geometry": {
                "status": geometry.get("status"),
                "capture_viewport_width": geometry.get("capture_viewport_width", geometry.get("viewport_width")),
                "layout_viewport_width": geometry.get("layout_viewport_width"),
                "document_width": geometry.get("document_width"),
                "visual_viewport_scale": geometry.get(
                    "visual_viewport_scale",
                    (geometry.get("layout_to_capture_scale_factor") or {}).get("x")),
                "desktop_width_scaled_to_mobile": geometry.get("desktop_width_scaled_to_mobile"),
                "evidence": geometry.get("measurement"),
            },
        },
        "interpretation": {
            "desktop_width_scaled_to_mobile": scaled_mobile,
            "mobile_responsiveness_is_separate_from_design_age": True,
            "historical_visual_review_contains_explicit_dated_cue_inventory": False,
            "historical_review_limitation": (
                "The preserved historical review records mobile clipping as a major issue and "
                "recommends modernizing visual identity/dated decorative treatments, but it does "
                "not preserve individually cited dated-style observations in this ledger extract."
            ),
            "current_evidence_limitation": (
                "Current DOM/CSS measurements support typography, hierarchy, component, color, "
                "and layout observations, but text-only evidence cannot independently validate "
                "the historical visual-age judgment."
            ),
            "disposition": (
                "Keep design_freshness unresolved pending paired review of the historical visual "
                "screenshots and current captures. Do not convert desktop-width mobile scaling "
                "into a design-age severity; retain it under layout_mobile."
            ),
        },
    }


def analyze(report,history,mappings,holdout_fraction=.25):
    history=prefer_authoritative_rows(history)
    site=domain(report.get("requested_url") or report.get("website") or "")
    historical=next((r for r in history if domain(r.get("website_url"))==site),None)
    reference_sites,heldout_sites=split_sites(history,holdout_fraction)
    reps=report.get("replicates") or []
    diagnostics=[]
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
            if isinstance(target,(int,float)) and target not in supported_point_values(factor,mappings):
                blocked="historical_target_outside_pinned_v25_factor_map"
            diagnostics.append({"site":site,"replicate":rid,"factor":factor,
                "assessment_state":assessment.get("state"),"severity":assessment.get("severity"),
                "predicted_points":predicted,"historical_points":target,
                "evidence":str(assessment.get("evidence") or "")[:700],"blocked_reason":blocked})
    site_summary={}
    for factor in FACTORS:
        pairs=[x for x in diagnostics if x["factor"]==factor and x["predicted_points"] is not None
               and isinstance(x["historical_points"],(int,float)) and
               x["historical_points"] in supported_point_values(factor,mappings)]
        errors=[x["predicted_points"]-x["historical_points"] for x in pairs]
        site_summary[factor]={"replicate_comparisons":len(pairs),
            "exact_point_agreement":round(sum(e==0 for e in errors)/len(errors),4) if errors else None,
            "mean_absolute_point_error":round(statistics.mean(abs(e) for e in errors),3) if errors else None,
            "mean_signed_point_error":round(statistics.mean(errors),3) if errors else None,
            "withheld_replicates":sum(x["predicted_points"] is None for x in diagnostics if x["factor"]==factor),
            "historical_targets_outside_pinned_map":sum(x["blocked_reason"]=="historical_target_outside_pinned_v25_factor_map" for x in diagnostics if x["factor"]==factor)}
    return {"schema_version":"historical_factor_calibration_comparison_v1","production_scoring_changed":False,"historical_evidence_used_for_scoring":False,
        "scoring_contract":"fixed-factors-v25","evaluator_version":mappings["evaluator_version"],
        "method":"calibration-only direct evidence severity to pinned v25 factor-points comparison; no fitted parameters or score mutation",
        "site":{"domain":site,"historical_match":bool(historical),"business_name":(historical or {}).get("business_name"),
            "historical_score":(historical or {}).get("final_score"),"historical_outcome":(historical or {}).get("final_outcome"),
            "historical_score_aggregation":(historical or {}).get("score_aggregation"),
            "historical_average_score_exact":(historical or {}).get("average_score_exact"),
            "historical_replicate_count":len((historical or {}).get("replicates",[]))},
        "historical_dataset":{"site_count":len(history),"reference_site_count":len(reference_sites),"heldout_site_count":len(heldout_sites),
            "site_split":"deterministic SHA-256 by normalized domain","reference_sites":reference_sites,"heldout_sites":heldout_sites,
            "source_ledger_branch":"git-chatgpt","source_ledger_blob_sha":next((r.get("source_ledger_blob_sha") for r in history if r.get("source_ledger_blob_sha")),None)},
        "site_factor_summary":site_summary,"historical_mapping_compatibility":mapping_compatibility,"site_factor_comparisons":diagnostics,
        "design_freshness_reconciliation":build_design_freshness_reconciliation(report,historical),
        "limitations":["Historical point labels are preserved as targets; zero is a real target, not missing data.",
            "Unknown or evidence-ineligible new factors are withheld and excluded from point-agreement metrics.",
            "Historical replicate scores, adjustments, and aggregation policy are preserved but are not recomputed here.",
            "This single-site report does not compute cross-site held-out metrics; multiple independent site reports are required before generalization can be measured.",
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
        "site_factor_summary":result["site_factor_summary"],"production_scoring_changed":False},indent=2))
if __name__=="__main__": main()
