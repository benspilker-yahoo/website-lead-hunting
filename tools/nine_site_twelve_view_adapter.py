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
from statistics import mean

from PIL import Image
import pytesseract
from playwright.async_api import async_playwright

from nim_text_evidence_adapter import build_text_evidence, compact_evidence_packet
from mobile_emulation import mobile_context_options, mobile_emulation_metadata, mobile_viewport_geometry
from phase1_capture_diagnostics import collect_phase1_layout_diagnostics, collect_intermediate_profiles
from mobile_navigation_interaction_capture import capture_mobile_navigation_interaction

VIEWS = (
    "desktop_top", "desktop_mid", "desktop_lower", "desktop_bottom",
    "mobile_top", "mobile_mid", "mobile_lower", "mobile_bottom",
    "desktop_scroll_sequence", "mobile_scroll_sequence",
    "desktop_bottom_text_detail", "mobile_bottom_text_detail",
)
VIEWPORTS = {
    "desktop": {"width": 1440, "height": 1000},
    "mobile": {"width": 390, "height": 844},
}

SCHEMA_VERSION = "nine-site-twelve-view-capture-v3"

PRIMARY_VIEWPORT_VIEWS = (
    "desktop_top", "desktop_mid", "desktop_lower", "desktop_bottom",
    "mobile_top", "mobile_mid", "mobile_lower", "mobile_bottom",
)
BOTTOM_DETAIL_VIEWS = ("desktop_bottom_text_detail", "mobile_bottom_text_detail")
DERIVED_ONLY_VIEWS = ("desktop_scroll_sequence", "mobile_scroll_sequence")
OCR_INPUT_VIEWS = PRIMARY_VIEWPORT_VIEWS + BOTTOM_DETAIL_VIEWS
REGION_LABELS = (
    "viewport_top_band", "viewport_upper_middle_band",
    "viewport_lower_middle_band", "viewport_bottom_band",
)


def _confidence_summary(words: list[dict]) -> dict:
    values = [float(word["confidence"]) for word in words
              if isinstance(word, dict) and word.get("confidence") is not None]
    return {
        "word_count": len(values),
        "mean_confidence": round(mean(values), 1) if values else None,
        "low_confidence_word_count_lt_50": sum(value < 50 for value in values),
        "high_confidence_word_count_ge_80": sum(value >= 80 for value in values),
        "low_confidence_share": round(sum(value < 50 for value in values) / len(values), 3)
            if values else None,
    }


def _add_document_coordinates(record: dict, offset_y: int) -> None:
    """Retain screenshot-local boxes and add page-document coordinates."""
    record["document_offset_y_px"] = int(offset_y)
    for word in record.get("ocr_words") or []:
        box = word.get("box_px") or [0, 0, 0, 0]
        if len(box) == 4:
            word["viewport_box_px"] = list(box)
            word["document_box_px"] = [int(box[0]), int(box[1]) + offset_y,
                                       int(box[2]), int(box[3])]
            word["document_y_px"] = int(box[1]) + offset_y
    for crop in record.get("regional_crops") or []:
        for word in crop.get("ocr_words") or []:
            box = word.get("box_px") or [0, 0, 0, 0]
            if len(box) == 4:
                word["viewport_box_px"] = list(box)
                word["document_box_px"] = [int(box[0]), int(box[1]) + offset_y,
                                           int(box[2]), int(box[3])]
                word["document_y_px"] = int(box[1]) + offset_y


def _mobile_layout_geometry(snapshot: dict) -> dict:
    layout_viewport = snapshot.get("layout_viewport") or snapshot.get("viewport") or {}
    capture_viewport = snapshot.get("capture_viewport") or snapshot.get("viewport") or {}
    document = snapshot.get("document") or {}
    width = int(capture_viewport.get("width") or 0)
    height = int(capture_viewport.get("height") or 0)
    layout_width = max(1, int(layout_viewport.get("width") or width or 1))
    layout_height = max(1, int(layout_viewport.get("height") or height or 1))
    scale_x = width / layout_width if width else 1.0
    scale_y = height / layout_height if height else 1.0
    document_width = int(document.get("width") or 0)
    links = [item for item in (snapshot.get("links") or [])
             if str(item.get("tag") or "").upper() in {"A", "BUTTON"}]
    target_measurements = []
    for item in links:
        box = item.get("box") or {}
        css_w, css_h = int(box.get("width") or 0), int(box.get("height") or 0)
        w, h = round(css_w * scale_x), round(css_h * scale_y)
        target_measurements.append({
            "tag": item.get("tag"), "text": str(item.get("text") or "")[:100],
            "box_layout_css_px": box, "box_capture_px": {"width": w, "height": h},
            "below_44px_width_or_height": bool(w < 44 or h < 44),
        })
    content_boxes = []
    for group_name in ("headings", "text_blocks", "sections"):
        for item in snapshot.get(group_name) or []:
            box = item.get("box") or {}
            if box:
                content_boxes.append({
                    "source": group_name, "tag": item.get("tag"),
                    "text": str(item.get("text") or "")[:120],
                    "box_layout_css_px": box,
                    "box_capture_px": {
                        "x": round(int(box.get("x") or 0) * scale_x),
                        "y": round(int(box.get("y") or 0) * scale_y),
                        "width": round(int(box.get("width") or 0) * scale_x),
                        "height": round(int(box.get("height") or 0) * scale_y),
                    },
                })
    layout_overflow = max(0, document_width - layout_width)
    scaled_desktop_layout = bool(width and layout_width > width * 1.2 and scale_x < 0.85)
    return {
        "status": "measured" if width and document_width else "incomplete",
        "viewport_px": {"width": width, "height": height},
        "layout_viewport_px": {"width": layout_width, "height": layout_height},
        "document_px": {"width": document_width, "height": int(document.get("height") or 0)},
        "horizontal_overflow_px": round(layout_overflow * scale_x),
        "layout_to_capture_scale_factor": {"x": round(scale_x, 4), "y": round(scale_y, 4)},
        "desktop_width_scaled_to_mobile": scaled_desktop_layout,
        "content_box_count": len(content_boxes),
        "content_boxes": content_boxes[:80],
        "interactive_target_count": len(target_measurements),
        "interactive_targets_below_44px_width_or_height": sum(
            item["below_44px_width_or_height"] for item in target_measurements),
        "interactive_targets": target_measurements[:80],
        "measurement_note": (
            "DOM boxes remain in CSS layout coordinates and are also scaled to physical capture pixels. "
            "A wide fixed layout scaled down to a device is distinct from true horizontal overflow. "
            "The 44px comparison is descriptive, not a complete WCAG conformance determination."
        ),
    }


