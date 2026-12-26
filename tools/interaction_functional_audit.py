#!/usr/bin/env python3
"""Safely verify a bounded subset of desktop/mobile interactions.

Only same-origin HTTP GET destinations and reversible disclosure controls are
tested. Forms are never submitted; external, destructive, payment, download,
and ambiguous controls are skipped and explicitly reported.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import socket
from pathlib import Path
from urllib.parse import urljoin, urlsplit

def safe_http_url(value: str) -> str:
    """Validate a public HTTP(S) URL without importing the heavyweight capture stack."""
    value = str(value or "").strip()
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError(f"Invalid target URL: {value!r}")
    host = parts.hostname
    try:
        addresses = {str(ipaddress.ip_address(host))}
    except ValueError:
        try:
            addresses = {item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
        except (OSError, socket.gaierror):
            addresses = set()
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError(f"Target host is not globally routable: {host}")
    return value


UNSAFE_WORDS = re.compile(r"delete|remove|purchase|checkout|pay|buy|order|submit|send|unsubscribe|cancel", re.I)


def safe_same_origin_target(base_url: str, href: str) -> str | None:
    if not href or str(href).strip().startswith(("#", "javascript:", "mailto:", "tel:")):
        return None
    try:
        base = urlsplit(safe_http_url(base_url))
        target = urlsplit(safe_http_url(urljoin(base_url, str(href))))
    except Exception:
        return None
    if target.scheme not in {"http", "https"} or target.netloc.casefold() != base.netloc.casefold():
        return None
    if target.username or target.password:
        return None
    return target.geturl()



def safe_anchor_click_candidate(item: dict, base_url: str) -> str | None:
    """Return a safe same-origin anchor target eligible for a bounded click test."""
    if (item.get("tag") != "a" or item.get("download")
            or item.get("target") == "_blank"
            or UNSAFE_WORDS.search(str(item.get("name") or ""))):
        return None
    target = safe_same_origin_target(base_url, str(item.get("href") or ""))
    if not target or target.rstrip("/") == base_url.rstrip("/"):
        return None
    return target

def safe_disclosure_control(tag: str, role: str | None, form_owner: bool,
                            button_type: str | None, aria_expanded: str | None,
                            aria_controls: str | None, name: str) -> bool:
    if form_owner or UNSAFE_WORDS.search(name or ""):
        return False
    tag = (tag or "").casefold()
    role = (role or "").casefold()
    if tag == "summary":
        return True
    if tag == "button" and (button_type or "submit").casefold() != "button":
        return False
    if tag == "a":
        return bool(aria_controls) and bool(re.search(r"menu|submenu|more|back|previous|return", name or "", re.I))
    return tag in {"button", "div", "span"} or role == "button" and bool(aria_controls) if (
        (tag == "summary") or (aria_expanded in {"true", "false"} and bool(aria_controls))
    ) else False


def _audit_view(browser, name: str, width: int, height: int, url: str, timeout: int) -> dict:
    viewport_name = name
    context = browser.new_context(viewport={"width": width, "height": height},
                                  is_mobile=(viewport_name == "mobile"),
                                  has_touch=(viewport_name == "mobile"))
    page = context.new_page()
    base_origin = urlsplit(url)
    def guard_request(route):
        request_url = route.request.url
        if request_url.startswith(("http://", "https://")):
            try:
                safe_http_url(request_url)
                request_origin = urlsplit(request_url)
                if route.request.is_navigation_request and request_origin.netloc.casefold() != base_origin.netloc.casefold():
                    route.abort("blockedbyclient")
                    return
                route.continue_()
            except Exception:
                route.abort("blockedbyclient")
        else:
            route.continue_()
    page.route("**/*", guard_request)
    failures = []
    page.on("requestfailed", lambda req: failures.append({"url": req.url[:220], "failure": str(req.failure)[:120]}))
    initial = None
    # A transient origin-side 5xx must not silently erase the mobile/desktop
    # control inventory. Retry only server errors; retain the final response.
    for load_attempt in range(1, 4):
        try:
            initial = page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception:
            if load_attempt == 3:
                raise
            page.wait_for_timeout(400 * load_attempt)
            continue
        if initial is None or initial.status < 500 or load_attempt == 3:
            break
        page.wait_for_timeout(400 * load_attempt)
    page.wait_for_timeout(700)
    inventory = page.evaluate("""() => [...document.querySelectorAll('a,button,input,select,textarea,[role="button"],[role="link"],summary')]
      .filter(e => { const r=e.getBoundingClientRect(),s=getComputedStyle(e); return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden'; })
      .slice(0,250).map((e,index) => ({index,tag:e.tagName.toLowerCase(),role:e.getAttribute('role'),
        name:(e.getAttribute('aria-label')||e.innerText||e.value||e.title||'').trim().replace(/\\s+/g,' ').slice(0,100),
        href:e.getAttribute('href'),download:e.hasAttribute('download'),target:e.getAttribute('target'),
        form_owner:!!e.form,button_type:e.tagName==='BUTTON'?(e.getAttribute('type')||'submit'):null,
        aria_expanded:e.getAttribute('aria-expanded'),aria_controls:e.getAttribute('aria-controls'),
        details_open:e.tagName==='SUMMARY'?!!e.parentElement.open:null}));""")
    origin = urlsplit(url)
    route_results = []
    seen = set()
    for item in inventory:
        if item["tag"] != "a":
            continue
        target = safe_same_origin_target(url, item.get("href") or "")
        if item.get("download") or item.get("target") == "_blank" or not target or target in seen:
            continue
        seen.add(target)
        try:
            response = page.request.get(target, timeout=timeout, max_redirects=0)
            location = response.headers.get("location")
            redirect_target = safe_same_origin_target(target, location) if location else None
            route_results.append({"name": item["name"], "href": target,
                "http_status": response.status, "reachable": 200 <= response.status < 400,
                "redirect_location": location, "redirect_same_origin": bool(redirect_target),
                "verification": "same_origin_get_probe_not_click"})
        except Exception as exc:
            route_results.append({"name": item["name"], "href": target,
                "reachable": False, "error_type": type(exc).__name__,
                "verification": "same_origin_get_probe_not_click"})
    # Activate a bounded set of low-risk, same-origin navigation anchors. This
    # exercises the actual browser click path (including JS handlers) without
    # submitting forms or touching external, destructive, purchase, or account actions.
    click_results = []
    click_seen = set()
    for item in inventory:
        name = str(item.get("name") or "")
        raw_href = str(item.get("href") or "")
        target = safe_anchor_click_candidate(item, url)
        if not target or target in click_seen:
            continue
        click_seen.add(target)
        if len(click_results) >= 12:
            break
        attempt_history = []
        expected_parts = urlsplit(target)

        def reached_expected(current_url):
            actual_parts = urlsplit(str(current_url))
            return (actual_parts.scheme in {"http", "https"}
                and actual_parts.netloc.casefold() == expected_parts.netloc.casefold()
                and actual_parts.path.rstrip("/") == expected_parts.path.rstrip("/")
                and actual_parts.query == expected_parts.query)

        final_status = "inconclusive_error"
        final_actual = ""
        final_error = None
        click_position = None
        # Retry only inconclusive click/navigation checks. A completed navigation
        # to a different destination is recorded as a failure and is not repeated.
        for attempt in range(1, 4):
            try:
                # Restore a known page before each attempt so one SPA or navigation
                # cannot contaminate the next control's result.
                page.goto(url, wait_until="domcontentloaded", timeout=timeout)
                anchor_index = page.locator("a").evaluate_all(
                    "(els, href) => els.findIndex(e => e.getAttribute('href') === href)", raw_href)
                if anchor_index < 0:
                    final_status = "inconclusive_error"
                    final_error = {"error_type": "ControlNotFound",
                                   "error": "control_not_found_after_reload"}
                    attempt_history.append({"attempt": attempt, "status": final_status})
                    break
                anchor = page.locator("a").nth(anchor_index)
                # Scroll before hit-testing so off-screen controls do not time out
                # merely because Playwright cannot bring them into the viewport.
                anchor.scroll_into_view_if_needed(timeout=3000)
                page.wait_for_timeout(150)
                click_position = anchor.evaluate("""e => {
                    const r = e.getBoundingClientRect();
                    const points = [
                      [0.50,0.50],[0.25,0.50],[0.75,0.50],
                      [0.50,0.25],[0.50,0.75],[0.15,0.50],[0.85,0.50]
                    ];
                    for (const [px,py] of points) {
                      const x = Math.min(r.width-1, Math.max(1, r.width*px));
                      const y = Math.min(r.height-1, Math.max(1, r.height*py));
                      const hit = document.elementFromPoint(r.left+x, r.top+y);
                      if (hit && (hit === e || e.contains(hit))) return {x,y};
                    }
                    return null;
                }""")
                if not click_position:
                    final_status = "inconclusive_obstructed"
                    final_error = {"error_type": "ObstructedClickPoint",
                                   "error": "no_unobstructed_click_point_after_scroll"}
                    attempt_history.append({"attempt": attempt, "status": final_status,
                                             "reason": final_error["error"]})
                    break
                # Do not let a slow post-click page-load event turn a completed click
                # into a false timeout. Verify the actual same-origin destination URL.
                anchor.click(position=click_position, timeout=8000, no_wait_after=True)
                navigation_wait_timed_out = False
                try:
                    page.wait_for_url(reached_expected, timeout=5000, wait_until="domcontentloaded")
                except Exception as wait_exc:
                    if "timeout" in type(wait_exc).__name__.casefold() or "timeout" in str(wait_exc).casefold():
                        navigation_wait_timed_out = True
                    else:
                        raise
                final_actual = page.url
                if reached_expected(final_actual):
                    final_status = "click_navigation_verified"
                elif not navigation_wait_timed_out and final_actual.rstrip("/") != url.rstrip("/"):
                    final_status = "click_did_not_reach_expected_destination"
                else:
                    final_status = "inconclusive_timeout" if navigation_wait_timed_out else "inconclusive_error"
                attempt_history.append({"attempt": attempt, "status": final_status,
                                         "actual_url": final_actual[:400]})
                if final_status in {"click_navigation_verified", "click_did_not_reach_expected_destination"}:
                    break
            except Exception as exc:
                error_type = type(exc).__name__
                error_text = str(exc)[:180]
                final_status = ("inconclusive_timeout" if "timeout" in error_type.casefold()
                                or "timeout" in error_text.casefold() else "inconclusive_error")
                final_error = {"error_type": error_type, "error": error_text}
                attempt_history.append({"attempt": attempt, "status": final_status,
                                         "error_type": error_type})
                if final_status != "inconclusive_timeout":
                    break
        click_results.append({"name": name, "href": target, "actual_url": final_actual[:400],
            "status": final_status, "attempt_count": len(attempt_history),
            "attempt_history": attempt_history,
            "verification": "browser_anchor_click_same_origin_url_with_bounded_retries",
            **(final_error or {})})
    # Restore the base URL before checking reversible disclosure controls.
    page.goto(url, wait_until="domcontentloaded", timeout=timeout)
    toggles = []
    locators = page.locator('button[aria-expanded][aria-controls], [role="button"][aria-expanded][aria-controls], details > summary, a[href^="#"][data-target], a[href^="#"][aria-controls], a[href^="#"][onclick], a[data-target][onclick], a[data-bs-target][onclick]')
    count = min(locators.count(), 40)
    for index in range(count):
        locator = locators.nth(index)
        try:
            before = locator.get_attribute("aria-expanded")
            tag = locator.evaluate("(e)=>e.tagName.toLowerCase()")
            name = (locator.inner_text() or locator.get_attribute("aria-label") or "").strip()[:100]
            form_owner = locator.evaluate("(e)=>!!e.form")
            button_type = locator.get_attribute("type") or ("submit" if tag == "button" else None)
            controls = (locator.get_attribute("aria-controls") or locator.get_attribute("data-target") or
                        locator.get_attribute("data-bs-target") or locator.get_attribute("href") or "")
            if not safe_disclosure_control(tag, locator.get_attribute("role"), form_owner,
                                           button_type, before, controls, name):
                toggles.append({"name": name, "status": "skipped_unsafe_or_ambiguous"})
                continue
            locator.click(timeout=2500)
            after = locator.get_attribute("aria-expanded")
            if tag == "summary":
                after = locator.evaluate("(e)=>String(!!e.parentElement.open)")
            panel_state = locator.evaluate("""e=>{
              const raw=e.getAttribute('aria-controls')||e.getAttribute('data-target')||
                e.getAttribute('data-bs-target')||(e.getAttribute('href')||'').replace(/^#/,'');
              const id=raw.trim().replace(/^#/,'');
              const p=id?document.getElementById(id):null;
              if(!p)return null;
              const r=p.getBoundingClientRect(),s=getComputedStyle(p);
              return !p.hidden&&s.display!=='none'&&s.visibility!=='hidden'&&
                Number(s.opacity||1)>0&&r.width>0&&r.height>0;
            }""")
            changed = after != before or panel_state is True
            toggles.append({"name": name, "status": "state_changed" if changed else "no_observed_state_change",
                            "before": before, "after": after, "panel_visible_after": panel_state,
                            "restored": False, "control_kind": "legacy_anchor_disclosure" if tag == "a" else "semantic_disclosure"})
            if changed:
                locator.click(timeout=2500)
                restored = locator.get_attribute("aria-expanded")
                if tag == "summary":
                    restored = locator.evaluate("(e)=>String(!!e.parentElement.open)")
                toggles[-1]["restored"] = restored == before or tag == "a"
        except Exception as exc:
            toggles.append({"status": "test_error", "error_type": type(exc).__name__})
    context.close()
    tested_routes = len(route_results)
    successful_routes = sum(1 for x in route_results if x.get("reachable"))
    tested_toggles = sum(1 for x in toggles if x.get("status") in {"state_changed", "no_observed_state_change"})
    return {
        "viewport": {"name": viewport_name, "width": width, "height": height},
        "initial_http_status": initial.status if initial else None,
        "control_inventory_count": len(inventory),
        "same_origin_route_probes": route_results,
        "same_origin_click_tests": click_results,
        "same_origin_click_test_count": len(click_results),
        "same_origin_click_success_count": sum(1 for x in click_results if x.get("status") == "click_navigation_verified"),
        "route_probe_count": tested_routes,
        "route_probe_success_count": successful_routes,
        "disclosure_toggle_tests": toggles,
        "disclosure_toggle_test_count": tested_toggles,
        "controls_activated": tested_toggles > 0 or any(x.get("status") == "click_navigation_verified" for x in click_results),
        "forms_submitted": False,
        "request_failures": failures[:30],
    }


def summarize_functional_interaction_evidence(audit: dict | None) -> dict:
    """Classify only observed interaction outcomes; timeouts remain inconclusive."""
    audit = audit or {}
    outcomes = []
    for view in audit.get("viewports") or []:
        viewport = (view.get("viewport") or {}).get("name", "unknown")
        for item in view.get("same_origin_click_tests") or []:
            status = item.get("status")
            if status == "click_navigation_verified":
                outcome = "verified_success"
            elif status == "click_did_not_reach_expected_destination":
                outcome = "verified_failure"
            elif status == "inconclusive_timeout":
                outcome = "inconclusive_timeout"
            else:
                outcome = "inconclusive"
            outcomes.append({"viewport": viewport, "kind": "anchor_navigation",
                "name": item.get("name"), "target": item.get("href"),
                "observed_status": status, "outcome": outcome,
                "error_type": item.get("error_type")})
        for item in view.get("disclosure_toggle_tests") or []:
            status = item.get("status")
            if status == "state_changed":
                outcome = "verified_success"
            elif status == "no_observed_state_change":
                outcome = "verified_failure"
            elif status == "test_error":
                outcome = "inconclusive_timeout" if "timeout" in str(item.get("error_type", "")).casefold() else "inconclusive"
            else:
                continue
            outcomes.append({"viewport": viewport, "kind": "reversible_disclosure",
                "name": item.get("name"), "observed_status": status, "outcome": outcome,
                "restored": item.get("restored"), "error_type": item.get("error_type")})
    counts = {key: sum(1 for item in outcomes if item["outcome"] == key) for key in (
        "verified_success", "verified_failure", "inconclusive_timeout", "inconclusive")}
    inventory_count = sum(int(view.get("control_inventory_count") or 0) for view in audit.get("viewports") or [])
    return {
        "schema_version": "interaction-outcome-classification-v1",
        "tested_outcome_count": len(outcomes),
        **{f"{key}_count": value for key, value in counts.items()},
        "control_inventory_count": inventory_count,
        "outcomes": outcomes,
        "factor_severity_assigned": False,
        "interpretation": "Verified success means the tested browser action reached its expected state or destination. Verified failure means the tested action did not. Timeout and other test errors are inconclusive, never counted as failures. Untested controls remain unverified."
    }


def validate_interaction_assessment(assessment: dict | None, outcome_classification: dict | None) -> dict:
    """Reject severity claims unsupported by observed success/failure/timeout outcomes."""
    result = dict(assessment or {})
    outcomes = outcome_classification or {}
    choice = str(result.get("choice") or "uncertain").casefold().strip()
    original_choice = choice
    evidence = str(result.get("evidence") or "").strip()
    successes = int(outcomes.get("verified_success_count") or 0)
    failures = int(outcomes.get("verified_failure_count") or 0)
    timeouts = int(outcomes.get("inconclusive_timeout_count") or 0)
    inconclusive = int(outcomes.get("inconclusive_count") or 0)
    tested = int(outcomes.get("tested_outcome_count") or 0)
    controls = int(outcomes.get("control_inventory_count") or 0)
    reason = None
    if controls == 0 and tested == 0:
        choice = "not_applicable"
        reason = "Both viewport inventories contain no relevant controls and no functional action was tested."
    elif tested == 0:
        choice = "uncertain"
        reason = "Relevant controls exist, but no actual interaction outcome was verified."
    elif failures > 0 and choice in {"none", "not_applicable"}:
        choice = "uncertain"
        reason = f"The model returned {original_choice}, but the audit recorded {failures} verified interaction failure(s); a clean or not-applicable result is unsupported."
    elif failures == 0 and (timeouts > 0 or inconclusive > 0):
        choice = "uncertain"
        reason = f"No verified failure was observed, but {timeouts} timeout(s) and {inconclusive} other inconclusive test(s) prevent a clean conclusion."
    elif failures == 0 and successes > 0 and choice in {"minor", "moderate", "severe"}:
        choice = "uncertain"
        reason = "No verified interaction failure supports a non-clean severity; successful tests cannot be converted into a defect."
    elif choice not in {"none", "minor", "moderate", "severe", "uncertain", "not_applicable"}:
        choice = "uncertain"
        reason = "The model returned an unsupported interaction severity label."
    if reason:
        evidence = (evidence + " " + "Evidence guard: " + reason).strip()
    result["choice"] = choice
    result["evidence"] = evidence or "Unverified: no supported interaction assessment evidence was returned."
    result["validation"] = {
        "status": "guarded" if reason else "supported_by_observed_outcomes",
        "verified_success_count": successes,
        "verified_failure_count": failures,
        "inconclusive_timeout_count": timeouts,
        "inconclusive_count": inconclusive,
        "tested_outcome_count": tested,
        "control_inventory_count": controls,
        "reason": reason,
    }
    return result


def run_audit(url: str, timeout: int = 45000) -> dict:
    safe_url = safe_http_url(url)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            views = [_audit_view(browser, "desktop", 1440, 900, safe_url, timeout),
                     _audit_view(browser, "mobile", 390, 844, safe_url, timeout)]
        finally:
            browser.close()
    route_count = sum(x["route_probe_count"] for x in views)
    route_success = sum(x["route_probe_success_count"] for x in views)
    toggle_count = sum(x["disclosure_toggle_test_count"] for x in views)
    skipped = sum(sum(1 for item in x["disclosure_toggle_tests"]
                      if item.get("status") == "skipped_unsafe_or_ambiguous") for x in views)
    outcome_classification = summarize_functional_interaction_evidence({"viewports": views})
    return {
        "schema_version": "safe-functional-interaction-audit-v1",
        "url": safe_url,
        "mode": "desktop_mobile_bounded_same_origin_anchor_clicks_and_reversible_disclosures",
        "actions_performed": ["page load", "same-origin HTTP GET route probes",
                              "bounded same-origin anchor click/navigation checks",
                              "reversible aria-expanded/details disclosure checks"],
        "controls_activated": toggle_count > 0 or any(v.get("same_origin_click_success_count", 0) > 0 for v in views),
        "forms_submitted": False,
        "destructive_actions_attempted": False,
        "viewports": views,
        "outcome_classification": outcome_classification,
        "summary": {
            "same_origin_route_probe_count": route_count,
            "same_origin_route_probe_success_count": route_success,
            "same_origin_route_probe_failure_count": route_count - route_success,
            "disclosure_toggle_test_count": toggle_count,
            "disclosure_toggle_skipped_count": skipped,
            "same_origin_click_test_count": sum(x.get("same_origin_click_test_count", 0) for x in views),
            "same_origin_click_success_count": sum(x.get("same_origin_click_success_count", 0) for x in views),
            "forms_submitted": False,
            "factor_severity_assigned": False,
            "unverified_controls_remain": True,
        },
        "interpretation_limit": "GET route probes verify destination responses, while bounded same-origin anchor click tests verify actual browser navigation for the specific tested links. Reversible disclosure checks verify only tested toggle state. Forms, external links, submit buttons, payments, destructive actions and ambiguous controls are not activated; untested controls remain unverified and this artifact does not assign interaction severity.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run_audit(args.url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": "completed", "summary": result["summary"],
                      "forms_submitted": False, "factor_severity_assigned": False}, indent=2))


if __name__ == "__main__":
    main()
