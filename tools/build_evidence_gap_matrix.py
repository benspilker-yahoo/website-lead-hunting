#!/usr/bin/env python3
"""Build an auditable per-question evidence-gap matrix and safe keyboard audit."""
from __future__ import annotations
import argparse, json, re
from collections import Counter, defaultdict
from pathlib import Path

def read_json(path):
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)

def recommendation(capability, cue_id):
    value = str(capability or "")
    if "interaction" in value:
        return "Add a read-only keyboard/focus and control-semantics audit; never auto-submit or activate destructive controls."
    if "scroll_sequence" in value:
        return "Capture controlled scroll checkpoints and compare sticky/fixed element geometry across the sequence."
    if "contrast" in value or "color_region" in value:
        return "Measure foreground/background colors per rendered text region and retain WCAG contrast ratios with element bounds."
    if "semantic_vision" in value or "image_embeddings" in value:
        return "Run local semantic image analysis; send only caption/embedding-derived text descriptors to NIM, never image bytes."
    if "multi_section" in value:
        return "Aggregate comparable style/layout measurements across top, middle, lower and footer sections."
    if "design_rules" in value or "dom_style" in value:
        return "Calibrate explicit computed-style and component-pattern rules against paired human/vision labels; abstain on weak evidence."
    if "cv" in value or "ocr" in value or "geometry" in value or "alignment" in value:
        return "Add a calibrated local OCR/CV/DOM geometry measurement and test its false-positive boundary."
    return "Review the cue's evidence requirements and document an explicit abstention rule."

def build_matrix(parity, evidence, report):
    questions = parity.get("questions") or []
    views = evidence.get("views") or {}
    dom = evidence.get("browser_dom_ground_truth") or {}
    derived = evidence.get("derived_visual_signals") or {}
    rows = []
    for q in questions:
        cue = q.get("cue_id")
        capability = q.get("evidence_capability")
        answers = q.get("candidate_answers") or []
        ev = q.get("candidate_evidence") or []
        rows.append({
            "factor_group": q.get("factor_group"),
            "cue_id": cue,
            "candidate_status": q.get("status"),
            "candidate_majority": q.get("candidate_majority"),
            "candidate_replicates_answered": sum(bool(str(x or "").strip()) for x in answers),
            "candidate_evidence_present": sum(bool(str(x or "").strip()) for x in ev),
            "evidence_capability": capability,
            "evidence_coverage_is_not_validation": True,
            "available_capture_views": sorted(views),
            "desktop_dom_available": bool(dom.get("desktop")),
            "mobile_dom_available": bool(dom.get("mobile")),
            "relevant_derived_signals": [key for key in derived if any(token in (cue or "") for token in
                ("hero", "image", "design", "mobile", "contrast", "readability", "blur"))],
            "gap_recommendation": recommendation(capability, cue),
            "reference_status": "awaiting_reference" if not q.get("reference_answers") else "reference_present",
        })
    capability_counts = Counter(str(x.get("evidence_capability") or "unspecified") for x in rows)
    factor_counts = Counter(str(x.get("factor_group") or "unspecified") for x in rows)
    return {
        "schema_version": "website-evidence-gap-matrix-v1",
        "site": report.get("site"),
        "website": report.get("website"),
        "generated_from": ["question-parity.json", "evidence-full.json", "report.json"],
        "question_count": len(rows),
        "candidate_answer_coverage_percent": parity.get("candidate_answer_coverage_percent"),
        "reference_comparison_status": parity.get("comparison_status"),
        "reference_compared_question_count": parity.get("compared_question_count", 0),
        "capability_counts": dict(capability_counts),
        "factor_question_counts": dict(factor_counts),
        "important_caveat": "A generated candidate answer or non-empty evidence note is not proof that the underlying visual question was meaningfully observable. Treat partial and vision-dependent cues as gaps until measured or paired against a reference.",
        "questions": rows,
    }

