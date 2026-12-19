"""Shared Android-style mobile emulation settings for site captures."""
from __future__ import annotations

import re


MOBILE_DEVICE_NAME = "Android phone, Galaxy S24 class"
MOBILE_VIEWPORT = {"width": 390, "height": 844}
MOBILE_SCREEN = {"width": 390, "height": 844}
MOBILE_DEVICE_SCALE_FACTOR = 1
MOBILE_MODEL = "SM-S921U"
MOBILE_ANDROID_VERSION = "14"


def chrome_major_version(version: str) -> str:
    match = re.search(r"\b(\d+)\.\d+\.\d+\.\d+\b", version)
    if not match:
        raise ValueError(f"Could not determine Chromium major version from {version!r}")
    return match.group(1)


def mobile_user_agent(chrome_version: str) -> str:
    major = chrome_major_version(chrome_version)
    return (
        "Mozilla/5.0 (Linux; Android 14; SM-S921U) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Mobile Safari/537.36"
    )


def mobile_context_options(chrome_version: str, **overrides) -> dict:
    """Return Playwright options for a consistent mobile form-factor capture."""
    options = {
        "viewport": dict(MOBILE_VIEWPORT),
        "screen": dict(MOBILE_SCREEN),
        "device_scale_factor": MOBILE_DEVICE_SCALE_FACTOR,
        "is_mobile": True,
        "has_touch": True,
        "user_agent": mobile_user_agent(chrome_version),
    }
    options.update(overrides)
    return options


def mobile_emulation_metadata(chrome_version: str) -> dict:
    return {
        "device": MOBILE_DEVICE_NAME,
        "android_version": MOBILE_ANDROID_VERSION,
        "model": MOBILE_MODEL,
        "user_agent": mobile_user_agent(chrome_version),
        "viewport": dict(MOBILE_VIEWPORT),
        "screen": dict(MOBILE_SCREEN),
        "device_scale_factor": MOBILE_DEVICE_SCALE_FACTOR,
        "mobile_form_factor": True,
        "touch_emulation": True,
        "forced_viewport_meta": False,
    }


def chrome_cdp_user_agent_metadata(chrome_version: str) -> dict:
    """Return UA Client Hints metadata matching the mobile user-agent string."""
    major = chrome_major_version(chrome_version)
    brands = [
        {"brand": "Chromium", "version": major},
        {"brand": "Google Chrome", "version": major},
    ]
    full_version = f"{major}.0.0.0"
    return {
        "brands": brands,
        "fullVersionList": [
            {"brand": item["brand"], "version": full_version} for item in brands
        ],
        "platform": "Android",
        "platformVersion": f"{MOBILE_ANDROID_VERSION}.0.0",
        "architecture": "arm",
        "model": MOBILE_MODEL,
        "mobile": True,
        "bitness": "64",
        "wow64": False,
    }
