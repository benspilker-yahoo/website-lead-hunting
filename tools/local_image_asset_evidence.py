"""Fetch and analyze original DOM image assets locally; never transmit pixels."""
from __future__ import annotations

import hashlib
import io
import json
import os
import socket
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

import cv2
import numpy as np
from PIL import Image, ImageStat

MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_ASSETS = 100
REDIRECT_CODES = {301, 302, 303, 307, 308}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _public_url(value: str) -> str:
    from nine_site_twelve_view_adapter import safe_http_url
    return safe_http_url(value)


def _redacted_url(value: str) -> str:
    parts = urlsplit(value)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))[:400]


def _fetch_image(url: str, timeout: int = 18) -> tuple[bytes, str, str]:
    current = _public_url(url)
    opener = urllib.request.build_opener(_NoRedirect)
    transient_retries = 0
    for _ in range(7):
        request = urllib.request.Request(current, headers={
            "User-Agent": "WebsiteEvidenceLocalImage/1.0",
            "Accept": "image/avif,image/webp,image/png,image/jpeg,image/gif,*/*;q=0.1",
        })
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code in REDIRECT_CODES:
                location = exc.headers.get("Location")
                if not location:
                    raise ValueError("redirect_without_location")
                current = _public_url(urljoin(current, location))
                continue
            # Retry transient origin/CDN failures, but never retry permanent
            # client errors such as 404. The final failure remains evidence.
            if exc.code in {408, 425, 429, 500, 502, 503, 504} and transient_retries < 2:
                transient_retries += 1
                time.sleep(0.25 * transient_retries)
                continue
            raise
        with response:
            final_url = _public_url(response.geturl())
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if not content_type.startswith("image/"):
                raise ValueError("response_not_image")
            length = response.headers.get("Content-Length")
            if length and int(length) > MAX_IMAGE_BYTES:
                raise ValueError("image_exceeds_size_limit")
            data = response.read(MAX_IMAGE_BYTES + 1)
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError("image_exceeds_size_limit")
            return data, content_type, final_url
    raise ValueError("too_many_redirects")


def _metrics(image: Image.Image) -> dict:
    rgb = image.convert("RGB")
    arr = np.asarray(rgb)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
    quantized = (arr // 16).astype(np.uint8)
    _, counts = np.unique(quantized.reshape(-1, 3), axis=0, return_counts=True)
    return {
        "laplacian_variance_sharpness_proxy": round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 2),
        "edge_density": round(float(np.mean(cv2.Canny(gray, 70, 150) > 0)), 4),
        "mean_brightness": round(float(np.mean(gray)), 1),
        "mean_saturation": round(float(np.mean(hsv[:, :, 1])), 1),
        "dominant_quantized_color_share": round(float(counts.max() / max(1, counts.sum())), 4),
        "quantized_unique_color_count": int(len(counts)),
        "grayscale_standard_deviation": round(float(np.std(gray)), 3),
        "file_dimensions_px": {"width": image.width, "height": image.height},
        "file_mode": image.mode,
    }


