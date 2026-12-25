#!/usr/bin/env python3
"""Recover historical Creative Stone screenshots and compare them with pinned current captures."""
from __future__ import annotations
import json, os, shutil, sys, urllib.error, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from historical_screenshot_reconciliation import build_inventory

ROOT=Path.cwd()
manifest=json.loads((ROOT/"evidence/historical/creative-stone-screenshot-recovery-manifest.json").read_text())
prov=manifest["provenance"]
historical_root=ROOT/"historical-root"
historical_root.mkdir(exist_ok=True)
headers={}
token=os.environ.get("HISTORICAL_SOURCE_TOKEN")
if token: headers["Authorization"]="Bearer "+token
results={}
for viewport,rel in manifest["expected_screenshots"].items():
    dest=historical_root/rel
    dest.parent.mkdir(parents=True,exist_ok=True)
    url=f"https://raw.githubusercontent.com/{prov['source_repository']}/{prov['source_branch']}/{rel}"
    request=urllib.request.Request(url,headers=headers)
    try:
        with urllib.request.urlopen(request,timeout=30) as response:
            data=response.read()
        if data:
            dest.write_bytes(data)
            results[viewport]={"status":"recovered","bytes":len(data),"url":url}
        else:
            results[viewport]={"status":"unavailable","reason":"empty_response","url":url}
    except urllib.error.HTTPError as exc:
        results[viewport]={"status":"unavailable","http_status":exc.code,"url":url}
    except Exception as exc:
        results[viewport]={"status":"unavailable","reason":type(exc).__name__,"detail":str(exc),"url":url}

current_source=ROOT/"current-artifact/capture/capture"
current_root=ROOT/"current-root"
current_root.mkdir(exist_ok=True)
for name in ("desktop_top.jpg","mobile_top.jpg"):
    source=current_source/name
    if not source.is_file():
        raise SystemExit(f"Required current capture missing: {source}")
    shutil.copy2(source,current_root/name)
current_manifest={"screenshots":{"desktop":"desktop_top.jpg","mobile":"mobile_top.jpg"}}
candidate={
    "candidate_id":"direct-creativestoneandwoodwork-com-49769461997",
    "source_run_key":"direct-creativestoneandwoodwork-com-49769461997",
    "final_url":"https://www.creativestoneandwoodwork.com/",
    "business_name":"Creative Stone and Woodwork",
    "captured_at_utc":prov["captured_at_utc"],
    "review_workflow_run_id":prov["historical_review_workflow_run_id"],
    "source_ledger":prov["historical_scoring_ledger_path"],
    "source_ledger_branch":prov["source_branch"],
    "source_ledger_blob_sha":prov["historical_scoring_ledger_blob_sha"],
    "screenshots":{k:{"path":v} for k,v in manifest["expected_screenshots"].items()},
    "historical_cross_checks":{"chatgpt_high_medium_visual_review":{"visual_verdict":manifest["historical_visual_review"]["verdict"],"visual_score":manifest["historical_visual_review"]["score"],"major_issues":manifest["historical_visual_review"]["major_issues"],"recommended_redesign_focus":manifest["historical_visual_review"]["redesign_focus"]}}
}
candidate_path=ROOT/"candidate-ledger.jsonl"
candidate_path.write_text(json.dumps(candidate)+"\n")
report=build_inventory(candidate_path,historical_root,current_root,current_manifest)
report["recovery_attempt"]={
    "source_repository":prov["source_repository"],
    "source_branch":prov["source_branch"],
    "capture_run_id":prov["historical_capture_run_id"],
    "review_run_id":prov["historical_review_workflow_run_id"],
    "historical_source_token_configured":bool(token),
    "screenshots":results,
    "status":"recovered" if all(x["status"]=="recovered" for x in results.values()) else "blocked_source_unavailable"
}
report["current_capture"]={
    "run_id":51843138567,
    "artifact":"website-ocr-assessment-51843138567",
    "views":["desktop_top.jpg","mobile_top.jpg"],
    "scope":"top viewport only; not a full-page historical comparison"
}
report["scoring_mutation"]=False
(ROOT/"screenshot-reconciliation.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps({"recovery_status":report["recovery_attempt"]["status"],"comparison_status":report["comparison_status"],"historical":{k:v["status"] for k,v in results.items()},"current":{x["viewport"]:x["status"] for x in report["screenshots"] if x["era"]=="current"}},indent=2))
