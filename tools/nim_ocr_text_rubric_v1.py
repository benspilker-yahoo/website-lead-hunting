"""OCR/DOM/CV rubric v1: text-evidence translation of the shared v25 website factors."""
from __future__ import annotations
import json
from playwright.sync_api import sync_playwright
from mobile_emulation import mobile_context_options, mobile_emulation_metadata
from nine_site_twelve_view_adapter import safe_http_url
import nim_visual_cue_calibration_v10 as v10
from readability_severity import READABILITY_CUES, classify_readability_severity

BASE_FACTOR_SEVERITIES = v10.cue_factor_severities
BASE_MAKE_CUE_PROMPT = v10.make_cue_prompt
CUE_QUESTIONS = {key:list(value) for key,value in v10.CUE_QUESTIONS.items()}
CUE_QUESTIONS.setdefault("readability",[]).extend([
 ("mobile_headline_clipping","Using the structured mobile heading_geometry and OCR/DOM comparison, is a primary heading clipped by its container or viewport? YES only with measured intersection/clipping evidence; cite heading text, viewport, and dimensions. If geometry is absent, NOT_VISIBLE."),
 ("accessibility_widget_obstruction","Does a fixed/floating accessibility widget overlap important text, navigation, or a primary control? YES only when the supplied overlap audit identifies both the widget and covered content with intersecting rectangles. A widget merely present at an edge is NO."),
 ("primary_content_substantially_unreadable","Is primary content (the main heading, key service descriptions, primary navigation, or primary contact/action information) so difficult to read that users cannot reliably understand or use the page? YES only for substantial impairment, not an isolated footer link or one contrast-threshold failure. Evidence note must use exact tags: `Primary content: <named area>. Impact: <what users cannot understand or do>`."),
 ("prominent_content_readability_problem","Does a readability defect materially affect important content in a prominent area (hero, primary navigation, service information, or main contact/action area), beyond a localized footer/utility issue? Cite the exact content and view."),
])
CUE_QUESTIONS.setdefault("hero_imagery",[]).extend([
 ("hero_business_relevance_mismatch","Use hero_imagery.by_viewport desktop/mobile local captions and the named business/service context. Is the actual described hero subject clearly unrelated to the business? YES only for a clear subject mismatch. If captions describe a patio, pool, hardscape, stonework, or landscaping for a hardscape/stonework contractor, that is relevant evidence, not a mismatch. A generic mobile caption does not contradict a specific desktop caption by itself. Do not use filename/alt text. Cite the exact caption and context. If all captions are vague or contradictory, NOT_VISIBLE."),
 ("hero_composition_fragmented","Use the desktop whole/left/right panel captions. YES only if the panels explicitly describe distinct, weakly related subjects or competing visual messages. Repeated or complementary descriptions of a patio, pool, home, and hardscape are not fragmentation. Mobile/desktop caption differences alone are not fragmentation. Cite both panel captions; if panel captions are unavailable or too vague, NOT_VISIBLE."),
 ("hero_embedded_text_dominant","Use hero OCR text and word_box_area_percent for each viewport. YES only when legible text is substantial and demonstrably obscures the photographic subject; a short slogan, logo, or small label is NO. Cite the exact OCR text and measured coverage. If OCR is noisy/unreadable, NOT_VISIBLE.")
])
CUE_QUESTIONS["image_quality"] = [
 ("blurry_images", "Use factor_evidence_bridge.image_quality.content_asset_evidence and rendered_regions. YES only when multiple eligible content photos have corroborated low-sharpness evidence (a relative outlier plus visible-region measurement or repeated outliers); one Laplacian proxy alone is insufficient. NO only when the eligible photo set is observable and no material blur/upscale defect is measured. Otherwise NOT_VISIBLE. Cite asset IDs, natural/rendered dimensions, and exact technical flags."),
 ("inconsistent_imagery", "Compare captions and technical evidence for eligible content photos only. YES only for a repeated, materially trust-reducing inconsistency supported by explicit captions or repeated technical defects; ordinary subject/style variety is not inconsistent quality. Do not count logos, icons, badges, or utility images. Cite at least two asset IDs and the distinct evidence. Otherwise NOT_VISIBLE."),
 ("blank_logo_content_placeholders", "Use the captured views and DOM/image inventory. YES only when a prominent logo/content grid visibly contains empty placeholder slots among populated items. Do not infer from missing asset retrieval or filename. Cite the view and section; otherwise NOT_VISIBLE if not inspectable."),
 ("large_blank_placeholder_module", "Use the captured views and measured image regions. YES only for a visibly empty/unloaded media module interrupting content, not ordinary whitespace or an uncaptured region. Cite view and measured region; otherwise NOT_VISIBLE if not inspectable."),
 ("dominant_blank_hero_placeholder", "Use desktop_top/mobile_top hero presence, source load state, rendered area and local crop evidence. YES only for a large visibly blank/failed media area where a hero should render. A loaded textured CSS background is not a placeholder. Cite viewport and area; otherwise NOT_VISIBLE if not inspectable.")
]

