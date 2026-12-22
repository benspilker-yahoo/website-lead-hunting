"""OCR/DOM/CV rubric v1: text-evidence translation of the shared v25 website factors."""
from __future__ import annotations
import json
from playwright.sync_api import sync_playwright
import nim_visual_cue_calibration_v10 as v10

BASE_FACTOR_SEVERITIES = v10.cue_factor_severities
BASE_MAKE_CUE_PROMPT = v10.make_cue_prompt
CUE_QUESTIONS = {key:list(value) for key,value in v10.CUE_QUESTIONS.items()}
CUE_QUESTIONS.setdefault("readability",[]).extend([
 ("mobile_headline_clipping","Using the structured mobile heading_geometry and OCR/DOM comparison, is a primary heading clipped by its container or viewport? YES only with measured intersection/clipping evidence; cite heading text, viewport, and dimensions. If geometry is absent, NOT_VISIBLE."),
 ("accessibility_widget_obstruction","Does a fixed/floating accessibility widget overlap important text, navigation, or a primary control? YES only when the supplied overlap audit identifies both the widget and covered content with intersecting rectangles. A widget merely present at an edge is NO."),
])
CUE_QUESTIONS.setdefault("layout_mobile",[]).extend([
 ("mobile_headline_clipping_layout","Does measured mobile heading geometry show a primary headline extending outside its clipping container or viewport? Cite exact measured bounds; do not infer from OCR omission alone."),
 ("accessibility_widget_obstruction_layout","Does a floating accessibility widget measurably obstruct important mobile content or controls? Require positive rectangle intersection and identify both elements."),
 ("bootstrap_integrity_failure","Is Bootstrap demonstrably expected by this page and failing to load or initialize? YES only when Bootstrap dependency evidence exists AND a matching resource fails or runtime initialization error is recorded. Absence of Bootstrap by itself is NOT a defect."),
])
# Alias cue IDs to the same factor question inventory so parser/scorer counts them.
def cue_factor_severities(answers):
    return BASE_FACTOR_SEVERITIES(answers)

