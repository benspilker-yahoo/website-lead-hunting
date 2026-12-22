#!/usr/bin/env python3
"""Lawson fixed-factors-v25 assessment using OCR/DOM/CV evidence and text-only NIM transport."""
from __future__ import annotations
import argparse, asyncio, csv, json, os, sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
TARGET={"business":"Lawson Flooring","location":"Indiana","website":"https://lawsonflooringin.com/","human_label":"high","human_review_note":""}
VIEWS=("desktop_top","desktop_mid","desktop_lower","mobile_top","mobile_mid","mobile_lower","desktop_scroll")
MODEL="nvidia/nemotron-3.5-super-vl-120b-a12b"
MODEL_ALIAS={"private/nvidia/nemotron-3.5-super-120b-a12b":MODEL}
REQUEST_LOG=[]
def now(): return datetime.now(timezone.utc).isoformat()
def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
def text_only_post(api_key,prompt,max_tokens=8192,state=None,assets=None):
    prompt=str(prompt)
    for old,new in (
        ("actual screenshot image payloads","OCR/DOM/CV evidence only; no images are attached"),
        ("attached website screenshots","supplied OCR/DOM/CV evidence packet"),
        ("attached screenshots","supplied OCR/DOM/CV evidence"),
        ("same seven screenshot images","same seven OCR/CV evidence views"),
        ("Inspect screenshots directly","Do not claim to inspect screenshots; use only supplied OCR/DOM/CV evidence"),
        ("inspect the actual website screenshots","assess only supplied OCR/DOM/CV text evidence")):
        prompt=prompt.replace(old,new)
    body={"model":MODEL,"messages":[
        {"role":"system","content":"Assess websites using only OCR text, browser DOM facts, and numeric computer-vision measurements supplied by the user. No screenshots or image payloads are provided. Do not claim to see photos or infer photo subjects. Use not_visible/unclear when evidence is insufficient."},
        {"role":"user","content":prompt}],"temperature":0,"top_p":1,"max_tokens":max_tokens,"stream":False,
        "chat_template_kwargs":{"enable_thinking":False}}
    wire=json.dumps(body,ensure_ascii=False).encode("utf-8")
    if b"image_url" in wire or b"data:image" in wire or not isinstance(body["messages"][1]["content"],str):
        raise RuntimeError("Text-only transport invariant violated.")
    req=Request("https://integrate.api.nvidia.com/v1/chat/completions",data=wire,headers={
        "Authorization":"Bearer "+api_key,"Content-Type":"application/json","Accept":"application/json"},method="POST")
    entry={"request_number":len(REQUEST_LOG)+1,"request_bytes":len(wire),"image_payloads_sent":False,
           "content_type":"plain_text_string","started_at":now()}
    try:
        with urlopen(req,timeout=240) as response:
            payload=json.loads(response.read().decode("utf-8",errors="replace"))
            entry.update({"http_status":response.status,"returned_model":payload.get("model"),
                          "usage":payload.get("usage") or {},"status":"success"})
        choices=payload.get("choices") or []
        if not choices: raise ValueError("NIM text-only response contained no completion choices.")
        content=(choices[0].get("message") or {}).get("content") or ""
        if isinstance(content,list): content="".join(x.get("text","") for x in content if isinstance(x,dict))
        if not isinstance(content,str) or not content.strip(): raise ValueError("NIM text-only response contained empty message content.")
        entry["response_chars"]=len(content); REQUEST_LOG.append(entry)
        print(json.dumps({"event":"text_only_nim_request","request_number":entry["request_number"],
            "http_status":entry["http_status"],"response_chars":len(content),"image_payloads_sent":False}),flush=True)
        return payload,content
    except HTTPError as exc:
        entry.update({"status":"failed","http_status":exc.code,"error":"HTTPError"}); REQUEST_LOG.append(entry)
        raise RuntimeError("NVIDIA NIM text-only request returned HTTP "+str(exc.code)+"; body suppressed.") from None
    except (URLError,TimeoutError) as exc:
        entry.update({"status":"failed","error":type(exc).__name__}); REQUEST_LOG.append(entry)
        raise RuntimeError("NVIDIA NIM text-only request failed ("+type(exc).__name__+").") from None
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--run-dir",type=Path,required=True); p.add_argument("--output",type=Path,required=True)
    p.add_argument("--evaluator-root",type=Path,default=Path("evaluator-v25")); args=p.parse_args()
    tools_dir=args.evaluator_root.resolve()/"tools"
    if not tools_dir.is_dir(): raise SystemExit("Pinned v25 evaluator tools are missing.")
    sys.path.insert(0,str(tools_dir)); sys.path.insert(0,str(Path(__file__).resolve().parent))
    import capture_human_high_calibration as capture
    import nim_visual_review as review
    import nim_visual_cue_calibration_v9 as v9
    import run_nim_visual_review as runner
    import nim_text_evidence_adapter as adapter
    from visual_factor_scoring import ASSESSMENT_VERSION
    if ASSESSMENT_VERSION!="fixed-factors-v25": raise SystemExit("Unexpected scoring contract: "+ASSESSMENT_VERSION)
    key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()
    if not key: raise SystemExit("NVIDIA_API_KEY secret is unavailable.")
    review.CUE_QUESTIONS=v9.CUE_QUESTIONS; review.cue_factor_severities=v9.cue_factor_severities
    review.make_cue_prompt=v9.make_cue_prompt; review.SCREEN_NAMES=VIEWS
    run_dir=args.run_dir.resolve(); run_dir.mkdir(parents=True,exist_ok=True)
    target_csv=run_dir/"lawson-target.csv"
    with target_csv.open("w",encoding="utf-8",newline="") as h:
        w=csv.DictWriter(h,fieldnames=["business","location","website","human_label","human_review_note"])
        w.writeheader(); w.writerow(TARGET)
    asyncio.run(capture.capture_run(argparse.Namespace(targets_csv=target_csv,labels_csv=None,run_dir=run_dir,
        target_url=None,blind_identifiers=True)))
    ledger=run_dir/"CANDIDATE_LEDGER.jsonl"
    candidates=[json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines() if x.strip()]
    if len(candidates)!=1: raise RuntimeError("Expected exactly one Lawson candidate; found "+str(len(candidates)))
    candidate=candidates[0]; final_url=candidate.get("final_url") or candidate.get("canonical_url") or TARGET["website"]
    host=(urlsplit(final_url).hostname or "").casefold().removeprefix("www.")
    if host!="lawsonflooringin.com" or candidate.get("site_check_status")!="loaded":
        raise RuntimeError("Lawson capture failed host/load validation: "+json.dumps({
            "host":host,"capture_status":candidate.get("site_check_status"),"capture_error":candidate.get("capture_error")}))
    review_dir=run_dir/"reviews"/candidate["candidate_id"]
    screenshot_dir,manifest=runner.capture_nim_screenshots_fresh(run_dir,candidate["candidate_id"],candidate,review_dir)
    packet,audit=adapter.build_text_evidence(screenshot_dir,VIEWS,final_url)
    packet.update({"candidate_id":candidate.get("candidate_id"),"business_name":candidate.get("business_name") or TARGET["business"],
        "capture_metadata":manifest,"evidence_mode":"ocr_dom_cv_text_only","screenshots_sent_to_nim":False})
    audit["interactions"]={"state":"not_applicable","severity":None,"source":"script_audit",
        "evidence":"No separate interaction test was run; no interaction finding is inferred."}
    write_json(args.output.parent/"evidence-full.json",packet); write_json(args.output.parent/"audit.json",audit)
    adapter._post_text=text_only_post
    original_prompt=adapter._cue_prompt
    adapter._cue_prompt=lambda: original_prompt().replace(
        "The request includes actual screenshot image payloads for exactly these seven capture views:",
        "The request includes OCR/DOM/CV text evidence for exactly these seven captured views; no screenshot images are sent:")
    adapter.install_text_only_nim(packet,audit,key)
    adapter.CURRENT_PACKET["screenshots_sent_to_nim"]=False
    adapter.CURRENT_PACKET["evidence_mode"]="ocr_dom_cv_text_only"
    original_evaluate=adapter.ORIGINAL_EVALUATE
    def evaluate_text_only(record,shot_dir,request_key,replicate_count=1,audit_factor_assessments=None,
        page_flow_context="not available",diagnostics_dir=None):
        record["visual_page_flow"]=audit.get("visual_page_flow") or {}; record["hero_media"]=audit.get("hero_media") or {}
        record["signals"]=audit.get("signals") or {}; record["site_checks"]=dict(record.get("site_checks") or {})
        record["site_checks"]["copyright_footer_signal"]=audit.get("copyright_footer_signal") or {}
        record["copyright_footer_signal"]=audit.get("copyright_footer_signal") or {}
        result=original_evaluate(record,shot_dir,request_key,replicate_count=replicate_count,
            audit_factor_assessments=audit,page_flow_context=page_flow_context,
            diagnostics_dir=diagnostics_dir or (shot_dir/"text-only-diagnostics"))
        result["evidence_mode"]="ocr_dom_cv_text_only"; result["image_payloads_sent_to_nim"]=False
        for rep in result.get("replicates",[]):
            rep["evidence_mode"]="ocr_dom_cv_text_only"; rep["image_payloads_sent_to_nim"]=False
            for group in (rep.get("factors") or {},(rep.get("scoring") or {}).get("factors") or {}):
                for factor in group.values():
                    factor["evidence_mode"]="ocr_dom_cv_text_only"
                    factor["evidence_source"]="OCR from captured views plus desktop/mobile DOM and local CV measurements"
        return result
    review.evaluate=evaluate_text_only
    record={k:v for k,v in candidate.items() if k!="human_review"}
    result=review.evaluate(record,screenshot_dir,key,replicate_count=1,audit_factor_assessments=audit,
        page_flow_context=json.dumps(audit.get("visual_page_flow") or {},separators=(",",":")),
        diagnostics_dir=review_dir/"text-only-diagnostics")
    scores=result.get("replicate_scores") or []
    if result.get("status")!="passed" or len(scores)!=1 or result.get("score") is None:
        raise RuntimeError("v25 scorer did not produce one complete score: "+json.dumps({
            "status":result.get("status"),"score":result.get("score"),
            "errors":result.get("errors"),"uncertain_factors":result.get("uncertain_factors")}))
    returned=result.get("model")
    report={"benchmark":"lawson-fixed-factors-v25-ocr-dom-cv-text-only","site":"Lawson Flooring","website":final_url,
        "capture_status":"loaded","scoring_contract":ASSESSMENT_VERSION,"pinned_evaluator_commit":"cfffb542507a760ae525ee70949b50b8bdbd96c9",
        "requested_model":review.REQUESTED_MODEL,"returned_model":returned,
        "model_identity_verified":MODEL_ALIAS.get(str(returned),str(returned))==review.REQUESTED_MODEL,
        "replicates_required":1,"replicates_completed":1,"replicate_scores":scores,"score":result.get("score"),
        "verdict":result.get("verdict"),"mean_score":result.get("mean_score"),"result":result,
        "evidence_mode":"ocr_dom_cv_text_only","image_payloads_sent_to_nim":False,
        "text_only_request_count":len(REQUEST_LOG),"text_only_requests":REQUEST_LOG,
        "captured_views":list(VIEWS),"capture_coverage":manifest.get("capture_coverage"),"finished_at":now()}
    write_json(args.output,report)
    factors=((result.get("replicates") or [{}])[0].get("factors") or {})
    lines=["# Lawson Flooring — v25 OCR/DOM/CV text-only assessment","",
        f"- Score: **{report['score']} / 100**",f"- Band: **{report['verdict']}**",
        f"- Scoring contract: {ASSESSMENT_VERSION}","- Replicates: **1**",f"- Model: {returned}",
        "- Image payloads sent: **No**",f"- Text-only NIM requests: **{len(REQUEST_LOG)}**","",
        "| Factor | State | Severity | Evidence |","|---|---|---|---|"]
    for name,item in factors.items():
        lines.append(f"| {name} | {item.get('state')} | {item.get('severity')} | {str(item.get('evidence') or '').replace('|','/')} |")
    (args.output.parent/"summary.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"status":"success","score":report["score"],"verdict":report["verdict"],
        "replicate_scores":scores,"scoring_contract":ASSESSMENT_VERSION,"evidence_mode":"ocr_dom_cv_text_only",
        "image_payloads_sent_to_nim":False,"text_only_request_count":len(REQUEST_LOG)},indent=2),flush=True)
if __name__=="__main__": raise SystemExit(main())
