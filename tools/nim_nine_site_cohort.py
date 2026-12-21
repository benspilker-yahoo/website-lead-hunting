#!/usr/bin/env python3
"""Production-aligned OCR/tool-calling benchmark over the fixed nine-site cohort."""
import io, json, os, time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import cv2
import numpy as np
import pytesseract
from PIL import Image
from pytesseract import Output

ROOT=Path("cohort-artifact"); SHOTS=ROOT/"screenshots"; OUT=Path("nim-nine-site-artifacts")
API="https://integrate.api.nvidia.com/v1/chat/completions"
MODEL="nvidia/nemotron-3.5-super-vl-120b-a12b"
IDS=[f"site_{i}" for i in range(1,10)]
SOURCE_RUN=50563107733
SOURCE_ARTIFACT=17342678954
SOURCE_NAME="lead-hunt-chatgpt-chunk-trial-20261219-nine-site-r1-50563107733"

def compact_dom(row):
    flow={}
    for mode in ("desktop","mobile"):
        p=(row.get("visual_page_flow") or {}).get(mode) or {}
        def img(x):
            x=x or {}
            return {k:x.get(k) for k in ("document_y","x","width","height","type","alt","frame_loaded","viewport_transitions") if k in x}
        hero=p.get("hero_media") or {}
        flow[mode]={
            "viewport":p.get("viewport"),"meaningful_image_count":p.get("meaningful_image_count"),
            "first_content_image":img(p.get("first_content_image")),
            "content_images":[img(x) for x in (p.get("content_images") or [])[:10]],
            "first_contact_form":p.get("first_contact_form"),
            "hero_media":{"status":hero.get("status"),"prominent_media_count":hero.get("prominent_media_count"),
                "media_candidates":[{k:x.get(k) for k in ("type","document_y","x","width","height","viewport_area_percent","loaded","video_present") if k in x}
                                    for x in (hero.get("media_candidates") or [])[:3]]},
            "buttons":[{k:x.get(k) for k in ("text","document_y","x","width","height") if k in x}
                       for x in (p.get("buttons") or [])[:10]]
        }
    c=row.get("site_checks") or {}
    nav=c.get("responsive_navigation_audit") or {}; broken=c.get("broken_images") or {}
    links=c.get("broken_links_and_interactions") or {}; form=c.get("contact_form_privacy") or {}
    copyright=c.get("copyright_footer_signal") or {}; resources=c.get("http_links_and_resources") or {}
    freshness=c.get("content_freshness") or {}; blog=c.get("latest_blog_post") or {}
    return {
      "source":"pre-existing Playwright/browser audit in the cohort ledger",
      "visual_page_flow":flow,
      "responsive_navigation_audit":{
        "status":nav.get("status"),"method":nav.get("method"),"viewports_tested":nav.get("viewports_tested"),
        "viewports":[{k:v.get(k) for k in ("viewport_width","document_width","navigation_link_count","overlap_pairs") if k in v}
                     for v in (nav.get("viewports") or [])],
        "confirmed_overlap_count":nav.get("confirmed_overlap_count"),"findings":nav.get("findings"),
        "scope_note":nav.get("scope_note")},
      "broken_images":{"status":broken.get("status"),"failed_image_count":broken.get("failed_image_count"),
        "reported_failed_image_count":broken.get("reported_failed_image_count"),
        "unresolved_image_count":broken.get("unresolved_image_count"),"lazy_loading":broken.get("lazy_loading"),
        "images":[{k:v.get(k) for k in ("alt","visible","failed","result","rendered_width","rendered_height") if k in v}
                  for v in (broken.get("images") or [])[:10] if isinstance(v,dict)]},
      "links_and_interactions":{"status":links.get("status"),"internal_links_checked":links.get("internal_links_checked"),
        "broken_internal_links":(links.get("broken_internal_links") or [])[:6],
        "broken_same_page_anchors":(links.get("broken_same_page_anchors") or [])[:6],
        "interactions":links.get("interactions")},
      "contact_form_privacy":{k:form.get(k) for k in ("status","form_detected","form_count","privacy_policy_link_found") if k in form},
      "copyright_footer":{k:copyright.get(k) for k in ("status","displayed_years","older_years","stale_copyright_points") if k in copyright},
      "http_resources":{k:resources.get(k) for k in ("status","http_link_count","insecure_resource_count") if k in resources},
      "content_freshness":{k:freshness.get(k) for k in ("status","latest_observed_content_date","age_band","confidence","note") if k in freshness},
      "latest_blog_post":{k:blog.get(k) for k in ("status","latest_date","age_band","note") if k in blog},
      "limits_note":"Not a complete DOM snapshot. CSS background-image URLs/boxes, complete computed CSS, and all headings/navigation/link/layout boxes were not retained. Missing fields are unavailable, not absent."
    }

