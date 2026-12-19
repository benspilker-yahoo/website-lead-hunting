#!/usr/bin/env python3
"""Capture ordinary stock-Chrome page views from an Xvfb desktop."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlparse, urlsplit, urlunsplit

try:
    from .mobile_emulation import (
        MOBILE_DEVICE_SCALE_FACTOR, MOBILE_SCREEN, MOBILE_VIEWPORT,
        chrome_cdp_user_agent_metadata, mobile_emulation_metadata, mobile_user_agent,
    )
except ImportError:
    from mobile_emulation import (
        MOBILE_DEVICE_SCALE_FACTOR, MOBILE_SCREEN, MOBILE_VIEWPORT,
        chrome_cdp_user_agent_metadata, mobile_emulation_metadata, mobile_user_agent,
    )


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


def wait_for_devtools_port(profile: Path, chrome: subprocess.Popen) -> int:
    port_file = profile / "DevToolsActivePort"
    for _ in range(60):
        if chrome.poll() is not None:
            raise RuntimeError(f"Chrome exited before enabling CDP (status {chrome.returncode})")
        if port_file.is_file():
            try:
                return int(port_file.read_text(encoding="utf-8").splitlines()[0])
            except (OSError, ValueError, IndexError):
                pass
        time.sleep(0.25)
    raise RuntimeError("Chrome did not publish its local DevTools port")


async def configure_mobile_emulation(port: int, url: str, chrome_version: str) -> None:
    """Apply mobile metrics and Android identity before the page's first navigation."""
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        if not browser.contexts or not browser.contexts[0].pages:
            raise RuntimeError("Chrome CDP did not expose the expected blank app page")
        context = browser.contexts[0]
        page = context.pages[0]
        session = await context.new_cdp_session(page)
        try:
            await session.send("Emulation.setDeviceMetricsOverride", {
                "width": MOBILE_VIEWPORT["width"],
                "height": MOBILE_VIEWPORT["height"],
                "screenWidth": MOBILE_SCREEN["width"],
                "screenHeight": MOBILE_SCREEN["height"],
                "deviceScaleFactor": MOBILE_DEVICE_SCALE_FACTOR,
                "mobile": True,
                "screenOrientation": {"angle": 0, "type": "portraitPrimary"},
            })
            await session.send("Emulation.setTouchEmulationEnabled", {
                "enabled": True, "maxTouchPoints": 5,
            })
            await session.send("Network.setUserAgentOverride", {
                "userAgent": mobile_user_agent(chrome_version),
                "platform": "Android",
                "acceptLanguage": "en-US,en;q=0.9",
                "userAgentMetadata": chrome_cdp_user_agent_metadata(chrome_version),
            })
            await session.send("Page.enable")
            await session.send("Page.navigate", {"url": url})
        finally:
            await session.detach()
            await browser.close()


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
    chrome_version = run("google-chrome", "--version").stdout.strip()
    mobile = args.viewport == "mobile"
    chrome_url = "about:blank" if mobile else args.url
    chrome_args = [
        "google-chrome", "--no-sandbox", "--disable-dev-shm-usage",
        "--no-first-run", "--no-default-browser-check",
        "--disable-session-crashed-bubble", "--user-data-dir=" + str(profile),
        f"--window-size={args.width},{args.height}", "--kiosk", "--app=" + chrome_url,
    ]
    if mobile:
        chrome_args.extend([
            "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
            "--remote-allow-origins=*",
        ])
    chrome = subprocess.Popen(chrome_args, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env=os.environ.copy())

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
        if mobile:
            port = wait_for_devtools_port(profile, chrome)
            asyncio.run(configure_mobile_emulation(port, args.url, chrome_version))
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
            "capture_method": "Stock Google Chrome GUI under Xvfb; local CDP mobile emulation/navigation; X11 screenshots and xdotool scrolling",
            "mobile_emulation": mobile_emulation_metadata(chrome_version) if mobile else None,
            "views": views,
            "scroll_sequence": sequence,
            "limitations": [
                "Mobile uses a Galaxy S24-class Android Chrome user agent, mobile device metrics, and touch emulation through local CDP.",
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
