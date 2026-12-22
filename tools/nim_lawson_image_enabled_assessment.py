#!/usr/bin/env python3
"""Three-replicate Lawson NIM assessment using actual screenshot image payloads."""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

TARGET = {
    "business": "Lawson Flooring",
    "location": "Indiana",
    "website": "https://lawsonflooringin.com/",
    "human_label": "high",
    "human_review_note": "Controlled comparison with historical Duck.ai factor breakdown; no score-weight changes.",
}
VIEWS = ("desktop_top", "desktop_mid", "desktop_lower", "desktop_bottom", "mobile_top", "mobile_mid", "mobile_lower", "mobile_bottom", "desktop_scroll", "desktop_scroll_sequence", "mobile_scroll_sequence", "desktop_bottom_text_detail", "mobile_bottom_text_detail")
EXPECTED_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
MODEL_ALIASES = {"private/nvidia/nemotron-3.5-super-120b-a12b": EXPECTED_MODEL}

def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--evaluator-root", type=Path, default=Path("evaluator-v25"))
    args = parser.parse_args()

    evaluator_tools = args.evaluator_root.resolve() / "tools"
    if not evaluator_tools.is_dir():
        raise SystemExit("Pinned v25 evaluator tools are missing.")
    sys.path.insert(0, str(evaluator_tools))
    sys.path.insert(1, str(Path(__file__).resolve().parent))

    import capture_human_high_calibration as capture
    import nim_visual_review as review
    import nim_visual_cue_calibration_v10 as v10
    import run_nim_visual_review as runner
    from visual_factor_scoring import ASSESSMENT_VERSION

    if ASSESSMENT_VERSION != "fixed-factors-v25":
        raise SystemExit("Unexpected scoring contract: " + ASSESSMENT_VERSION)
    if not os.environ.get("NVIDIA_NIM_API_KEY", "").strip():
        raise SystemExit("NVIDIA_API_KEY secret is unavailable.")

    review.CUE_QUESTIONS = v10.CUE_QUESTIONS
    review.cue_factor_severities = v10.cue_factor_severities
    review.make_cue_prompt = v10.make_cue_prompt
    review.SCREEN_NAMES = VIEWS

    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    targets_csv = run_dir / "lawson-target.csv"
    with targets_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(TARGET))
        writer.writeheader()
        writer.writerow(TARGET)

    asyncio.run(capture.capture_run(argparse.Namespace(
        targets_csv=targets_csv, labels_csv=None, run_dir=run_dir,
        target_url=None, blind_identifiers=True,
    )))
    ledger = run_dir / "CANDIDATE_LEDGER.jsonl"
    candidates = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(candidates) != 1:
        raise RuntimeError("Expected exactly one Lawson candidate; found " + str(len(candidates)))
    candidate = candidates[0]
    final_url = candidate.get("final_url") or candidate.get("canonical_url") or TARGET["website"]
    host = (urlsplit(final_url).hostname or "").casefold().removeprefix("www.")
    if host != "lawsonflooringin.com" or candidate.get("site_check_status") != "loaded":
        raise RuntimeError("Lawson capture failed host/load validation: " + json.dumps({
            "host": host, "capture_status": candidate.get("site_check_status"),
            "capture_error": candidate.get("capture_error"),
        }))

    review_dir = run_dir / "reviews" / candidate["candidate_id"]
    screenshot_dir, manifest = runner.capture_nim_screenshots_fresh(
        run_dir, candidate["candidate_id"], candidate, review_dir
    )
    missing = [name for name in VIEWS if not any((screenshot_dir / (name + ext)).is_file() for ext in (".jpg", ".jpeg", ".png"))]
    if missing:
        raise RuntimeError("Required visual screenshot views are missing: " + ", ".join(missing))

    # This is the unmodified image-enabled evaluator request path. No OCR-only adapter,
    # prompt rewriting, score floor, or factor-point override is installed.
    record = {key: value for key, value in candidate.items() if key != "human_review"}
    result = review.evaluate(
        record, screenshot_dir, os.environ["NVIDIA_NIM_API_KEY"].strip(),
        replicate_count=3,
        audit_factor_assessments=None,
        page_flow_context=json.dumps(candidate.get("visual_page_flow") or {}, separators=(",", ":")),
        diagnostics_dir=review_dir / "image-enabled-diagnostics",
    )
    scores = result.get("replicate_scores") or []
    if result.get("status") != "passed" or len(scores) != 3 or result.get("score") is None:
        raise RuntimeError("Expected three complete v25 image-enabled replicates: " + json.dumps({
            "status": result.get("status"), "score": result.get("score"),
            "errors": result.get("errors"), "uncertain_factors": result.get("uncertain_factors"),
            "replicates_completed": result.get("replicates_completed"),
        }))

    returned_model = result.get("model")
    returned_models = [returned_model] if returned_model else []
    identity_ok = bool(returned_models) and all(MODEL_ALIASES.get(str(model), str(model)) == EXPECTED_MODEL for model in returned_models)
    report = {
        "benchmark": "lawson-fixed-factors-v25-image-enabled-design-freshness-v10",
        "site": "Lawson Flooring",
        "website": final_url,
        "capture_status": "loaded",
        "scoring_contract": ASSESSMENT_VERSION,
        "pinned_evaluator_commit": "cfffb542507a760ae525ee70949b50b8bdbd96c9",
        "requested_model": EXPECTED_MODEL,
        "returned_models": returned_models,
        "model_identity_verified": identity_ok,
        "replicates_required": 3,
        "replicates_completed": len(scores),
        "replicate_scores": scores,
        "score": result.get("score"),
        "verdict": result.get("verdict"),
        "mean_score": result.get("mean_score"),
        "result": result,
        "evidence_mode": "actual_desktop_mobile_screenshot_images",
        "image_payloads_sent_to_nim": True,
        "rubric": "experimental-v10-broader-holistic-design-freshness",
        "scoring_weights_changed": False,
        "capture_manifest": manifest,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    write_json(args.output, report)
    write_json(args.output.parent / "evidence-manifest.json", {
        "evidence_mode": report["evidence_mode"],
        "screenshot_views": list(VIEWS),
        "screenshot_directory": str(screenshot_dir),
        "capture_manifest": manifest,
        "replicate_scores": scores,
        "model_identity_verified": identity_ok,
        "scoring_weights_changed": False,
    })
    print(json.dumps({
        "event": "lawson_image_enabled_assessment_complete",
        "replicates_completed": len(scores),
        "score": report["score"],
        "verdict": report["verdict"],
        "model_identity_verified": identity_ok,
        "image_payloads_sent_to_nim": True,
    }), flush=True)
    if not identity_ok:
        raise RuntimeError("Returned NIM model identity did not match the requested model/approved alias.")

if __name__ == "__main__":
    main()
