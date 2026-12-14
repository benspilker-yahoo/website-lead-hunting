#!/usr/bin/env python3
"""Capture ordinary stock-Chrome page views from an Xvfb desktop."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlparse, urlsplit, urlunsplit


ALLOWED_HOSTS = {
    "woodyscarmel.com", "www.woodyscarmel.com",
    "fisherslandscapelighting.com", "www.fisherslandscapelighting.com",
    "hometownredesign.com", "www.hometownredesign.com",
}


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, check=check, text=True, capture_output=True)


def capture(path: Path) -> dict:
    result = run("import", "-window", "root", str(path), check=False)
    if result.returncode != 0 or not path.is_file():
        raise RuntimeError(f"X11 screenshot failed: {result.stderr.strip()}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    dimensions = run("identify", "-format", "%wx%h", str(path)).stdout
    return {"file": path.name, "sha256": digest, "image_dimensions": dimensions}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--viewport", choices=("desktop", "mobile"), required=True)
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--allow-any-public-host", action="store_true",
                        help="Allow a URL already validated as public by the calling workflow")
    args = parser.parse_args()

    parsed = urlparse(args.url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        parser.error("URL must use HTTP(S) and include a hostname")
    if not args.allow_any_public_host and parsed.hostname not in ALLOWED_HOSTS:
        parser.error("URL host is not in the configured diagnostic host list")
    for command in ("google-chrome", "xdotool", "import", "identify"):
        if shutil.which(command) is None:
            raise RuntimeError(f"Required command not found: {command}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    parts = urlsplit(args.url)
    safe_manifest_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    profile = Path(tempfile.mkdtemp(prefix="chrome-xvfb-profile-"))
    chrome = subprocess.Popen([
        "google-chrome", "--no-sandbox", "--disable-dev-shm-usage",
        "--no-first-run", "--no-default-browser-check",
        "--disable-session-crashed-bubble", "--user-data-dir=" + str(profile),
        f"--window-size={args.width},{args.height}", "--kiosk", "--app=" + args.url,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ.copy())

    try:
        window_id = None
        for _ in range(60):
            if chrome.poll() is not None:
                raise RuntimeError(f"Chrome exited early with status {chrome.returncode}")
            found = run("xdotool", "search", "--onlyvisible", "--class", "chrome", check=False)
            if found.returncode == 0 and found.stdout.strip():
                window_id = found.stdout.strip().splitlines()[-1]
                break
            time.sleep(0.5)
        if window_id is None:
            raise RuntimeError("Could not find the visible Chrome window")
        run("xdotool", "windowactivate", "--sync", window_id, check=False)
        time.sleep(12)  # Allow ordinary page scripts and images to settle.
        run("xdotool", "mousemove", str(args.width // 2), str(args.height // 2))

        # Capture four sequential scroll stages, retaining every individual frame.
        sequence = []
        for index in range(1, 5):
            run("xdotool", "click", "5")
            time.sleep(1.5)
            sequence.append(capture(args.output_dir / f"{args.viewport}_scroll_{index}.png"))

        # Reset, then take the canonical top/mid/lower/bottom views.
        run("xdotool", "key", "Home")
        time.sleep(1.5)
        views = {"top": capture(args.output_dir / f"{args.viewport}_top.png")}
        for name in ("mid", "lower"):
            run("xdotool", "key", "Page_Down")
            time.sleep(1.5)
            views[name] = capture(args.output_dir / f"{args.viewport}_{name}.png")
        run("xdotool", "key", "End")
        time.sleep(1.5)
        views["bottom"] = capture(args.output_dir / f"{args.viewport}_bottom.png")

        # Extra desktop-only view expected in NIM's expanded set.
        if args.viewport == "desktop":
            run("xdotool", "key", "Home")
            time.sleep(1)
            run("xdotool", "key", "Page_Down")
            time.sleep(1.5)
            views["desktop_scroll"] = capture(args.output_dir / "desktop_scroll.png")

        manifest = {
            "url": safe_manifest_url,
            "viewport": args.viewport,
            "requested_screen_dimensions": f"{args.width}x{args.height}",
            "capture_method": "Stock Google Chrome GUI under Xvfb; X11 root-window screenshots; xdotool keyboard/wheel scrolling",
            "views": views,
            "scroll_sequence": sequence,
            "limitations": [
                "Mobile uses a narrow desktop Chrome window; no mobile user agent or touch emulation was applied.",
                "Scroll positions are driven by X11 input and are not DOM-verified; short pages can repeat views.",
                "This probe does not run the assessment, broken-image audit, or mobile-navigation interaction audit.",
            ],
        }
        (args.output_dir / "capture-manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"url": safe_manifest_url, "viewport": args.viewport,
                          "views": len(views), "scroll_frames": len(sequence),
                          "manifest": str(args.output_dir / "capture-manifest.json")}, indent=2))
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()
            chrome.wait()
        shutil.rmtree(profile, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
