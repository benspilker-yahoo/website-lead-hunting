#!/usr/bin/env python3
"""Validate standalone HTML candidates for the Website POC Generator.

Usage:
  python validate_candidates.py candidate-forty.html candidate-story.html

Uses only the Python standard library. These checks are structural heuristics,
not a substitute for browser rendering, accessibility testing, or visual QA.
Source-derived contact fields also require an enabled, named ``<button
type="button">`` send CTA; rendered visibility remains a browser check.
"""
from __future__ import annotations

import re
import sys
import json
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

UPLOAD_OPTION_TEXT = re.compile(
    r"\b(?:upload|attach(?:ment)?|drop\s+(?:a\s+)?files?|"
    r"(?:choose|browse|select)\s+(?:a\s+)?(?:files?|photos?|images?)|"
    r"add\s+(?:a\s+)?(?:files?|photos?|images?))\b",
    re.IGNORECASE,
)
UPLOAD_OPTION_MARKER = re.compile(r"(?:upload|attachment|drop[-_ ]?zone|file[-_ ]?picker)", re.IGNORECASE)


class DocumentCheck(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = Counter()
        self.ids = []
        self.anchors = []
        self.images = []
        self.styles = 0
        self.external_styles = []
        self.focus_css = False
        self.viewport = False
        self.stack = []
        self.contact_depth = 0
        self.contact_fields = 0
        self.file_upload_controls = 0
        self.upload_option_issues = []
        self._upload_text_stack = []
        self.mobile_menu_buttons = []
        self._active_mobile_menu_button = None
        self.contact_text = []
        self.contact_buttons = []
        self._button_stack = []
        self._contact_stack = []
        self.errors = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags[tag] += 1
        attributes = " ".join(
            str(attrs.get(key, "")) for key in ("id", "class", "aria-label", "title", "value")
        )
        if UPLOAD_OPTION_MARKER.search(" ".join(str(attrs.get(key, "")) for key in ("id", "class"))):
            self.upload_option_issues.append(f"<{tag}> upload-related UI marker")
        upload_text_target = tag in {"label", "button", "a", "summary"} or attrs.get("role", "").lower() == "button"
        if upload_text_target:
            target = {"tag": tag, "parts": [attributes]}
            self._upload_text_stack.append(target)
            if UPLOAD_OPTION_TEXT.search(attributes):
                self.upload_option_issues.append(f"<{tag}> upload option label")
        contact_markers = [attrs.get("id", ""), attrs.get("class", ""), attrs.get("aria-label", "")]
        opens_contact = any("contact" in marker.lower() for marker in contact_markers)
        in_contact = self.contact_depth > 0 or opens_contact
        if tag == "style":
            self.styles += 1
        if tag == "link" and "stylesheet" in attrs.get("rel", "").lower():
            self.external_styles.append(attrs.get("href", "(missing href)"))
        if tag == "meta" and attrs.get("name", "").lower() == "viewport":
            self.viewport = True
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.anchors.append(attrs["href"][1:])
        if tag == "img":
            self.images.append(attrs.get("src", ""))
        if tag == "input" and attrs.get("type", "text").lower() == "file":
            self.file_upload_controls += 1
        if tag == "button" and attrs.get("aria-controls"):
            self._active_mobile_menu_button = {
                "in_header": "header" in self.stack,
                "type": attrs.get("type", "").lower(),
                "class": attrs.get("class", "").lower(),
                "controls": attrs.get("aria-controls", "").strip(),
                "expanded": attrs.get("aria-expanded", "").lower(),
                "aria_label": attrs.get("aria-label", "").strip(),
                "labelledby": attrs.get("aria-labelledby", "").split(),
                "visible_text": "",
                "bars": [],
            }
            self.mobile_menu_buttons.append(self._active_mobile_menu_button)
        if (
            tag == "span"
            and self._active_mobile_menu_button is not None
            and self.stack
            and self.stack[-1] == "button"
            and attrs.get("aria-hidden", "").lower() == "true"
        ):
            self._active_mobile_menu_button["bars"].append(attrs)
        if in_contact and tag in {"input", "select", "textarea"}:
            input_type = attrs.get("type", "text").lower() if tag == "input" else "text"
            if input_type not in {"hidden", "submit", "reset", "button", "image"}:
                self.contact_fields += 1
        if in_contact and tag == "button":
            button = {
                "type": attrs.get("type", "submit").lower(),
                "disabled": "disabled" in attrs,
                "hidden": "hidden" in attrs,
                "aria_hidden": attrs.get("aria-hidden", "").lower() == "true",
                "style": attrs.get("style", "").lower(),
                "aria_label": attrs.get("aria-label", "").strip(),
                "text": "",
            }
            self.contact_buttons.append(button)
            self._button_stack.append(button)
        if tag not in self.VOID:
            self.stack.append(tag)
            self._contact_stack.append(opens_contact)
            if opens_contact:
                self.contact_depth += 1

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if tag in self.stack:
            # Recover from optional/malformed nesting but flag mismatched structure.
            idx = len(self.stack) - 1 - self.stack[::-1].index(tag)
            if idx != len(self.stack) - 1:
                self.errors.append(f"Unexpected closing tag </{tag}>")
            removed_contact = self._contact_stack[idx:]
            self.contact_depth -= sum(removed_contact)
            del self.stack[idx:]
            del self._contact_stack[idx:]
            if tag == "button" and self._button_stack:
                self._button_stack.pop()
            if tag == "button":
                self._active_mobile_menu_button = None
        else:
            self.errors.append(f"Closing tag without open tag: </{tag}>")
        for index in range(len(self._upload_text_stack) - 1, -1, -1):
            if self._upload_text_stack[index]["tag"] == tag:
                target = self._upload_text_stack.pop(index)
                if UPLOAD_OPTION_TEXT.search(" ".join(target["parts"])):
                    self.upload_option_issues.append(f"<{tag}> upload option label")
                break

    def handle_data(self, data):
        if "focus-visible" in data or ":focus" in data:
            self.focus_css = True
        if self.contact_depth:
            self.contact_text.append(data)
        for target in self._upload_text_stack:
            target["parts"].append(data)
        for button in self._button_stack:
            button["text"] += data
        if self._active_mobile_menu_button is not None:
            self._active_mobile_menu_button["visible_text"] += data

    def has_accessible_mobile_menu_button(self) -> bool:
        known_ids = set(self.ids)
        menu_buttons = [button for button in self.mobile_menu_buttons if button["in_header"]]
        return len(menu_buttons) == 1 and any(
            button["in_header"]
            and button["type"] == "button"
            and button["controls"] in known_ids
            and button["expanded"] in {"true", "false"}
            and (
                button["aria_label"]
                or (button["labelledby"] and all(label_id in known_ids for label_id in button["labelledby"]))
            )
            and re.search(r"(?:^|[\s_-])(?:menu|nav)(?:$|[\s_-])", button["class"]) is not None
            and " ".join(button["visible_text"].split()).lower() != "menu"
            for button in self.mobile_menu_buttons
        )


def has_valid_contact_send_cta(parser: DocumentCheck) -> bool:
    send_labels = re.compile(
        r"\b(send(?:\s+(?:inquiry|message|request))?|submit|request\s+(?:a\s+)?quote)\b",
        re.I,
    )
    return any(
        button["type"] == "button"
        and not button["disabled"]
        and not button["hidden"]
        and not button["aria_hidden"]
        and "display:none" not in button["style"].replace(" ", "")
        and "visibility:hidden" not in button["style"].replace(" ", "")
        and send_labels.search(button["text"])
        for button in parser.contact_buttons
    )


def check(path: Path) -> list[str]:
    issues = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{path}: cannot read file: {exc}"]

    if not text.lstrip().lower().startswith("<!doctype html"):
        issues.append("Missing HTML5 doctype")
    parser = DocumentCheck()
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:
        issues.append(f"HTML parser error: {exc}")

    for tag in ("html", "head", "body"):
        if parser.tags[tag] != 1:
            issues.append(f"Expected exactly one <{tag}>; found {parser.tags[tag]}")
    if parser.styles < 1:
        issues.append("No embedded <style> block found")
    if parser.file_upload_controls or parser.upload_option_issues:
        issues.append(
            "File upload options and controls are prohibited in POC candidates; "
            f"found {parser.file_upload_controls} file input(s) and "
            f"{len(parser.upload_option_issues)} upload label/control marker(s)"
        )
    if parser.mobile_menu_buttons and not parser.has_accessible_mobile_menu_button():
        issues.append(
            'Collapsed mobile navigation needs one accessible header button with aria-controls, '
            'aria-expanded, and type="button"'
        )
    if parser.external_styles:
        issues.append("External stylesheet link(s): " + ", ".join(parser.external_styles))
    if not parser.viewport:
        issues.append("Missing responsive viewport meta")
    duplicates = sorted(k for k, n in Counter(parser.ids).items() if n > 1)
    if duplicates:
        issues.append("Duplicate IDs: " + ", ".join(duplicates))
    known_ids = set(parser.ids)
    broken = sorted(set(parser.anchors) - known_ids)
    if broken:
        issues.append("Broken internal anchors: " + ", ".join("#" + x for x in broken))
    if any(not src.strip() for src in parser.images):
        issues.append("Image with missing/empty src")
    if not parser.focus_css:
        issues.append("No visible-focus CSS selector detected (manual review required)")
    if parser.stack:
        issues.append("Unclosed element(s): " + ", ".join(parser.stack[-8:]))

    if parser.contact_fields:
        if not has_valid_contact_send_cta(parser):
            issues.append(
                "Contact inquiry fields need an enabled, named no-op CTA such as "
                '<button type="button">Send inquiry</button>'
            )
        disclosure = " ".join(" ".join(parser.contact_text).lower().split())
        if "nothing is sent or stored" not in disclosure:
            issues.append('Contact inquiry demo needs a nearby "nothing is sent or stored" disclosure')

    # Heuristic only: catches a few common sources of horizontal overflow.
    if "width: 100vw" in text.lower() and "box-sizing: border-box" not in text.lower():
        issues.append("Possible 100vw overflow; review sizing and box model")
    if "overflow-x: hidden" in text.lower():
        issues.append("Review overflow-x:hidden; it can conceal layout defects")

    return issues



IMAGE_LEDGER_MARKER = "IMAGE-ASSET-LEDGER:"
RASTER_URL = re.compile(r"^https?://", re.IGNORECASE)


class ImageLedgerParser(HTMLParser):
    """Read the machine-readable image ledger and the image elements that use it."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ledger = None
        self.image_elements = []
        self._header_depth = 0
        self._hero_ids = []

    def handle_comment(self, data):
        if IMAGE_LEDGER_MARKER in data:
            raw = data.split(IMAGE_LEDGER_MARKER, 1)[1].strip()
            try:
                self.ledger = json.loads(raw)
            except (TypeError, ValueError):
                self.ledger = {"_invalid": raw}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "header":
            self._header_depth += 1
        if tag == "img":
            image_id = (attrs.get("data-image-id") or "").strip()
            src = (attrs.get("src") or "").strip()
            role = (attrs.get("data-image-role") or "").strip().lower()
            self.image_elements.append({"id": image_id, "src": src, "role": role})
            if role == "hero":
                self._hero_ids.append(image_id)

    def handle_endtag(self, tag):
        if tag == "header" and self._header_depth:
            self._header_depth -= 1


def canonical_photo_url(value: str) -> str:
    """Normalize URL variants; provider photo IDs in the ledger catch cross-CDN duplicates."""
    value = (value or "").strip()
    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    host = parsed.netloc.lower()
    path = re.sub(r"/+", "/", parsed.path)
    # Wix media URLs carry the stable media ID before rendition suffixes.
    wix = re.search(r"/media/([^/]+)", path, re.IGNORECASE)
    if wix:
        return "wix-media:" + wix.group(1).split("/", 1)[0].split("#", 1)[0]
    # Pexels/Unsplash page IDs are stored as image_id; URL query strings and
    # crop/resize paths are intentionally not treated as separate photographs.
    return f"{host}{path.rstrip('/')}"


def inspect_image_ledger(path: Path) -> tuple[list[str], dict | None]:
    issues = []
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{path}: cannot read image ledger: {exc}"], None
    parser = ImageLedgerParser()
    try:
        parser.feed(source)
        parser.close()
    except Exception as exc:
        return [f"{path}: image-ledger parse error: {exc}"], None

    ledger = parser.ledger
    if not isinstance(ledger, dict) or not isinstance(ledger.get("images"), list):
        return [f"{path}: missing valid <!-- {IMAGE_LEDGER_MARKER} {{...}} --> comment"], None
    entries = ledger["images"]
    if len(entries) < 6:
        issues.append(f"{path}: image ledger must contain at least 6 selected photographs; found {len(entries)}")
    ids = [str(item.get("image_id", "")).strip() for item in entries if isinstance(item, dict)]
    if len(ids) != len(entries) or any(not item for item in ids):
        issues.append(f"{path}: every image-ledger entry needs a non-empty stable image_id")
    if len(set(ids)) != len(ids):
        issues.append(f"{path}: duplicate image_id values in image ledger")
    canonical_urls = [canonical_photo_url(str(item.get("url", ""))) for item in entries if isinstance(item, dict)]
    canonical_urls = [url for url in canonical_urls if url]
    if len(set(canonical_urls)) != len(canonical_urls):
        issues.append(f"{path}: duplicate underlying image URLs in this candidate; crops/query variants do not count as separate photos")

    element_by_id = {}
    for element in parser.image_elements:
        if element["id"]:
            element_by_id.setdefault(element["id"], []).append(element)
    for item in entries:
        if not isinstance(item, dict):
            continue
        image_id = str(item.get("image_id", "")).strip()
        url = str(item.get("url", "")).strip()
        if not image_id:
            continue
        if not canonical_photo_url(url):
            issues.append(f"{path}: {image_id} needs an absolute HTTP(S) image URL")
        if image_id not in element_by_id:
            issues.append(f"{path}: ledger image {image_id} is not used by an <img data-image-id=...> element")
        elif url and not any(canonical_photo_url(el["src"]) == canonical_photo_url(url) for el in element_by_id[image_id]):
            issues.append(f"{path}: rendered src for {image_id} does not match its ledger URL")

        required = ("section", "source_type", "source_page", "creator", "rights_basis", "alt")
        for field in required:
            if not str(item.get(field, "")).strip():
                issues.append(f"{path}: {image_id} missing image provenance field '{field}'")
        source_type = item.get("source_type")
        if source_type not in {"business_source", "pexels", "unsplash", "fixed_category_pool"}:
            issues.append(f"{path}: {image_id} has unsupported source_type {source_type!r}")
        if source_type in {"pexels", "unsplash"}:
            if not str(item.get("photo_page", "")).strip():
                issues.append(f"{path}: stock image {image_id} needs its individual photo_page URL")
            # The project accepts the provider's standard free-use license as
            # a workflow default. Per-photo terms research is intentionally
            # not a publication gate; terms_url/license_summary are optional
            # provenance metadata and must not be fabricated.
        if item.get("attribution_required") is True and not str(item.get("attribution_text", "")).strip():
            issues.append(f"{path}: {image_id} requires attribution_text")

    heroes = [el["id"] for el in parser.image_elements if el["role"] == "hero"]
    if len(heroes) != 1 or not heroes[0]:
        issues.append(f"{path}: mark exactly one rendered hero <img> with data-image-role=\"hero\" and data-image-id")
    elif heroes[0] not in ids:
        issues.append(f"{path}: hero image must appear in the image ledger")
    hero_entry = next((item for item in entries if isinstance(item, dict) and str(item.get("image_id", "")).strip() == (heroes[0] if len(heroes) == 1 else "")), {})
    return issues, {"path": str(path), "entries": entries, "hero_id": heroes[0] if len(heroes) == 1 else "", "hero_url": canonical_photo_url(str(hero_entry.get("url", "")))}


def validate_candidate_image_set(paths: list[Path]) -> list[str]:
    """Validate candidate-specific uniqueness and unique hero across the submitted set."""
    if len(paths) != 2 or {path.name for path in paths} != {"candidate-forty.html", "candidate-story.html"}:
        return ["Image-set validation requires exactly candidate-forty.html and candidate-story.html."]
    issues = []
    ledgers = []
    for path in paths:
        item_issues, data = inspect_image_ledger(path)
        issues.extend(item_issues)
        if data:
            ledgers.append(data)
    if len(ledgers) != len(paths):
        return issues
    heroes = [item["hero_id"] for item in ledgers]
    hero_urls = [item["hero_url"] for item in ledgers]
    if len(set(heroes)) != len(heroes) or len(set(hero_urls)) != len(hero_urls):
        issues.append("Every candidate must use a different hero photograph; duplicate hero image_id detected.")
    for candidate in ledgers:
        peers = [peer for peer in ledgers if peer is not candidate]
        exclusive = 0
        for entry in candidate["entries"]:
            if not isinstance(entry, dict):
                continue
            image_id = str(entry.get("image_id", "")).strip()
            photo_url = canonical_photo_url(str(entry.get("url", "")))
            shared = any(
                image_id == str(other.get("image_id", "")).strip()
                or photo_url == canonical_photo_url(str(other.get("url", "")))
                for peer in peers for other in peer["entries"] if isinstance(other, dict)
            )
            if not shared:
                exclusive += 1
        if exclusive < 3:
            issues.append(f"{candidate['path']}: needs at least 3 candidate-exclusive photographs (including its hero); found {exclusive}")
    return issues


def main(argv: list[str]) -> int:
    if len(argv) != 2 or {Path(filename).name for filename in argv} != {"candidate-forty.html", "candidate-story.html"}:
        print("Usage: validate_candidates.py candidate-forty.html candidate-story.html")
        return 2
    failed = False
    candidate_paths = [Path(filename) for filename in argv]
    for filename in argv:
        path = Path(filename)
        issues = check(path)
        if issues:
            failed = True
            print(f"FAIL {path}")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print(f"PASS {path} (structural heuristics only)")
    image_issues = validate_candidate_image_set(candidate_paths)
    if image_issues:
        failed = True
        print("FAIL candidate image set")
        for issue in image_issues:
            print(f"  - {issue}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