CUE_QUESTIONS["design_freshness_modern_evidence"] = [
 ("modern_hierarchy_coherent", "Is there affirmative evidence of a coherent visual hierarchy across at least two named content areas? YES only when the supplied heading/body scale, spacing, and section geometry support it. Evidence note must use `Area: <named area>; Measurement: <exact supplied fields and values>`."),
 ("modern_typography_coherent", "Is typography demonstrably coherent and readable across headings and body text? Use supplied font family, size, weight, line-height, letter-spacing, and heading/body ratios. Do not equate a particular font family or serif/sans-serif choice with modernity. Cite exact measurements and area."),
 ("modern_component_system_consistent", "Do repeated buttons, links, cards, navigation, or section components show a consistent, intentional visual system? Compare repeated computed background, border, radius, shadow, padding, and spacing signatures. Cite at least two component instances and their areas."),
 ("modern_layout_responsive", "Does measured desktop/mobile geometry show an intentional responsive composition, with content fitting and adapting rather than merely shrinking or overflowing? Cite desktop and mobile widths, layout measurements, and named areas."),
 ("modern_color_system_coherent", "Do measured foreground, background, and border colors form a coherent, consistently applied palette with usable text contrast? Cite the computed color distribution and named areas; do not judge a single color preference."),
 ("modern_presentation_coherent", "Do section composition, image placement, spacing, and content grouping show a coherent presentation across multiple named areas? Use only supplied geometry and style evidence; cite the specific sections and measurements.")
]
CUE_QUESTIONS.setdefault("layout_mobile",[]).extend([
 ("mobile_headline_clipping_layout","Does measured mobile heading geometry show a primary headline extending outside its clipping container or viewport? Cite exact measured bounds; do not infer from OCR omission alone."),
 ("accessibility_widget_obstruction_layout","Does a floating accessibility widget measurably obstruct important mobile content or controls? Require positive rectangle intersection and identify both elements."),
 ("bootstrap_integrity_failure","Is Bootstrap demonstrably expected by this page and failing to load or initialize? YES only when Bootstrap dependency evidence exists AND a matching resource fails or runtime initialization error is recorded. Absence of Bootstrap by itself is NOT a defect."),
])
# Alias cue IDs to the same factor question inventory so parser/scorer counts them.
def cue_factor_severities(answers):
    factors,desktop,mobile=BASE_FACTOR_SEVERITIES(answers)
    factors["readability"]=classify_readability_severity(answers)
    hero_ids=[cue_id for cue_id,_ in CUE_QUESTIONS["hero_imagery"]]
    yes_count=sum(1 for cue_id in hero_ids if str(answers.get(cue_id,"no")).strip().lower()=="yes")
    moderate_ids={"no_hero_image","hero_promo_overlay","dated_nav_buttons","image_text_obstruction","hero_business_relevance_mismatch"}
    if yes_count>=3:
        hero_severity="severe"
    elif yes_count>=2 or any(answers.get(cue_id)=="yes" for cue_id in moderate_ids):
        hero_severity="moderate"
    elif yes_count==1:
        hero_severity="minor"
    else:
        hero_severity="none"
    factors["hero_imagery"]=hero_severity
    return factors,desktop,mobile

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
Do not infer hero subject or business relevance from filenames or alt text alone. The packet includes local BLIP image-to-text captions for the whole hero and, for wide banners, overlapping left/right panels. Use these captions with business context and local OCR/geometry to assess subject relevance and composition; captions are fallible, so use not_visible if they are vague or contradictory. Distinguish absence of hero media from the quality or relevance of media that exists. Generic stock-photo provenance is not observable from captions, OCR, or DOM alone; set generic_stock_photo to not_visible unless independent source/provenance or human-reference evidence is supplied. Raw screenshots and image bytes are never sent to NIM.
Mobile headline clipping requires measured heading/container/viewport geometry; OCR omission alone is only a candidate clue.
Accessibility obstruction requires intersecting widget and important-content rectangles; a floating widget at the edge is not automatically obstructive.
READABILITY SEVERITY CALIBRATION: An isolated contrast or small-text defect in a footer, legal link, or utility area is MINOR, even if a numeric contrast threshold is missed. MODERATE requires an explicitly supported material problem in one prominent section or recurrence across at least two distinct prominent sections. SEVERE requires the main heading, primary navigation, key service information, or primary contact/action content to be substantially unreadable or unusable. Do not count two descriptions of the same footer defect as recurrence. For a prominent-section finding, use the exact evidence tag `Affected section: <hero|primary_navigation|services|main_content|main_contact|primary_contact|primary_action>; Impact: <material reading problem>`. For recurrence, use `Affected sections: <section 1>; <section 2>; Impact: <repeated problem>`. For severe, use `Primary content: <named area>. Impact: <what users cannot understand or do>`. Footer/legal/utility are not prominent sections; desktop/mobile crops of the same footer are one section. If scope is unclear, use not_visible rather than escalating severity.
DESIGN FRESHNESS ASSESSMENT: Evaluate six independent dimensions from the supplied design_freshness_evidence.measured_style_profile and named observations: (1) visual hierarchy/composition, (2) typography, (3) component consistency, (4) layout conventions and responsive geometry, (5) color/surface consistency, and (6) contemporary presentation patterns. For each yes/no/not_visible decision, cite the exact viewport, page area, and measured properties (for example fontFamily/fontSize/fontWeight/lineHeight, borderRadius/boxShadow/padding, display/gap/width/overflow, or computed color/backgroundImage). Do not treat a serif font, plain links, low CSS diversity, gradients, grid/flex use, or a single color as inherently dated. A dated finding must describe a concrete pattern that materially weakens the presentation in context. A holistic overall-age YES requires at least two independent patterns in two named areas, not two measurements of the same pattern. A NO requires at least three affirmative modern-evidence cues from distinct dimensions, supported by measurements across at least two named areas; absence of dated cues is not enough. Evaluate the six `design_freshness_modern_evidence` cues separately from dated-design cues. For each modern YES, include an evidence note with `Area:` and `Measurement:` tags and quote exact packet measurements. If a dimension lacks measurements, mark it not_visible. The collector is descriptive, not a freshness verdict. Semantic photo subject/relevance may be assessed from local image captions and panel comparisons, but not filenames or alt text alone.