def _prepare_pilot_evidence(packet: dict, audit: dict, manifest: dict,
                            output_dir: Path) -> dict:
    """Apply Lawson-pilot OCR selection, provenance, and structural measurements."""
    packet["evidence_mode"] = "text_only_ocr_dom_cv_no_image_payloads"
    packet["screenshots_sent_to_nim"] = False
    packet["capture_view_inventory"] = list(VIEWS)
    packet["views"] = packet.get("views") or {}
    capture_fingerprint = str(manifest.get("capture_fingerprint") or "")
    dom_snapshots = packet.get("browser_dom_ground_truth") or {}
    for snapshot in dom_snapshots.values():
        if isinstance(snapshot, dict):
            snapshot["capture_fingerprint"] = capture_fingerprint
    packet["dom_capture_binding"] = {
        "capture_fingerprint": capture_fingerprint,
        "same_session_as_mobile_navigation_interaction": True,
        "note": "DOM snapshots and mobile navigation interaction evidence share the same Playwright capture-session fingerprint.",
    }

    capture_records = {}
    for device in ("desktop", "mobile"):
        for item in (manifest.get(device) or {}).get("captures") or []:
            capture_records[item.get("view")] = item
    scroll_by_view = {
        name: int((capture_records.get(name) or {}).get("scroll_y_px") or 0)
        for name in PRIMARY_VIEWPORT_VIEWS
    }

    confidence_by_view = {}
    for name in OCR_INPUT_VIEWS:
        record = packet["views"].get(name)
        if not isinstance(record, dict):
            raise RuntimeError(f"Missing OCR evidence record for {name}")
        raw_words = [item for item in (record.get("ocr_words") or [])
                     if isinstance(item, dict)]
        primary_words = [item for item in raw_words if item.get("ocr_pass") == "psm11"]
        alternate_words = [item for item in raw_words if item.get("ocr_pass") == "psm6"]
        record["raw_combined_ocr_word_count"] = record.get("ocr_word_count", len(raw_words))
        record["ocr_pass_selection"] = {
            "primary": "psm11",
            "secondary_retained_for_audit_only": "psm6",
            "reason": (
                "The full-frame PSM6 pass added substantially more low-confidence tokens "
                "on this pilot. PSM11 is the canonical full-frame transcript; crop-level "
                "PSM6 remains available separately."
            ),
        }
        record["alternate_ocr_pass"] = _confidence_summary(alternate_words)
        record["alternate_ocr_words"] = alternate_words[:140]
        record["ocr_words"] = primary_words
        record["ocr_text"] = " ".join(str(item.get("text") or "") for item in primary_words)[:6000]
        record["ocr_word_count"] = len(primary_words)
        record["ocr_mean_confidence"] = _confidence_summary(primary_words)["mean_confidence"]
        record["ocr_quality"] = _confidence_summary(primary_words)
        record["ocr_passes"] = ["psm11_primary_full_frame", "psm6_regional_crops"]

        dimensions = record.get("dimensions_px") or [0, 0]
        height = int(dimensions[1] if len(dimensions) > 1 else 0)
        if name in PRIMARY_VIEWPORT_VIEWS:
            offset_y = scroll_by_view[name]
            for index, crop in enumerate(record.get("regional_crops") or []):
                crop["crop_id"] = REGION_LABELS[min(index, len(REGION_LABELS) - 1)]
                crop["region_type"] = "fixed_viewport_band_not_semantic_element"
                crop["overlap_policy"] = (
                    "Intentional overlapping viewport bands. Labels describe image coordinates, "
                    "not inferred page semantics."
                )
            confidence_by_view[name] = record["ocr_quality"]
        else:
            parent = name.replace("_text_detail", "")
            parent_scroll = scroll_by_view.get(parent, 0)
            offset_y = parent_scroll + round(height * (0.58 / 0.42))
            # The detail image is the lower 42% of its parent viewport. Its single
            # full-frame OCR region is more honest than reusing header/hero labels.
            record["regional_crops"] = [{
                "crop_id": "bottom_detail_full_frame",
                "parent_view": parent,
                "bounds_px": [0, 0, int(dimensions[0]), height],
                "region_type": "derived_bottom_detail",
                "ocr_word_count": len(primary_words),
                "ocr_mean_confidence": record["ocr_mean_confidence"] or 0,
                "ocr_text": record["ocr_text"][:3500],
                "ocr_words": primary_words[:180],
            }]
            record["regional_crop_count"] = 1
            confidence_by_view[name] = record["ocr_quality"]
        record["document_offset_y_px"] = offset_y
        _add_document_coordinates(record, offset_y)

    for name in DERIVED_ONLY_VIEWS:
        path = output_dir / f"{name}.jpg"
        with Image.open(path) as image:
            width, height = image.size
        packet["views"][name] = {
            "view": name, "dimensions_px": [width, height],
            "ocr_status": "excluded_derived_contact_sheet",
            "source_views": [
                name.replace("_scroll_sequence", "_top"),
                name.replace("_scroll_sequence", "_mid"),
                name.replace("_scroll_sequence", "_lower"),
                name.replace("_scroll_sequence", "_bottom"),
            ],
            "ocr_text": "", "ocr_word_count": 0, "ocr_words": [],
            "ocr_mean_confidence": None, "regional_crop_count": 0,
            "regional_crops": [],
            "limits": (
                "Derived 2x2 contact sheet retained for human visual review only. "
                "It is not OCR-processed because downscaled repeated panels created "
                "low-confidence duplicate text."
            ),
        }

    all_primary_words = [
        word for name in PRIMARY_VIEWPORT_VIEWS
        for word in (packet["views"][name].get("ocr_words") or [])
    ]
    aggregate_quality = _confidence_summary(all_primary_words)
    packet["ocr_structural_checks"] = {
        "status": "measured",
        "primary_view_count": len(PRIMARY_VIEWPORT_VIEWS),
        "bottom_detail_view_count": len(BOTTOM_DETAIL_VIEWS),
        "derived_contact_sheets_excluded_from_ocr": list(DERIVED_ONLY_VIEWS),
        "all_primary_views_present": all(name in packet["views"] for name in PRIMARY_VIEWPORT_VIEWS),
        "primary_full_frame_ocr_pass": "psm11",
        "secondary_full_frame_pass": "psm6 retained in alternate_ocr_words, not canonical transcript",
        "regional_ocr_pass": "psm6",
        "primary_view_confidence": confidence_by_view,
        "aggregate_primary_view_quality": aggregate_quality,
        "region_labels_are_coordinate_bands_not_semantic_claims": True,
        "document_coordinates_added": True,
    }
    mobile_dom = (packet.get("browser_dom_ground_truth") or {}).get("mobile") or {}
    packet["mobile_layout_geometry"] = _mobile_layout_geometry(mobile_dom)
    packet["derived_visual_signals"] = {
        key: audit.get(key) for key in (
            "broken_images", "copyright_footer_signal", "hero_media",
            "visual_page_flow", "mobile_layout_overflow", "signals",
        )
    }
    packet["audit_signals"] = audit
    packet["transport_policy"] = {
        "screenshots_sent_to_nim": False,
        "image_payloads_sent_to_nim": False,
        "image_bytes_persisted_in_evidence_json": False,
        "note": "Screenshots remain local artifacts. Only OCR text, DOM measurements, and numeric CV descriptors are represented in the text packet."
    }
    packet.setdefault("interpretation_rules", []).extend([
        "The desktop/mobile scroll-sequence contact sheets are visual-review aids only and are excluded from OCR transcripts.",
        "OCR primary full-frame transcript uses PSM11; PSM6 full-frame tokens are retained separately as alternatives, not merged into the canonical transcript.",
        "Regional crop IDs identify fixed viewport-coordinate bands, not semantic page elements. Use DOM text and element geometry for semantic attribution.",
        "Word records retain viewport-local boxes and document-coordinate boxes; use document coordinates to recognize repeated content across overlapping scroll captures.",
        "Mobile layout geometry contains measurements, not a WCAG pass/fail verdict.",
    ])
    return packet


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


def _safe_resource_ref(value: str) -> str:
    """Keep resource host/path for diagnostics while dropping query strings and fragments."""
    parts = urlsplit(str(value or ""))
    if not parts.scheme or not parts.netloc:
        return str(value or "")[:240]
    return f"{parts.scheme}://{parts.netloc}{parts.path}"[:400]


