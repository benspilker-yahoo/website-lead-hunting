#!/usr/bin/env python3
"""Single-call Lawson visual inference smoke test; intentionally skips multi-call scoring extras."""
from __future__ import annotations
import argparse, asyncio, base64, csv, json, os, sys, uuid
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image, ImageOps

TARGET = {"business":"Lawson Flooring","location":"Indiana","website":"https://lawsonflooringin.com/","human_label":"high","human_review_note":""}
EXPECTED_HOST = "lawsonflooringin.com"
SCREENS = ("desktop_top","desktop_mid","desktop_lower","desktop_bottom","mobile_top","mobile_mid","mobile_lower","mobile_bottom","desktop_scroll_sequence","mobile_scroll_sequence","desktop_bottom_text_detail","mobile_bottom_text_detail")

def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def main() -> int:
    p=argparse.ArgumentParser()
    p.add_argument("--run-dir",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--evaluator-root",type=Path,default=Path("evaluator-v25"))
    args=p.parse_args()
    tools_dir=args.evaluator_root.resolve()/"tools"
    if not tools_dir.is_dir():
        raise SystemExit(f"Pinned evaluator tools missing: {tools_dir}")
    sys.path.insert(0,str(tools_dir))
    import capture_human_high_calibration as capture
    import nim_visual_review
    import nim_visual_cue_calibration_v9 as v9_cues
    import run_nim_visual_review as runner
    from visual_factor_scoring import ASSESSMENT_VERSION
    if ASSESSMENT_VERSION != "fixed-factors-v25":
        raise SystemExit(f"Unexpected scoring contract: {ASSESSMENT_VERSION}")
    key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()
    if not key:
        raise SystemExit("NVIDIA_API_KEY secret is unavailable.")
    if (urlsplit(TARGET["website"]).hostname or "").casefold().removeprefix("www.") != EXPECTED_HOST:
        raise SystemExit("Embedded Lawson host mismatch.")
    run_dir=args.run_dir.resolve()
    run_dir.mkdir(parents=True,exist_ok=True)
    targets=run_dir/"private-high-targets.csv"
    with targets.open("w",encoding="utf-8",newline="") as h:
        w=csv.DictWriter(h,fieldnames=["business","location","website","human_label","human_review_note"])
        w.writeheader(); w.writerow(TARGET)
    asyncio.run(capture.capture_run(argparse.Namespace(targets_csv=targets,labels_csv=None,run_dir=run_dir,target_url=None,blind_identifiers=True)))
    ledger=run_dir/"CANDIDATE_LEDGER.jsonl"
    candidates=[json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(candidates)!=1:
        raise SystemExit(f"Expected one Lawson site candidate; found {len(candidates)}.")
    candidate=candidates[0]
    if candidate.get("site_check_status")!="loaded":
        raise RuntimeError(candidate.get("capture_error") or "Lawson capture did not load.")
    nim_visual_review.CUE_QUESTIONS=v9_cues.CUE_QUESTIONS
    nim_visual_review.cue_factor_severities=v9_cues.cue_factor_severities
    nim_visual_review.make_cue_prompt=v9_cues.make_cue_prompt
    nim_visual_review.SCREEN_NAMES=SCREENS
    review_dir=run_dir/"reviews"/candidate["candidate_id"]
    screenshot_dir,manifest=runner.capture_nim_screenshots_fresh(run_dir,candidate["candidate_id"],candidate,review_dir)
    refs,assets={},{}
    prepared_bytes=0
    for name in SCREENS:
        path=screenshot_dir/f"{name}.jpg"
        if not path.is_file():
            raise FileNotFoundError(f"Required visual input missing: {name}.jpg")
        with Image.open(path) as original:
            image=ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((1568,1568),Image.Resampling.LANCZOS)
            from io import BytesIO
            buf=BytesIO(); image.save(buf,format="JPEG",quality=86,optimize=True,progressive=False)
            payload=buf.getvalue()
        prepared_bytes+=len(payload)
        ref="nim-"+uuid.uuid4().hex
        refs[name]=ref
        assets[ref]={"type":"image","format":"jpg","data_base64":base64.b64encode(payload).decode("ascii")}
    if prepared_bytes*4//3>30*1024*1024:
        raise ValueError("Prepared visual inputs exceed the safe NIM request-size budget.")
    record={k:v for k,v in candidate.items() if k!="human_review"}
    state={
        "business":record.get("business_name"),
        "website":record.get("final_url") or record.get("canonical_url"),
        "screenshots":refs,
        "instruction":f"Judge visual design only from these supplied screenshots: {', '.join(SCREENS)}. Do not browse or infer unseen content. Use the explicitly supplied responsive-navigation geometry audit as source-backed evidence for that cue.",
        "page_flow_context":str(runner.summarize_page_flow(manifest.get("images") or [])),
        "responsive_navigation_audit":(record.get("site_checks") or {}).get("responsive_navigation_audit") or ((record.get("evidence") or {}).get("site_checks") or {}).get("responsive_navigation_audit") or {},
    }
    requested=nim_visual_review.REQUESTED_MODEL
    # First verify the same API key and model with a tiny text-only request.
    text_body={"model":requested,"messages":[{"role":"user","content":"Reply with exactly OK."}],"temperature":0.0,"max_tokens":8,"stream":False}
    text_request=Request(nim_visual_review.API_URL,data=json.dumps(text_body).encode("utf-8"),headers={"Authorization":f"Bearer {key}","Content-Type":"application/json","Accept":"application/json"},method="POST")
    text_probe={}
    try:
        with urlopen(text_request,timeout=60) as http_response:
            text_payload=json.loads(http_response.read().decode("utf-8"))
            text_probe={"status":"success","http_status":http_response.status,"returned_model":text_payload.get("model"),"response_text":str(((text_payload.get("choices") or [{}])[0].get("message") or {}).get("content") or "")[:200]}
    except HTTPError as exc:
        body=exc.read(2048).decode("utf-8","replace")
        text_probe={"status":"failed","http_status":exc.code,"response_body":body[:1000]}
    write_json(args.output.parent/"text-only-probe.json",text_probe)
    base_report={"benchmark":"lawson-single-inference-smoke-test","created_at":datetime.now(timezone.utc).isoformat(),
        "site":"Lawson Flooring","website":state["website"],"capture_status":"loaded","capture_failures":0,
        "scoring_contract_reference":ASSESSMENT_VERSION,"requested_model":requested,
        "text_only_probe":text_probe,"capture_coverage":manifest.get("capture_coverage"),
        "screenshots_sent":list(SCREENS),
        "note":"This diagnostic distinguishes basic API/key access from image-input inference. It is not a final historical site score."}
    if text_probe.get("status")!="success":
        base_report.update({"inference_status":"text_probe_failed","inference_success":False})
        write_json(args.output,base_report)
        raise RuntimeError(f"Text-only NIM probe failed with HTTP {text_probe.get('http_status')}.")
    # Exactly one primary visual-model judgment. No supplemental calibration or card-density batches.
    try:
        response=nim_visual_review.request_nim(key,state,assets)
    except Exception as exc:
        base_report.update({"inference_status":"visual_inference_failed","inference_success":False,
            "visual_inference_error":f"{type(exc).__name__}: {str(exc)[:1000]}"})
        write_json(args.output,base_report)
        raise
    if not isinstance(response,dict) or not response.get("model") or not isinstance(response.get("answers"),dict) or not response.get("cue_answers"):
        base_report.update({"inference_status":"incomplete_response","inference_success":False})
        write_json(args.output,base_report)
        raise RuntimeError("NIM returned an incomplete visual inference response.")
    aliases={"private/nvidia/nemotron-3.5-super-120b-a12b":requested}
    returned=str(response.get("model") or "").strip()
    normalized=aliases.get(returned,returned)
    report={**base_report,
        "returned_model":returned,"model_identity_verified":normalized==requested,
        "inference_status":"success","inference_success":True,
        "primary_visual_judgments":response["answers"],"cue_answers":response["cue_answers"],
        "cue_evidence":response.get("cue_evidence") or {},"focused_recheck":response.get("focused_recheck"),
        "usage":response.get("usage") or {},
    }
    write_json(args.output,report)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    (args.output.parent/"summary.md").write_text(
        "# Lawson Flooring — single inference smoke test\n\n"
        f"- Inference: **SUCCESS**\n- Requested model: `{requested}`\n"
        f"- Returned model: `{returned}`\n- Model identity verified: **{normalized==requested}**\n"
        f"- Visual factors returned: **{len(response['answers'])}**\n"
        "- This confirms model inference only; a full v25 score follows after inference is available.\n",
        encoding="utf-8")
    print(json.dumps({"inference_status":"success","requested_model":requested,"returned_model":returned,
      "model_identity_verified":normalized==requested,"visual_factors_returned":len(response["answers"]),
      "focused_recheck_status":(response.get("focused_recheck") or {}).get("status")},indent=2),flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