def interaction_audit(url, timeout=45000):
    from playwright.sync_api import sync_playwright
    from nine_site_twelve_view_adapter import safe_http_url
    safe_url = safe_http_url(url)
    result = {"schema_version": "read-only-browser-interaction-audit-v1", "url": safe_url,
              "mode": "non_activating_keyboard_and_semantics", "actions_performed": ["page load", "Tab key focus traversal"],
              "controls_activated": False, "forms_submitted": False}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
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
        failures = []
        page.on("requestfailed", lambda req: failures.append({"url": req.url[:240], "failure": str(req.failure)[:160]}))
        response = page.goto(safe_url, wait_until="domcontentloaded", timeout=timeout)
        page.wait_for_timeout(1200)
        controls = page.evaluate("""() => {
          const visible = e => { const s=getComputedStyle(e),r=e.getBoundingClientRect(); return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity)>0; };
          const name = e => (e.getAttribute('aria-label') || e.getAttribute('title') || e.innerText || e.value || '').trim().replace(/\\s+/g,' ').slice(0,120);
          return [...document.querySelectorAll('a,button,input,select,textarea,[role="button"],[role="link"],[tabindex]')]
            .filter(visible).slice(0,250).map(e => {
              const s=getComputedStyle(e), r=e.getBoundingClientRect(), tag=e.tagName.toLowerCase();
              const href=e.getAttribute('href');
              return {tag,role:e.getAttribute('role'),name:name(e),href:href,href_state:tag==='a'?(href===null?'missing':href.trim()===''?'empty':/^javascript:/i.test(href)?'javascript':'present'):'not_link',
                disabled:!!e.disabled,tabindex:e.tabIndex,focusable:e.tabIndex>=0,
                target_size_px:[Math.round(r.width),Math.round(r.height)],
                has_click_handler:!!(e.onclick || e.getAttribute('onclick')),
                form_owner:!!e.form,button_type:tag==='button'?(e.getAttribute('type')||'submit'):'not_button',
                accessible_name_present:!!name(e),position:s.position};
            });
        }""")
        focused = []
        page.keyboard.press("Tab")
        for _ in range(40):
            focused.append(page.evaluate("""() => { const e=document.activeElement; if(!e || e===document.body) return null;
              const r=e.getBoundingClientRect(); return {tag:e.tagName.toLowerCase(),name:(e.getAttribute('aria-label')||e.innerText||e.value||'').trim().replace(/\\s+/g,' ').slice(0,100),
                href:e.getAttribute('href'),tabindex:e.tabIndex,visible:r.width>0&&r.height>0}; }"""))
            page.keyboard.press("Tab")
        browser.close()
    named = [x for x in controls if x["focusable"]]
    result.update({"http_status": response.status if response else None, "visible_control_count": len(controls),
        "focusable_control_count": len(named), "controls": controls,
        "keyboard_focus_sequence": [x for x in focused if x],
        "unnamed_focusable_control_count": sum(1 for x in named if not x["accessible_name_present"]),
        "empty_or_javascript_link_count": sum(1 for x in controls if x["href_state"] in {"empty","javascript"}),
        "disabled_focusable_control_count": sum(1 for x in named if x["disabled"]),
        "request_failures": failures[:30],
        "interpretation_limit": "This is a non-activating keyboard and semantics audit. It does not prove that links reach intended destinations or that application actions work. No button, link, menu, form, purchase, or destructive control is activated."})
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--artifact-dir",type=Path,required=True)
    p.add_argument("--url",default="")
    args=p.parse_args()
    root=args.artifact_dir
    parity=read_json(root/"question-parity.json")
    evidence=read_json(root/"evidence-full.json")
    report=read_json(root/"report.json")
    matrix=build_matrix(parity,evidence,report)
    (root/"evidence-gap-matrix.json").write_text(json.dumps(matrix,indent=2,ensure_ascii=False)+chr(10),encoding="utf-8")
    summary_path = root/"summary.md"
    if summary_path.is_file():
        summary = summary_path.read_text(encoding="utf-8")
        summary = summary.replace("- Historical image-based score: **100 / 100 / 100**",
            "- Historical image-based score: **Unavailable; no paired reference report supplied**")
        summary_path.write_text(summary, encoding="utf-8")
    if args.url:
        audit=interaction_audit(args.url)
        (root/"interaction-audit.json").write_text(json.dumps(audit,indent=2,ensure_ascii=False)+chr(10),encoding="utf-8")
    print(json.dumps({"question_count":matrix["question_count"],"capability_counts":matrix["capability_counts"],
        "reference_status":matrix["reference_comparison_status"],"interaction_audit_written":bool(args.url)},indent=2))

if __name__ == "__main__":
    main()