def _record_network_event(events: dict, kind: str, item: dict) -> None:
    events.setdefault("counts", {})
    events["counts"][kind] = int(events["counts"].get(kind, 0)) + 1
    bucket = events.setdefault(kind, [])
    if len(bucket) < 100:
        bucket.append(item)


async def guard_public_requests(context, events: dict | None = None) -> None:
    """Block private, loopback, link-local, reserved, and unresolved request hosts."""
    host_cache: dict[str, bool] = {}

    async def check_request(route):
        request = route.request
        request_url = request.url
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
            if events is not None:
                _record_network_event(events, "blocked_requests", {
                    "url": _safe_resource_ref(request_url),
                    "host": host,
                    "resource_type": request.resource_type,
                })
            await route.abort("blockedbyclient")

    await context.route("**/*", check_request)


async def wait_for_embedded_layout(page, viewport_name: str) -> dict:
    """Wait for the Lawson Google Maps embed to be present and geometrically stable.

    A missing iframe is recorded as a timeout, not silently treated as a stable page.
    The embed remains third-party content; no cross-origin frame contents are inspected.
    """
    selector = 'iframe[src*="google.com/maps/embed"]'
    started = datetime.now(timezone.utc)
    present = False
    try:
        await page.locator(selector).first.wait_for(state="attached", timeout=12000)
        present = True
    except Exception:
        pass
    samples = []
    stable = False
    if present:
        for _ in range(5):
            sample = await page.locator(selector).first.evaluate("""frame => {
              const r = frame.getBoundingClientRect();
              return {width: Math.round(r.width), height: Math.round(r.height),
                document_y: Math.round(r.y + scrollY), connected: frame.isConnected,
                src: frame.src.split('?')[0]};
            }""")
            samples.append(sample)
            await page.wait_for_timeout(500)
            if len(samples) >= 2 and samples[-1] == samples[-2]:
                stable = True
                break
    return {
        "viewport": viewport_name,
        "status": "present_and_geometry_stable" if present and stable else
                  "present_but_unstable" if present else "not_present_timeout",
        "present": present,
        "geometry_stable": stable,
        "wait_elapsed_ms": round((datetime.now(timezone.utc) - started).total_seconds() * 1000),
        "samples": samples,
        "note": "Iframe geometry only; cross-origin frame content and semantic map readiness are not inspected."
    }


async def audit_bootstrap_sri(page) -> dict:
    """Compare the page's declared Bootstrap SRI digest with bytes fetched locally."""
    selector = 'script[src*="bootstrap@4.6.2"][src*="bootstrap.min.js"], script[src*="bootstrap/4.6.2"][src*="bootstrap.min.js"], script[src*="bootstrap.min.js"]'
    scripts = await page.locator(selector).evaluate_all("""items => items
      .filter(item => /bootstrap\\.min\\.js(?:$|[?#])/.test(item.src))
      .map(item => ({src: item.src, integrity: item.integrity || '',
        crossorigin: item.crossOrigin || ''}))""")
    results = []
    for script in scripts:
        record = {"src": _safe_resource_ref(script["src"]),
                  "declared_integrity": script["integrity"],
                  "crossorigin": script["crossorigin"]}
        try:
            response = await page.request.get(script["src"], timeout=20000)
            body = await response.body()
            digest = "sha384-" + __import__("base64").b64encode(
                hashlib.sha384(body).digest()).decode("ascii")
            declared = set((script["integrity"] or "").split())
            record.update({
                "fetch_status": response.status,
                "response_url": _safe_resource_ref(response.url),
                "content_type": response.headers.get("content-type", ""),
                "response_bytes": len(body),
                "computed_sha384": digest,
                "declared_digest_matches_response": digest in declared,
                "official_bootstrap_4_6_2_sha384_matches": digest ==
                    "sha384-+sLIOodYLS7CIrQpBjl+C7nPvqq+FbNUBDunl/OZv93DB7Ln/533i8e/mZXLi/P+",
            })
        except Exception as error:
            record.update({"fetch_error": str(error)[:300],
                           "declared_digest_matches_response": None})
        results.append(record)
    return {
        "status": "audited" if results else "no_matching_script_tag",
        "script_count": len(results),
        "scripts": results,
        "method": "Playwright API response body hashed locally; response bytes are discarded and never added to evidence payloads."
    }


async def settle_page_layout(page, viewport_height: int) -> dict:
    """Prewarm lazy content and sample document height until two passes agree."""
    samples = []
    stable = False
    for attempt in range(3):
        before = int(await page.evaluate(
            "() => Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"
        ))
        step = max(320, int(viewport_height * 0.75))
        for y in range(0, max(1, before), step):
            await page.evaluate(
                "(y) => window.scrollTo({top:y,left:0,behavior:'instant'})", y
            )
            await page.wait_for_timeout(180)
            await page.evaluate("""async () => {
              const images = Array.from(document.images).filter(image => {
                const rect = image.getBoundingClientRect();
                return rect.bottom > -innerHeight && rect.top < innerHeight * 2;
              });
              await Promise.all(images.map(image => image.decode().catch(() => {})));
            }""")
        await page.evaluate("() => window.scrollTo({top:0,left:0,behavior:'instant'})")
        await page.wait_for_timeout(350)
        after = int(await page.evaluate(
            "() => Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"
        ))
        samples.append({"before_scroll_px": before, "after_scroll_px": after})
        if after == before:
            stable = True
            break
    return {
        "stable": stable,
        "passes": len(samples),
        "height_samples": samples,
        "note": "Lazy content was prewarmed by scrolling the page before final viewport positions were calculated.",
    }


def _scroll_position_for_fraction(scroll_height: int, viewport_height: int,
                               fraction: float) -> int:
    """Calculate a capture position from the latest measured document height."""
    max_scroll = max(0, int(scroll_height) - int(viewport_height))
    return round(max_scroll * min(1.0, max(0.0, float(fraction))))


def _scroll_positions(scroll_height: int, viewport_height: int) -> list[int]:
    return [_scroll_position_for_fraction(scroll_height, viewport_height, fraction)
            for fraction in (0.0, 0.34, 0.68, 1.0)]


def _select_visible_navigation_candidate(inventory: list[dict]) -> dict | None:
    """Select only a visible, enabled, hit-testable control using measured geometry."""
    eligible = []
    for item in inventory:
        rect = item.get("rect") or {}
        try:
            x, y = float(rect["x"]), float(rect["y"])
            width, height = float(rect["width"]), float(rect["height"])
        except (KeyError, TypeError, ValueError):
            continue
        center_x, center_y = x + width / 2, y + height / 2
        if (width <= 1 or height <= 1 or not item.get("visible")
                or not item.get("enabled") or not item.get("in_viewport")
                or item.get("pointer_events") == "none"
                or not item.get("hit_test_is_control_or_child")
                or not item.get("center_in_viewport") or item.get("aria_hidden")):
            continue
        eligible.append((center_y, center_x, int(item.get("index", 0)), item))
    return min(eligible, key=lambda row: (row[0], row[1], row[2]))[3] if eligible else None


