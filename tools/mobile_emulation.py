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


async def mobile_viewport_geometry(page, expected_emulation: dict | None = None) -> dict:
    """Record the real CSS/layout viewport and element geometry for mobile evidence."""
    return await page.evaluate(r"""(expected_emulation) => {
      const rect = el => {
        const r = el.getBoundingClientRect();
        return {x: Math.round(r.x * 100) / 100, y: Math.round(r.y * 100) / 100,
          width: Math.round(r.width * 100) / 100, height: Math.round(r.height * 100) / 100,
          right: Math.round(r.right * 100) / 100, bottom: Math.round(r.bottom * 100) / 100};
      };
      const visible = el => {
        const s = getComputedStyle(el), r = el.getBoundingClientRect();
        return s.display !== 'none' && s.visibility !== 'hidden' &&
          Number(s.opacity || 1) > .05 && r.width > 0 && r.height > 0;
      };
      const landmarks = {};
      for (const [name, selector] of Object.entries({
        header: 'header, [role="banner"]', navigation: 'nav, [role="navigation"]',
        main: 'main, [role="main"]', firstHeading: 'h1',
        firstSection: 'main section, body > section, section',
        firstImage: 'main img, body img'
      })) {
        const el = [...document.querySelectorAll(selector)].find(visible);
        if (el) landmarks[name] = {tag: el.tagName.toLowerCase(), ...rect(el),
          fontSize: getComputedStyle(el).fontSize};
      }
      const overflowElements = [...document.querySelectorAll('body *')]
        .filter(el => visible(el))
        .map(el => ({el, box: rect(el)}))
        .filter(x => x.box.x < -1 || x.box.right > innerWidth + 1)
        .slice(0, 30)
        .map(({el, box}) => ({tag: el.tagName.toLowerCase(),
          id: (el.id || '').slice(0, 80),
          className: (typeof el.className === 'string' ? el.className : '').slice(0, 120),
          ...box}));
      const vv = window.visualViewport;
      const meta = document.querySelector('meta[name="viewport"]');
      return {
        expectedEmulation: expected_emulation || {width: innerWidth, height: innerHeight, isMobile: false, hasTouch: false},
        window: {innerWidth, innerHeight, outerWidth, outerHeight, devicePixelRatio},
        visualViewport: vv ? {width: vv.width, height: vv.height, scale: vv.scale,
          offsetLeft: vv.offsetLeft, offsetTop: vv.offsetTop} : null,
        screen: {width: screen.width, height: screen.height, availWidth: screen.availWidth,
          availHeight: screen.availHeight},
        document: {clientWidth: document.documentElement.clientWidth,
          clientHeight: document.documentElement.clientHeight,
          scrollWidth: document.documentElement.scrollWidth,
          scrollHeight: document.documentElement.scrollHeight,
          bodyScrollWidth: document.body?.scrollWidth || 0},
        viewportMeta: meta?.content || null,
        cssToPhysicalWidthRatio: Math.round((innerWidth / Math.max(1, screen.width)) * 10000) / 10000,
        horizontalOverflowPx: Math.max(0, document.documentElement.scrollWidth - innerWidth),
        landmarks, overflowElements
      };
    }""", expected_emulation or {"width": 390, "height": 844, "isMobile": True, "hasTouch": True})
