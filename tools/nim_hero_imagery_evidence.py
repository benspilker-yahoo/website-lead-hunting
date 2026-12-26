#!/usr/bin/env python3
"""Convert rendered hero-image pixels into compact text evidence before NIM."""
from __future__ import annotations
import os
import re
from pathlib import Path
from typing import Callable
from PIL import Image

MODEL_ID = "Salesforce/blip-image-captioning-base"

class LocalBlipCaptioner:
    """Small CPU captioner; image bytes never leave this process."""
    def __init__(self, model_id: str = MODEL_ID):
        import torch
        from transformers import BlipForConditionalGeneration, BlipProcessor
        torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))
        self.processor = BlipProcessor.from_pretrained(model_id)
        self.model = BlipForConditionalGeneration.from_pretrained(model_id)
        self.model.eval()
        self.torch = torch
    def __call__(self, image: Image.Image) -> str:
        inputs = self.processor(images=image.convert("RGB"), return_tensors="pt")
        with self.torch.inference_mode():
            output = self.model.generate(**inputs, max_new_tokens=40, num_beams=3)
        return self.processor.decode(output[0], skip_special_tokens=True).strip()

def _box(item: dict, key: str) -> dict:
    value = item.get(key) or {}
    return {k: int(value.get(k) or 0) for k in ("x", "y", "width", "height")}

def _ocr_crop(image: Image.Image) -> dict:
    try:
        import pytesseract
        from pytesseract import Output
        data = pytesseract.image_to_data(image.convert("L"), output_type=Output.DICT,
                                         config="--psm 6 preserve_interword_spaces=1")
        words, covered = [], 0
        area = max(1, image.width * image.height)
        for i, raw in enumerate(data.get("text", [])):
            token = str(raw or "").strip()
            try: confidence = float(data["conf"][i])
            except (ValueError, TypeError): confidence = -1
            if not token or confidence < 35: continue
            x, y, w, h = (int(data[k][i]) for k in ("left", "top", "width", "height"))
            covered += max(0, w) * max(0, h)
            words.append({"text": token, "confidence": round(confidence, 1), "box_px": [x, y, w, h]})
        return {"text": " ".join(x["text"] for x in words)[:1200], "words": words[:80],
                "word_box_area_percent": round(min(100.0, covered * 100 / area), 2), "status": "complete"}
    except Exception as exc:
        return {"text": "", "words": [], "word_box_area_percent": None,
                "status": "unavailable", "error_type": type(exc).__name__}

def _caption_regions(image: Image.Image):
    regions = [("whole", image)]
    # Compare overlapping panels for wide and landscape hero regions. The overlap
    # helps distinguish a coherent single subject from unrelated banner panels.
    if image.width >= 700 and image.width / max(1, image.height) >= 1.5:
        regions.extend([
            ("left_panel", image.crop((0, 0, min(image.width, int(image.width * .62)), image.height))),
            ("right_panel", image.crop((max(0, int(image.width * .38)), 0, image.width, image.height))),
        ])
    return regions


def has_quoted_caption_evidence(hero_evidence: dict, evidence_note: str) -> bool:
    """Require a verbatim local caption in a focused hero-relevance evidence note.

    The collector's canonical schema uses images[].captions[].caption. The
    captions_by_region form is accepted only for compatibility with older
    stored evidence packets.
    """
    note = str(evidence_note or "").casefold()
    if not note:
        return False
    for image in (hero_evidence or {}).get("images") or []:
        captions = image.get("captions") or image.get("captions_by_region") or []
        for item in captions:
            caption = str(item.get("caption") or "").strip()
            if caption and caption.casefold() in note:
                return True
    return False

