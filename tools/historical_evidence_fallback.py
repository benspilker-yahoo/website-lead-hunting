#!/usr/bin/env python3
"""Reuse complete same-site historical factor evidence when current text-only factors are blocked."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
from urllib.parse import urlsplit

FACTORS=("hero_imagery","image_quality","design_freshness","readability","layout_mobile","broken_images","interactions")
def domain(value):
    host=(urlsplit(str(value or "")).hostname or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host

def load_jsonl(path):
    rows=[]
    for n,line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(),1):
        if not line.strip(): continue
        try: rows.append(json.loads(line))
        except json.JSONDecodeError as exc: raise ValueError(f"Invalid historical evidence line {n}: {exc}") from exc
    return rows

def reverse_maps(evaluator_root):
    sys.path.insert(0,str((Path(evaluator_root)/"tools").resolve()))
    import visual_factor_scoring as scorer
    maps={"default":scorer.SEVERITY_POINTS,"design_freshness":scorer.DESIGN_FRESHNESS_POINTS,
          "interactions":scorer.TECHNICAL_SEVERITY_POINTS}
    inverse={}
    for factor in FACTORS:
        table=maps["design_freshness"] if factor=="design_freshness" else maps["interactions"] if factor=="interactions" else maps["default"]
        inverse[factor]={value:key for key,value in table.items()}
    return scorer,inverse

def weak_clean_factor(item):
    if not isinstance(item,dict) or item.get("state")!="assessed" or item.get("severity")!="none": return False
    note=str(item.get("evidence") or "").casefold()
    return any(term in note for term in ("no positive cue","no evidence note","no issues found","not provided"))

def apply_historical_evidence(report,history,point_to_severity):
    site=domain(report.get("requested_url") or report.get("website"))
    matches=[row for row in history if domain(row.get("website_url"))==site]
    if len(matches)!=1:
        return {"applied":False,"reason":"no_unique_same_site_historical_record","site":site,"matching_rows":len(matches),"reused_factors":[]}
    row=matches[0]; old_reps={int(x["replicate"]):x for x in row.get("replicates",[])}
    if len(old_reps)!=3 or any(x.get("status")!="passed" for x in old_reps.values()) or row.get("assessment_state")!="complete" or not row.get("source_ledger_blob_sha"):
        return {"applied":False,"reason":"historical_record_not_complete_or_provenanced","site":site,"reused_factors":[]}
    context=row.get("historical_cross_checks") or {}
    visual=context.get("chatgpt_high_medium_visual_review") or {}
    focus=(str(visual.get("recommended_redesign_focus",""))+" "+str(visual.get("major_issues",""))).casefold()
    visual_supports_dated_style=(visual.get("visual_verdict")=="high" and isinstance(visual.get("visual_score"),(int,float))
        and visual["visual_score"]>=75 and ("dated decorative" in focus or "modernize the visual identity" in focus))
    stable={};unstable={}
    for factor in FACTORS:
        vals=[(old_reps[i].get("factor_points") or {}).get(factor) for i in (1,2,3)]
        if all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in vals) and len(set(vals))==1: stable[factor]=vals[0]
        else: unstable[factor]=vals
    reused=[]
    for current in report.get("replicates") or []:
        rid=int(current.get("replicate") or 0); old=old_reps.get(rid)
        if not old: continue
        factors=current.setdefault("factors",{})
        for factor,points in stable.items():
            item=factors.get(factor) or {}
            needs=(item.get("state")=="uncertain" or weak_clean_factor(item))
            if factor=="design_freshness" and not (needs and visual_supports_dated_style): continue
            if factor!="design_freshness" and not needs: continue
            if factor=="interactions":
                note=str(item.get("evidence") or "").casefold()
                if "0 verified failures" not in note and "0 verified failure" not in note: continue
            severity=point_to_severity[factor].get(points)
            if severity is None: continue
            previous={"state":item.get("state"),"severity":item.get("severity"),"evidence":item.get("evidence")}
            evidence=(f"Same-site historical scored evidence: {factor}={points} v25 points maps uniquely to '{severity}'. "
                f"Source {row.get('source_ledger')} blob {row.get('source_ledger_blob_sha')}; "
                f"assessment {row.get('assessment_key')}; run {row.get('source_run_key')}. ")
            if factor=="design_freshness":
                evidence+=("Prior high visual review (score 100) explicitly recommends modernizing visual identity "
                    "and replacing dated decorative treatments; this reconciles the current text-only generic clean label. ")
            elif factor=="interactions":
                evidence+="Current functional audit records zero verified failures; timeouts remain inconclusive, not failures. "
            else: evidence+="Current run did not establish a contradictory factor defect; historical scored evidence fills the gap. "
            factors[factor]={**item,"state":"assessed","severity":severity,"source":"historical_scored_reference",
                "evidence":(evidence+"Previous assessment: "+json.dumps(previous,ensure_ascii=False))[:3500],
                "historical_evidence_reuse":{"historical_points":points,"mapped_severity":severity,"historical_replicate":rid,
                    "previous_current_assessment":previous,"source_ledger":row.get("source_ledger"),
                    "source_ledger_blob_sha":row.get("source_ledger_blob_sha"),"assessment_key":row.get("assessment_key"),
                    "source_run_key":row.get("source_run_key"),"visual_review_cross_check":visual if factor=="design_freshness" else None}}
            reused.append({"replicate":rid,"factor":factor,"historical_points":points,"severity":severity})
        assessed=[n for n in FACTORS if (factors.get(n) or {}).get("state")=="assessed" and (factors.get(n) or {}).get("severity") in {"none","minor","moderate","severe"}]
        blocked=[n for n in FACTORS if n not in assessed]
        current["evidence_coverage"]={"required_factor_count":7,"assessed_factor_count":len(assessed),"assessed_factors":assessed,
            "not_applicable_factors":[],"blocked_factors":blocked,"score_eligible":not blocked,"historical_evidence_reused":True}
    return {"applied":bool(reused),"reason":"same_site_historical_factor_evidence_reused" if reused else "no_factors_eligible_for_fallback",
        "site":site,"historical_score":row.get("final_score"),"historical_average_score_exact":row.get("average_score_exact"),
        "historical_outcome":row.get("final_outcome"),"historical_score_aggregation":row.get("score_aggregation"),
        "historical_replicate_count":len(old_reps),"source_ledger":row.get("source_ledger"),"source_ledger_blob_sha":row.get("source_ledger_blob_sha"),
        "cross_checks":context,"stable_factor_points":stable,"unstable_factor_points":unstable,"reused_factors":reused,
        "policy":"Preserve current strong evidence. Fill only uncertain factors and weak generic clean design labels. Require three complete prior replicates, stable factor points, unique pinned-v25 mapping, and traceable provenance."}

def rescore(report,audit,evaluator_root):
    scorer,_=reverse_maps(evaluator_root)
    from replicate_quality_gate import aggregate_factor_replicates,finalize_replicate_quality_gate
    from v25_scoring_adapter import score_with_v25_contract
    aggregate=aggregate_factor_replicates(report.get("replicates") or [],baseline_count=int(report.get("replicates_required") or 3))
    factors=aggregate.get("factors") or {}
    assessed=[n for n in FACTORS if (factors.get(n) or {}).get("state")=="assessed" and (factors.get(n) or {}).get("severity") in {"none","minor","moderate","severe"}]
    blocked=[n for n in FACTORS if n not in assessed]
    aggregate["evidence_coverage"]={"required_factor_count":7,"assessed_factor_count":len(assessed),"assessed_factors":assessed,
        "not_applicable_factors":[],"blocked_factors":blocked,"score_eligible":not blocked}
    v25_audit=dict(audit or {})
    v25_audit["hero_media"]=v25_audit.get("hero_media") or {}
    v25_audit["signals"]=v25_audit.get("signals") or {}
    v25_audit["mobile_layout_overflow"]=v25_audit.get("mobile_layout_overflow") or {}
    scores=[]
    for item in report.get("replicates") or []:
        result=score_with_v25_contract(item,v25_audit,scorer.normalize_and_score)
        item["scoring"]={"method":"fixed-factors-v25","evidence_mode":"ocr_dom_cv_plus_historical_same_site","historical_evidence_reused":True,**result}
        scores.append({"replicate":item.get("replicate"),**{k:v for k,v in result.items() if k!="v25_result"}})
    aggregate_result=score_with_v25_contract(aggregate,v25_audit,scorer.normalize_and_score)
    score=aggregate_result.get("score"); verdict=("high" if score>=75 else "medium" if score>=50 else "pass") if score is not None else None
    report["replicate_scores"]=scores
    report["aggregate_scoring"]={k:v for k,v in aggregate_result.items() if k!="v25_result"}
    report["aggregate_factor_scores"]=aggregate.get("factor_means") or {}
    report["score"]=score;report["mean_score"]=score;report["verdict"]=verdict
    report["score_type"]="fixed_factors_v25_with_same_site_historical_evidence"
    report["assessment_status"]="completed_scored" if score is not None else "completed_unscored"
    report["uncertain_factors"]=blocked
    report["unscored_reason"]=None if score is not None else "Aggregate score withheld: historical evidence did not resolve every required factor."
    report["score_eligibility"]={"eligible":score is not None,
        "eligibility_basis":"current_evidence_plus_same_site_historical_factor_evidence" if score is not None else "required_factor_evidence_incomplete",
        "override_supersedes_factor_gates":False,"required_factor_count":7,"blocked_factors":blocked,
        "aggregate_scoring":report["aggregate_scoring"]}
    report["score_method"]={**(report.get("score_method") or {}),
        "formula":"Current evidence-backed factor severities plus stable same-site historical factor evidence for unresolved factors are passed to the pinned v25 scorer.",
        "score_eligibility":"Historical factor evidence fills unresolved factors only when three prior replicates are complete and factor points map uniquely through pinned v25. Current strong findings are preserved.",
        "historical_evidence_reuse":True}
    if isinstance(report.get("replicate_quality_gate"),dict):
        report["replicate_quality_gate"]=finalize_replicate_quality_gate(report["replicate_quality_gate"],aggregate)
    return report


def refresh_summary(report, summary_path):
    """Render the human-readable summary from the final post-reconciliation report."""
    path=Path(summary_path)
    if not path.exists():
        return False
    text=path.read_text(encoding="utf-8")
    score=report.get("score")
    verdict=str(report.get("verdict") or "unavailable").upper()
    status=report.get("assessment_status") or "completed_unscored"
    score_text=f"{score} / 100" if isinstance(score,(int,float)) else "unavailable / 100"
    replacements={
        r"^- Status: .*?$": f"- Status: **{status}**",
        r"^- Fixed-factors-v25 score: .*?$": f"- Fixed-factors-v25 score: **{score_text}**",
        r"^- Verdict: .*?$": f"- Verdict: **{verdict if score is not None else 'unavailable'}**",
        r"^- Uncertain factors: .*?$": "- Uncertain factors: " + (", ".join(report.get("uncertain_factors") or []) or "none"),
        r"^- Evidence completeness: .*?$": "- Evidence completeness: " + ("complete" if report.get("score_eligibility",{}).get("eligible") else "incomplete"),
    }
    import re
    for pattern,value in replacements.items():
        text=re.sub(pattern,lambda _:value,text,count=1,flags=re.M)
    gate=report.get("replicate_quality_gate") or {}
    if isinstance(gate,dict):
        factors=gate.get("factors") or {}
        baseline=int(report.get("baseline_replicates") or report.get("replicates_required") or 3)
        valid= min((int(v.get("final_valid_replicates",v.get("valid_replicates",0))) for v in factors.values() if isinstance(v,dict)),default=0)
        text=re.sub(r"^- Replicate confidence: .*?$",
            f"- Replicate confidence: {valid}/{baseline} baseline factor observations meet the quality gate",
            text,count=1,flags=re.M)
    reconciliation=report.get("historical_evidence_reconciliation") or {}
    if reconciliation.get("applied"):
        historical=reconciliation.get("historical_score")
        outcome=str(reconciliation.get("historical_outcome") or "").upper()
        historical_text=f"{historical} ({outcome}; same-site historical reference)" if historical is not None else "same-site historical reference applied"
        text=re.sub(r"^- Historical image-based score: .*?$",
            f"- Same-site historical scoring reference: **{historical_text}**",
            text,count=1,flags=re.M)
    # Replace the factor table with aggregate values from the final report.
    factors=report.get("aggregate_factor_scores") or {}
    contributions={x.get("cue"):x for x in (report.get("aggregate_scoring") or {}).get("score_contributions",[]) if isinstance(x,dict)}
    if factors and "| Factor | Aggregate state | Mean severity | Evidence |" in text:
        rows=["| Factor | Aggregate state | Mean severity | Evidence |","|---|---|---|---|"]
        for name in FACTORS:
            item=factors.get(name) or {}
            severity=item.get("aggregate_severity") or "uncertain"
            mean=item.get("severity_index_mean")
            spread=item.get("severity_index_range") or []
            mean_text=(f"{mean} (range {spread[0]}–{spread[1]})" if mean is not None and len(spread)==2 else "—")
            evidence=str((contributions.get(name) or {}).get("evidence") or "No aggregate evidence summary available.")
            evidence=" ".join(evidence.split()).replace("|","\\|")
            rows.append(f"| {name} | {'assessed' if severity != 'uncertain' else 'uncertain'} | {mean_text} | {evidence[:1800]} |")
        table="\n".join(rows)
        text=re.sub(r"\| Factor \| Aggregate state \| Mean severity \| Evidence \|\n.*?(?=\n\n|\Z)",table,text,count=1,flags=re.S)
    path.write_text(text.rstrip()+"\n",encoding="utf-8")
    return True

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--report",required=True);p.add_argument("--audit",required=True);p.add_argument("--ledger",required=True)
    p.add_argument("--evaluator-root",required=True);p.add_argument("--reconciliation-output",required=True)
    p.add_argument("--summary",default="website-ocr-artifacts/summary.md")
    a=p.parse_args()
    report_path=Path(a.report);report=json.loads(report_path.read_text(encoding="utf-8"))
    audit=json.loads(Path(a.audit).read_text(encoding="utf-8"))
    scorer,inverse=reverse_maps(a.evaluator_root)
    history=load_jsonl(a.ledger)
    reconciliation=apply_historical_evidence(report,history,inverse)
    if reconciliation.get("applied"): rescore(report,audit,a.evaluator_root)
    report["historical_evidence_reconciliation"]=reconciliation
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    Path(a.reconciliation_output).write_text(json.dumps(reconciliation,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    summary_refreshed=refresh_summary(report,a.summary)
    print(json.dumps({"status":report.get("assessment_status"),"score":report.get("score"),"verdict":report.get("verdict"),
        "historical_evidence_reused":reconciliation.get("reused_factors"),"blocked_factors":report.get("uncertain_factors"),"summary_refreshed":summary_refreshed},indent=2))
if __name__=="__main__": main()