def collect_local_image_asset_evidence(dom_snapshots: dict, output_dir: Path,
                                       business_name: str = "", location: str = "",
                                       captioner=None) -> dict:
    """Download DOM assets with public-host/redirect checks; dedupe URL and content hash."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    candidates, seen_urls = [], set()
    for viewport in ("desktop", "mobile"):
        snapshot = dom_snapshots.get(viewport) or {}
        for index, item in enumerate(snapshot.get("images") or []):
            alt = str(item.get("alt") or "").strip()
            src = str(item.get("currentSrc") or item.get("src") or "").strip()
            if not src:
                continue
            try:
                src = _public_url(src)
            except Exception:
                continue
            if src in seen_urls:
                continue
            seen_urls.add(src)
            candidates.append({"viewport": viewport, "dom_index": index, "src": src,
                               "alt": alt[:180], "natural_width": int(item.get("naturalWidth") or 0),
                               "natural_height": int(item.get("naturalHeight") or 0),
                               "rendered": item.get("rendered") or {},
                               "object_fit": item.get("objectFit") or "unknown",
                               "source_kind": "img_element",
                               "asset_role": "logo_or_branding" if re.search(r"logo|brand.?mark", alt + " " + src, re.I) else "content_or_utility_image"})
        for index, item in enumerate(snapshot.get("css_background_images") or []):
            src = str(item.get("src") or item.get("url") or "").strip()
            if not src:
                continue
            try:
                src = _public_url(src)
            except Exception:
                continue
            if src in seen_urls:
                continue
            seen_urls.add(src)
            box = item.get("box") or {}
            candidates.append({"viewport": viewport, "dom_index": index, "src": src,
                               "alt": str(item.get("alt") or "CSS background image")[:180],
                               "natural_width": 0, "natural_height": 0,
                               "rendered": {"width": int(box.get("width") or 0),
                                            "height": int(box.get("height") or 0)},
                               "object_fit": "background-size", "source_kind": "css_background",
                               "asset_role": "background_image"})
    candidates = candidates[:MAX_ASSETS]
    by_hash, records, errors = {}, [], []
    model = captioner
    if model is None:
        try:
            from nim_hero_imagery_evidence import LocalBlipCaptioner
            model = LocalBlipCaptioner()
            caption_status = "loaded_local_cpu"
        except Exception as exc:
            caption_status = "unavailable_" + type(exc).__name__
    else:
        caption_status = "injected_test_captioner"

    for candidate in candidates:
        try:
            data, content_type, final_url = _fetch_image(candidate["src"])
            digest = hashlib.sha256(data).hexdigest()
            if digest in by_hash:
                by_hash[digest]["duplicate_dom_references"].append({
                    "viewport": candidate["viewport"], "dom_index": candidate["dom_index"]})
                continue
            with Image.open(io.BytesIO(data)) as source:
                if source.width * source.height > 40_000_000:
                    raise ValueError("image_exceeds_pixel_limit")
                source.verify()
            with Image.open(io.BytesIO(data)) as source:
                if source.width * source.height > 40_000_000:
                    raise ValueError("image_exceeds_pixel_limit")
                image = source.convert("RGB")
                image.load()
            asset_path = output_dir / (digest + ".jpg")
            image.save(asset_path, format="JPEG", quality=94, optimize=True)
            metrics = _metrics(image)
            caption = ""
            caption_state = "unavailable"
            if model is not None:
                try:
                    caption = str(model(image) or "").strip()[:500]
                    caption_state = "complete" if caption else "empty"
                except Exception as exc:
                    caption_state = "error_" + type(exc).__name__
            rendered = candidate["rendered"] or {}
            rendered_w, rendered_h = int(rendered.get("width") or 0), int(rendered.get("height") or 0)
            rec = {
                "asset_id": digest[:16], "sha256": digest, "source_url": _redacted_url(final_url),
                "content_type": content_type, "file_bytes": len(data),
                "local_file": str(asset_path.relative_to(output_dir.parent)),
                # Decoded source-file dimensions are authoritative for technical screening.
                "natural_dimensions_px": {"width": image.width, "height": image.height},
                "file_dimensions_px": {"width": image.width, "height": image.height},
                "dom_natural_dimensions_px": {"width": candidate["natural_width"], "height": candidate["natural_height"]},
                "dimension_reconciliation": {
                    "authoritative_source": "decoded_downloaded_file",
                    "file_matches_dom_natural_dimensions": (
                        not candidate["natural_width"] or not candidate["natural_height"] or
                        (candidate["natural_width"] == image.width and candidate["natural_height"] == image.height)),
                    "dom_dimension_discrepancy": (
                        bool(candidate["natural_width"] and candidate["natural_height"]) and
                        (candidate["natural_width"] != image.width or candidate["natural_height"] != image.height)),
                },
                "rendered_dimensions_px": {"width": rendered_w, "height": rendered_h},
                "object_fit": candidate.get("object_fit", "unknown"),
                "upscale_ratio": {
                    "width": round(rendered_w / max(1, image.width), 3) if rendered_w else None,
                    "height": round(rendered_h / max(1, image.height), 3) if rendered_h else None},
                "alt": candidate["alt"], "asset_role": candidate.get("asset_role", "content_or_utility_image"), "source_kind": candidate.get("source_kind", "img_element"), "first_dom_reference": {
                    "viewport": candidate["viewport"], "dom_index": candidate["dom_index"]},
                "duplicate_dom_references": [], "technical_quality_screening": metrics,
                "semantic_subject_evidence": {"caption": caption, "caption_status": caption_state,
                    "alt_text": candidate["alt"], "business_context": business_name,
                    "location_context": location,
                    "status": "caption_evidence_for_review" if caption_state == "complete" else "insufficient"},
                "aesthetic_screening": {
                    "status": "descriptive_metrics_only",
                    "brightness": metrics["mean_brightness"], "saturation": metrics["mean_saturation"],
                    "edge_density": metrics["edge_density"],
                    "note": "These descriptors do not establish aesthetic quality or professionalism."},
            }
            by_hash[digest] = rec
            records.append(rec)
        except Exception as exc:
            errors.append({"source_url": _redacted_url(candidate["src"]),
                           "viewport": candidate["viewport"], "dom_index": candidate["dom_index"],
                           "reason": type(exc).__name__ + ":" + str(exc)[:120]})
    return {
        "status": "measured" if records else "no_assets_retrieved",
        "candidate_count": len(candidates), "unique_asset_count": len(records),
        "duplicate_content_count": sum(bool(x["duplicate_dom_references"]) for x in records),
        "retrieval_error_count": len(errors), "retrieval_errors": errors[:50],
        "assets": records[:MAX_ASSETS],
        "captioner": {"status": caption_status, "execution": "local_cpu",
                      "image_bytes_sent_to_nim": False},
        "transport_invariant": "Original image bytes are downloaded and analyzed locally only; text descriptors may be included in the text-only evidence packet.",
        "limits": "Technical metrics are screening proxies. Captions and alt text are semantic clues, not verified relevance judgments. Aesthetic quality is not automatically scored.",
    }
