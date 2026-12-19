#!/usr/bin/env python3
"""Replace a failed Playwright direct capture with stock-Chrome screenshots."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit, urlunsplit

from PIL import Image

try:
    from .capture_human_high_calibration import public_host, safe_url
except ImportError:
    from capture_human_high_calibration import public_host, safe_url


def read_candidate(run_dir: Path, candidate_id: str) -> tuple[list[dict], int]:
    path = run_dir / "CANDIDATE_LEDGER.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for index, row in enumerate(rows):
        if row.get("candidate_id") == candidate_id:
            return rows, index
    raise ValueError(f"Candidate {candidate_id} was not found in {path}")


def capture_view(url: str, viewport: str, width: int, height: int, output_dir: Path) -> dict:
    xvfb_run = shutil.which("xvfb-run")
    if not xvfb_run:
        raise RuntimeError("xvfb-run is required for the Chrome fallback")
    command = [
        xvfb_run, "--auto-servernum", "--server-args", f"-screen 0 {width}x{height}x24",
        sys.executable, str(Path(__file__).with_name("chrome_xvfb_probe.py")),
        "--url", url, "--viewport", viewport, "--width", str(width), "--height", str(height),
        "--output-dir", str(output_dir), "--allow-any-public-host",
    ]
    subprocess.run(command, check=True, timeout=240)
    manifest_path = output_dir / "capture-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    required_views = ("top", "mid", "lower", "bottom")
    for view in required_views:
        item = manifest.get("views", {}).get(view) or {}
        image_path = output_dir / item.get("file", "")
        if not image_path.is_file():
            raise FileNotFoundError(f"Chrome fallback {viewport} {view} screenshot is missing")
        with Image.open(image_path) as image:
            image.verify()
    top = output_dir / manifest["views"]["top"]["file"]
    mid = output_dir / manifest["views"]["mid"]["file"]
    if hashlib.sha256(top.read_bytes()).digest() == hashlib.sha256(mid.read_bytes()).digest():
        raise RuntimeError(f"Chrome fallback {viewport} top and mid screenshots are identical")
    montage = shutil.which("montage")
    convert = shutil.which("convert")
    if not montage or not convert:
        raise RuntimeError("ImageMagick montage and convert commands are required for the screenshot set")
    subprocess.run([
        montage,
        *[str(output_dir / f"{viewport}_scroll_{index}.png") for index in range(1, 5)],
        "-tile", "2x2", "-geometry", "720x500+8+24", "-set", "label", "%f",
        str(output_dir / f"{viewport}_scroll_sequence.jpg"),
    ], check=True, timeout=60)
    subprocess.run([
        convert, str(output_dir / f"{viewport}_bottom.png"), "-gravity", "south",
        "-crop", "100%x50%+0+0", "+repage", "-resize", "200%",
        str(output_dir / f"{viewport}_bottom_text_detail.jpg"),
    ], check=True, timeout=60)
    return manifest


def capture_chrome_xvfb_views(url: str, base_dir: Path) -> dict:
    """Capture the complete desktop/mobile screenshot set with a fresh Xvfb display per viewport."""
    manifests = {
        "desktop": capture_view(url, "desktop", 1440, 1000, base_dir / "desktop"),
        "mobile": capture_view(url, "mobile", 390, 844, base_dir / "mobile"),
    }
    parts = urlsplit(url)
    safe_manifest_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    manifest = {
        "capture_method": "Google Chrome stable GUI under Xvfb; screenshots captured with X11 tools",
        "fallback_reason": "Playwright main-document navigation returned HTTP 403",
        "website_url": safe_manifest_url,
        "browser_scroll_geometry_verified": False,
        "mobile_user_agent_or_touch_emulation": True,
        "mobile_emulation": manifests["mobile"].get("mobile_emulation"),
        "mobile_navigation_audit": "not_run",
        "viewports": manifests,
        "limitations": [
            "Top, mid, lower, and bottom are X11 viewport screenshots; exact document scroll offsets are not DOM-verified.",
            "Mobile uses a 390x844 Galaxy S24-class Android profile with mobile device metrics, user agent, and touch emulation; screenshots remain X11 captures.",
            "Browser DOM checks, broken-image checks, and mobile navigation interaction checks did not run.",
        ],
    }
    base_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "capture-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--website-url", required=True)
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args()

    requested_url = safe_url(args.website_url)
    parts = urlsplit(requested_url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    if not host or not public_host(host):
        parser.error("Chrome fallback is restricted to a publicly resolvable website")

    run_dir = args.run_dir.resolve()
    rows, index = read_candidate(run_dir, args.candidate_id)
    record = rows[index]
    if record.get("capture_http_status") != 403:
        raise ValueError("Chrome screenshot fallback is only enabled after a Playwright HTTP 403")
    if record.get("site_check_status") == "loaded":
        raise ValueError("Candidate already has a successful Playwright capture")

    base_dir = run_dir / "screenshots" / "chrome-xvfb"
    fallback_manifest = capture_chrome_xvfb_views(requested_url, base_dir)
    manifests = fallback_manifest["viewports"]
    screenshot_records = {}
    for viewport, manifest in manifests.items():
        viewport_dir = base_dir / viewport
        primary = manifest["views"]
        top_path = (viewport_dir / primary["top"]["file"]).resolve()
        screenshot_records[viewport] = {
            "status": "saved",
            "path": top_path.relative_to(Path.cwd().resolve()).as_posix(),
            "mode": "chrome_xvfb_viewport_screenshot",
            "final_url": requested_url,
            "viewport": {"width": 1440 if viewport == "desktop" else 390,
                         "height": 1000 if viewport == "desktop" else 844},
        }

    manifest_path = base_dir / "capture-manifest.json"

    prior_error = record.get("capture_error")
    record.pop("capture_error", None)
    record["playwright_capture_failure_class"] = record.pop("capture_failure_class", None)
    record["playwright_capture_error"] = prior_error
    record["capture_method"] = "google_chrome_xvfb_screenshot_fallback"
    record["capture_fallback_reason"] = "playwright_http_403"
    record["mobile_emulation"] = fallback_manifest.get("mobile_emulation")
    record["site_check_status"] = "captured_screenshots_only"
    record["hero_media"] = {"status": "uncertain", "trigger_views": ["desktop", "mobile"]}
    record["visual_page_flow"] = {}
    record["visual_review_trigger"] = True
    record["site_checks"] = {
        "status": "unknown",
        "site_availability": {
            "status": "not_confirmed_by_browser_metadata",
            "source": "google_chrome_xvfb_screenshots",
            "evidence": "Page images were captured, but title and HTTP status were not available from the GUI-only fallback.",
        },
        "broken_images": {
            "status": "screenshot_fallback",
            "screenshot_fallback_allowed": True,
            "scope_note": "Only images visible in the supplied Chrome screenshots were assessed; no image request audit ran.",
        },
        "capture_fallback": {
            "reason": "playwright_http_403",
            "capture_manifest": manifest_path.relative_to(run_dir).as_posix(),
            "dom_audit_status": "not_run",
        },
    }
    record["screenshots"] = screenshot_records
    record["evidence"] = {"capture_fallback": record["site_checks"]["capture_fallback"],
                          "site_checks": record["site_checks"]}
    record["chrome_xvfb_capture"] = {
            "manifest_path": manifest_path.relative_to(run_dir).as_posix(),
        "mobile_emulation": fallback_manifest.get("mobile_emulation"),
        "viewports": {
            viewport: {
                "top_path": (base_dir / viewport / manifest["views"]["top"]["file"])
                    .resolve().relative_to(Path.cwd().resolve()).as_posix(),
                "mid_path": (base_dir / viewport / manifest["views"]["mid"]["file"])
                    .resolve().relative_to(Path.cwd().resolve()).as_posix(),
                "lower_path": (base_dir / viewport / manifest["views"]["lower"]["file"])
                    .resolve().relative_to(Path.cwd().resolve()).as_posix(),
                "bottom_path": (base_dir / viewport / manifest["views"]["bottom"]["file"])
                    .resolve().relative_to(Path.cwd().resolve()).as_posix(),
                "scroll_position_verified": False,
            }
            for viewport, manifest in manifests.items()
        },
    }
    record["automated_priority"] = "uncertain"
    record["website_opportunity_score"] = None
    record["evidence_confidence"] = "limited"
    record["score_basis"] = "Visual screenshots only; automated site checks were unavailable after the Playwright block."
    rows[index] = record
    (run_dir / "CANDIDATE_LEDGER.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")

    run_manifest_path = run_dir / "RUN_MANIFEST.json"
    run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
    run_manifest.update({
        "capture_status": "captured_screenshots_only",
        "capture_method": "google_chrome_xvfb_screenshot_fallback",
        "capture_fallback_reason": "playwright_http_403",
        "browser_scroll_geometry_verified": False,
        "visual_review_dispatched": False,
    })
    run_manifest_path.write_text(json.dumps(run_manifest, indent=2) + "\n", encoding="utf-8")

    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write("capture_method=google_chrome_xvfb_screenshot_fallback\n")
            output.write("chrome_fallback_used=true\n")
    print(json.dumps({"candidate_id": args.candidate_id, "capture_status": "captured_screenshots_only",
                      "capture_method": "google_chrome_xvfb_screenshot_fallback",
                      "manifest": str(manifest_path), "viewports": list(manifests)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