FACTOR EVIDENCE HANDOFF — HERO / IMAGE QUALITY:
The packet contains factor_evidence_bridge, image_evidence_review, hero_visual_evidence, and factor_review_packet. Read those structured fields directly; do not substitute generic statements about missing visual access. For hero_imagery, make separate decisions for presence, business relevance, panel composition, and embedded text. If a specific caption answers a cue, decide YES or NO with that caption; reserve NOT_VISIBLE for genuinely vague, absent, or contradictory evidence. Do not treat caption-model wording differences across viewports as a defect by themselves.
For image_quality, evaluate eligible content assets only. Use the per-asset evidence_readiness, semantic_caption, natural/rendered dimensions, upscale ratios, technical_review_flags, and corresponding rendered-region CV measurements. A complete technical inventory is affirmative evidence that those technical properties were inspected; it is not proof of aesthetic quality. Technical flags may support a technical defect only when corroborated by relevant rendered-region evidence or repeated affected assets. A missing aesthetic assessment must remain NOT_VISIBLE for aesthetic claims, not be converted to NO. Explicitly distinguish (a) technical rendering quality, (b) semantic subject/relevance, and (c) aesthetic quality. Never treat logos, icons, or utility assets as content photography. Do not invent an overall quality judgment from brightness, saturation, edge density, or a single sharpness proxy.
For interactions, distinguish verified click success, verified click failure, and inconclusive outcomes. Route GET probes are not click evidence. A successful sample does not establish that untested controls work; timeouts and obstructed click points remain inconclusive.
"""

def collect_structural_evidence(url):
    result={"desktop":{},"mobile":{}}
    with sync_playwright() as p:
        browser=p.chromium.launch()
        for name,width,height in (("desktop",1440,1000),("mobile",390,844)):
            if name == "mobile":
                context_options = mobile_context_options(browser.version, ignore_https_errors=False)
                emulation_profile = mobile_emulation_metadata(browser.version)
            else:
                context_options = {
                    "viewport": {"width": width, "height": height},
                    "ignore_https_errors": False,
                }
                emulation_profile = {
                    "device": "desktop", "viewport": {"width": width, "height": height},
                    "mobile_form_factor": False, "touch_emulation": False,
                    "device_scale_factor": 1, "forced_viewport_meta": False,
                }
            context=browser.new_context(**context_options)
            page=context.new_page()
            # Apply the same public-host/redirect policy to this supplementary DOM pass.
            def guard_request(route):
                request_url=route.request.url
                if request_url.startswith(("http://","https://")):
                    try:
                        safe_http_url(request_url)
                        route.continue_()
                    except Exception:
                        route.abort("blockedbyclient")
                else:
                    route.continue_()
            page.route("**/*",guard_request)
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
                  return {viewport:{width:innerWidth,height:innerHeight},screen:{width:screen.width,height:screen.height},visual_viewport:window.visualViewport?{width:visualViewport.width,height:visualViewport.height,scale:visualViewport.scale}:null,device_pixel_ratio:devicePixelRatio,user_agent:navigator.userAgent,viewport_meta:document.querySelector('meta[name="viewport"]')?.content||null,document:{width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight},headings,floating_accessibility_candidates:floats,important_elements:important,accessibility_overlaps:overlaps,bootstrap_resource_urls:bootstrapHints,bootstrap_markup_hints:bootstrapMarkup,bootstrap_dependency_evidence:bootstrapHints.length>0||bootstrapMarkup,bootstrap_resource_entries:performance.getEntriesByType('resource').filter(x=>/bootstrap/i.test(x.name)).map(x=>({name:x.name,responseStatus:x.responseStatus,duration:Math.round(x.duration)}))};
                }""")
                data["http_status"]=response.status if response else None
                data["failed_requests"]=failures
                data["runtime_errors"]=console_errors[:30]
                data["emulation_profile"]=emulation_profile
                result[name]=data
            finally:
                page.close()
                context.close()
        browser.close()
    for name,data in result.items():
        deps=data.get("bootstrap_dependency_evidence")
        resources=data.get("bootstrap_resource_entries") or []
        failed=[x for x in data.get("failed_requests",[]) if "bootstrap" in x.get("url","").lower()]
        data["bootstrap_integrity_state"]="not_applicable" if not deps else "failed" if failed or any(x.get("responseStatus",0)>=400 for x in resources) else "loaded_or_unconfirmed"
        data["mobile_headline_clipping_candidates"]=[h for h in data.get("headings",[]) if h["box"]["x"]<0 or h["box"]["right"]>data["viewport"]["width"] or h["scrollWidth"]>h["clientWidth"]+2 or h["scrollHeight"]>h["clientHeight"]+2]
    return result