def make_cue_prompt(business, website, page_flow_context):
    old=v10.CUE_QUESTIONS
    v10.CUE_QUESTIONS=CUE_QUESTIONS
    try:
        prompt=BASE_MAKE_CUE_PROMPT(business,website,page_flow_context)
    finally:
        v10.CUE_QUESTIONS=old
    return prompt + """
OCR/TEXT-ONLY RUBRIC v1 — EVIDENCE TRANSLATION RULES:
You receive no screenshots or image payloads. Do not claim to see photographic subjects or aesthetic details that the measurements cannot establish. You MAY assess measured CSS colors, contrast ratios, typography, spacing, borders, backgrounds, and layout geometry.
Use OCR text, DOM facts, computed styles, measured geometry, resource results, and local CV descriptors.
For every cue return yes/no/not_visible plus a specific evidence note. not_visible means the required evidence is genuinely unavailable; it is not a clean NO. Do not use not_visible when a measured DOM/CV signal can answer the question.
Do not penalize a site for not using Bootstrap. Bootstrap integrity is a failure only when dependency evidence is present and its resource or initialization fails.
Do not infer image quality or hero subject from filenames, alt text, or OCR. Distinguish absence of meaningful hero media from quality of media that exists.
Mobile headline clipping requires measured heading/container/viewport geometry; OCR omission alone is only a candidate clue.
Accessibility obstruction requires intersecting widget and important-content rectangles; a floating widget at the edge is not automatically obstructive.
Assess design freshness using measured typography, navigation styling, component/section treatment, color surfaces, spacing and responsive geometry. A holistic overall-age YES needs two independent structural patterns across two named areas; a NO requires affirmative modern-style evidence. Use not_visible only when measurements are insufficient. Semantic photo subject/relevance and aesthetic judgments that cannot be grounded in measured evidence remain not_visible.
"""
def collect_structural_evidence(url):
    result={"desktop":{},"mobile":{}}
    with sync_playwright() as p:
        browser=p.chromium.launch()
        for name,width,height in (("desktop",1440,900),("mobile",390,844)):
            page=browser.new_page(viewport={"width":width,"height":height})
            failures=[]; console_errors=[]
            page.on("requestfailed",lambda req, bucket=failures: bucket.append({"url":req.url[:300],"failure":str(req.failure)}))
            page.on("console",lambda msg,bucket=console_errors: bucket.append(msg.text[:300]) if msg.type=="error" else None)
            page.on("pageerror",lambda err,bucket=console_errors: bucket.append(str(err)[:300]))
            try:
                response=page.goto(url,wait_until="domcontentloaded",timeout=45000)
                page.wait_for_timeout(1600)
                data=page.evaluate("""() => {
                  const rect=e=>{const r=e.getBoundingClientRect();return {x:Math.round(r.x),y:Math.round(r.y),right:Math.round(r.right),bottom:Math.round(r.bottom),width:Math.round(r.width),height:Math.round(r.height)}};
                  const visible=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity)>0};
                  const headings=[...document.querySelectorAll('h1,h2')].filter(visible).slice(0,20).map(e=>({text:(e.innerText||'').trim().slice(0,180),box:rect(e),overflow:getComputedStyle(e).overflow,whiteSpace:getComputedStyle(e).whiteSpace,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,scrollHeight:e.scrollHeight,clientHeight:e.clientHeight}));
                  const floats=[...document.querySelectorAll('body *')].filter(visible).filter(e=>{const s=getComputedStyle(e);return (s.position==='fixed'||s.position==='sticky')&&((e.id+' '+e.className+' '+e.getAttribute('aria-label')).toLowerCase().match(/access|a11y|widget|assist|recite|userway|equalweb|audioeye|ally/));}).slice(0,20).map(e=>({tag:e.tagName,id:e.id,classes:String(e.className||'').slice(0,120),label:e.getAttribute('aria-label'),box:rect(e),position:getComputedStyle(e).position}));
                  const important=[...document.querySelectorAll('h1,h2,nav a,main a,button,[role=button]')].filter(visible).slice(0,80).map(e=>({tag:e.tagName,text:(e.innerText||e.getAttribute('aria-label')||'').trim().slice(0,100),box:rect(e)}));
                  const scripts=[...document.scripts].map(s=>s.src).filter(Boolean), links=[...document.querySelectorAll('link[rel=stylesheet]')].map(x=>x.href);
                  const bootstrapHints=[...scripts,...links].filter(x=>/bootstrap/i.test(x));
                  const bootstrapMarkup=!!document.querySelector('[data-bs-toggle],[data-toggle],.container,.container-fluid,.row,[class*="col-"]');
                  const overlaps=[];
                  for(const f of floats){for(const e of important){const a=f.box,b=e.box,area=Math.max(0,Math.min(a.right,b.right)-Math.max(a.x,b.x))*Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y));if(area>0)overlaps.push({widget:f,covered:e,intersection_area_px:area});}}
                  return {viewport:{width:innerWidth,height:innerHeight},document:{width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight},headings,floating_accessibility_candidates:floats,important_elements:important,accessibility_overlaps:overlaps,bootstrap_resource_urls:bootstrapHints,bootstrap_markup_hints:bootstrapMarkup,bootstrap_dependency_evidence:bootstrapHints.length>0||bootstrapMarkup,bootstrap_resource_entries:performance.getEntriesByType('resource').filter(x=>/bootstrap/i.test(x.name)).map(x=>({name:x.name,responseStatus:x.responseStatus,duration:Math.round(x.duration)}))};
                }""")
                data["http_status"]=response.status if response else None
                data["failed_requests"]=failures
                data["runtime_errors"]=console_errors[:30]
                result[name]=data
            finally: page.close()
        browser.close()
    for name,data in result.items():
        deps=data.get("bootstrap_dependency_evidence")
        resources=data.get("bootstrap_resource_entries") or []
        failed=[x for x in data.get("failed_requests",[]) if "bootstrap" in x.get("url","").lower()]
        data["bootstrap_integrity_state"]="not_applicable" if not deps else "failed" if failed or any(x.get("responseStatus",0)>=400 for x in resources) else "loaded_or_unconfirmed"
        data["mobile_headline_clipping_candidates"]=[h for h in data.get("headings",[]) if h["box"]["x"]<0 or h["box"]["right"]>data["viewport"]["width"] or h["scrollWidth"]>h["clientWidth"]+2 or h["scrollHeight"]>h["clientHeight"]+2]
    return result