def build_hero_factor_assessment(hero_visual_evidence: dict,
                                 image_evidence_review: dict) -> dict:
    """Validate observable hero presence/relevance from local OCR and caption evidence.

    This does not classify stock-photo provenance or aesthetic quality. It only
    resolves the observable presence/relevance questions when both desktop and
    mobile evidence are complete and independently correlated with page context.
    """
    visual = hero_visual_evidence or {}
    review = (image_evidence_review or {}).get("hero_imagery") or {}
    if visual.get("status") != "captioned":
        return {"status": "insufficient", "reason": "hero_not_fully_captioned"}
    sources = {str(item.get("viewport")): item for item in visual.get("images") or []}
    measured = review.get("by_viewport") or {}
    evidence = {}
    for viewport in ("desktop", "mobile"):
        source = sources.get(viewport) or {}
        row = measured.get(viewport) or {}
        captions = [item for item in source.get("captions") or []
                    if item.get("status") == "complete" and str(item.get("caption") or "").strip()]
        whole = next((item for item in captions if item.get("region") == "whole"), None)
        relevance = row.get("service_relevance_evidence") or {}
        matched = relevance.get("matched_context_terms") or []
        area = row.get("rendered_area_percent_of_viewport")
        if (source.get("capture_status") != "complete"
                or source.get("caption_status") != "complete"
                or row.get("status") != "observed"
                or not whole
                or row.get("ocr_status") != "complete"
                or not isinstance(area, (int, float)) or area < 4
                or relevance.get("state") != "service_context_alignment_detected"
                or not matched):
            return {"status": "insufficient", "reason": "desktop_mobile_evidence_not_conclusive",
                    "viewport": viewport}
        evidence[viewport] = {
            "caption": str(whole.get("caption")).strip(),
            "rendered_area_percent": area,
            "ocr_word_box_area_percent": row.get("ocr_word_box_area_percent"),
            "matched_context_terms": list(matched),
        }
    return {
        "status": "assessed", "severity": "none",
        "basis": "current_run_desktop_mobile_caption_ocr_dom_context",
        "supporting_viewports": evidence,
        "evidence": (
            "Current-run desktop and mobile hero regions were both rendered, locally captioned, "
            "OCR-processed, and measured against the page's service context. "
            f'Desktop caption: "{evidence["desktop"]["caption"]}" '
            f'(rendered area {evidence["desktop"]["rendered_area_percent"]}% of viewport; '
            f'OCR word-box coverage {evidence["desktop"]["ocr_word_box_area_percent"]}%). '
            f'Mobile caption: "{evidence["mobile"]["caption"]}" '
            f'(rendered area {evidence["mobile"]["rendered_area_percent"]}% of viewport; '
            f'OCR word-box coverage {evidence["mobile"]["ocr_word_box_area_percent"]}%). '
            "Both captions have measured lexical alignment with visible business/service terms. "
            "This supports hero presence and relevance only; stock-photo provenance and aesthetic "
            "quality are not inferred from OCR/DOM/captions."
        ),
    }


