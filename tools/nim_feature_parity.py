#!/usr/bin/env python3
"""Question-by-question parity reporting for OCR/DOM/CV versus image-based NIM."""
from __future__ import annotations
import argparse, json
from collections import Counter
from pathlib import Path

VALID={"yes","no","not_visible"}

def _replicates(report):
    return [r for r in (report.get("replicates") or []) if isinstance(r,dict)] if isinstance(report,dict) else []

def _answers(rep):
    return {str(k):str(v).strip().casefold() for k,v in (rep.get("cue_answers") or {}).items()}

def _majority(values):
    clean=[v for v in values if v in VALID]
    if not clean: return "not_visible"
    counts=Counter(clean); top=max(counts.values())
    winners=sorted(k for k,v in counts.items() if v==top)
    return winners[0] if len(winners)==1 else "not_visible"

def build_question_parity(candidate_report, original_questions, reference_report=None,
                          reference_label="image_based_reference"):
    candidate_reps=_replicates(candidate_report)
    reference_reps=_replicates(reference_report) if reference_report else []
    candidate_answers=[_answers(r) for r in candidate_reps]
    reference_answers=[_answers(r) for r in reference_reps]
    rows=[]
    for factor, entries in original_questions.items():
        for cue_id, question in entries:
            cand=[a.get(cue_id) for a in candidate_answers]
            ref=[a.get(cue_id) for a in reference_answers]
            cand_majority=_majority(cand)
            ref_majority=_majority(ref) if reference_reps else None
            rows.append({
                "factor_group":factor,"cue_id":cue_id,"question":question,
                "candidate_answers":cand,"candidate_majority":cand_majority,
                "candidate_evidence":[(r.get("cue_evidence") or {}).get(cue_id,"") for r in candidate_reps],
                "reference_answers":ref if reference_reps else [],
                "reference_majority":ref_majority,
                "agreement":(cand_majority==ref_majority) if reference_reps else None,
                "status":("match" if cand_majority==ref_majority else "mismatch") if reference_reps else "awaiting_reference",
                "missing_candidate_replicates":[i+1 for i,a in enumerate(candidate_answers) if cue_id not in a],
            })
    matched=sum(1 for r in rows if r["agreement"] is True)
    compared=sum(1 for r in rows if r["agreement"] is not None)
    answered=sum(1 for a in candidate_answers for r in rows if a.get(r["cue_id"]) in VALID)
    return {
        "schema_version":"nim-question-parity-v1","reference_label":reference_label,
        "reference_available":bool(reference_reps),
        "comparison_status":"compared" if reference_reps else "awaiting_reference",
        "original_question_count":len(rows),"candidate_replicates":len(candidate_reps),
        "reference_replicates":len(reference_reps),"agreement_count":matched,
        "compared_question_count":compared,
        "agreement_percent":round(100*matched/compared,1) if compared else None,
        "candidate_answer_coverage_percent":round(100*answered/max(1,len(rows)*len(candidate_answers)),1) if candidate_answers else 0.0,
        "questions":rows,
    }

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--candidate-report",type=Path,required=True)
    p.add_argument("--original-questions",type=Path,required=True)
    p.add_argument("--reference-report",type=Path)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    candidate=json.loads(args.candidate_report.read_text(encoding="utf-8"))
    questions=json.loads(args.original_questions.read_text(encoding="utf-8"))
    reference=json.loads(args.reference_report.read_text(encoding="utf-8")) if args.reference_report else None
    result=build_question_parity(candidate,questions,reference_report=reference)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({k:result[k] for k in ("comparison_status","original_question_count","candidate_replicates","reference_replicates","agreement_percent","candidate_answer_coverage_percent")},indent=2))
if __name__=="__main__": main()
