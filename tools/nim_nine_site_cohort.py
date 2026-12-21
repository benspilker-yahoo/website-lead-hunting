#!/usr/bin/env python3
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image
ROOT=Path("cohort-artifact"); SHOTS=ROOT/"screenshots"; OUT=Path("nim-nine-site-production-artifacts")
sys.path.insert(0,str(Path("production/tools").resolve()))
from prepare_chatgpt_visual_review import content_aware_mid_position, validate_source_viewport
from nim_visual_review import evaluate, SCREEN_NAMES
SOURCE_RUN=50563107733; SOURCE_ARTIFACT=17342678954
SOURCE_NAME="lead-hunt-chatgpt-chunk-trial-20261219-nine-site-r1-50563107733"
def main():
    manifest=json.loads((ROOT/"RUN_MANIFEST.json").read_text())
    rows=[json.loads(x) for x in (ROOT/"CANDIDATE_LEDGER.jsonl").read_text().splitlines() if x.strip()]
    if manifest.get("target_count")!=9 or len(rows)!=9: raise SystemExit("Expected exact nine-site cohort.")
    key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()
    if not key: raise SystemExit("NVIDIA_NIM_API_KEY unavailable.")
    OUT.mkdir(parents=True,exist_ok=True); results={}; refs={}; captures={}
    for i,row in enumerate(rows,1):
        sid=f"site_{i}"; folder=OUT/"screenshots"/sid; folder.mkdir(parents=True,exist_ok=True)
        flow=row.get("visual_page_flow") or {}; views={}
        for vp,height in (("desktop",900),("mobile",844)):
            rec=(row.get("screenshots") or {}).get(vp) or {}; source=SHOTS/Path(str(rec.get("path") or "")).name
            if not source.is_file(): raise SystemExit(f"{sid}: missing {vp} original screenshot.")
            with Image.open(source) as im:
                im=im.convert("RGB"); validate_source_viewport(vp,im.width,im.height,source)
                if im.height<height: raise SystemExit(f"{sid}: {vp} source is shorter than production crop.")
                mid,note=content_aware_mid_position(flow.get(vp) or {},im.height-height,height)
                for view,top in (("top",0),("mid",mid)):
                    target=folder/f"{vp}_{view}.jpg"
                    im.crop((0,top,im.width,top+height)).save(target,format="JPEG",quality=90,optimize=True)
                    views[f"{vp}_{view}"]={"file":target.name,"source_file":source.name,"source_top_px":top,
                        "distinct_mid_view":bool(view=="mid" and mid>0),"mid_selection":note if view=="mid" else "top"}
        record={k:row.get(k) for k in ("business_name","final_url","canonical_url","site_title","signals","evidence",
            "site_checks","visual_page_flow","hero_media","capture_method") if k in row}
        record["candidate_id"]=sid
        context=json.dumps({"desktop":flow.get("desktop") or {},"mobile":flow.get("mobile") or {}},
            ensure_ascii=False,separators=(",",":"))[:12000]
        result=evaluate(record,folder,key,replicate_count=3,page_flow_context=context,
            diagnostics_dir=OUT/"diagnostics"/sid)
        if result.get("status")!="passed" or result.get("replicates_completed")!=3:
            raise SystemExit(f"{sid}: production NIM evaluation did not complete three replicates.")
        score=result.get("score")
        if not isinstance(score,(int,float)) or not 0<=score<=100: raise SystemExit(f"{sid}: invalid score.")
        verdict="pass" if score<50 else "medium" if score<75 else "high"
        if result.get("verdict")!=verdict: raise SystemExit(f"{sid}: production verdict threshold mismatch.")
        results[sid]={"business_name":row.get("business_name"),"website":row.get("final_url") or row.get("canonical_url"),
            "score":score,"verdict":verdict,"replicate_scores":result.get("replicate_scores"),
            "mean_score":result.get("mean_score"),"replicates_completed":3,
            "replicate_aggregation":result.get("replicate_aggregation"),"production_scorecard":result,
            "screenshot_views":views}
        captures[sid]=views
        h=row.get("human_review") or {}
        refs[sid]={"stored_decision":h.get("decision"),"basis":h.get("basis"),
            "note":"Post-hoc only; excluded from every NIM prompt and evaluator input."}
        print(json.dumps({"site_id":sid,"score":score,"verdict":verdict,"replicates":result.get("replicate_scores")}),flush=True)
    report={"created_at":datetime.now(timezone.utc).isoformat(),"source_artifact_run_id":SOURCE_RUN,
        "source_artifact_id":SOURCE_ARTIFACT,"source_artifact_name":SOURCE_NAME,"source_manifest":manifest,
        "model":"nvidia/nemotron-3.5-super-vl-120b-a12b","production_source_branch":"git-chatgpt",
        "production_evaluator":"tools/nim_visual_review.py","production_scorer":"tools/visual_factor_scoring.py",
        "production_aggregation":"tools/visual_replicate_aggregation.py","views":list(SCREEN_NAMES),
        "core_replicates_per_site":3,"core_image_inputs_per_site":12,"core_image_inputs_total":108,
        "production_supplemental_calls_enabled":True,"source_images_preserved":18,"site_count":9,
        "human_labels_sent_to_nim":False,"site_results":results,"capture_audit":captures,
        "post_hoc_human_reference":refs}
    (OUT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    lines=["# Nine-site production-aligned NIM benchmark","",
        f"- Source: run {SOURCE_RUN}, artifact {SOURCE_ARTIFACT}; original 18 images preserved",
        "- Four production views per site; three independent core replicates per site",
        "- 12 core image inputs/site; 108 total; production supplemental calls also enabled",
        "- Human labels sent to NIM: No","","| Site | Score / 100 | Verdict | Replicate scores |","|---|---:|---|---|"]
    for sid,x in results.items(): lines.append(f"| {x['business_name']} | {x['score']} | {x['verdict'].title()} | {', '.join(map(str,x['replicate_scores'] or []))} |")
    lines += ["","Human reference labels were added only after each site's NIM evaluation."]
    (OUT/"report.md").write_text("\n".join(lines)+"\n")
    Path(os.environ.get("GITHUB_STEP_SUMMARY",str(OUT/"summary.md"))).write_text("\n".join(lines)+"\n")
    print(json.dumps({"status":"complete","sites":9,"core_image_inputs":108,"human_labels_sent_to_nim":False}),flush=True)
if __name__=="__main__": main()
