#!/usr/bin/env python3
"""Twelve-view capture/OCR adapter for the versioned nine-site evidence audit.

Screenshots stay local. This module produces an auditable capture package and OCR
transcripts; it deliberately does not invoke NIM or calculate a production score.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import ipaddress
import json
import socket
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image
from playwright.async_api import async_playwright

from nim_text_evidence_adapter import build_text_evidence, compact_evidence_packet

VIEWS = (
    "desktop_top", "desktop_mid", "desktop_lower", "desktop_bottom",
    "mobile_top", "mobile_mid", "mobile_lower", "mobile_bottom",
    "desktop_scroll_sequence", "mobile_scroll_sequence",
    "desktop_bottom_text_detail", "mobile_bottom_text_detail",
)
VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900},
    "mobile": {"width": 390, "height": 844},
}
SCHEMA_VERSION = "nine-site-twelve-view-capture-v1"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_public_host(host: str) -> bool:
    """Require every resolved address to be globally routable (SSRF guard)."""
    try:
        literal = ipaddress.ip_address(host)
        return literal.is_global
    except ValueError:
        pass
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except (OSError, socket.gaierror):
        return False
    if not addresses:
        return False
    try:
        return all(ipaddress.ip_address(address).is_global for address in addresses)
    except ValueError:
        return False


def safe_http_url(value: str) -> str:
    value = value.strip()
    parts = urlsplit(value)
    if (parts.scheme not in {"http", "https"} or not parts.hostname
            or parts.username or parts.password):
        raise ValueError(f"Invalid target URL: {value!r}")
    if not is_public_host(parts.hostname):
        raise ValueError(f"Target host is not globally routable: {parts.hostname}")
    return value


async def guard_public_requests(context) -> None:
    """Block private, loopback, link-local, reserved, and unresolved request hosts."""
    host_cache: dict[str, bool] = {}

    async def check_request(route):
        request_url = route.request.url
        parts = urlsplit(request_url)
        host = (parts.hostname or "").lower()
        allowed = False
        if parts.scheme in {"http", "https"} and host and not parts.username and not parts.password:
            if host not in host_cache:
                host_cache[host] = await asyncio.to_thread(is_public_host, host)
            allowed = host_cache[host]
        if allowed:
            await route.continue_()
        else:
            await route.abort("blockedbyclient")

    await context.route("**/*", check_request)


async def wait_for_page(page) -> None:
    await page.goto(page.url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(900)
    await page.evaluate("""async () => {
      for (const image of Array.from(document.images)) image.loading = 'eager';
      await Promise.all(Array.from(document.images).map(i => i.decode().catch(() => {})));
      await document.fonts.ready.catch(() => {});
    }""")


async def capture_viewport(browser, url: str, viewport_name: str, output: Path) -> dict:
    dimensions = VIEWPORTS[viewport_name]
    context = await browser.new_context(viewport=dimensions, device_scale_factor=1,
                                        is_mobile=(viewport_name == "mobile"),
                                        has_touch=(viewport_name == "mobile"))
    await guard_public_requests(context)
    page = await context.new_page()
    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(900)
    await page.evaluate("""async () => {
      for (const image of Array.from(document.images)) image.loading = 'eager';
      await Promise.all(Array.from(document.images).map(i => i.decode().catch(() => {})));
      await document.fonts.ready.catch(() => {});
    }""")
    final_url = await page.evaluate("() => location.href")
    safe_http_url(final_url)
    metrics = await page.evaluate("""() => ({
      url: location.href, title: document.title,
      scrollHeight: Math.max(document.documentElement.scrollHeight, document.body.scrollHeight),
      viewportWidth: innerWidth, viewportHeight: innerHeight,
      documentWidth: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth)
    })""")
    max_scroll = max(0, int(metrics["scrollHeight"]) - dimensions["height"])
    positions = [0, round(max_scroll * 0.34), round(max_scroll * 0.68), max_scroll]
    names = ["top", "mid", "lower", "bottom"]
    records = []
    for name, y in zip(names, positions):
        await page.evaluate("(y) => window.scrollTo(0, y)", y)
        await page.wait_for_timeout(350)
        target = output / f"{viewport_name}_{name}.jpg"
        await page.screenshot(path=str(target), type="jpeg", quality=90,
                              full_page=False, animations="disabled")
        records.append({
            "view": f"{viewport_name}_{name}", "file": target.name,
            "scroll_y_px": int(await page.evaluate("() => window.scrollY")),
            "sha256": sha256(target), "bytes": target.stat().st_size,
            "viewport": dimensions,
        })
    await context.close()
    return {"viewport": viewport_name, "metrics": metrics, "captures": records}


def make_sequence(output: Path, viewport: str) -> None:
    names = [f"{viewport}_{part}.jpg" for part in ("top", "mid", "lower", "bottom")]
    images = [Image.open(output / name).convert("RGB") for name in names]
    thumb_w = 720 if viewport == "desktop" else 390
    thumb_h = round(images[0].height * thumb_w / images[0].width)
    sheet = Image.new("RGB", (thumb_w * 2, thumb_h * 2), "white")
    for index, image in enumerate(images):
        image.thumbnail((thumb_w, thumb_h))
        x = (index % 2) * thumb_w
        y = (index // 2) * thumb_h
        sheet.paste(image, (x, y))
    sheet.save(output / f"{viewport}_scroll_sequence.jpg", "JPEG", quality=90)


def make_bottom_detail(output: Path, viewport: str) -> None:
    source = Image.open(output / f"{viewport}_bottom.jpg").convert("RGB")
    width, height = source.size
    # Retain the lower 42% at native pixel scale for small footer/contact text.
    source.crop((0, round(height * 0.58), width, height)).save(
        output / f"{viewport}_bottom_text_detail.jpg", "JPEG", quality=95
    )


async def capture_site(url: str, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            desktop = await capture_viewport(browser, url, "desktop", output)
            mobile = await capture_viewport(browser, url, "mobile", output)
        finally:
            await browser.close()
    make_sequence(output, "desktop")
    make_sequence(output, "mobile")
    make_bottom_detail(output, "desktop")
    make_bottom_detail(output, "mobile")
    captures = desktop["captures"] + mobile["captures"]
    for name in ("desktop_scroll_sequence", "mobile_scroll_sequence",
                 "desktop_bottom_text_detail", "mobile_bottom_text_detail"):
        path = output / f"{name}.jpg"
        captures.append({"view": name, "file": path.name, "sha256": sha256(path),
                         "bytes": path.stat().st_size, "derived": True})
    inventory = {item["view"] for item in captures}
    if inventory != set(VIEWS):
        raise RuntimeError(f"Capture inventory mismatch: {sorted(inventory)}")
    return {
        "schema_version": SCHEMA_VERSION,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "requested_url": url,
        "final_url": mobile["metrics"]["url"],
        "desktop": desktop, "mobile": mobile,
        "views": captures,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--business", default="")
    args = parser.parse_args()
    url = safe_http_url(args.url)
    output = args.output_dir.resolve()
    manifest = asyncio.run(capture_site(url, output))
    (output / "capture-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    packet, audit = build_text_evidence(output, VIEWS, manifest["final_url"])
    packet["business_name"] = args.business
    packet["capture_metadata"] = manifest
    packet["capture_view_inventory"] = list(VIEWS)
    compact = compact_evidence_packet(packet)
    compact["audit_signals"] = audit
    compact["transport_policy"] = {
        "screenshots_sent_to_nim": False,
        "image_payloads_sent_to_nim": False,
        "image_bytes_persisted_in_evidence_json": False,
        "note": "This adapter does not call NIM. It writes local screenshots and text-only OCR/DOM/CV evidence."
    }
    (output / "ocr-evidence.json").write_text(
        json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output / "nim-text-packet.json").write_text(
        json.dumps(compact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    parity_gate = {
        "status": "blocked_not_comparable",
        "reason": "Production visual review requires screenshot image input; this adapter produces text-only OCR/DOM/CV evidence.",
        "production_contract": {
            "scoring_version": "fixed-factors-v26",
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "input_modality": "screenshots plus script-audit evidence",
            "factor_count": 7,
            "aggregation": "three validated replicates using the production replicate aggregation policy"
        },
        "experimental_adapter": {
            "model": "not_invoked",
            "input_modality": "text-only OCR/DOM/CV evidence",
            "screenshots_sent_to_nim": False,
            "replicates_run": 0
        },
        "parity_claim_permitted": False,
        "next_gate": "Do not run cohort NIM scoring. Establish an explicitly approved input-modality bridge or retain the modality mismatch as a documented limitation."
    }
    (output / "parity-gate.json").write_text(
        json.dumps(parity_gate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