def collect_hero_visual_evidence(screenshot_dir: Path, packet: dict, business_name: str,
                                 captioner: Callable[[Image.Image], str] | None = None) -> dict:
    """Find first-viewport hero media, crop it locally, and convert pixels to text."""
    screenshots = Path(screenshot_dir)
    dom = packet.get("browser_dom_ground_truth") or {}
    candidates = []
    for viewport in ("desktop", "mobile"):
        snapshot = dom.get(viewport) or {}
        vp = snapshot.get("capture_viewport") or snapshot.get("viewport") or {}
        layout_vp = snapshot.get("layout_viewport") or snapshot.get("viewport") or vp
        shot_path = screenshots / f"{viewport}_top.jpg"
        if shot_path.is_file():
            with Image.open(shot_path) as shot_meta:
                vw, vh = shot_meta.size
        else:
            vw = int(vp.get("width") or (1440 if viewport == "desktop" else 390))
            vh = int(vp.get("height") or (900 if viewport == "desktop" else 844))
        layout_w = max(1, int(layout_vp.get("width") or vw))
        layout_h = max(1, int(layout_vp.get("height") or vh))
        scale_x, scale_y = vw / layout_w, vh / layout_h
        for kind, items, key in (("img", snapshot.get("images") or [], "rendered"),
                                 ("css_background", snapshot.get("css_background_images") or [], "box")):
            for index, item in enumerate(items):
                layout_box = _box(item, key)
                b = {k: int(round(layout_box[k] * (scale_x if k in ("x", "width") else scale_y)))
                     for k in ("x", "y", "width", "height")}
                visible_h = max(0, min(b["y"] + b["height"], vh) - max(0, b["y"]))
                visible_w = max(0, min(b["x"] + b["width"], vw) - max(0, b["x"]))
                area_pct = 100 * visible_w * visible_h / max(1, vw * vh)
                if b["y"] >= vh or area_pct < 4 or b["width"] < 24 or b["height"] < 24:
                    continue
                background = str(item.get("backgroundImage") or "")
                source = str(item.get("src") or item.get("url") or "")
                if not source and "url(" in background:
                    source = background.split("url(", 1)[1].split(")", 1)[0].strip().strip("\\\"'")

                class_name = str(item.get("className") or "")
                priority = 2 if "cycle-slide-active" in class_name else 1 if "slides_" in source else 0
                candidates.append({"viewport": viewport, "kind": kind, "index": index, "box": b,
                    "layout_box": layout_box, "coordinate_scale": {"x": round(scale_x, 6), "y": round(scale_y, 6)},
                    "selection_priority": priority,
                    "area_percent": round(area_pct, 2), "src": source[:300],
                    "alt": str(item.get("alt") or "")[:180],
                    "natural_dimensions_px": {"width": int(item.get("naturalWidth") or 0),
                                              "height": int(item.get("naturalHeight") or 0)},
                    "source_load_state": ("loaded" if kind == "img" and int(item.get("naturalWidth") or 0) > 0 and int(item.get("naturalHeight") or 0) > 0 else "broken_or_unavailable" if kind == "img" else "css_background_not_individually_load_verified")})
    candidates.sort(key=lambda x: (x["viewport"] != "desktop",
                                   -x.get("selection_priority", 0), -x["area_percent"]))
    if not candidates:
        return {"status": "no_hero_media_detected", "business_name": business_name,
                "candidate_count": 0, "images": [],
                "transport_invariant": "No screenshot or image bytes are sent to NIM."}
    # Caption only the largest rendered hero per viewport. This avoids spending
    # inference time on small badges/icons while retaining responsive crop evidence.
    selected = []
    for viewport in ("desktop", "mobile"):
        match = next((x for x in candidates if x["viewport"] == viewport), None)
        if match:
            selected.append(match)
    model = captioner
    captioner_status = "injected_test_captioner" if model else "not_loaded"
    results = []
    crop_dir = screenshots / "hero-image-text-evidence"
    crop_dir.mkdir(parents=True, exist_ok=True)
    for number, candidate in enumerate(selected, 1):
        viewport = candidate["viewport"]
        if candidate.get("kind") == "img" and candidate.get("source_load_state") == "broken_or_unavailable":
            candidate["capture_status"] = "source_not_loaded"
            candidate["caption_status"] = "not_attempted_broken_source"
            results.append(candidate)
            continue
        shot_path = screenshots / f"{viewport}_top.jpg"
        if not shot_path.is_file():
            candidate["capture_status"] = "top_screenshot_missing"
            results.append(candidate)
            continue
        with Image.open(shot_path) as shot:
            frame = shot.convert("RGB")
            b = candidate["box"]
            x0, y0 = max(0, b["x"]), max(0, b["y"])
            x1, y1 = min(frame.width, b["x"] + b["width"]), min(frame.height, b["y"] + b["height"])
            if x1 - x0 < 24 or y1 - y0 < 24:
                candidate["capture_status"] = "hero_crop_outside_screenshot"
                results.append(candidate)
                continue
            hero = frame.crop((x0, y0, x1, y1))
        crop_name = f"hero-{number}-{viewport}.jpg"
        hero_path = crop_dir / crop_name
        hero.save(hero_path, format="JPEG", quality=92, optimize=True)
        candidate["crop_file"] = str(hero_path.relative_to(screenshots))
        candidate["rendered_crop_dimensions_px"] = {"width": hero.width, "height": hero.height}
        candidate["ocr"] = _ocr_crop(hero)
        if model is None:
            try:
                model = LocalBlipCaptioner()
                captioner_status = "loaded"
            except Exception as exc:
                captioner_status = "unavailable"
                candidate["caption_error_type"] = type(exc).__name__
        captions = []
        if model is not None:
            for region_name, region_image in _caption_regions(hero):
                try:
                    caption = str(model(region_image) or "").strip()
                    captions.append({"region": region_name, "caption": caption[:500],
                                     "status": "complete" if caption else "empty"})
                except Exception as exc:
                    captions.append({"region": region_name, "caption": "",
                                     "status": "error", "error_type": type(exc).__name__})
        successes = sum(1 for x in captions if x["status"] == "complete")
        candidate["captions"] = captions
        candidate["caption_status"] = ("complete" if successes == len(captions) and successes else
                                       "partial" if successes else "unavailable")
        candidate["caption_model"] = MODEL_ID if model is not None and captioner is None else "injected_test_captioner" if captioner else None
        candidate["capture_status"] = "complete"
        results.append(candidate)
    completed = [x for x in results if x.get("capture_status") == "complete"]
    broken_hero = [x for x in results if x.get("capture_status") == "source_not_loaded"]
    captions_ok = any(x.get("caption_status") in {"complete", "partial"} for x in completed)
    text_lines = [
        f"{x['viewport']} {x['kind']} hero ({x['area_percent']}% of viewport); "
        f"alt={x.get('alt') or '[none]'}; source={x.get('src') or '[inline/unknown]'}; "
        f"OCR={x.get('ocr', {}).get('text') or '[no legible embedded text]'}; "
        f"OCR_word_box_area_percent={x.get('ocr', {}).get('word_box_area_percent')}; captions=" +
        __import__("json").dumps(x.get("captions") or [], ensure_ascii=False)
        for x in completed
    ]
    status = "captioned" if captions_ok else "broken_hero_media" if broken_hero and not completed else "captions_incomplete" if completed else "capture_incomplete"
    return {"status": status,
        "business_name": business_name, "candidate_count": len(candidates), "images": results,
        "broken_hero_media": [{"viewport": x["viewport"], "src": x.get("src"), "alt": x.get("alt"), "natural_dimensions_px": x.get("natural_dimensions_px")} for x in broken_hero],
        "text_evidence": "\n".join(text_lines)[:7000],
        "captioner": {"model": MODEL_ID, "status": captioner_status, "execution": "local_cpu",
                      "image_bytes_sent_to_nim": False},
        "transport_invariant": "Rendered image crops are analyzed locally; only captions, OCR, and geometry are placed in the NIM text request."}