def analyze_image(path,mode):
    with Image.open(path) as src:
        im=src.convert("RGB"); original=list(im.size)
        im.thumbnail((1100,7600) if mode=="desktop" else (500,9000),Image.Resampling.LANCZOS)
        w,h=im.size; arr=np.asarray(im); bgr=cv2.cvtColor(arr,cv2.COLOR_RGB2BGR)
        gray=cv2.cvtColor(bgr,cv2.COLOR_BGR2GRAY); hsv=cv2.cvtColor(bgr,cv2.COLOR_BGR2HSV)
        edges=cv2.Canny(gray,70,150)
        d=pytesseract.image_to_data(im,output_type=Output.DICT,config="--psm 11")
        words=[]
        for i,t in enumerate(d.get("text",[])):
            t=t.strip()
            try: conf=float(d["conf"][i])
            except (ValueError,TypeError): conf=-1
            if t and conf>=30:
                x,y,bw,bh=[int(d[k][i]) for k in ("left","top","width","height")]
                words.append({"text":t,"confidence":round(conf,1),
                    "box_normalized":[round(x/w,3),round(y/h,3),round(bw/w,3),round(bh/h,3)],
                    "height_px":bh})
        lines=[]
        for z in sorted(words,key=lambda a:(round(a["box_normalized"][1]*h/18),a["box_normalized"][0])):
            y=z["box_normalized"][1]*h
            line=next((q for q in lines if abs(q["y"]-y)<18),None)
            if line is None: line={"y":y,"words":[]}; lines.append(line)
            line["words"].append(z["text"])
        colors=Counter(im.resize((100,max(1,int(100*h/w)))).quantize(colors=6).convert("RGB").getdata())
        bands=[]
        for j in range(10):
            y0,y1=j*h//10,(j+1)*h//10
            bands.append({"band":j,"edge_density":round(float(np.mean(edges[y0:y1]>0)),4),
                "brightness":round(float(np.mean(hsv[y0:y1,:,2])),1),"saturation":round(float(np.mean(hsv[y0:y1,:,1])),1)})
        grid=[]
        for gy in range(4):
            for gx in range(3):
                x0,x1=gx*w//3,(gx+1)*w//3; y0,y1=gy*h//4,(gy+1)*h//4
                grid.append({"cell":[gy,gx],"edge_density":round(float(np.mean(edges[y0:y1,x0:x1]>0)),4),
                    "brightness":round(float(np.mean(hsv[y0:y1,x0:x1,2])),1),
                    "saturation":round(float(np.mean(hsv[y0:y1,x0:x1,1])),1)})
        heights=[x["height_px"] for x in words]
        return {"mode":mode,"original_dimensions_px":original,"analyzed_dimensions_px":[w,h],
            "ocr_lines":[" ".join(x["words"]) for x in sorted(lines,key=lambda x:x["y"])[:60]],
            "ocr_word_count":len(words),"ocr_text_geometry_sample":words[:45],
            "text_height_median_px":round(float(np.median(heights)),1) if heights else 0,
            "text_height_max_px":max(heights) if heights else 0,
            "dominant_colors":[{"rgb":list(c),"share":round(n/sum(colors.values()),3)} for c,n in colors.most_common(5)],
            "overall_edge_density":round(float(np.mean(edges>0)),4),"vertical_bands":bands,"spatial_grid_4x3":grid,
            "limitations":"OCR may misread text. Color/edge metrics indicate visual density and layout only; they do not identify photo subjects."}

