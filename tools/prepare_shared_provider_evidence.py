#!/usr/bin/env python3
"""Build a shared upload set that stays within Duck.ai's three-image limit."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def make_view_sheet(review_dir: Path, viewport: str, views: list[dict], filename: str) -> dict:
    view_order = {"top": 0, "mid": 1, "lower": 2, "bottom": 3}
    ordered = sorted(views, key=lambda item: view_order.get(item.get("view"), 99))
    if not ordered:
        raise ValueError(f"No {viewport} screenshots were supplied for the shared evidence")

    images = []
    for item in ordered:
        path = review_dir / item["filename"]
        if not path.is_file():
            raise FileNotFoundError(f"Missing {viewport} screenshot: {path}")
        images.append((item, Image.open(path).convert("RGB")))

    width = max(image.width for _, image in images)
    banner = 42
    gap = 12
    height = sum(image.height + banner for _, image in images) + gap * (len(images) - 1)
    sheet = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 22)
    except OSError:
        font = ImageFont.load_default()

    y = 0
    covers = []
    try:
        for index, (item, image) in enumerate(images):
            label = f"{viewport.upper()} {str(item.get('view', 'view')).upper()} VIEW"
            draw.rectangle((0, y, width, y + banner), fill="#162536")
            draw.text((14, y + 8), label, fill="white", font=font)
            y += banner
            sheet.paste(image, ((width - image.width) // 2, y))
            y += image.height
            if index < len(images) - 1:
                y += gap
            covers.append(item["filename"])
        target = review_dir / filename
        sheet.save(target, format="JPEG", quality=90, optimize=True)
        return {
            "filename": target.name,
            "viewport": viewport,
            "covers": covers,
            "dimensions": {"width": width, "height": height},
        }
    finally:
        sheet.close()
        for _, image in images:
            image.close()


def combine_view_sheets(review_dir: Path, sheets: list[dict], filename: str) -> dict:
    """Combine desktop/mobile scroll sheets while keeping both top views standalone."""
    if not sheets:
        raise ValueError("At least one scroll-view sheet is required")
    opened = []
    for item in sheets:
        path = review_dir / item["filename"]
        if not path.is_file():
            raise FileNotFoundError(f"Missing scroll-view sheet: {path}")
        opened.append((item, Image.open(path).convert("RGB")))

    width = max(image.width for _, image in opened)
    banner = 42
    gap = 12
    height = sum(image.height + banner for _, image in opened) + gap * (len(opened) - 1)
    combined = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(combined)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 22)
    except OSError:
        font = ImageFont.load_default()

    y = 0
    covers = []
    try:
        for index, (item, image) in enumerate(opened):
            label = f"{str(item['viewport']).upper()} SCROLL VIEWS"
            draw.rectangle((0, y, width, y + banner), fill="#162536")
            draw.text((14, y + 8), label, fill="white", font=font)
            y += banner
            combined.paste(image, ((width - image.width) // 2, y))
            y += image.height
            if index < len(opened) - 1:
                y += gap
            covers.extend(item["covers"])
        target = review_dir / filename
        combined.save(target, format="JPEG", quality=90, optimize=True)
        return {
            "filename": target.name,
            "covers": covers,
            "dimensions": {"width": width, "height": height},
        }
    finally:
        combined.close()
        for _, image in opened:
            image.close()


def prepare_upload_set(review_dir: Path) -> list[dict]:
    context_path = review_dir / "candidate-context.json"
    context = json.loads(context_path.read_text(encoding="utf-8"))
    source_screenshots = context.get("screenshots")
    if not isinstance(source_screenshots, list) or not source_screenshots:
        raise ValueError("candidate-context.json has no source screenshots")

    by_view = {(item.get("viewport"), item.get("view")): item for item in source_screenshots}
    desktop_top = by_view.get(("desktop", "top"))
    if not desktop_top:
        raise ValueError("Desktop top screenshot is missing from candidate context")

    uploads: list[dict] = []
    scroll_sheets: list[dict] = []
    desktop_views = [item for item in source_screenshots if item.get("viewport") == "desktop"]
    desktop_rest = [item for item in desktop_views if item.get("view") != "top"]
    if desktop_rest:
        scroll_sheets.append(make_view_sheet(review_dir, "desktop", desktop_rest, "desktop_review_sheet.jpg"))
    desktop_top_path = review_dir / desktop_top["filename"]
    if not desktop_top_path.is_file():
        raise FileNotFoundError(f"Missing desktop top screenshot: {desktop_top_path}")
    with Image.open(desktop_top_path) as image:
        dimensions = {"width": image.width, "height": image.height}
    uploads.append({"filename": desktop_top["filename"], "covers": [desktop_top["filename"]],
                    "dimensions": dimensions})

    mobile_views = [item for item in source_screenshots if item.get("viewport") == "mobile"]
    mobile_top = by_view.get(("mobile", "top"))
    if mobile_views and mobile_top:
        mobile_top_path = review_dir / mobile_top["filename"]
        if not mobile_top_path.is_file():
            raise FileNotFoundError(f"Missing mobile top screenshot: {mobile_top_path}")
        with Image.open(mobile_top_path) as image:
            mobile_dimensions = {"width": image.width, "height": image.height}
        uploads.append({"filename": mobile_top["filename"], "covers": [mobile_top["filename"]],
                        "dimensions": mobile_dimensions})
        mobile_rest = [item for item in mobile_views if item.get("view") != "top"]
        if mobile_rest:
            scroll_sheets.append(make_view_sheet(review_dir, "mobile", mobile_rest, "mobile_review_sheet.jpg"))
    elif mobile_views:
        scroll_sheets.append(make_view_sheet(review_dir, "mobile", mobile_views, "mobile_review_sheet.jpg"))
    if scroll_sheets:
        uploads.append(combine_view_sheets(review_dir, scroll_sheets, "combined_scroll_views.jpg"))
    if len(uploads) > 3:
        raise ValueError(f"Shared provider upload set must contain at most three images, got {len(uploads)}")

    covered = [filename for image in uploads for filename in image["covers"]]
    source_names = [item["filename"] for item in source_screenshots]
    if len(covered) != len(set(covered)) or set(covered) != set(source_names):
        raise ValueError("Shared provider uploads do not cover every source screenshot exactly once")

    context["upload_images"] = uploads
    context_path.write_text(json.dumps(context, indent=2) + "\n", encoding="utf-8")

    mapping = "; ".join(
        f"{item['filename']} contains {', '.join(item['covers'])}"
        for item in uploads
    )
    adapter_guidance = (
        "\n\nPAIRED-PROVIDER IMAGE MAPPING: Both ChatGPT and Duck.ai receive the same uploaded image files. "
        f"The source-view mapping is: {mapping}. Contact sheets have visible viewport and view labels. "
        "Use standalone desktop_top.jpg and mobile_top.jpg when present to judge image quality; use contact sheets for their labeled lower-page views. "
        "Cite the original source screenshot filename and identify the corresponding labeled panel when using a contact sheet. "
        "Do not treat a contact sheet as a new capture or as evidence beyond its labeled panels."
    )
    instructions_path = review_dir / "instructions.txt"
    instructions = instructions_path.read_text(encoding="utf-8")
    if "PAIRED-PROVIDER IMAGE MAPPING:" not in instructions:
        instructions_path.write_text(instructions.rstrip() + adapter_guidance + "\n", encoding="utf-8")

    prompt_path = review_dir / "prompt.txt"
    prompt = prompt_path.read_text(encoding="utf-8")
    upload_names = ", ".join(item["filename"] for item in uploads)
    prompt_path.write_text(
        f"Assess the shared uploaded images ({upload_names}) using the source-view mapping in candidate-context.json "
        "and the seven-factor rubric in the instructions. ChatGPT and Duck.ai receive identical image files. "
        "Use the labeled contact sheets for the source views they contain. Return the required labeled assessment only, "
        "with factor evidence and no score or verdict.\n",
        encoding="utf-8",
    )

    manifest_path = review_dir / "input-manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["upload_images"] = uploads
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return uploads


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review-dir", type=Path, required=True)
    args = parser.parse_args()
    uploads = prepare_upload_set(args.review_dir.resolve())
    print(json.dumps({"upload_images": uploads}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
