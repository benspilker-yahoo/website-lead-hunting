#!/usr/bin/env python3
"""Open Woody's public homepage in stock Chrome under Xvfb and save the screen."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


def chrome_window_titles() -> list[str]:
    result = subprocess.run(["wmctrl", "-l"], check=False, capture_output=True, text=True)
    return [line.split(maxsplit=3)[-1] for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://www.woodyscarmel.com/")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/chrome-xvfb"))
    args = parser.parse_args()

    parts = urlsplit(args.url)
    if (parts.scheme != "https" or (parts.hostname or "").lower() not in
            {"woodyscarmel.com", "www.woodyscarmel.com"}):
        parser.error("This diagnostic is restricted to Woody's Carmel HTTPS homepage")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    screenshot = args.output_dir / "chrome-xvfb.png"
    profile = Path(tempfile.mkdtemp(prefix="chrome-xvfb-profile-"))
    chrome = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
    if not chrome:
        raise RuntimeError("Google Chrome executable was not found")

    process = subprocess.Popen([
        chrome,
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={profile}",
        "--window-size=1440,1000",
        f"--app={args.url}",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    title = ""
    deadline = time.monotonic() + 30
    try:
        while time.monotonic() < deadline:
            titles = chrome_window_titles()
            page_titles = [value for value in titles
                           if value and "Google Chrome" not in value and "New Tab" not in value]
            if page_titles:
                title = page_titles[0]
                break
            if process.poll() is not None:
                break
            time.sleep(0.5)

        time.sleep(2)
        subprocess.run(["import", "-window", "root", str(screenshot)], check=True, timeout=20)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    report = {
        "browser": "Google Chrome launched directly, without Playwright or WebDriver",
        "display": "Xvfb headed GUI",
        "url": args.url,
        "window_title": title or None,
        "screenshot": screenshot.as_posix(),
        "screenshot_saved": screenshot.is_file(),
        "blocked_page_title": bool(title and "cloudflare" in title.casefold()),
    }
    (args.output_dir / "probe.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if screenshot.is_file() else 1


if __name__ == "__main__":
    raise SystemExit(main())
