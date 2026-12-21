#!/usr/bin/env python3
"""Run the blinded nine-site cohort through the exact git-chatgpt production NIM entry-point logic."""
from __future__ import annotations
import json, os
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path("cohort-artifact")
OUT=Path("nim-nine-site-production-artifacts")
PRODUCTION_TOOLS=Path("production/tools").resolve()
import sys
sys.path.insert(0,str(PRODUCTION_TOOLS))
import nim_visual_review
import nim_visual_cue_calibration_v9 as v9_cues
import run_nim_visual_review as production_runner

SOURCE_RUN=50563107733
SOURCE_ARTIFACT=17342678954
SOURCE_NAME="lead-hunt-chatgpt-chunk-trial-20261219-nine-site-r1-50563107733"
PRODUCTION_VIEWS=(
 "desktop_top","desktop_mid","desktop_lower","desktop_bottom",
 "mobile_top","mobile_mid","mobile_lower","mobile_bottom",
 "desktop_scroll_sequence","mobile_scroll_sequence",
 "desktop_bottom_text_detail","mobile_bottom_text_detail",
)

def main():
    manifest=json.loads((ROOT/"RUN_MANIFEST.json").read_text(encoding="utf-8"))
    rows=[json.loads(line) for line in (ROOT/"CANDIDATE_LEDGER.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    if manifest.get("target_count")!=9 or len(rows)!=9:
        raise SystemExit("Expected exactly the original nine-site source cohort.")
    key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()
    if not key: raise SystemExit("NVIDIA_NIM_API_KEY is unavailable.")
    # Match the production runner's runtime rubric patch exactly.
    nim_visual_review.CUE_QUESTIONS=v9_cues.CUE_QUESTIONS
    nim_visual_review.cue_factor_severities=v9_cues.cue_factor_severities
    nim_visual_review.make_cue_prompt=v9_cues.make_cue_prompt
    nim_visual_review.SCREEN_NAMES=PRODUCTION_VIEWS
    OUT.mkdir(parents=True,exist_ok=True)
    results={}; capture_audit={}; human_reference={}
    started=datetime.now(timezone.utc).isoformat()
    for index,candidate in enumerate(rows,1):
        candidate_id=str(candidate.get("candidate_id") or "")
        if not candidate_id: raise SystemExit(f"Source row {index} has no candidate_id.")
        site_id=f"site_{index}"
        review_dir=OUT/"sites"/site_id
        review_dir.mkdir(parents=True,exist_ok=True)
        # Use production's own fresh browser recapture, navigation probe, staged-scroll
        # probe, 12-view assembly, and capture manifest. Do not crop the old full-page
        # images into substitutes for live viewport captures.
        nim_dir,nim_manifest=production_runner.capture_nim_screenshots_fresh(
            ROOT,candidate_id,candidate,review_dir
        )
        fresh_capture_manifest=nim_manifest.get("recapture_manifest") or {}
        fresh_page_flow={
            str(item.get("viewport")):item.get("page_flow")
            for item in (fresh_capture_manifest.get("screenshots") or [])
            if item.get("viewport") in {"desktop","mobile"} and isinstance(item.get("page_flow"),dict)
        }
        nim_candidate=dict(candidate)
        if fresh_page_flow:
            nim_candidate["visual_page_flow"]={
                **(candidate.get("visual_page_flow") or {}),**fresh_page_flow
            }
        # Same page-flow summary, v9 rubric, audit-derived factors, and floors as production.
        page_flow_context=str(production_runner.summarize_page_flow(nim_manifest.get("images",[])))
        short_pages=[
            viewport for viewport,coverage in (nim_manifest.get("capture_coverage") or {}).items()
            if isinstance(coverage,dict) and coverage.get("status")=="short_page_no_mid_view"
        ]
        if short_pages:
            page_flow_context+=(
                "\nCapture coverage note: "+", ".join(sorted(short_pages))
                +" has no vertical scroll range. Repeated positions are not distinct vertical evidence; "
                "do not infer unseen content."
            )
        audit_factors={
            "broken_images":production_runner.broken_image_audit_factor(candidate,[])
        }
        mobile_navigation_audit=nim_manifest.get("mobile_navigation_audit") or {}
        if mobile_navigation_audit.get("status")=="confirmed_unusable":
            audit_factors["interactions"]={
                "state":"assessed","severity":"severe","source":"script_audit",
                "evidence":str(mobile_navigation_audit.get("evidence") or
                    "A safe mobile menu-toggle probe did not expose usable navigation links.")
            }
        elif mobile_navigation_audit.get("status")=="menu_opened_with_visible_links":
            audit_factors["interactions"]={
                "state":"assessed","severity":"none","source":"script_audit",
                "evidence":str(mobile_navigation_audit.get("evidence") or
                    "The mobile menu toggle opened and exposed visible navigation links.")
            }
        else:
            audit_factors["interactions"]={
                "state":"not_applicable","severity":None,"source":"script_audit",
                "evidence":"The bounded mobile navigation probe did not establish a menu interaction result: "+
                    str(mobile_navigation_audit.get("status") or "not assessed")+"."
            }
        nim=nim_visual_review.evaluate(
            nim_candidate,nim_dir,key,replicate_count=3,
            audit_factor_assessments=audit_factors,
            page_flow_context=page_flow_context,
            diagnostics_dir=review_dir/"nim-replicate-diagnostics"
        )
        audit_summary=nim_visual_review.script_audit_summary(candidate)
        copyright_signal=audit_summary.get("copyright_footer_signal") or {}
        nim=production_runner.apply_v9_floors(
            nim,nim_manifest,str((candidate.get("hero_media") or {}).get("status") or "unknown"),
            copyright_signal,mobile_navigation_audit
        )
        if nim.get("status")!="passed" or nim.get("replicates_completed")!=3:
            raise SystemExit(f"{site_id}: production NIM did not complete all three replicates.")
        score=nim.get("score")
        if not isinstance(score,(int,float)) or not 0<=score<=100:
            raise SystemExit(f"{site_id}: invalid production score {score!r}.")
        expected="pass" if score<50 else "medium" if score<75 else "high"
        if nim.get("verdict")!=expected:
            raise SystemExit(f"{site_id}: production verdict does not match score thresholds.")
        nim["candidate_id"]=candidate_id
        nim["capture_coverage"]=nim_manifest.get("capture_coverage") or {}
        nim["views_used"]=list(PRODUCTION_VIEWS)
        (review_dir/"nim-review.json").write_text(json.dumps(nim,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        view_entries={str(item.get("view")):item for item in nim_manifest.get("images",[]) if isinstance(item,dict)}
        results[site_id]={
            "business_name":candidate.get("business_name"),
            "website":candidate.get("final_url") or candidate.get("canonical_url"),
            "score":score,"verdict":nim["verdict"],
            "replicate_scores":nim.get("replicate_scores"),
            "mean_score":nim.get("mean_score"),
            "replicates_required":nim.get("replicates_required"),
            "replicates_completed":nim.get("replicates_completed"),
            "replicate_aggregation":nim.get("replicate_aggregation"),
            "production_scorecard":nim,
            "views_used":list(PRODUCTION_VIEWS),
            "capture_coverage":nim.get("capture_coverage"),
            "screenshot_manifest":nim_manifest,
        }
        capture_audit[site_id]={
            "method_version":nim_manifest.get("method_version"),
            "capture_coverage":nim_manifest.get("capture_coverage"),
            "mobile_navigation_audit":mobile_navigation_audit,
            "views":{name:view_entries.get(name) for name in PRODUCTION_VIEWS},
            "source_images_untouched":True,
        }
        # Read human labels only after NIM has completed; never include them in candidate/evaluator input.
        human=candidate.get("human_review") or {}
        human_reference[site_id]={
            "stored_decision":human.get("decision"),"basis":human.get("basis"),
            "note":"Post-hoc reference only; excluded from all NIM prompts and evaluator inputs."
        }
        print(json.dumps({"site_id":site_id,"score":score,"verdict":nim["verdict"],
            "replicate_scores":nim.get("replicate_scores"),"views":len(PRODUCTION_VIEWS)}),flush=True)
    report={
        "created_at":datetime.now(timezone.utc).isoformat(),"started_at":started,
        "source_artifact_run_id":SOURCE_RUN,"source_artifact_id":SOURCE_ARTIFACT,
        "source_artifact_name":SOURCE_NAME,"source_manifest":manifest,
        "production_source_branch":"git-chatgpt",
        "production_entry_point":"tools/run_nim_visual_review.py",
        "production_evaluator":"tools/nim_visual_review.py",
        "production_cue_inventory":"tools/nim_visual_cue_calibration_v9.py",
        "production_scorer":"tools/visual_factor_scoring.py",
        "production_aggregation":"tools/visual_replicate_aggregation.py",
        "model":"nvidia/nemotron-3.5-super-vl-120b-a12b",
        "views_per_replicate":len(PRODUCTION_VIEWS),
        "views":list(PRODUCTION_VIEWS),
        "core_replicates_per_site":3,
        "core_image_inputs_per_site":len(PRODUCTION_VIEWS)*3,
        "core_image_inputs_total":len(PRODUCTION_VIEWS)*3*len(results),
        "supplemental_calibration_and_service_card_calls":"Production evaluator enabled; uses same 12-view image set.",
        "source_images_preserved":18,"site_count":len(results),
        "human_labels_sent_to_nim":False,
        "site_results":results,"capture_audit":capture_audit,
        "post_hoc_human_reference":human_reference,
    }
    (OUT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    lines=[
        "# Nine-site production NIM benchmark","",
        f"- Source cohort: run {SOURCE_RUN}, artifact {SOURCE_ARTIFACT}; original 18 source images preserved",
        "- Exact production v9 entry-point logic, cue inventory, scorer, replicate aggregation, and calibrated floors",
        "- Fresh production browser capture: 12 named views per replicate",
        f"- Three core replicates/site: {len(PRODUCTION_VIEWS)*3} image inputs/site; {len(PRODUCTION_VIEWS)*3*len(results)} total",
        "- Production supplemental calibration and three service-card calls enabled",
        "- Human labels sent to NIM: No","",
        "| Site | Score / 100 | Production verdict | Replicate scores |",
        "|---|---:|---|---|"
    ]
    for sid,item in results.items():
        lines.append(f"| {item['business_name']} | {item['score']} | {item['verdict'].title()} | {', '.join(map(str,item['replicate_scores'] or []))} |")
    lines += ["","Human reference labels are included only in the post-hoc section after each site's NIM assessment."]
    (OUT/"report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    Path(os.environ.get("GITHUB_STEP_SUMMARY",str(OUT/"summary.md"))).write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"status":"complete","sites":len(results),
        "views_per_replicate":len(PRODUCTION_VIEWS),"core_image_inputs_total":len(PRODUCTION_VIEWS)*3*len(results),
        "human_labels_sent_to_nim":False}),flush=True)

if __name__=="__main__": main()
