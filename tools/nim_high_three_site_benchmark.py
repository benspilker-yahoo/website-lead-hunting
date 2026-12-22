#!/usr/bin/env python3
"""Run the Lawson-only historical High NIM benchmark using the exact v25 scorer."""
from __future__ import annotations
import argparse, asyncio, csv, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

EXPECTED_HIGH_HOSTS = {"lawsonflooringin.com"}
EXPECTED_SCORER = "fixed-factors-v25"
TARGETS = [
    {"business": "Lawson Flooring", "location": "Indiana", "website": "https://lawsonflooringin.com/", "human_label": "high", "human_review_note": ""},
]
NIM_VIEWS = ("desktop_top","desktop_mid","desktop_lower","desktop_bottom","mobile_top","mobile_mid","mobile_lower","mobile_bottom","desktop_scroll_sequence","mobile_scroll_sequence","desktop_bottom_text_detail","mobile_bottom_text_detail")

def now():
    return datetime.now(timezone.utc).isoformat()

def host(url):
    return (urlsplit(url).hostname or "").casefold().removeprefix("www.")

def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--evaluator-root", type=Path, default=Path("evaluator-v25"))
    args = parser.parse_args()

    evaluator_tools = args.evaluator_root.resolve() / "tools"
    if not evaluator_tools.is_dir():
        raise SystemExit(f"Pinned v25 evaluator tools are missing: {evaluator_tools}")
    sys.path.insert(0, str(evaluator_tools))
    import capture_human_high_calibration as capture
    import nim_visual_review
    import nim_visual_cue_calibration_v9 as v9_cues
    import run_nim_visual_review as runner
    from visual_factor_scoring import ASSESSMENT_VERSION

    if ASSESSMENT_VERSION != EXPECTED_SCORER:
        raise SystemExit(f"Scorer pin mismatch: expected {EXPECTED_SCORER}, got {ASSESSMENT_VERSION}")
    key = os.environ.get("NVIDIA_NIM_API_KEY", "").strip()
    if not key:
        raise SystemExit("NVIDIA_API_KEY secret is unavailable.")

    high_rows = TARGETS
    selected = {host(row.get("website") or "") for row in high_rows}
    if len(high_rows) != 1 or selected != EXPECTED_HIGH_HOSTS:
        raise SystemExit("Embedded High-only cohort mismatch: " + json.dumps({"rows": len(high_rows), "hosts": sorted(selected)}))

    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    private_targets = run_dir / "private-high-targets.csv"
    with private_targets.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["business","location","website","human_label","human_review_note"])
        writer.writeheader()
        for row in high_rows:
            writer.writerow({"business":row.get("business",""),"location":row.get("location",""),"website":row.get("website",""),"human_label":"high","human_review_note":""})

    asyncio.run(capture.capture_run(argparse.Namespace(targets_csv=private_targets, labels_csv=None, run_dir=run_dir, target_url=None, blind_identifiers=True)))
    ledger_path = run_dir / "CANDIDATE_LEDGER.jsonl"
    candidates = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    expected_candidate_count = len(high_rows)
    if len(candidates) != expected_candidate_count:
        raise SystemExit(f"Capture ledger contains {len(candidates)} site candidates; expected exactly {expected_candidate_count}.")

    nim_visual_review.CUE_QUESTIONS = v9_cues.CUE_QUESTIONS
    nim_visual_review.cue_factor_severities = v9_cues.cue_factor_severities
    nim_visual_review.make_cue_prompt = v9_cues.make_cue_prompt
    nim_visual_review.SCREEN_NAMES = NIM_VIEWS

    report = {"benchmark":"historical-high-only","created_at":now(),"scoring_contract":ASSESSMENT_VERSION,
      "pinned_evaluator_commit":"cfffb542507a760ae525ee70949b50b8bdbd96c9",
      "requested_model":nim_visual_review.REQUESTED_MODEL,"expected_site_count":1,"replicates_per_site":1,
      "expected_band":"High","labels_hidden_from_model":True,"provider_specific_score_floors_applied":False,"sites":[]}
    expected_by_host = {host(row["website"]):row["business"] for row in high_rows}
    any_execution_failure = False

    for candidate in candidates:
        candidate_id = candidate["candidate_id"]
        site_host = host(candidate.get("final_url") or candidate.get("canonical_url") or "")
        site_result = {"candidate_id":candidate_id,"business":expected_by_host.get(site_host,candidate.get("business_name")),
          "website":candidate.get("final_url") or candidate.get("canonical_url"),"expected_band":"High",
          "capture_status":candidate.get("site_check_status"),"status":"failed"}
        try:
            if site_host not in EXPECTED_HIGH_HOSTS:
                raise ValueError(f"Unexpected candidate host: {site_host}")
            if candidate.get("site_check_status") != "loaded":
                raise RuntimeError(candidate.get("capture_error") or "Site capture did not load.")
            review_dir = run_dir / "reviews" / candidate_id
            screenshot_dir, manifest = runner.capture_nim_screenshots_fresh(run_dir,candidate_id,candidate,review_dir)
            mobile_nav = manifest.get("mobile_navigation_audit") or {}
            audit_factors = {"broken_images":runner.broken_image_audit_factor(candidate,[])}
            if mobile_nav.get("status") == "confirmed_unusable":
                audit_factors["interactions"] = {"state":"assessed","severity":"severe","source":"script_audit",
                  "evidence":str(mobile_nav.get("evidence") or "A safe mobile menu-toggle probe did not expose usable navigation links.")}
            elif mobile_nav.get("status") == "menu_opened_with_visible_links":
                audit_factors["interactions"] = {"state":"assessed","severity":"none","source":"script_audit",
                  "evidence":str(mobile_nav.get("evidence") or "The mobile menu toggle opened and exposed visible navigation links.")}
            else:
                audit_factors["interactions"] = {"state":"not_applicable","severity":None,"source":"script_audit",
                  "evidence":"The bounded mobile navigation probe did not establish a menu interaction result: "+str(mobile_nav.get("status") or "not assessed")+"."}

            model_record = {k:v for k,v in candidate.items() if k != "human_review"}
            result = None
            inference_attempts = []
            for attempt in range(1, 7):
                try:
                    result = nim_visual_review.evaluate(model_record,screenshot_dir,key,replicate_count=1,
                      audit_factor_assessments=audit_factors,page_flow_context=str(runner.summarize_page_flow(manifest.get("images") or [])),
                      diagnostics_dir=review_dir / "nim-replicate-diagnostics")
                    inference_attempts.append({"attempt":attempt,"status":"completed"})
                    break
                except RuntimeError as retry_error:
                    message = str(retry_error)
                    retryable = any(f"HTTP {code}" in message for code in (429, 500, 502, 503, 504)) or "connection failed" in message.casefold()
                    inference_attempts.append({"attempt":attempt,"status":"retryable_error" if retryable else "failed","error":message[:500]})
                    if not retryable or attempt == 6:
                        raise
                    delay = min(120, 15 * (2 ** (attempt - 1)))
                    print(json.dumps({"event":"nim_inference_retry","attempt":attempt,"next_attempt":attempt+1,"delay_seconds":delay,"error":message[:300]}), flush=True)
                    time.sleep(delay)
            if result is None:
                raise RuntimeError("NVIDIA NIM inference did not produce a result after retry attempts.")
            returned_models = sorted({str(item.get("model") or "").strip() for item in result.get("replicates",[]) if str(item.get("model") or "").strip()})
            aliases = {"private/nvidia/nemotron-3.5-super-120b-a12b":nim_visual_review.REQUESTED_MODEL}
            resolved = [aliases.get(model,model) for model in returned_models]
            identity_verified = bool(returned_models) and all(model == nim_visual_review.REQUESTED_MODEL for model in resolved)
            replicate_scores = result.get("replicate_scores") or []
            site_result.update({"status":result.get("status"),"score":result.get("score"),"verdict":result.get("verdict"),
              "replicate_scores":replicate_scores,
              "replicate_bands":["High" if value>=75 else "Medium" if value>=50 else "Pass" for value in replicate_scores],
              "replicates_completed":result.get("replicates_completed"),"inference_attempts":inference_attempts,"scoring_contract":ASSESSMENT_VERSION,
              "returned_models":returned_models,"model_identity_verified":identity_verified,
              "manual_model_identity_review_required":not identity_verified,
              "capture_coverage":manifest.get("capture_coverage"),"result":result})
            if result.get("status") != "passed" or len(replicate_scores) != 1:
                any_execution_failure = True
        except Exception as exc:
            any_execution_failure = True
            site_result["error"] = f"{type(exc).__name__}: {str(exc)[:1200]}"
        report["sites"].append(site_result)
        write_json(args.output,report)

    completed = [item for item in report["sites"] if item.get("status") == "passed"]
    high_sites = [item for item in completed if item.get("verdict") == "high"]
    single_replicate_high_sites = sum(1 for item in completed if len(item.get("replicate_bands") or []) == 1 and item["replicate_bands"][0]=="High")
    report.update({"completed_sites":len(completed),"aggregate_high_sites":len(high_sites),
      "aggregate_high_target_result":f"{len(high_sites)}/1","sites_with_single_replicate_high_sites":single_replicate_high_sites,
      "replicate_high_count":sum(band=="High" for item in completed for band in (item.get("replicate_bands") or [])),
      "replicate_total":1,"benchmark_passed":len(completed)==1 and len(high_sites)==1,"finished_at":now()})
    write_json(args.output,report)
    summary = ["# NIM historical High-only benchmark","",f"- Scoring contract: {ASSESSMENT_VERSION}",
      "- Pinned evaluator commit: cfffb542507a760ae525ee70949b50b8bdbd96c9",
      f"- Sites classified High: **{len(high_sites)}/1**",
      f"- Sites with the single replicate High: **{single_replicate_high_sites}/1**",
      f"- Replicate High results: **{report['replicate_high_count']}/3**","",
      "| Site | Aggregate score | Aggregate band | Replicate scores | Replicate bands |","|---|---:|---|---|---|"]
    for item in report["sites"]:
        summary.append(f"| {item.get('business','Unknown')} | {item.get('score','—')} | {item.get('verdict','failed')} | {item.get('replicate_scores',[])} | {item.get('replicate_bands',[])} |")
    summary.extend(["","The expected High labels were removed from each model record before evaluation.",
      "No provider-specific score floor or score offset was applied.",
      "This single-replicate smoke test verifies successful visual-model inference; it is not a stability estimate."])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    (args.output.parent/"summary.md").write_text("\n".join(summary)+"\n",encoding="utf-8")
    print(json.dumps({"scoring_contract":ASSESSMENT_VERSION,"completed_sites":len(completed),
      "aggregate_high_sites":len(high_sites),"aggregate_high_target_result":report["aggregate_high_target_result"],
      "sites_with_single_replicate_high_sites":single_replicate_high_sites,"replicate_high_count":report["replicate_high_count"],
      "replicate_total":1},indent=2))
    return 1 if any_execution_failure else 0

if __name__ == "__main__":
    raise SystemExit(main())
