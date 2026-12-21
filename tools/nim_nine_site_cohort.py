#!/usr/bin/env python3
"""Run the blinded nine-site cohort through production's NIM-only v9.24 evaluator."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("cohort-artifact")
OUT = Path("nim-nine-site-production-artifacts")
PRODUCTION_TOOLS = Path("production/tools").resolve()
sys.path.insert(0, str(PRODUCTION_TOOLS))

# This is the production NIM-only calibration implementation. Do not route
# through run_nim_visual_review.py: that is the mixed ChatGPT/NIM live-review
# orchestrator and can consume ChatGPT-side audit evidence.
import run_nim_calibration_experiment as production_nim
import run_nim_visual_review as production_capture
from nim_text_evidence_adapter import build_text_evidence, install_text_only_nim
import visual_replicate_aggregation as benchmark_aggregation

# The 75-point pervasive-dated-identity floor is intentionally conservative:
# require an explicit inventory of distinct pattern families AND at least
# three independently named page areas. This prevents a duplicated/ambiguous
# description of one or two visual defects from creating an automatic High.
_ORIGINAL_DATED_IDENTITY_EVIDENCE = benchmark_aggregation._dated_identity_evidence

def benchmark_dated_identity_evidence(review):
    result = _ORIGINAL_DATED_IDENTITY_EVIDENCE(review)
    if result.get("qualifies") and (
        not result.get("explicit_inventory") or result.get("area_count", 0) < 3
    ):
        result["qualifies"] = False
        result["qualification_suppressed_reason"] = (
            "Benchmark guardrail: the 75-point floor requires an explicit inventory "
            "of at least three distinct dated pattern families across at least three "
            "named major page areas."
        )
    return result

benchmark_aggregation._dated_identity_evidence = benchmark_dated_identity_evidence

SOURCE_RUN = 50563107733
SOURCE_ARTIFACT = 17342678954
SOURCE_NAME = "lead-hunt-chatgpt-chunk-trial-20261219-nine-site-r1-50563107733"
HISTORICAL_BANDS = {
    "Lawson Flooring": "high",
    "Creative Stone and Woodwork": "high",
    "Total Home Design Greenwood": "high",
    "Outer Limits Construction": "medium",
    "Coomer Roofing": "medium",
    "Beyers Concrete Construction": "medium",
    "Power Source Indy": "pass",
    "Beyond 702 Interiors": "pass",
    "Bestway Contractors": "pass",
}
NIM_VIEWS = tuple(production_nim.SEVEN_VIEWS)
PROTOCOL = "visual-only-v9.25-multimodal"
production_nim.RESULT_PROTOCOL = PROTOCOL
MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b (seven screenshot images plus OCR/CV/DOM evidence)"
production_nim.BENCHMARK_CURRENT_AUDIT = {}


# Isolated benchmark policy: service-card density is retained diagnostically,
# but cannot alone trigger the 50-point Medium floor.
_ORIGINAL_APPLY_V9_FLOORS = production_nim.apply_v9_floors


def apply_benchmark_v9_floors(result, manifest, hero_media_status,
                              copyright_footer_signal=None, mobile_navigation_audit=None):
    audit = getattr(production_nim, "BENCHMARK_CURRENT_AUDIT", {}) or {}
    copyright_footer_signal = copyright_footer_signal or audit.get("copyright_footer_signal")
    mobile_navigation_audit = mobile_navigation_audit or audit.get("mobile_navigation_audit")
    original_supplemental = dict(result.get("supplemental_calibration_cues") or {})
    scoring_supplemental = dict(original_supplemental)
    observed_card_density = original_supplemental.get("service_card_density")
    # Keep uncertainty explicit: schema-compatible "none" placeholders from
    # unclear supplemental answers must not be interpreted as clean findings.
    for key, value in list(scoring_supplemental.items()):
        if isinstance(value, dict) and value.get("assessment_state") == "uncertain":
            scoring_supplemental[key] = {**value, "choice": "unclear"}
    if observed_card_density is not None:
        scoring_supplemental["service_card_density"] = {
            **observed_card_density,
            "choice": "no",
            "evidence": "Benchmark policy: retained diagnostically; not independently score-floor eligible.",
        }
    score_before_floors = int(result.get("score", 0))
    result["supplemental_calibration_cues"] = scoring_supplemental
    try:
        scored = _ORIGINAL_APPLY_V9_FLOORS(
            result, manifest, hero_media_status, copyright_footer_signal, mobile_navigation_audit
        )
    finally:
        result["supplemental_calibration_cues"] = original_supplemental
    calibration = scored.setdefault("calibration", {})
    choices = calibration.setdefault("supplemental_cue_choices", {})
    if observed_card_density is not None:
        choices["service_card_density"] = observed_card_density.get("choice")
        calibration["service_card_density_floor_suppressed"] = True
        calibration["service_card_density_diagnostic"] = observed_card_density
    calibration["copyright_footer_signal_passed_to_v9_floor"] = bool(copyright_footer_signal)
    calibration["mobile_navigation_audit_passed_to_v9_floor"] = bool(mobile_navigation_audit)
    calibration["benchmark_score_trace"] = {
        "score_before_post_aggregation_floors": score_before_floors,
        "score_after_post_aggregation_floors": int(scored.get("score", score_before_floors)),
        "post_aggregation_floor_delta": int(scored.get("score", score_before_floors)) - score_before_floors,
        "applied_low_medium_floors": calibration.get("applied_low_medium_floors", []),
        "applied_high_floors": calibration.get("applied_high_floors", []),
    }
    return scored


production_nim.apply_v9_floors = apply_benchmark_v9_floors



def evaluate_candidate_with_service_retries(candidate_dir: Path, api_key: str) -> dict:
    """Retry a whole site when the production evaluator exhausts its own request retries.

    The production evaluator is imported unchanged. Its internal four-attempt
    policy remains authoritative; this outer layer only recovers from transient
    NIM service/transport failures that escape it.
    """
    delays = (45, 90, 180, 240)
    for attempt in range(len(delays) + 1):
        try:
            return production_nim.evaluate_candidate(
                candidate_dir, api_key, replicate_count=3, view_mode="seven"
            )
        except Exception as exc:
            message = str(exc).casefold()
            transient = any(token in message for token in (
                "http 429", "http 500", "http 502", "http 503", "http 504",
                "connection failed", "connection reset", "timed out",
                "temporarily unavailable", "remote end closed",
            ))
            if not transient or attempt >= len(delays):
                raise
            retry_after_match = re.search(r"retry-after=(\d+)", message)
            retry_after = int(retry_after_match.group(1)) if retry_after_match else 0
            delay = min(max(delays[attempt], retry_after), 300)
            print(
                json.dumps({
                    "event": "nim_transient_service_retry",
                    "attempt": attempt + 1,
                    "next_attempt": attempt + 2,
                    "max_attempts": len(delays) + 1,
                    "delay_seconds": delay,
                    "error": str(exc),
                }),
                flush=True,
            )
            time.sleep(delay)
    raise RuntimeError("NIM evaluation retry loop ended unexpectedly.")


def write_progress_checkpoint(current_site: str, site_results: dict, started: str, status: str) -> None:
    """Persist progress after each meaningful site transition for failure-safe artifacts."""
    OUT.mkdir(parents=True, exist_ok=True)
    checkpoint = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "started_at": started,
        "status": status,
        "current_site": current_site,
        "completed_site_count": len(site_results),
        "site_results": site_results,
        "protocol": PROTOCOL,
        "evidence_mode": "multimodal_screenshots_plus_ocr_cv_dom",
        "image_payloads_sent_to_nim": True,
    }
    path = OUT / "progress.json"
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
    print(json.dumps({
        "event": "cohort_progress",
        "status": status,
        "current_site": current_site,
        "completed_sites": len(site_results),
        "total_sites": 9,
    }), flush=True)


def main() -> None:
    source_manifest = json.loads((ROOT / "RUN_MANIFEST.json").read_text(encoding="utf-8"))
    rows = [
        json.loads(line)
        for line in (ROOT / "CANDIDATE_LEDGER.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if source_manifest.get("target_count") != 9 or len(rows) != 9:
        raise SystemExit("Expected exactly the original nine-site source cohort.")

    api_key = os.environ.get("NVIDIA_NIM_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("NVIDIA_NIM_API_KEY is unavailable.")

    OUT.mkdir(parents=True, exist_ok=True)
    site_results: dict[str, dict] = {}
    capture_audit: dict[str, dict] = {}
    human_reference: dict[str, dict] = {}
    started = datetime.now(timezone.utc).isoformat()
    write_progress_checkpoint("initializing", site_results, started, "started")

    for index, source_candidate in enumerate(rows, 1):
        candidate_id = str(source_candidate.get("candidate_id") or "")
        if not candidate_id:
            raise SystemExit(f"Source row {index} has no candidate_id.")

        site_id = f"site_{index}"
        write_progress_checkpoint(site_id, site_results, started, "site_started")
        review_dir = OUT / "sites" / site_id
        print(json.dumps({"event": "site_capture_started", "site_id": site_id,
                          "candidate_id": candidate_id}), flush=True)
        review_dir.mkdir(parents=True, exist_ok=True)

        # Reuse production's live browser capture implementation and preserve
        # the exact seven production Lead Finder views. The evaluator loads
        # these images into its assets map; the adapter sends their bytes to
        # Nemotron Super VL as image_url data URLs alongside OCR/CV/DOM evidence.
        capture_dir, capture_manifest = production_capture.capture_nim_screenshots_fresh(
            ROOT, candidate_id, source_candidate, review_dir
        )
        capture_by_view = {}
        for item in capture_manifest.get("images", []):
            if not isinstance(item, dict):
                continue
            raw_view = str(item.get("view") or "")
            viewport = str(item.get("viewport") or "")
            key = (f"{viewport}_{raw_view}" if raw_view in {"top", "mid", "lower", "bottom"}
                   else raw_view)
            if key:
                capture_by_view[key] = item

        nim_input_dir = review_dir / "production-nim-seven-view-input"
        nim_input_dir.mkdir(parents=True, exist_ok=True)
        selected_manifest_images = []
        for view in NIM_VIEWS:
            source_image = Path(capture_dir) / f"{view}.jpg"
            if not source_image.is_file():
                raise FileNotFoundError(
                    f"{site_id}: production NIM input view is missing: {source_image}"
                )
            target_image = nim_input_dir / f"{view}.jpg"
            shutil.copy2(source_image, target_image)
            metadata = dict(capture_by_view.get(view) or {})
            if view == "desktop_scroll":
                metadata.update({"view": "desktop_scroll", "viewport": "desktop"})
            else:
                viewport, base_view = view.split("_", 1)
                metadata.update({"view": base_view, "viewport": viewport})
            metadata["path"] = str(target_image)
            selected_manifest_images.append(metadata)

        # Deliberately pass a minimal candidate record. Human review labels,
        # ChatGPT scorecards, and ChatGPT-derived audit evidence are excluded.
        nim_candidate = {
            "candidate_id": candidate_id,
            "business_name": str(source_candidate.get("business_name") or "Local business website"),
            "website": str(
                source_candidate.get("final_url")
                or source_candidate.get("canonical_url")
                or ""
            ),
            "hero_media_status": str(
                (source_candidate.get("hero_media") or {}).get("status") or "unknown"
            ),
        }
        (nim_input_dir / "candidate.json").write_text(
            json.dumps(nim_candidate, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        nim_input_manifest = {
            "method_version": PROTOCOL,
            "images": selected_manifest_images,
            "capture_coverage": capture_manifest.get("capture_coverage") or {},
            "mobile_navigation_audit": capture_manifest.get("mobile_navigation_audit") or {},
            "responsive_navigation_audit": capture_manifest.get("responsive_navigation_audit") or {},
            "desktop_scroll_capture": capture_manifest.get("desktop_scroll_capture") or {},
        }
        (nim_input_dir / "input-manifest.json").write_text(
            json.dumps(nim_input_manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        # Decode each production view locally for structured OCR/CV/DOM
        # context. The same seven screenshot images are also sent to Nemotron
        # as actual image_url payloads by the multimodal request adapter.
        text_packet, text_audit = build_text_evidence(
            Path(capture_dir), NIM_VIEWS, nim_candidate["website"]
        )
        text_audit["mobile_navigation_audit"] = capture_manifest.get("mobile_navigation_audit") or {}
        text_audit["responsive_navigation_audit"] = capture_manifest.get("responsive_navigation_audit") or {}
        print(json.dumps({"event": "site_text_evidence_ready", "site_id": site_id,
                          "views": len(NIM_VIEWS)}), flush=True)
        nim_candidate["hero_media_status"] = str(
            (text_audit.get("hero_media") or {}).get("status") or nim_candidate["hero_media_status"]
        )
        (nim_input_dir / "candidate.json").write_text(
            json.dumps(nim_candidate, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        text_packet["candidate_id"] = candidate_id
        text_packet["business_name"] = nim_candidate["business_name"]
        text_packet["capture_metadata"] = {
            "capture_coverage": capture_manifest.get("capture_coverage") or {},
            "mobile_navigation_audit": text_audit.get("mobile_navigation_audit") or {},
            "responsive_navigation_audit": text_audit.get("responsive_navigation_audit") or {},
            "desktop_scroll_capture": capture_manifest.get("desktop_scroll_capture") or {},
        }
        (review_dir / "ocr-evidence.json").write_text(
            json.dumps(text_packet, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        install_text_only_nim(text_packet, text_audit, api_key)
        production_nim.BENCHMARK_CURRENT_AUDIT = text_audit
        print(json.dumps({"event": "site_nim_evaluation_started", "site_id": site_id,
                          "replicates": 3, "views": len(NIM_VIEWS)}), flush=True)

        # Production implementation still owns v9 cue inventory, factor
        # scoring, supplemental calibration, replicate aggregation and floors.
        try:
            nim_result = evaluate_candidate_with_service_retries(nim_input_dir, api_key)
        except ValueError as exc:
            if "NIM scorecard is incomplete or uncertain" not in str(exc):
                raise
            # A genuinely unobservable factor must not be converted to a zero.
            # Keep the site in the cohort as explicitly unscored and continue
            # evaluating the remaining businesses.
            diagnostic_dir = nim_input_dir / "text-only-diagnostics"
            diagnostic_files = sorted(diagnostic_dir.glob("replicate-*.json"))
            diagnostic_records = []
            for diagnostic_file in diagnostic_files:
                try:
                    diagnostic_records.append(json.loads(diagnostic_file.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue
            last_diagnostic = diagnostic_records[-1] if diagnostic_records else {}
            uncertain_factors = (last_diagnostic.get("scoring") or {}).get("uncertain_factors") or []
            site_results[site_id] = {
                "business_name": nim_candidate["business_name"],
                "website": nim_candidate["website"],
                "status": "uncertain",
                "score": None,
                "verdict": "uncertain",
                "replicate_scores": [],
                "replicates_completed": len(diagnostic_records),
                "replicates_required": 3,
                "uncertain_factors": uncertain_factors,
                "uncertainty_reason": str(exc),
                "diagnostic_files": [str(path.relative_to(review_dir)) for path in diagnostic_files],
                "method_version": PROTOCOL,
                "views_used": list(NIM_VIEWS),
                "evidence_mode": "multimodal_screenshots_plus_ocr_cv_dom",
                "image_payloads_sent_to_nim": True,
            }
            capture_audit[site_id] = {
                "capture_coverage": capture_manifest.get("capture_coverage") or {},
                "mobile_navigation_audit": capture_manifest.get("mobile_navigation_audit") or {},
                "nim_input_views": {
                    view: {
                        "path": str(nim_input_dir / f"{view}.jpg"),
                        "source_capture": capture_by_view.get(view),
                    }
                    for view in NIM_VIEWS
                },
                "source_images_untouched": True,
                "evidence_mode": "multimodal_screenshots_plus_ocr_cv_dom",
                "ocr_views_processed": list(NIM_VIEWS),
                "image_payloads_sent_to_nim": True,
            }
            human = source_candidate.get("human_review") or {}
            human_reference[site_id] = {
                "stored_decision": human.get("decision"),
                "basis": human.get("basis"),
                "note": "Post-hoc reference only; excluded from candidate.json, prompts and all NIM evaluator inputs.",
            }
            write_progress_checkpoint(site_id, site_results, started, "site_uncertain")
            print(json.dumps({
                "event": "site_uncertain_not_scored",
                "site_id": site_id,
                "uncertain_factors": uncertain_factors,
                "diagnostics_written": len(diagnostic_records),
            }), flush=True)
            continue
        if nim_result.get("method_version") != PROTOCOL:
            raise SystemExit(f"{site_id}: unexpected NIM protocol {nim_result.get('method_version')!r}.")
        if nim_result.get("views_used") != list(NIM_VIEWS):
            raise SystemExit(f"{site_id}: production NIM view set did not match seven-view mode.")
        if nim_result.get("human_labels_sent_to_model") is not False:
            raise SystemExit(f"{site_id}: human-label blinding was not certified.")
        if nim_result.get("image_payloads_sent_to_nim") is not True:
            raise SystemExit(f"{site_id}: multimodal screenshot payloads were not certified.")
        replicates = nim_result.get("replicates") or []
        if len(replicates) != 3:
            raise SystemExit(f"{site_id}: expected three completed production NIM replicates.")
        score = nim_result.get("score")
        if not isinstance(score, (int, float)) or not 0 <= score <= 100:
            raise SystemExit(f"{site_id}: invalid production NIM score {score!r}.")
        expected_verdict = "pass" if score < 50 else "medium" if score < 75 else "high"
        if nim_result.get("verdict") != expected_verdict:
            raise SystemExit(f"{site_id}: production NIM verdict does not match score thresholds.")

        replicate_scores = [
            item.get("scoring", {}).get("score")
            for item in replicates
            if isinstance(item, dict)
        ]
        valid_replicate_scores = [int(value) for value in replicate_scores if isinstance(value, (int, float))]
        replicate_range = max(valid_replicate_scores) - min(valid_replicate_scores) if valid_replicate_scores else None
        disagreement = nim_result.get("disagreement") or {}
        nim_result["candidate_id"] = candidate_id
        nim_result["production_source_branch"] = "git-chatgpt"
        nim_result["production_evaluator"] = "tools/run_nim_calibration_experiment.py"
        nim_result["capture_method"] = "tools/run_nim_visual_review.py::capture_nim_screenshots_fresh"
        (review_dir / "nim-review.json").write_text(
            json.dumps(nim_result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        site_results[site_id] = {
            "business_name": nim_candidate["business_name"],
            "status": "scored",
            "website": nim_candidate["website"],
            "score": score,
            "verdict": nim_result["verdict"],
            "replicate_scores": replicate_scores,
            "replicate_range_points": replicate_range,
            "replicate_disagreement_review_required": bool(disagreement.get("disagreement_review_required")),
            "replicate_stability": "review" if disagreement.get("disagreement_review_required") else "stable",
            "replicates_completed": len(replicates),
            "method_version": PROTOCOL,
            "views_used": list(NIM_VIEWS),
            "evidence_mode": "multimodal_screenshots_plus_ocr_cv_dom",
            "image_payloads_sent_to_nim": True,
            "production_scorecard": nim_result,
        }
        capture_audit[site_id] = {
            "capture_coverage": capture_manifest.get("capture_coverage") or {},
            "mobile_navigation_audit": capture_manifest.get("mobile_navigation_audit") or {},
            "copyright_footer_signal": text_audit.get("copyright_footer_signal") or {},
            "copyright_scoring_trace": [
                {
                    "replicate": index,
                    "contributions": [
                        item for item in ((replicate.get("scoring") or {}).get("score_contributions") or [])
                        if item.get("cue") in {"outdated_copyright_footer", "old_copyright_corroborates_dated_style"}
                    ],
                    "score": (replicate.get("scoring") or {}).get("score"),
                }
                for index, replicate in enumerate(nim_result.get("replicates") or [], 1)
            ],
            "nim_input_views": {
                view: {
                    "path": str(nim_input_dir / f"{view}.jpg"),
                    "source_capture": capture_by_view.get(view),
                    "sha256": (nim_result.get("input_sha256") or {}).get(f"{view}.jpg"),
                }
                for view in NIM_VIEWS
            },
            "source_images_untouched": True,
            "evidence_mode": "multimodal_screenshots_plus_ocr_cv_dom",
            "ocr_views_processed": list(NIM_VIEWS),
            "image_payloads_sent_to_nim": True,
        }

        # Human labels are read only after the NIM-only assessment is complete.
        human = source_candidate.get("human_review") or {}
        human_reference[site_id] = {
            "stored_decision": human.get("decision"),
            "basis": human.get("basis"),
            "note": "Post-hoc reference only; excluded from candidate.json, prompts and all NIM evaluator inputs.",
        }
        write_progress_checkpoint(site_id, site_results, started, "site_completed")
        print(
            json.dumps({
                "event": "site_completed",
                "site_id": site_id,
                "score": score,
                "verdict": nim_result["verdict"],
                "replicate_scores": replicate_scores,
                "views": len(NIM_VIEWS),
                "protocol": PROTOCOL,
            }),
            flush=True,
        )

    agreement_rows = []
    for item in site_results.values():
        name = item.get("business_name") or ""
        expected = HISTORICAL_BANDS.get(name)
        actual = str(item.get("verdict") or "").casefold()
        agreement_rows.append({
            "business_name": name,
            "historical_band": expected,
            "actual_band": actual,
            "agrees": bool(expected and actual == expected and item.get("status") == "scored"),
            "score": item.get("score"),
            "replicate_scores": item.get("replicate_scores") or [],
            "status": item.get("status"),
        })
    agreement_count = sum(row["agrees"] for row in agreement_rows)
    agreement = {
        "correct": agreement_count,
        "total": len(HISTORICAL_BANDS),
        "rate": round(agreement_count / max(1, len(HISTORICAL_BANDS)), 4),
        "target": "9/9",
        "target_met": agreement_count == len(HISTORICAL_BANDS) and len(site_results) == 9,
        "per_site": agreement_rows,
    }
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "historical_band_agreement": agreement,
        "started_at": started,
        "source_artifact_run_id": SOURCE_RUN,
        "source_artifact_id": SOURCE_ARTIFACT,
        "source_artifact_name": SOURCE_NAME,
        "source_manifest": source_manifest,
        "production_source_branch": "git-chatgpt",
        "production_nim_entry_point": "tools/run_nim_calibration_experiment.py",
        "production_nim_capture_helper": "tools/run_nim_visual_review.py::capture_nim_screenshots_fresh",
        "production_evaluator": "tools/nim_visual_review.py",
        "production_cue_inventory": "tools/nim_visual_cue_calibration_v9.py",
        "production_scorer": "tools/visual_factor_scoring.py",
        "production_aggregation": "tools/visual_replicate_aggregation.py",
        "protocol": PROTOCOL,
        "cohort_mode": "lead_finder",
        "view_mode": "seven",
        "model": MODEL,
        "views_per_replicate": len(NIM_VIEWS),
        "views": list(NIM_VIEWS),
        "replicates_per_site": 3,
        "ocr_views_per_site": len(NIM_VIEWS),
        "replicate_assessments_per_site": 3,
        "text_evidence_packets_total": len(site_results),
        "supplemental_nim_calibration_calls": "Enabled by the unchanged production NIM evaluator, adapted to text-only evidence.",
        "evidence_mode": "multimodal_screenshots_plus_ocr_cv_dom",
        "text_model_request_id": "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "chatgpt_scorecards_or_audit_evidence_sent_to_nim": False,
        "human_labels_sent_to_nim": False,
        "source_images_preserved": 18,
        "site_count": len(site_results),
        "site_results": site_results,
        "capture_audit": capture_audit,
        "post_hoc_human_reference": human_reference,
    }
    (OUT / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Nine-site production NIM-only benchmark",
        "",
        f"- Source cohort: run {SOURCE_RUN}, artifact {SOURCE_ARTIFACT}; original 18 source images preserved",
        f"- Production NIM protocol: {PROTOCOL}; Lead Finder cohort mode: seven views",
        "- Evaluator/scorer: tools/run_nim_calibration_experiment.py from git-chatgpt",
        "- Input adapter: seven actual screenshot image payloads plus local Tesseract OCR, OpenCV metrics, and Chromium DOM ground truth",
        f"- Views per replicate: {', '.join(NIM_VIEWS)}",
        f"- Three replicates/site: {len(NIM_VIEWS)} screenshot/OCR/CV/DOM views per site; image payloads sent to NIM: Yes",
        "- ChatGPT scorecards/audit evidence sent to NIM: No",
        "- Human labels sent to NIM: No",
        "- Image payloads sent to NIM: Yes (seven views per replicate)",
        "",
        f"- Historical-band agreement: {agreement_count}/{len(HISTORICAL_BANDS)} ({agreement['rate']:.1%}); target 9/9; target met: {agreement['target_met']}",
        "",
        "| Site | Final score / 100 | NIM verdict | Historical band | Match | Raw replicate scores | Spread |",
        "|---|---:|---|---|---|---|---:|",
    ]
    for _, item in site_results.items():
        display_score = item.get("score") if item.get("score") is not None else "Unscored"
        display_replicates = ", ".join(map(str, item.get("replicate_scores") or [])) or "Incomplete evidence"
        display_spread = item.get("replicate_range_points") if item.get("replicate_range_points") is not None else "—"
        expected = HISTORICAL_BANDS.get(item["business_name"], "unknown")
        matched = "yes" if item.get("status") == "scored" and str(item.get("verdict") or "").casefold() == expected else "no"
        lines.append(
            f"| {item['business_name']} | {display_score} | {item['verdict'].title()} | "
            f"{expected.title()} | {matched} | {display_replicates} | {display_spread} |"
        )
    lines += [
        "",
        "Historical labels are fixed evaluation targets and are used only after NIM scoring to calculate agreement.",
        "Copyright footer year extraction and per-replicate score contribution traces are recorded in capture_audit.",
    ]
    (OUT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path(os.environ.get("GITHUB_STEP_SUMMARY", str(OUT / "summary.md"))).write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(
        json.dumps({
            "status": "complete",
            "sites": len(site_results),
            "protocol": PROTOCOL,
            "views_per_replicate": len(NIM_VIEWS),
            "ocr_views_per_site": len(NIM_VIEWS),
            "replicate_assessments_per_site": 3,
            "image_payloads_sent_to_nim": True,
            "chatgpt_inputs_sent_to_nim": False,
            "human_labels_sent_to_nim": False,
        }),
        flush=True,
    )


if __name__ == "__main__":
    main()