async def wait_for_page(page) -> None:
    await page.goto(page.url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(900)
    await page.evaluate("""async () => {
      for (const image of Array.from(document.images)) image.loading = 'eager';
      await Promise.all(Array.from(document.images).map(i => i.decode().catch(() => {})));
      await document.fonts.ready.catch(() => {});
    }""")


async def audit_bootstrap_interaction(browser, url: str, viewport_name: str) -> dict:
    """Compare navbar collapse behavior before and after a local script intervention."""
    dimensions = VIEWPORTS[viewport_name]
    if viewport_name == "mobile":
        context_options = mobile_context_options(browser.version, ignore_https_errors=False)
        expected_emulation = mobile_emulation_metadata(browser.version)
    else:
        # Match the desktop capture-only baseline exactly: Chromium defaults,
        # certificate validation enabled, and a 1440 x 1000 CSS viewport.
        context_options = {"viewport": dict(dimensions), "ignore_https_errors": False}
        expected_emulation = {
            "device": "desktop", "viewport": dict(dimensions),
            "mobile_form_factor": False, "touch_emulation": False,
            "device_scale_factor": 1, "forced_viewport_meta": False,
        }
    context = await browser.new_context(**context_options)
    await guard_public_requests(context)
    page = await context.new_page()
    selector = '[data-toggle="collapse"], [data-bs-toggle="collapse"], .navbar-toggler'
    async def inspect_and_click():
        candidates = page.locator(selector)
        count = await candidates.count()
        inventory = await candidates.evaluate_all("""items => items.map((el, index) => {
          const r = el.getBoundingClientRect();
          const x = r.left + r.width / 2;
          const y = r.top + r.height / 2;
          const centerInViewport = x >= 0 && x < innerWidth && y >= 0 && y < innerHeight;
          const hit = r.width > 1 && r.height > 1 && centerInViewport
            ? document.elementFromPoint(x, y) : null;
          const targetId = el.getAttribute('data-target') || el.getAttribute('href') ||
            (el.getAttribute('aria-controls') ? '#' + el.getAttribute('aria-controls') : '');
          const target = targetId ? document.querySelector(targetId) : null;
          const style = getComputedStyle(el);
          return {index, tag: el.tagName,
            label: (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim().slice(0,100),
            aria_label: el.getAttribute('aria-label'), aria_expanded: el.getAttribute('aria-expanded'),
            target_id: targetId, target_found: !!target,
            target_display: target ? getComputedStyle(target).display : null,
            rect: {x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height)},
            in_viewport: r.width > 1 && r.height > 1 && r.right > 0 && r.left < innerWidth && r.bottom > 0 && r.top < innerHeight,
            center_in_viewport: centerInViewport,
            visible: style.display !== 'none' && style.visibility !== 'hidden' && Number(style.opacity) > 0,
            aria_hidden: el.getAttribute('aria-hidden') === 'true',
            enabled: !el.disabled, pointer_events: style.pointerEvents,
            hit_test_tag: hit ? hit.tagName : null, hit_test_id: hit ? hit.id : null,
            hit_test_class: hit ? String(hit.className || '').slice(0,120) : null,
            hit_test_is_control_or_child: !!hit && (hit === el || el.contains(hit))};
        })""")
        # No label can override measured visibility or hit-test geometry.
        chosen = _select_visible_navigation_candidate(inventory)
        if not chosen:
            nav_controls = await page.locator("nav a, nav button, header a, header button, [role='navigation'] a, [role='navigation'] button").evaluate_all("""items => items.map((el,index) => {
              const r=el.getBoundingClientRect(), s=getComputedStyle(el);
              const x=r.left+r.width/2, y=r.top+r.height/2;
              const hit=r.width>1&&r.height>1&&x>=0&&x<innerWidth&&y>=0&&y<innerHeight
                ? document.elementFromPoint(x,y) : null;
              const href=el.getAttribute('href')||'';
              const target=href.startsWith('#')&&href.length>1?document.querySelector(href):null;
              return {index,tag:el.tagName,text:(el.innerText||el.getAttribute('aria-label')||'').trim().slice(0,100),
                href,target_found:!!target,rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)},
                visible:s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity)>0,
                enabled:!el.disabled,pointer_events:s.pointerEvents,aria_hidden:el.getAttribute('aria-hidden')==='true',
                in_viewport:r.width>1&&r.height>1&&r.right>0&&r.left<innerWidth&&r.bottom>0&&r.top<innerHeight,
                center_in_viewport:x>=0&&x<innerWidth&&y>=0&&y<innerHeight,
                hit_test_is_control_or_child:!!hit&&(hit===el||el.contains(hit))};
            })""")
            anchor_candidates = [item for item in nav_controls
                if item.get("href", "").startswith("#") and item.get("target_found")
                and str(item.get("text") or "").strip()
                and str(item.get("href") or "") != "#home-section"]
            anchor = _select_visible_navigation_candidate(anchor_candidates)
            if anchor:
                link_locator = page.locator("nav a, nav button, header a, header button, [role='navigation'] a, [role='navigation'] button").nth(anchor["index"])
                before_nav = {"url": page.url, "hash": await page.evaluate("() => location.hash"),
                              "scroll_y": await page.evaluate("() => Math.round(scrollY)")}
                try:
                    await link_locator.click(timeout=3000)
                    await page.wait_for_timeout(250)
                    after_nav = {"url": page.url, "hash": await page.evaluate("() => location.hash"),
                                 "scroll_y": await page.evaluate("() => Math.round(scrollY)")}
                    return {"status": "clicked_visible_navigation_link",
                            "selection_basis": "visible_enabled_nonzero_geometry_center_hit_test",
                            "selected_navigation_control": anchor,
                            "visible_navigation_controls": nav_controls,
                            "before": before_nav, "after": after_nav,
                            "observable_navigation_change": before_nav["hash"] != after_nav["hash"] or
                                before_nav["scroll_y"] != after_nav["scroll_y"]}
                except Exception as error:
                    return {"status": "visible_navigation_link_click_failed",
                            "selected_navigation_control": anchor,
                            "visible_navigation_controls": nav_controls,
                            "error": str(error)[:500]}
            return {"status": "no_actionable_toggle_or_anchor_in_viewport" if count else "no_collapse_toggle_found",
                    "toggle_count": count, "candidate_inventory": inventory,
                    "visible_navigation_controls": nav_controls}
        button = candidates.nth(chosen["index"])
        before = await button.evaluate("""el => {
          const r = el.getBoundingClientRect();
          const targetId = el.getAttribute('data-target') || el.getAttribute('href') ||
            (el.getAttribute('aria-controls') ? '#' + el.getAttribute('aria-controls') : '');
          const target = targetId ? document.querySelector(targetId) : null;
          return {tag: el.tagName, text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0,100),
            aria_expanded: el.getAttribute('aria-expanded'), target_id: targetId,
            target_found: !!target, target_class: target ? target.className : null,
            target_display: target ? getComputedStyle(target).display : null,
            rect: {x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height)}};
        }""")
        try:
            await button.click(timeout=3000)
            await page.wait_for_timeout(350)
            after = await button.evaluate("""el => {
              const targetId = el.getAttribute('data-target') || el.getAttribute('href') ||
                (el.getAttribute('aria-controls') ? '#' + el.getAttribute('aria-controls') : '');
              const target = targetId ? document.querySelector(targetId) : null;
              return {aria_expanded: el.getAttribute('aria-expanded'),
                target_class: target ? target.className : null,
                target_display: target ? getComputedStyle(target).display : null};
            }""")
            changed = (before.get("aria_expanded") != after.get("aria_expanded") or
                       before.get("target_class") != after.get("target_class") or
                       before.get("target_display") != after.get("target_display"))
            return {"status": "clicked", "toggle_count": count, "selected_index": chosen["index"],
                    "selection_basis": "visible_enabled_nonzero_geometry_center_hit_test",
                    "candidate_inventory": inventory, "before": before,
                    "after": after, "observable_state_change": changed}
        except Exception as error:
            return {"status": "click_failed", "toggle_count": count, "selected_index": chosen["index"],
                    "candidate_inventory": inventory, "before": before, "error": str(error)[:500]}
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(1000)
        jquery_present = await page.evaluate("() => typeof window.jQuery === 'function'")
        bootstrap_before = await page.evaluate("() => !!(window.jQuery && window.jQuery.fn && window.jQuery.fn.collapse)")
        baseline = await inspect_and_click()
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(1000)
        injection = {"status": "not_attempted"}
        try:
            await page.add_script_tag(url="https://cdn.jsdelivr.net/npm/bootstrap@4.6.2/dist/js/bootstrap.min.js")
            await page.wait_for_timeout(250)
            bootstrap_after = await page.evaluate("() => !!(window.jQuery && window.jQuery.fn && window.jQuery.fn.collapse)")
            injected = await inspect_and_click()
            injection = {"status": "loaded", "bootstrap_collapse_plugin_registered": bootstrap_after,
                         "interaction": injected}
        except Exception as error:
            injection = {"status": "failed", "error": str(error)[:300]}
        return {
            "status": "measured", "viewport": viewport_name,
            "jquery_present": jquery_present,
            "bootstrap_collapse_plugin_registered_before_intervention": bootstrap_before,
            "blocked_script_baseline": baseline,
            "official_cdn_script_intervention": injection,
            "interpretation": "Diagnostic intervention only. A changed interaction after injection supports a causal role for the blocked script; no change is inconclusive and does not prove all site interactions work.",
        }
    finally:
        await context.close()


async def capture_viewport(browser, url: str, viewport_name: str, output: Path) -> dict:
    dimensions = VIEWPORTS[viewport_name]
    if viewport_name == "mobile":
        context_options = mobile_context_options(browser.version, ignore_https_errors=False)
        expected_emulation = mobile_emulation_metadata(browser.version)
    else:
        # Match the desktop capture-only baseline exactly: Chromium defaults,
        # certificate validation enabled, and a 1440 x 1000 CSS viewport.
        context_options = {"viewport": dict(dimensions), "ignore_https_errors": False}
        expected_emulation = {
            "device": "desktop", "viewport": dict(dimensions),
            "mobile_form_factor": False, "touch_emulation": False,
            "device_scale_factor": 1, "forced_viewport_meta": False,
        }
    context = await browser.new_context(**context_options)
    network_audit = {
        "blocked_requests": [], "failed_requests": [], "http_errors": [],
        "page_errors": [], "console_errors": [], "counts": {},
    }
    await guard_public_requests(context, network_audit)
    page = await context.new_page()
    await context.add_init_script("""(() => {
      const state = window.__layoutAudit = {startedAt: performance.now(), mutations: [], resizes: [], observed: 0};
      const seen = new WeakSet();
      const round = value => Math.round(value * 10) / 10;
      const describe = el => {
        if (!(el instanceof Element)) return null;
        const r = el.getBoundingClientRect();
        return {tag: el.tagName, id: el.id || null, class: String(el.className || '').slice(0,180),
          text: (el.innerText || el.textContent || '').trim().replace(/\\s+/g,' ').slice(0,100),
          rect: {x: round(r.x), y: round(r.y + scrollY), width: round(r.width), height: round(r.height)},
          html: el.outerHTML.slice(0,260)};
      };
      const ro = new ResizeObserver(entries => {
        for (const entry of entries) {
          const el = entry.target, box = entry.contentRect;
          const size = {width: round(box.width), height: round(box.height)};
          const prior = el.__layoutAuditPrior;
          // ResizeObserver emits an initial notification for every observed element.
          // Store that as a baseline, but record only subsequent measured size changes.
          if (prior && (Math.abs(prior.height-size.height)>1 || Math.abs(prior.width-size.width)>1)) {
            if (state.resizes.length < 600) state.resizes.push({t: round(performance.now()-state.startedAt),
              before: prior, after: size, element: describe(el)});
          }
          el.__layoutAuditPrior = size;
        }
      });
      const observe = root => {
        if (!(root instanceof Element)) return;
        const nodes = [root, ...root.querySelectorAll('*')];
        for (const el of nodes) if (!seen.has(el)) {
          seen.add(el); state.observed++;
          if (state.observed <= 2500) ro.observe(el);
        }
      };
      const start = () => {
        observe(document.documentElement);
        const mo = new MutationObserver(records => {
          for (const record of records) {
            if (state.mutations.length < 600) {
              const target = record.target instanceof Element ? record.target : record.target.parentElement;
              state.mutations.push({t: round(performance.now()-state.startedAt),
                type: record.type, attribute: record.attributeName || null,
                old_value: record.oldValue == null ? null : String(record.oldValue).slice(0,220),
                new_value: record.attributeName && target ? target.getAttribute(record.attributeName) : null,
                document_height_px: Math.max(document.documentElement.scrollHeight, document.body.scrollHeight),
                target: describe(target),
                added: Array.from(record.addedNodes).filter(n=>n instanceof Element).slice(0,8).map(describe),
                removed: Array.from(record.removedNodes).filter(n=>n instanceof Element).slice(0,8).map(describe)});
            }
            for (const node of record.addedNodes) if (node instanceof Element) observe(node);
          }
        });
        mo.observe(document.documentElement, {subtree:true, childList:true, attributes:true,
          attributeOldValue:true, attributeFilter:['class','style','hidden','aria-expanded','src']});
        state.mutationObserverConnected = true;
        state.resizeObserverConnected = true;
        state.observerStarted = true;
      };
      if (document.documentElement) start();
      else document.addEventListener('DOMContentLoaded', start, {once:true});
    })();""")
    page.on("requestfailed", lambda request: _record_network_event(
        network_audit, "failed_requests", {
            "url": _safe_resource_ref(request.url),
            "resource_type": request.resource_type,
            "failure": str(request.failure or "")[:240],
        }))
    page.on("response", lambda response: (
        _record_network_event(network_audit, "http_errors", {
            "url": _safe_resource_ref(response.url),
            "status": response.status,
            "resource_type": response.request.resource_type,
        }) if response.status >= 400 else None
    ))
    page.on("pageerror", lambda error: _record_network_event(
        network_audit, "page_errors", {"message": str(error)[:500]}))
    page.on("console", lambda message: (
        _record_network_event(network_audit, "console_errors", {"message": message.text[:500]})
        if message.type == "error" else None
    ))
    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(900)
    observer_installation = await page.evaluate("""() => {
      const state = window.__layoutAudit;
      return {state_present: !!state, observer_started: !!(state && state.observerStarted),
        mutation_observer_connected: !!(state && state.mutationObserverConnected),
        resize_observer_connected: !!(state && state.resizeObserverConnected),
        observed_element_count: state ? (state.observed || 0) : 0};
    }""")
    if not (observer_installation["observer_started"] and
            observer_installation["mutation_observer_connected"] and
            observer_installation["resize_observer_connected"] and
            observer_installation["observed_element_count"] > 0):
        raise RuntimeError(f"Layout observers failed installation/verification: {observer_installation}")
    await page.evaluate("""async () => {
      for (const image of Array.from(document.images)) image.loading = 'eager';
      await Promise.all(Array.from(document.images).map(i => i.decode().catch(() => {})));
      await document.fonts.ready.catch(() => {});
    }""")
    final_url = await page.evaluate("() => location.href")
    safe_http_url(final_url)
    layout_stability = await settle_page_layout(page, dimensions["height"])
    if viewport_name == "mobile":
        viewport_geometry = await mobile_viewport_geometry(page, expected_emulation)
    else:
        viewport_geometry = await page.evaluate("""(expected) => ({
          expectedEmulation: expected,
          window: {innerWidth, innerHeight, outerWidth, outerHeight, devicePixelRatio},
          visualViewport: window.visualViewport ? {
            width: visualViewport.width, height: visualViewport.height, scale: visualViewport.scale
          } : null,
          screen: {width: screen.width, height: screen.height},
          document: {clientWidth: document.documentElement.clientWidth,
            clientHeight: document.documentElement.clientHeight,
            scrollWidth: document.documentElement.scrollWidth,
            scrollHeight: document.documentElement.scrollHeight},
          viewportMeta: document.querySelector('meta[name="viewport"]')?.content || null,
          cssToPhysicalWidthRatio: Math.round(innerWidth / Math.max(1, screen.width) * 10000) / 10000,
          horizontalOverflowPx: Math.max(0, document.documentElement.scrollWidth - innerWidth)
        })""", expected_emulation)
    embedded_layout = await wait_for_embedded_layout(page, viewport_name)
    if not embedded_layout["present"]:
        # A lazy third-party embed may only be injected after its section is visited.
        # Re-prewarm once, then recheck; retain an explicit timeout if it stays absent.
        retry_stability = await settle_page_layout(page, dimensions["height"])
        embedded_layout["retry_layout_stability"] = retry_stability
        embedded_layout = await wait_for_embedded_layout(page, viewport_name)
        embedded_layout["initial_wait_status"] = "not_present_timeout"
    # Phase 1 baseline measurements are collected on this exact page/context
    # that produces the scored screenshots, after the page has settled.
    phase1_profile = {
        "name": "baseline_desktop_1440" if viewport_name == "desktop" else "baseline_mobile_390",
        "form_factor": "desktop" if viewport_name == "desktop" else "mobile",
        "expected_viewport": dict(dimensions),
    }
    phase1_measurements = await collect_phase1_layout_diagnostics(page, phase1_profile)
    phase1_measurements["profile"]["emulation"] = expected_emulation
    bootstrap_sri = await audit_bootstrap_sri(page)
    metrics = await page.evaluate("""() => ({
      url: location.href, title: document.title,
      scrollHeight: Math.max(document.documentElement.scrollHeight, document.body.scrollHeight),
      viewportWidth: innerWidth, viewportHeight: innerHeight,
      documentWidth: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth),
      iframeCount: document.querySelectorAll('iframe').length,
      iframes: Array.from(document.querySelectorAll('iframe')).slice(0, 20).map(frame => {
        const rect = frame.getBoundingClientRect();
        return {src: frame.src.split('?')[0], loading: frame.loading || '',
          width: Math.round(rect.width), height: Math.round(rect.height),
          documentY: Math.round(rect.y + scrollY)};
      })
    })""")
    metrics["phase1_layout_diagnostics"] = phase1_measurements
    metrics["layout_stability"] = layout_stability
    metrics["embedded_layout_readiness"] = embedded_layout
    metrics["viewport_geometry"] = viewport_geometry
    metrics["emulation_profile"] = expected_emulation
    metrics["bootstrap_sri_audit"] = bootstrap_sri
    names = ["top", "mid", "lower", "bottom"]
    fractions = (0.0, 0.34, 0.68, 1.0)
    records = []
    for name, fraction in zip(names, fractions):
        # Recompute from the live document height for every view. If scrolling
        # triggers lazy layout changes, recalculate and settle before screenshot.
        height_before = int(await page.evaluate(
            "() => Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"
        ))
        requested_y = _scroll_position_for_fraction(height_before, dimensions["height"], fraction)
        recalc_count = 0
        height_after = height_before
        for attempt in range(3):
            await page.evaluate("(y) => window.scrollTo({top:y,left:0,behavior:'instant'})", requested_y)
            await page.wait_for_timeout(350)
            height_after = int(await page.evaluate(
                "() => Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"
            ))
            recalculated_y = _scroll_position_for_fraction(
                height_after, dimensions["height"], fraction
            )
            if recalculated_y == requested_y:
                break
            requested_y = recalculated_y
            recalc_count += 1
        actual_y = int(await page.evaluate("() => window.scrollY"))
        target = output / f"{viewport_name}_{name}.jpg"
        await page.screenshot(path=str(target), type="jpeg", quality=90,
                              full_page=False, animations="disabled")
        records.append({
            "view": f"{viewport_name}_{name}", "file": target.name,
            "position_fraction": fraction,
            "requested_scroll_y_px": requested_y,
            "actual_scroll_y_px": actual_y,
            "position_error_px": actual_y - requested_y,
            "scroll_height_before_positioning_px": height_before,
            "scroll_height_at_capture_px": height_after,
            "position_recalculation_count": recalc_count,
            "scroll_y_px": actual_y,
            "scroll_height_px_at_capture": height_after,
            "sha256": sha256(target), "bytes": target.stat().st_size,
            "viewport": dimensions,
        })
    final_height = int(await page.evaluate(
        "() => Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"
    ))
    metrics["scroll_height_after_capture_px"] = final_height
    metrics["height_changed_during_capture"] = final_height != int(metrics["scrollHeight"])
    metrics["layout_dom_audit"] = await page.evaluate("""() => {
      const state = window.__layoutAudit || {};
      const largest = Array.from(document.querySelectorAll('body *')).map(el => {
        const r = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return {tag: el.tagName, id: el.id || null, class: String(el.className || '').slice(0,160),
          text: (el.innerText || '').trim().replace(/\\s+/g,' ').slice(0,100),
          y: Math.round(r.y + scrollY), width: Math.round(r.width), height: Math.round(r.height),
          display: style.display, position: style.position, overflow: style.overflow};
      }).filter(x => x.width > 0 && x.height > 20).sort((a,b) => b.height-a.height).slice(0,35);
      return {observer_started: !!state.observerStarted,
        mutation_observer_connected: !!state.mutationObserverConnected,
        resize_observer_connected: !!state.resizeObserverConnected,
        observed_element_count: state.observed || 0,
        mutation_count: (state.mutations || []).length, resize_count: (state.resizes || []).length,
        mutations: (state.mutations || []).slice(0,600), resizes: (state.resizes || []).slice(0,600),
        largest_elements_at_end: largest,
        note: 'Mutation/ResizeObserver diagnostic. Records are bounded and may include unrelated dynamic content; correlate timestamps and element geometry with the first height transition.'};
    }""")
    metrics["layout_dom_audit"]["installation_verification"] = observer_installation
    # Run interaction-only menu probing after all scored viewport screenshots are saved.
    # A menu that resists Escape can therefore never contaminate baseline scored views.
    if viewport_name == "mobile":
        # Three independent browser-page reloads provide three separate touch
        # interaction captures. Each writes to its own directory so screenshots
        # and OCR evidence cannot overwrite or alias another replicate.
        navigation_replicates = []
        for navigation_replicate in range(1, 4):
            if navigation_replicate > 1:
                try:
                    await page.reload(wait_until="domcontentloaded", timeout=20000)
                    await page.wait_for_timeout(450)
                except Exception as exc:
                    navigation_replicates.append({
                        "replicate_id": navigation_replicate,
                        "status": "inconclusive",
                        "activation_method": "playwright_touchscreen_tap",
                        "diagnostic_only": True,
                        "scoring_eligibility": "diagnostic_only",
                        "provider_prompt_inclusion": True,
                        "score_aggregation_inclusion": False,
                        "submenu_states": [],
                        "screenshots": [],
                        "outcomes": {"positive": [], "negative": [],
                                     "inconclusive": [{"code":"replicate_reload_failed",
                                       "detail":type(exc).__name__}]},
                    })
                    continue
            replicate_audit = await capture_mobile_navigation_interaction(
                page, output / "mobile-navigation" / f"replicate-{navigation_replicate}"
            )
            replicate_audit["replicate_id"] = navigation_replicate
            navigation_replicates.append(replicate_audit)
        navigation_audit = dict(navigation_replicates[0])
        navigation_audit["replicate_observations"] = [{
            "replicate_id": item.get("replicate_id"),
            "status": item.get("status"),
            "main_menu_opened": bool(item.get("expanded_state") and item.get("menu_control")),
            "independent_capture": True,
            "capture_fingerprint": hashlib.sha256(json.dumps(
                {"replicate_id":item.get("replicate_id"),
                 "screenshots":[{"file":shot.get("file"),"sha256":shot.get("sha256")}
                                for shot in item.get("screenshots") or []]},
                sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()
                if item.get("screenshots") else None,
        } for item in navigation_replicates]
        navigation_audit["replicate_runs"] = navigation_replicates
        navigation_audit["submenu_states"] = [
            {**state, "replicate_id": item.get("replicate_id")}
            for item in navigation_replicates for state in item.get("submenu_states") or []
        ]
        navigation_audit["screenshots"] = [
            shot for item in navigation_replicates for shot in item.get("screenshots") or []
        ]
        navigation_audit["navigation_depth"] = max(
            [int(item.get("navigation_depth") or 1) for item in navigation_replicates] or [1]
        )
        navigation_audit["status"] = (
            "completed" if len(navigation_replicates) == 3 and
            all(item.get("status") == "completed" for item in navigation_replicates)
            else "partial"
        )
        metrics["mobile_navigation_interaction"] = navigation_audit
    metrics["desktop_height_drift"] = {
        "initial_height_px": int(metrics["scrollHeight"]),
        "prewarm_height_px": int((layout_stability.get("height_samples") or [{}])[-1].get("after_scroll_px") or metrics["scrollHeight"]),
        "after_capture_height_px": final_height,
        "delta_from_initial_px": final_height - int(metrics["scrollHeight"]),
        "per_capture": [{
            "view": item["view"],
            "height_before_positioning_px": item["scroll_height_before_positioning_px"],
            "height_at_capture_px": item["scroll_height_at_capture_px"],
            "position_recalculation_count": item["position_recalculation_count"],
            "actual_scroll_y_px": item["actual_scroll_y_px"],
        } for item in records],
        "note": "Height is sampled at distinct capture phases to localize geometry changes; a stable delta does not identify its DOM cause by itself.",
    }
    await context.close()
    return {
        "viewport": viewport_name, "metrics": metrics,
        "emulation_profile": expected_emulation,
        "network_audit": network_audit, "captures": records,
    }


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
            intermediate = await collect_intermediate_profiles(browser, mobile["metrics"]["url"],
                guard_public_requests, [
                    {"name":"mobile_narrow_360","form_factor":"mobile","expected_viewport":{"width":360,"height":800}},
                    {"name":"mobile_wide_430","form_factor":"mobile","expected_viewport":{"width":430,"height":932}},
                    {"name":"tablet_touch_768","form_factor":"tablet","expected_viewport":{"width":768,"height":1024}},
                ])
            desktop["metrics"]["bootstrap_interaction_audit"] = await audit_bootstrap_interaction(
                browser, url, "desktop"
            )
            mobile["metrics"]["bootstrap_interaction_audit"] = await audit_bootstrap_interaction(
                browser, url, "mobile"
            )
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
    navigation_audit = mobile["metrics"].get("mobile_navigation_interaction") or {}
    navigation_screenshots = navigation_audit.get("screenshots") or []
    fingerprint_records = ([{"file":item["file"],"sha256":item.get("sha256")} for item in captures] +
        [{"file":item["file"],"sha256":item.get("sha256")} for item in navigation_screenshots])
    capture_fingerprint = hashlib.sha256(json.dumps(
        fingerprint_records, sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()
    navigation_audit["capture_fingerprint"] = capture_fingerprint
    navigation_audit["capture_binding"] = "Same mobile Playwright page/context as baseline mobile screenshots and Phase 1 diagnostics."
    navigation_audit["screenshot_directory"] = "mobile-navigation/"
    navigation_audit["ocr_dom_crosscheck"] = _crosscheck_mobile_navigation_ocr(
        navigation_audit, output, capture_fingerprint
    )
    ocr_records = navigation_audit["ocr_dom_crosscheck"].get("screenshots") or []
    for observation in navigation_audit.get("replicate_observations") or []:
        replicate_id = observation.get("replicate_id")
        replicate_states = [
            state for state in navigation_audit.get("submenu_states") or []
            if state.get("replicate_id") == replicate_id and state.get("status") == "expanded"
        ]
        reconciled_paths = []
        for state in replicate_states:
            ocr = next((record for record in ocr_records
                        if record.get("replicate_id") == replicate_id
                        and record.get("screenshot") == state.get("screenshot")
                        and record.get("screenshot_directory") == state.get("screenshot_directory")), None)
            if ocr and ocr.get("status") == "matching":
                reconciled_paths.append({
                    "label": state.get("label"),
                    "parent_path": state.get("parent_path") or [],
                    "depth": state.get("depth"),
                    "controlled_panel_id": (state.get("controlled_panel") or {}).get("id"),
                })
        observation["verified_nested_paths"] = [
            item for item in reconciled_paths if int(item.get("depth") or 0) >= 2
        ]
        observation["inconclusive_state_count"] = sum(
            1 for state in navigation_audit.get("submenu_states") or []
            if state.get("replicate_id") == replicate_id and state.get("status") == "inconclusive"
        )
        observation["panel_ocr_reconciled"] = (
            len(reconciled_paths) == len(replicate_states)
            and observation["inconclusive_state_count"] == 0
        )
    (output / "mobile-navigation-interaction.json").write_text(
        json.dumps(navigation_audit,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    phase1_profiles = [
        desktop["metrics"]["phase1_layout_diagnostics"],
        mobile["metrics"]["phase1_layout_diagnostics"],
        *intermediate,
    ]
    phase1 = {
        "schema_version":"phase1-layout-diagnostics-v1",
        "capture_fingerprint":capture_fingerprint,
        "captured_at":datetime.now(timezone.utc).isoformat(),
        "diagnostic_only":True,"scoring_eligibility":"diagnostic_only",
        "independent_verification":"pending",
        "status":"observed" if all(x.get("measurement_status")=="observed" for x in phase1_profiles) else "partial",
        "profiles":phase1_profiles,
        "capture_binding":"Baseline desktop/mobile measurements were collected on the same Playwright pages and contexts used for scored screenshots; additional responsive widths were collected in the same browser process and capture run.",
        "scoring_boundary":"Excluded from provider prompts and all scoring/aggregation inputs.",
    }
    (output / "phase1-layout-diagnostics.json").write_text(
        json.dumps(phase1,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "requested_url": url,
        "final_url": mobile["metrics"]["url"],
        "capture_fingerprint":capture_fingerprint,
        "phase1_layout_diagnostics":phase1,
        "mobile_navigation_interaction":navigation_audit,
        "desktop": desktop, "mobile": mobile,
        "capture_profiles": {"desktop": desktop["emulation_profile"],
                             "mobile": mobile["emulation_profile"]},
        "viewport_geometry": {"desktop": desktop["metrics"]["viewport_geometry"],
                              "mobile": mobile["metrics"]["viewport_geometry"]},
        "views": captures,
    }
    (output / "capture-manifest.json").write_text(
        json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return manifest


def _normalize_navigation_ocr_text(value: str) -> str:
    import re
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def _crosscheck_mobile_navigation_ocr(navigation_audit: dict, output: Path,
                                      capture_fingerprint: str) -> dict:
    """OCR expanded-menu screenshots and cross-check visible labels against DOM evidence."""
    states = navigation_audit.get("submenu_states") or []
    screenshots = navigation_audit.get("screenshots") or []
    by_name = {(item.get("directory") or "", item.get("file")): item
               for item in screenshots if item.get("file")}
    records = []
    for state in states:
        filename = state.get("screenshot")
        directory = state.get("screenshot_directory") or ""
        screenshot_key = (directory, filename)
        if state.get("status") != "expanded" or not filename or screenshot_key not in by_name:
            continue
        path = output / "mobile-navigation" / directory / filename
        if not path.is_file():
            records.append({"screenshot": filename, "status": "ocr_unavailable",
                            "reason": "Expanded submenu screenshot file was not present."})
            continue
        try:
            image = Image.open(path).convert("RGB")
            panel = state.get("controlled_panel") or {}
            bounds = panel.get("bounds") or {}
            viewport = navigation_audit.get("viewport") or {}
            viewport_width = float(viewport.get("width") or 0)
            viewport_height = float(viewport.get("height") or 0)
            if not bounds or viewport_width <= 0 or viewport_height <= 0:
                records.append({"screenshot": filename, "screenshot_directory": directory,
                    "status": "ocr_unavailable",
                    "reason": "Control-owned panel bounds or viewport metadata are unavailable."})
                continue
            visual = viewport.get("visual_viewport") or {}
            visual_scale = float(visual.get("scale") or 0)
            if visual_scale <= 0:
                visual_scale = min(image.width / viewport_width, image.height / viewport_height)
            offset_left = float(visual.get("offsetLeft") or 0)
            offset_top = float(visual.get("offsetTop") or 0)
            left = max(0, int(round((float(bounds.get("x") or 0) - offset_left) * visual_scale)))
            top = max(0, int(round((float(bounds.get("y") or 0) - offset_top) * visual_scale)))
            right = min(image.width, int(round((float(bounds.get("x") or 0) +
                                                float(bounds.get("width") or 0) - offset_left) * visual_scale)))
            bottom = min(image.height, int(round((float(bounds.get("y") or 0) +
                                                  float(bounds.get("height") or 0) - offset_top) * visual_scale)))
            if right <= left or bottom <= top:
                records.append({"screenshot": filename, "screenshot_directory": directory,
                    "status": "ocr_unavailable",
                    "reason": "Control-owned panel bounds do not intersect the screenshot."})
                continue
            panel_crop = image.crop((left, top, right, bottom))
            data = pytesseract.image_to_data(panel_crop, output_type=pytesseract.Output.DICT,
                                             config="--psm 11")
        except Exception as exc:
            records.append({"screenshot": filename, "status": "ocr_unavailable",
                            "reason": type(exc).__name__})
            continue
        lines = {}
        words = []
        for index, raw in enumerate(data.get("text") or []):
            token = str(raw or "").strip()
            try:
                confidence = float(data.get("conf", [])[index])
            except (ValueError, TypeError, IndexError):
                confidence = -1.0
            if not token or confidence < 0:
                continue
            key = (data.get("block_num", [0])[index], data.get("par_num", [0])[index],
                   data.get("line_num", [0])[index])
            lines.setdefault(key, []).append(token)
            words.append({"text": token, "confidence": round(confidence, 1),
                          "box_px": [int(data.get("left", [0])[index]) + left,
                                     int(data.get("top", [0])[index]) + top,
                                     int(data.get("width", [0])[index]),
                                     int(data.get("height", [0])[index])]})
        ocr_lines = [" ".join(parts) for _, parts in sorted(lines.items())]
        ocr_text = " | ".join(ocr_lines)
        normalized_ocr = _normalize_navigation_ocr_text(ocr_text)
        dom_labels = list(dict.fromkeys(str(x).strip() for x in
                         (state.get("visible_navigation_labels") or []) if str(x).strip()))
        comparisons = []
        matched_ocr = set()
        for label in dom_labels:
            normalized = _normalize_navigation_ocr_text(label)
            tokens = set(normalized.split())
            ocr_tokens = set(normalized_ocr.split())
            overlap = len(tokens & ocr_tokens) / max(1, len(tokens))
            matched = bool(normalized and (normalized in normalized_ocr or overlap >= 0.6))
            comparisons.append({"label": label,
                                "classification": "matching" if matched else "dom_only",
                                "token_overlap": round(overlap, 3)})
            if matched:
                matched_ocr.add(normalized)
        ocr_only = []
        for line in ocr_lines:
            normalized = _normalize_navigation_ocr_text(line)
            if normalized and not any(normalized in label or label in normalized
                                      for label in matched_ocr if label):
                if not any(_normalize_navigation_ocr_text(label) in normalized
                           for label in dom_labels if _normalize_navigation_ocr_text(label)):
                    ocr_only.append(line)
        matching_count = sum(x["classification"] == "matching" for x in comparisons)
        dom_only_count = len(comparisons) - matching_count
        status = ("matching" if matching_count and not dom_only_count else
                  "partial_match" if matching_count else
                  "dom_only" if dom_only_count else
                  "ocr_only" if ocr_only else "inconclusive")
        records.append({
            "screenshot": filename, "screenshot_directory": directory,
            "replicate_id": state.get("replicate_id"),
            "panel_crop_bounds_px": [left, top, right-left, bottom-top],
            "status": status, "depth": state.get("depth"),
            "parent_path": state.get("parent_path") or [],
            "dom_visible_labels": dom_labels, "ocr_lines": ocr_lines[:100],
            "ocr_text": ocr_text[:5000], "ocr_words": words[:500],
            "ocr_word_count": len(words),
            "ocr_mean_confidence": round(sum(x["confidence"] for x in words) / len(words), 1)
                if words else None,
            "label_crosscheck": comparisons, "ocr_only_lines": ocr_only[:50],
            "dom_only_label_count": dom_only_count,
            "matching_label_count": matching_count,
            "interpretation": (
                "DOM supplies parent-child hierarchy and depth; OCR independently confirms visible text and its screen position. "
                "OCR ordering/geometry is not treated as authoritative hierarchy."
            ),
        })
    return {
        "schema_version": "mobile-navigation-ocr-dom-crosscheck-v1",
        "capture_fingerprint": capture_fingerprint,
        "status": "observed" if records else "not_available",
        "perspectives": {"ocr": "expanded submenu screenshots", "dom": "interactive disclosure inventory and visible labels"},
        "crosscheck_status_counts": {
            key: sum(1 for item in records if item.get("status") == key)
            for key in ("matching", "partial_match", "ocr_only", "dom_only", "inconclusive", "ocr_unavailable")
        },
        "screenshots": records,
        "hierarchy_source": "dom",
        "scoring_eligibility": "diagnostic_only",
        "limits": [
            "OCR-only and DOM-only observations are retained separately; neither is silently promoted to a match.",
            "OCR confirms rendered labels and approximate positions, not semantic parent-child relationships.",
            "OCR failures and low-confidence text are inconclusive, not site defects.",
            "This evidence is excluded from scoring and provider prompts."
        ],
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
    packet, audit = build_text_evidence(output, OCR_INPUT_VIEWS, manifest["final_url"])
    packet["business_name"] = args.business
    packet["capture_metadata"] = manifest
    packet = _prepare_pilot_evidence(packet, audit, manifest, output)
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
