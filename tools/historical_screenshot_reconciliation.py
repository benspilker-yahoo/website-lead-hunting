#!/usr/bin/env python3
"""Recover and compare historical/current website screenshots without changing scoring.

The historical candidate ledger is the provenance authority for screenshot paths.
Missing source images are reported explicitly; current captures are never silently
substituted for historical screenshots.
"""
from __future__ import annotations
import argparse, hashlib, json, sys
from pathlib import Path
from urllib.parse import urlsplit

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
VIEWPORTS = ("desktop", "mobile")
SECTIONS = ("header", "hero", "services", "gallery", "about", "footer")


def _domain(value):
    host = (urlsplit(str(value or "")).hostname or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host


def _sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _image_info(path):
    result = {"sha256": _sha256(path), "bytes": Path(path).stat().st_size}
    try:
        from PIL import Image
        with Image.open(path) as image:
            result.update({"width": image.width, "height": image.height, "format": image.format})
    except ImportError:
        result["dimensions_status"] = "pillow_unavailable"
    except Exception as exc:
        result["dimensions_status"] = "unreadable_image"
        result["dimensions_error"] = str(exc)
    return result


def _resolve(root, relative):
    if not relative:
        return None
    candidate = (Path(root) / relative).resolve()
    base = Path(root).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        raise ValueError(f"Screenshot path escapes evidence root: {relative}")
    return candidate if candidate.is_file() else None


def _entry(root, relative, viewport, era):
    path = _resolve(root, relative) if root and relative else None
    return {
        "era": era, "viewport": viewport, "source_relative_path": relative,
        "status": "recovered" if path else "missing",
        "resolved_path": str(path) if path else None,
        "image": _image_info(path) if path else None,
    }


def build_inventory(candidate_ledger, historical_root, current_root, current_manifest=None):
    row = json.loads(Path(candidate_ledger).read_text(encoding="utf-8").splitlines()[0])
    site = _domain(row.get("final_url") or row.get("canonical_url") or row.get("domain"))
    if not site:
        raise ValueError("Candidate ledger does not contain a valid site identity")
    source_run = row.get("candidate_id")
    screenshots = row.get("screenshots") or {}
    entries = []
    for viewport in VIEWPORTS:
        source = screenshots.get(viewport) or {}
        entries.append(_entry(historical_root, source.get("path"), viewport, "historical"))
    current_manifest = current_manifest or {}
    current_paths = current_manifest.get("screenshots") or {}
    for viewport in VIEWPORTS:
        entries.append(_entry(current_root, current_paths.get(viewport), viewport, "current"))
    pairs = {}
    for viewport in VIEWPORTS:
        old = next(x for x in entries if x["era"] == "historical" and x["viewport"] == viewport)
        new = next(x for x in entries if x["era"] == "current" and x["viewport"] == viewport)
        pairs[viewport] = {
            "status": "ready_for_visual_comparison" if old["status"] == new["status"] == "recovered"
                      else "historical_screenshot_missing" if old["status"] != "recovered"
                      else "current_screenshot_missing",
            "historical_sha256": (old.get("image") or {}).get("sha256"),
            "current_sha256": (new.get("image") or {}).get("sha256"),
            "byte_identical": bool(old.get("image") and new.get("image")
                                   and old["image"]["sha256"] == new["image"]["sha256"]),
        }
    cross = row.get("historical_cross_checks") or {}
    review = cross.get("chatgpt_high_medium_visual_review") or {}
    return {
        "schema_version": "historical_screenshot_reconciliation_v1",
        "site": {"domain": site, "business_name": row.get("business_name")},
        "historical_provenance": {
            "candidate_id": source_run,
            "capture_run_id": row.get("source_run_key"),
            "review_workflow_run_id": row.get("review_workflow_run_id"),
            "captured_at_utc": row.get("captured_at_utc"),
            "source_ledger": row.get("source_ledger"),
            "source_ledger_branch": row.get("source_ledger_branch"),
            "source_ledger_blob_sha": row.get("source_ledger_blob_sha"),
            "visual_review_verdict": review.get("visual_verdict"),
            "visual_review_score": review.get("visual_score"),
            "historical_major_issues": review.get("major_issues"),
            "historical_redesign_focus": review.get("recommended_redesign_focus"),
        },
        "screenshots": entries,
        "viewport_pairs": pairs,
        "comparison_status": "ready" if all(x["status"] == "ready_for_visual_comparison" for x in pairs.values())
                            else "blocked_missing_historical_or_current_images",
        "scoring_mutation": False,
        "notes": [
            "A current capture is never used as a substitute for a historical screenshot.",
            "Compare matching viewport dimensions and the same page sections before drawing design-age conclusions.",
            "Mobile overflow/scaled desktop layout is a layout-usability finding, not independent proof of dated visual style.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-ledger", required=True)
    parser.add_argument("--historical-root", required=True)
    parser.add_argument("--current-root", required=True)
    parser.add_argument("--current-manifest", help="JSON object with screenshots.desktop/mobile relative paths")
    parser.add_argument("--output", required=True)
    parser.add_argument("--allow-missing", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(Path(args.current_manifest).read_text()) if args.current_manifest else {}
    result = build_inventory(args.candidate_ledger, args.historical_root, args.current_root, manifest)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps({"comparison_status": result["comparison_status"],
                      "historical_capture_run": result["historical_provenance"]["capture_run_id"],
                      "review_run": result["historical_provenance"]["review_workflow_run_id"],
                      "viewport_pairs": result["viewport_pairs"]}, indent=2))
    if result["comparison_status"] != "ready" and not args.allow_missing:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
