#!/usr/bin/env python3
"""Read-only desktop/mobile keyboard and accessible-control audit.

No links, buttons, menus, forms, purchases, or destructive controls are
activated. The audit records operability signals, not proof of functional
application behavior.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from nine_site_twelve_view_adapter import safe_http_url

def _audit_view(page, name: str, width: int, height: int, url: str, timeout: int) -> dict:
    page.set_viewport_size({"width": width, "height": height})
    failures = []
    page.on("requestfailed", lambda req: failures.append({
        "url": req.url[:240], "failure": str(req.failure)[:160]}))
    response = page.goto(url, wait_until="domcontentloaded", timeout=timeout)
    page.wait_for_timeout(900)
    controls = page.evaluate("""() => {
      const visible = e => {
        const s=getComputedStyle(e), r=e.getBoundingClientRect();
        return r.width>0 && r.height>0 && s.display!=='none' &&
          s.visibility!=='hidden' && Number(s.opacity)>0;
      };
      const text = e => (e.innerText || e.value || '').trim().replace(/\\s+/g,' ').slice(0,120);
      const name = e => {
        const labelledby=(e.getAttribute('aria-labelledby')||'').split(/\\s+/).filter(Boolean)
          .map(id=>document.getElementById(id)?.innerText||'').join(' ').trim();
        const label=e.labels ? [...e.labels].map(x=>x.innerText).join(' ').trim() : '';
        return (e.getAttribute('aria-label') || labelledby || label ||
          e.getAttribute('title') || e.getAttribute('alt') || text(e) ||
          e.getAttribute('placeholder') || '').trim().replace(/\\s+/g,' ').slice(0,120);
      };
      return [...document.querySelectorAll('a,button,input,select,textarea,[role="button"],[role="link"],[role="menuitem"],[tabindex]')]
        .filter(visible).slice(0,300).map(e => {
          const r=e.getBoundingClientRect(), s=getComputedStyle(e), tag=e.tagName.toLowerCase();
          const role=e.getAttribute('role');
          const href=e.getAttribute('href');
          const label=name(e);
          const focusable=e.tabIndex>=0 && !e.disabled;
          return {
            tag, role, name:label, accessible_name_present:!!label,
            aria_label:e.getAttribute('aria-label'), labelledby:e.getAttribute('aria-labelledby'),
            associated_label_count:e.labels ? e.labels.length : 0,
            href_state:tag!=='a'?'not_link':href===null?'missing':href.trim()===''?'empty':/^javascript:/i.test(href)?'javascript':'present',
            href:href ? href.slice(0,300) : null,
            disabled:!!e.disabled, focusable, tabindex:e.tabIndex,
            target_size_px:[Math.round(r.width),Math.round(r.height)],
            target_below_44px:r.width<44 || r.height<44,
            form_control:!!e.form,
            button_type:tag==='button'?(e.getAttribute('type')||'submit'):'not_button',
            position:s.position
          };
        });
    }""")
    sequence = []
    page.keyboard.press("Tab")
    for _ in range(50):
        sequence.append(page.evaluate("""() => {
          const e=document.activeElement;
          if(!e || e===document.body) return null;
          const s=getComputedStyle(e), r=e.getBoundingClientRect();
          return {
            tag:e.tagName.toLowerCase(),
            name:(e.getAttribute('aria-label') || e.innerText || e.value || e.title || '')
              .trim().replace(/\\s+/g,' ').slice(0,100),
            href:e.getAttribute('href'), tabindex:e.tabIndex,
            visible:r.width>0 && r.height>0,
            focus_visible:e.matches(':focus-visible'),
            focus_indicator:{
              outline_style:s.outlineStyle, outline_width:s.outlineWidth,
              outline_color:s.outlineColor, box_shadow:s.boxShadow
            }
          };
        }"""))
        page.keyboard.press("Tab")
    focus = [item for item in sequence if item]
    focus_without_indicator = [
        item for item in focus
        if item.get("focus_visible") and
        item.get("focus_indicator", {}).get("outline_style") in {"none", "hidden"} and
        item.get("focus_indicator", {}).get("box_shadow") in {"none", ""}
    ]
    focusable = [item for item in controls if item["focusable"]]
    return {
        "viewport": {"name": name, "width": width, "height": height},
        "http_status": response.status if response else None,
        "visible_control_count": len(controls),
        "focusable_control_count": len(focusable),
        "unnamed_focusable_control_count": sum(1 for item in focusable if not item["accessible_name_present"]),
        "small_focusable_target_count": sum(1 for item in focusable if item["target_below_44px"]),
        "empty_or_javascript_link_count": sum(1 for item in controls if item["href_state"] in {"empty", "javascript"}),
        "missing_href_link_count": sum(1 for item in controls if item["href_state"] == "missing"),
        "keyboard_focus_sequence": focus,
        "focus_visible_without_detected_outline_or_shadow_count": len(focus_without_indicator),
        "controls": controls,
        "request_failures": failures[:30],
        "controls_activated": False,
        "forms_submitted": False,
    }

def run_audit(url: str, timeout: int = 45000) -> dict:
    safe_url = safe_http_url(url)
    from playwright.sync_api import sync_playwright
    result = {
        "schema_version": "read-only-interaction-behavior-audit-v1",
        "url": safe_url,
        "mode": "desktop_mobile_keyboard_and_accessible_control_inventory",
        "actions_performed": ["page load", "Tab key focus traversal"],
        "controls_activated": False,
        "forms_submitted": False,
        "behavioral_functionality": "unverified",
        "interpretation_limit": (
            "This audit measures accessible names, label associations, target geometry, "
            "keyboard focus order and visible focus indicators. It does not activate controls "
            "or prove that links, menus, buttons, forms, or application workflows function."
        ),
    }
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        page = context.new_page()
        def guard_request(route):
            request_url = route.request.url
            if request_url.startswith(("http://", "https://")):
                try:
                    safe_http_url(request_url)
                    route.continue_()
                except Exception:
                    route.abort("blockedbyclient")
            else:
                route.continue_()
        page.route("**/*", guard_request)
        try:
            result["viewports"] = [
                _audit_view(page, "desktop", 1440, 900, safe_url, timeout),
                _audit_view(page, "mobile", 390, 844, safe_url, timeout),
            ]
        finally:
            context.close()
            browser.close()
    result["summary"] = {
        "visible_control_count": sum(x["visible_control_count"] for x in result["viewports"]),
        "focusable_control_count": sum(x["focusable_control_count"] for x in result["viewports"]),
        "unnamed_focusable_control_count": sum(x["unnamed_focusable_control_count"] for x in result["viewports"]),
        "small_focusable_target_count": sum(x["small_focusable_target_count"] for x in result["viewports"]),
        "focus_visible_without_detected_outline_or_shadow_count": sum(
            x["focus_visible_without_detected_outline_or_shadow_count"] for x in result["viewports"]),
    }
    return result

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run_audit(args.url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
    print(json.dumps({"status": "completed", "summary": result["summary"],
                      "controls_activated": False, "behavioral_functionality": "unverified"}, indent=2))

if __name__ == "__main__":
    main()