def post(payload,key):
    req=Request(API,data=json.dumps(payload).encode(),headers={"Authorization":"Bearer "+key,
      "Content-Type":"application/json","Accept":"application/json"},method="POST")
    with urlopen(req,timeout=300) as r: return r.status,json.loads(r.read().decode("utf-8",errors="replace"))

def call(payload,key):
    for attempt in range(4):
        try: return post(payload,key)
        except (HTTPError,URLError,TimeoutError,ConnectionError) as e:
            code=getattr(e,"code",None)
            if code not in (None,429,500,502,503,504) or attempt==3: raise
            try: wait=int(e.headers.get("Retry-After","0"))
            except Exception: wait=0
            time.sleep(max(wait,min(8*(2**attempt),32)))

def main():
    ledger_path=ROOT/"CANDIDATE_LEDGER.jsonl"; manifest_path=ROOT/"RUN_MANIFEST.json"
    if not ledger_path.is_file() or not manifest_path.is_file(): raise SystemExit("Cohort artifact is incomplete")
    manifest=json.loads(manifest_path.read_text())
    rows=[json.loads(x) for x in ledger_path.read_text().splitlines() if x.strip()]
    if manifest.get("target_count")!=9 or len(rows)!=9: raise SystemExit("Expected exact nine-site source cohort")
    site_meta={}; evidence={}; human={}
    for i,row in enumerate(rows,1):
        sid=f"site_{i}"; paths={}
        for mode in ("desktop","mobile"):
            name=Path(row["screenshots"][mode]["path"]).name; paths[mode]=SHOTS/name
            if not paths[mode].is_file(): raise SystemExit(f"Missing {mode} screenshot for {sid}")
        site_meta[sid]={"business_name":row.get("business_name"),"domain":row.get("domain"),
            "website":row.get("final_url") or row.get("canonical_url"),"site_title":row.get("site_title"),
            "category":row.get("category"),"desktop_screenshot":paths["desktop"].name,
            "mobile_screenshot":paths["mobile"].name}
        evidence[sid]={"desktop":analyze_image(paths["desktop"],"desktop"),
            "mobile":analyze_image(paths["mobile"],"mobile"),"browser_dom_ground_truth":compact_dom(row)}
        h=row.get("human_review") or {}
        human[sid]={"business_name":site_meta[sid]["business_name"],"stored_decision":h.get("decision"),
            "basis":h.get("basis"),"note":"Post-hoc only; never sent to NIM."}

    tool={"type":"function","function":{"name":"analyze_cohort_site_screenshots",
      "description":"Call separately for site_1 through site_9. Returns OCR and local image-layout measurements for both existing screenshots plus recorded browser/DOM ground truth. Human labels are excluded.",
      "parameters":{"type":"object","properties":{"site_id":{"type":"string","enum":IDS}},
      "required":["site_id"],"additionalProperties":False}}}
    prompt="""You are evaluating nine REAL small-business websites from one existing cohort. These are distinct businesses, NOT competing design candidates for the same business. You MUST call analyze_cohort_site_screenshots separately for site_1 through site_9 and inspect all nine before reporting. Each handle returns the exact existing desktop/mobile screenshot analysis and source-recorded browser/DOM evidence. Do not substitute another site, browse, or infer unseen pages.

Use OCR, computer-vision metrics AND the available browser/DOM ground truth. Available recorded facts can include image elements, alt text, rendered dimensions and document positions, loaded state, viewport transitions, first-contact-form position, button geometry, responsive-navigation hitbox audit, link/resource checks, broken-image audit, and bounded interaction checks. This is NOT a complete DOM snapshot: CSS background-image URLs and boxes, complete computed CSS, and all headings/navigation/link/layout boxes were not retained. Treat missing fields as unavailable, not absent or clean. Separate measured facts from interpretation and cite the evidence source/view.

Use this same seven-dimension rubric for every site:
1. Visual hierarchy/readability
2. Layout/spacing
3. Brand fit/trust
4. Photography placement
5. Clarity of calls to action/conversion path
6. Responsive behavior evidenced by CSS/DOM and desktop/mobile captures
7. Accessibility/basic structure

Give each site a 1-10 score for EACH dimension (1 very weak, 10 excellent) and an overall score equal to the arithmetic mean of the seven dimensions. Do not substitute broad service clarity or other dimensions, add lead-quality criteria, or score commercial value. Scores describe the visible website experience only.

For every site state strongest design decisions, three highest-impact improvements in priority order, and factual issues visible in available browser/DOM evidence. Distinguish measured facts from interpretation and classify each material factual finding CONFIRMED, CONTRADICTED, or UNCERTAIN against recorded browser/DOM evidence. If OCR and DOM disagree, explain the conflict and prefer the direct source appropriate to the claim. OCR can misread text; pixel metrics cannot identify photo subjects. Do not infer photo subjects from edge/color metrics alone; images may be CSS backgrounds or have no alt text. Do not claim missing imagery from sparse OCR, blank space, filenames, or pixel metrics. Do not claim phone-number mismatch from partial OCR fragments without corroboration. Unavailable DOM fields do not prove a feature is absent.

Review each business independently; do not rank businesses against each other because industries, brand needs, and conversion goals differ. End with a comparative table containing all seven dimension scores and overall score for every site (no rank column), then cross-cohort patterns: recurring strengths, recurring weaknesses, and reusable small-business design lessons. Be candid and mark insufficient evidence. Stored human-review labels are blinded reference data and are NOT supplied to you."""
    key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()
    if not key: raise SystemExit("NVIDIA_API_KEY repository secret unavailable")
    messages=[{"role":"user","content":prompt}]
    base={"model":MODEL,"tools":[tool],"tool_choice":"auto","temperature":0,"max_tokens":32768,"stream":False}
    started=datetime.now(timezone.utc).isoformat()
    status,response=call({**base,"messages":messages},key); first_status=status
    results={}; calls=[]
    for _ in range(7):
        choices=response.get("choices") or []; assistant=(choices[0].get("message") or {}) if choices else {}
        pending=assistant.get("tool_calls") or []
        if not pending: break
        calls.extend(pending); messages.append(assistant)
        for item in pending:
            fn=item.get("function") or {}; args={}
            try:
                args=json.loads(fn.get("arguments") or "{}"); sid=args.get("site_id","")
                result=({"site_id":sid,**site_meta[sid],**evidence[sid]}
                    if fn.get("name")=="analyze_cohort_site_screenshots" and sid in evidence else {"error":"Unknown tool or site handle"})
                if sid in evidence: results[sid]=result
            except Exception as e: result={"error":type(e).__name__+": "+str(e)[:300]}
            messages.append({"role":"tool","tool_call_id":item.get("id"),
                "content":json.dumps(result,ensure_ascii=False,separators=(",",":"))})
        status,response=call({**base,"messages":messages},key)
    missing=[sid for sid in IDS if sid not in results]
    if missing:
        messages.append({"role":"user","content":"Still required: "+", ".join(missing)+". Call the screenshot tool for each remaining site before writing the report."})
        status,response=call({**base,"messages":messages},key)
        for _ in range(4):
            choices=response.get("choices") or []; assistant=(choices[0].get("message") or {}) if choices else {}
            pending=assistant.get("tool_calls") or []
            if not pending: break
            calls.extend(pending); messages.append(assistant)
            for item in pending:
                fn=item.get("function") or {}; args={}
                try:
                    args=json.loads(fn.get("arguments") or "{}"); sid=args.get("site_id","")
                    result=({"site_id":sid,**site_meta[sid],**evidence[sid]}
                        if fn.get("name")=="analyze_cohort_site_screenshots" and sid in evidence else {"error":"Unknown handle"})
                    if sid in evidence: results[sid]=result
                except Exception as e: result={"error":type(e).__name__+": "+str(e)[:300]}
                messages.append({"role":"tool","tool_call_id":item.get("id"),"content":json.dumps(result,ensure_ascii=False,separators=(",",":"))})
            status,response=call({**base,"messages":messages},key)
    missing=[sid for sid in IDS if sid not in results]
    if missing: raise SystemExit("NIM did not inspect all sites: "+", ".join(missing))
    choices=response.get("choices") or []; final=(choices[0].get("message") or {}) if choices else {}
    text=final.get("content") or ""
    if isinstance(text,list): text="".join(x.get("text","") for x in text if isinstance(x,dict))
    if not str(text).strip():
        messages.append({"role":"user","content":"All nine tools returned. Now write the complete requested seven-dimension report using supplied evidence only. Do not call tools."})
        status,response=call({"model":MODEL,"messages":messages,"temperature":0,"max_tokens":32768,"stream":False,"tool_choice":"none"},key)
        choices=response.get("choices") or []; final=(choices[0].get("message") or {}) if choices else {}
        text=final.get("content") or ""
        if isinstance(text,list): text="".join(x.get("text","") for x in text if isinstance(x,dict))
    report={"created_at":datetime.now(timezone.utc).isoformat(),"started_at":started,
      "source_artifact_run_id":SOURCE_RUN,"source_artifact_id":SOURCE_ARTIFACT,"source_artifact_name":SOURCE_NAME,
      "source_manifest":manifest,"model":MODEL,
      "rubric":["visual hierarchy/readability","layout/spacing","brand fit/trust","photography placement",
        "calls to action/conversion path","responsive behavior evidenced by CSS/DOM","accessibility/basic structure"],
      "scoring":"1-10 each dimension; overall arithmetic mean of seven dimensions",
      "input_mode":"Existing desktop/mobile screenshots analyzed locally with OCR/OpenCV plus recorded Playwright/browser/DOM evidence; raw screenshot pixels were not sent to NIM",
      "blind_review":True,"human_labels_sent_to_model":False,"site_count":len(results),"viewport_screenshot_count":18,
      "first_http_status":first_status,"last_http_status":status,"tool_call_count":len(calls),
      "site_analyses_returned":len(results),"tool_results":list(results.values()),"analysis":text,
      "finish_reason":choices[0].get("finish_reason") if choices else None,"usage":response.get("usage"),
      "post_hoc_blinded_human_reference":human,
      "human_reference_caveat":"Stored human-review decisions are cohort outcome labels, not established pure visual-design ratings. They were never supplied to NIM."}
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    (OUT/"report.md").write_text(str(text).strip()+"\n")
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
        f.write("# Nemotron nine-site production-rubric OCR benchmark\n\n")
        f.write(f"- Source: run {SOURCE_RUN}; artifact {SOURCE_ARTIFACT} (9 sites, 18 screenshots)\n")
        f.write(f"- Model: {MODEL}\n- Production-aligned seven-dimension rubric: yes\n")
        f.write("- Evidence: OCR/OpenCV plus recorded browser/DOM audit; raw screenshots not sent to NIM\n")
        f.write("- Human labels withheld from model\n")
        f.write(f"- Tool calls: {len(calls)}; unique site analyses: {len(results)}\n\n{text}\n")
    print(json.dumps({"first_http_status":first_status,"last_http_status":status,"tool_calls":len(calls),
      "unique_site_analyses":len(results),"site_ids":sorted(results),"finish_reason":report["finish_reason"],
      "analysis_characters":len(str(text)),"analysis_preview":str(text)[:1800],"usage":report["usage"]},ensure_ascii=False,indent=2))
    if len(results)!=9 or not str(text).strip(): raise SystemExit("Incomplete nine-site report")

if __name__=="__main__": main()
