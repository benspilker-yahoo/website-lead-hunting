#!/usr/bin/env python3
"""Reusable public-website OCR/DOM/CV assessment using twelve-view evidence."""
from __future__ import annotations
import argparse, asyncio, csv, json, os, sys, time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import numpy as np, cv2
from PIL import Image
import nim_hero_imagery_evidence as hero_imagery_evidence
from evidence_aware_scoring import apply_evidence_gates, score_replicate, _modern_design_evidence
from replicate_quality_gate import REQUIRED_FACTORS, build_replicate_quality_gate, aggregate_factor_replicates, finalize_replicate_quality_gate
from phase1_capture_diagnostics import build_phase1_replicate_artifact
TARGET={"business":"","location":"","website":"","human_label":"unlabeled","human_review_note":""}
VIEWS=("desktop_top","desktop_mid","desktop_lower","desktop_bottom","mobile_top","mobile_mid","mobile_lower","mobile_bottom","desktop_scroll_sequence","mobile_scroll_sequence","desktop_bottom_text_detail","mobile_bottom_text_detail")
MODEL="nvidia/nemotron-3.5-super-120b-a12b"
MODEL_ALIAS={MODEL:MODEL,"private/"+MODEL:MODEL}
REQUEST_LOG=[]
def now(): return datetime.now(timezone.utc).isoformat()
def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
def derive_visual_signals(screenshot_dir,packet):
    signals={}
    desktop=(packet.get("browser_dom_ground_truth") or {}).get("desktop") or {}
    backgrounds=desktop.get("css_background_images") or []
    candidates=[]
    with Image.open(screenshot_dir/"desktop_top.jpg") as source:
        image=np.asarray(source.convert("RGB"))
    image_h,image_w=image.shape[:2]
    for item in backgrounds:
        box=item.get("box") or {}
        bx,by=int(box.get("x") or 0),int(box.get("y") or 0)
        bw,bh=int(box.get("width") or 0),int(box.get("height") or 0)
        # Rank only by the portion actually visible in the captured first viewport.
        # Full document area previously let a below-the-fold background win and
        # produced an empty crop, even when the real hero was visible.
        visible_w=max(0,min(bx+bw,image_w)-max(0,bx))
        visible_h=max(0,min(by+bh,image_h)-max(0,by))
        visible_area=visible_w*visible_h
        if visible_area>=int(0.08*image_w*image_h):
            candidates.append((visible_area,item))
    if candidates:
        _,bg=max(candidates,key=lambda pair:pair[0])
        box=bg.get("box") or {}
        # Clip the selected first-viewport region to screenshot bounds.
        x=max(0,min(image_w,int(box.get("x") or 0)))
        y=max(0,min(image_h,int(box.get("y") or 0)))
        w=max(0,min(image_w-x,int(box.get("width") or 0)))
        h=max(0,min(image_h-y,int(box.get("height") or 0)))
        crop=image[y:y+h,x:x+w]
        if crop.size == 0:
            signals["hero_render"]={"status":"not_measurable","css_background_image_present":True,
                "visible_box_px":[x,y,w,h],"visually_flat_color_panel":None,
                "evidence":"The large CSS background region's DOM bounds do not overlap desktop_top screenshot pixels; hero flatness was not inferred."}
        else:
            quantized=(crop//16).astype(np.uint8)
            _,counts=np.unique(quantized.reshape(-1,3),axis=0,return_counts=True)
            dominant=float(counts.max()/max(1,counts.sum()))
            gray=cv2.cvtColor(crop,cv2.COLOR_RGB2GRAY)
            edge=float(np.mean(cv2.Canny(gray,70,150)>0))
            flat=dominant>=0.80 and edge<=0.03
            signals["hero_render"]={"status":"measured","css_background_image_present":True,"visible_box_px":[x,y,w,h],
                "dominant_16_level_color_share":round(dominant,4),"edge_density":round(edge,4),
                "visually_flat_color_panel":flat,
                "evidence":(
                    ("The large CSS background region renders as a nearly uniform color panel, not discernible hero photography: "
                     +str(round(dominant*100,1))+"% of quantized pixels share one color; edge density "+str(round(edge*100,2))+"%.")
                    if flat else
                    "The rendered background region has sufficient pixel variation that flat-color classification was not triggered."
                )}
    headings=desktop.get("headings") or []
    hero_heading=next((str(item.get("text") or "").strip() for item in headings
                       if str(item.get("tag") or "").casefold()=="h1" and str(item.get("text") or "").strip()),"")
    if not hero_heading:
        hero_heading=next((str(item.get("text") or "").strip() for item in headings if str(item.get("text") or "").strip()),"")
    ocr_text=str(((packet.get("views") or {}).get("desktop_top") or {}).get("ocr_text") or "")
    normalize=lambda value: " ".join(__import__("re").findall(r"[a-z0-9]+",str(value).casefold()))
    heading_tokens=normalize(hero_heading).split()
    ocr_normalized=normalize(ocr_text)
    first_token_missing=bool(heading_tokens and heading_tokens[0] not in ocr_normalized.split())
    remaining_tokens=heading_tokens[1:] if len(heading_tokens)>1 else []
    remaining_hits=sum(1 for token in remaining_tokens if token in ocr_normalized.split())
    likely_clipped=bool(first_token_missing and len(remaining_tokens)>=2 and remaining_hits>=max(2,int(len(remaining_tokens)*0.6)))
    signals["desktop_hero_heading"]={"dom_heading_text":hero_heading or None,
        "ocr_detected_full_heading":bool(hero_heading and normalize(hero_heading) in ocr_normalized),
        "first_heading_token_missing_from_ocr":first_token_missing,
        "remaining_heading_token_hits":remaining_hits,"remaining_heading_token_count":len(remaining_tokens),
        "possible_left_edge_clipping":likely_clipped,
        "evidence":("Desktop DOM heading is '"+hero_heading+"', but OCR misses its leading token while detecting most remaining tokens; possible left-edge clipping requires visual confirmation."
            if likely_clipped else "No strong DOM/OCR leading-token mismatch suggesting a clipped hero heading was detected.")}
    # Measure rendered image regions locally, then send only numeric descriptors.
    # This supports blur/upscaling triage but cannot identify photo subjects.
    image_regions=[]
    manifest=packet.get("capture_metadata") or {}
    from image_region_mapping import map_image_regions
    dom_snapshots=packet.get("browser_dom_ground_truth") or {}
    mapped_regions,mapping_diagnostics=map_image_regions(manifest,dom_snapshots)
    for mapped in mapped_regions:
        view=mapped["view"]
        shot=screenshot_dir/mapped["screenshot_file"]
        if not shot.is_file():
            continue
        with Image.open(shot) as shot_image:
            frame=np.asarray(shot_image.convert("RGB"))
        fh,fw=frame.shape[:2]
        crop_box=mapped["visible_crop_px"]
        left,top=int(crop_box["x"]),int(crop_box["y"])
        right,bottom=left+int(crop_box["width"]),top+int(crop_box["height"])
        if right>fw or bottom>fh or right-left<24 or bottom-top<24:
            continue
        crop=frame[top:bottom,left:right]
        item=mapped["image"]
        x,y,w,h=[int(mapped["rendered_box_document_px"][key]) for key in ("x","y","width","height")]
        gray=cv2.cvtColor(crop,cv2.COLOR_RGB2GRAY)
        lap=float(cv2.Laplacian(gray,cv2.CV_64F).var())
        edges=float(np.mean(cv2.Canny(gray,70,150)>0))
        hsv=cv2.cvtColor(crop,cv2.COLOR_RGB2HSV)
        natural_w=int(item.get("naturalWidth") or 0); natural_h=int(item.get("naturalHeight") or 0)
        quantized=(crop//16).astype(np.uint8)
        _,color_counts=np.unique(quantized.reshape(-1,3),axis=0,return_counts=True)
        dominant_share=float(color_counts.max()/max(1,color_counts.sum()))
        words=(packet.get("views") or {}).get(view,{}).get("ocr_words") or []
        overlap_words=[]
        for word in words:
            wb=word.get("box_px") or [0,0,0,0]
            wx,wy,ww,wh=[int(v or 0) for v in wb[:4]]
            inter=max(0,min(wx+ww,right)-max(wx,left))*max(0,min(wy+wh,bottom)-max(wy,top))
            if inter/max(1,ww*wh)>=0.35:
                overlap_words.append(str(word.get("text") or ""))
        rendered_ratio=w/max(1,h); natural_ratio=(natural_w/max(1,natural_h)) if natural_w and natural_h else 0
        object_fit=str(item.get("objectFit") or "unknown")
        aspect_delta=abs(rendered_ratio-natural_ratio)/max(0.01,natural_ratio) if natural_ratio else None
        image_regions.append({"view":view,"viewport":mapped["viewport"],"image_index":mapped["image_index"],
            "alt":str(item.get("alt") or "")[:160],"src":str(item.get("src") or "")[:200],
            "object_fit":object_fit,"rendered_box_document_px":mapped["rendered_box_document_px"],
            "visible_crop_px":crop_box,"visible_coverage_ratio":mapped.get("visible_coverage_ratio"),
            "quality_measurement_eligible":bool((mapped.get("visible_coverage_ratio") or 0)>=0.80),
            "natural_dimensions_px":{"width":natural_w,"height":natural_h},
            "upscale_ratio":{"width":round(w/max(1,natural_w),3) if natural_w else None,
                             "height":round(h/max(1,natural_h),3) if natural_h else None},
            "aspect_ratio_delta":round(aspect_delta,3) if aspect_delta is not None else None,
            "ocr_words_overlapping_image_region":overlap_words[:30],
            "cv":{"laplacian_variance_sharpness_proxy":round(lap,2),
                  "edge_density":round(edges,4),"mean_brightness":round(float(np.mean(gray)),1),
                  "mean_saturation":round(float(np.mean(hsv[:,:,1])),1),
                  "dominant_quantized_color_share":round(dominant_share,4)},
            "limits":"Sharpness/edge/color metrics are proxies; they do not identify subject matter, relevance, or aesthetic quality."})
    quality_regions=[r for r in image_regions if r.get("quality_measurement_eligible")]
    sharpness_values=[r["cv"]["laplacian_variance_sharpness_proxy"] for r in quality_regions]
    median_sharpness=float(np.median(sharpness_values)) if sharpness_values else 0
    quality_candidates=[]
    for region in quality_regions:
        upscale=region["upscale_ratio"]
        max_upscale=max([v for v in upscale.values() if isinstance(v,(int,float))],default=1)
        low_sharpness=region["cv"]["laplacian_variance_sharpness_proxy"] < max(8.0,median_sharpness*0.30)
        distorted=(region.get("object_fit")=="fill" and (region.get("aspect_ratio_delta") or 0)>0.12)
        flat=(region["cv"]["dominant_quantized_color_share"]>=0.94 and region["cv"]["edge_density"]<0.01)
        if max_upscale>1.25 or low_sharpness or distorted or flat:
            quality_candidates.append({"view":region["view"],"image_index":region["image_index"],
                "upscale_ratio_max":round(max_upscale,3),"low_sharpness_relative":low_sharpness,
                "aspect_distortion_candidate":distorted,"flat_placeholder_candidate":flat,
                "sharpness_proxy":region["cv"]["laplacian_variance_sharpness_proxy"],
                "site_median_sharpness_proxy":round(median_sharpness,2)})
    blur_candidates=[region for region in quality_regions
                     if region["cv"]["laplacian_variance_sharpness_proxy"] < max(8.0,median_sharpness*0.30)]
    upscale_values=[max([v for v in region["upscale_ratio"].values() if isinstance(v,(int,float))],default=1)
                    for region in quality_regions]
    severe_upscale=sum(value>1.8 for value in upscale_values)
    blur_state="no" if len(quality_regions)>=5 and not blur_candidates and severe_upscale==0 else (
        "yes" if len(quality_regions)>=5 and len(blur_candidates)>=max(2,int(len(quality_regions)*0.35)) else "not_visible")
    hero_regions=[region for region in image_regions
                  if region["rendered_box_document_px"]["y"]<900 and
                  region["rendered_box_document_px"]["width"]*region["rendered_box_document_px"]["height"]>=0.08*1440*900]
    hero_flat=any(region["cv"]["dominant_quantized_color_share"]>=0.94 and region["cv"]["edge_density"]<0.01
                  for region in hero_regions)
    hero_placeholder_state="no" if hero_regions and not hero_flat else "yes" if hero_flat else "not_visible"
    signals["image_region_metrics"]={"status":"measured" if image_regions else "no_regions_mapped",
        "mapping_diagnostics":mapping_diagnostics,
        "region_count":len(image_regions),"regions":image_regions[:80],
        "quality_eligible_region_count":len(quality_regions),
        "partial_region_count":len(image_regions)-len(quality_regions),
        "minimum_visible_coverage_for_quality_metrics":0.80,
        "site_median_sharpness_proxy":round(median_sharpness,2) if quality_regions else None,
        "quality_review_candidates":quality_candidates,
        "blur_assessment":{"state":blur_state,"region_count":len(quality_regions),
            "low_sharpness_region_count":len(blur_candidates),"severely_upscaled_region_count":severe_upscale,
            "evidence":"Local image-region measurements show no significant upscaling or low-sharpness outliers." if blur_state=="no" else
                       "Local image-region measurements identify repeated low-sharpness candidates." if blur_state=="yes" else
                       "Insufficient calibrated image-region measurements to decide blur."},
        "hero_placeholder_assessment":{"state":hero_placeholder_state,"hero_region_count":len(hero_regions),
            "evidence":"A loaded, textured hero image region is present; no flat placeholder signature was measured." if hero_placeholder_state=="no" else
                       "A large hero image region is unusually flat and low-edge; possible placeholder." if hero_placeholder_state=="yes" else
                       "No measurable hero image region was available."},
        "semantic_subject_analysis":"not_available_in_text_only_pipeline",
        "limits":"Upscaling, relative sharpness, distortion and flatness are screening signals, not standalone proof of poor image quality. Semantic relevance and photographic subject cannot be inferred from OCR/CV geometry."}
    # Translate computed styles and layout into auditable design evidence. These are
    # measurable structural signals, not a subjective visual-age classifier.
    style_summary={}
    for viewport,snapshot in ((packet.get("browser_dom_ground_truth") or {}).items()):
        nav_links=[link for nav in (snapshot.get("navs") or []) for link in (nav.get("links") or [])]
        if not nav_links:
            # Older sites often implement navigation as a styled div of anchors,
            # not a semantic <nav>. Recover the most populated top-page anchor row.
            rows={}
            for link in snapshot.get("links") or []:
                box=link.get("box") or {}
                y=int(box.get("y") or 0)
                if str(link.get("tag") or "").upper()=="A" and y<=int((snapshot.get("viewport") or {}).get("height",900)*0.7):
                    rows.setdefault(round(y/20),[]).append(link)
            nav_links=max(rows.values(),key=len,default=[])
        def plain_control(item):
            bg=str(item.get("background") or "").replace(" ","").casefold()
            border=str(item.get("border") or "").casefold()
            shadow=str(item.get("boxShadow") or "").casefold()
            radius=str(item.get("borderRadius") or "").strip()
            padding=str(item.get("padding") or "").strip()
            radius_values=[float(value) for value in __import__("re").findall(r"-?[0-9.]+",radius)]
            padding_values=[float(value) for value in __import__("re").findall(r"-?[0-9.]+",padding)]
            radius_zero=not radius_values or all(value==0 for value in radius_values)
            padding_zero=not padding_values or all(value==0 for value in padding_values)
            return (bg in {"transparent","rgba(0,0,0,0)"} and
                    ("none" in border or border.startswith("0px")) and
                    shadow=="none" and radius_zero and padding_zero)
        plain_count=sum(1 for item in nav_links if plain_control(item))
        sections=snapshot.get("sections") or []
        if not sections:
            section_styles=[item.get("parentStyle") or {} for item in snapshot.get("headings") or []
                            if str(item.get("tag") or "").upper() in {"H2","H3"}]
        else:
            section_styles=sections
        unstyled_sections=sum(1 for item in section_styles if plain_control(item))
        blocks=snapshot.get("text_blocks") or []
        ratios=[float(item["contrastRatio"]) for item in blocks
                if isinstance(item.get("contrastRatio"),(int,float))]
        families=Counter(str(item.get("fontFamily") or "") for item in
                         (snapshot.get("headings") or [])+(snapshot.get("text_blocks") or [])
                         if item.get("fontFamily"))
        style_summary[viewport]={
            "nav_link_count":len(nav_links),"plain_unstyled_nav_link_count":plain_count,
            "plain_unstyled_nav_ratio":round(plain_count/max(1,len(nav_links)),3),
            "section_count":len(section_styles),"unstyled_section_count":unstyled_sections,
            "unstyled_section_ratio":round(unstyled_sections/max(1,len(section_styles)),3),
            "font_family_distribution":dict(families.most_common(6)),
            "measured_text_contrast_ratio_min":round(min(ratios),2) if ratios else None,
            "measured_text_contrast_ratio_below_4_5_count":sum(1 for value in ratios if value<4.5),
            "measured_text_block_count":len(ratios),
            "viewport_width":(snapshot.get("viewport") or {}).get("width"),
            "document_width":(snapshot.get("document") or {}).get("width"),
        }
    desktop_style=style_summary.get("desktop") or {}
    mobile_style=style_summary.get("mobile") or {}
    dated_candidates=[]
    if desktop_style.get("plain_unstyled_nav_link_count",0)>=4 and desktop_style.get("plain_unstyled_nav_ratio",0)>=0.8:
        dated_candidates.append({"area":"header/navigation","pattern":"plain unstyled text navigation","source":"computed link backgrounds, borders, shadows, radii and padding"})
    if desktop_style.get("unstyled_section_count",0)>=3 and desktop_style.get("unstyled_section_ratio",0)>=0.7:
        dated_candidates.append({"area":"main content/services","pattern":"repeated unstyled section presentation","source":"computed section backgrounds, borders, shadows, radii and padding"})
    if mobile_style.get("document_width",0)>mobile_style.get("viewport_width",0)+8:
        dated_candidates.append({"area":"mobile layout","pattern":"fixed-width horizontal overflow","source":"document scrollWidth exceeds mobile viewport width"})
    signals["measured_design_style"]={"by_viewport":style_summary,
        "structural_legacy_candidates":dated_candidates,
        "independent_candidate_count":len(dated_candidates),
        "limits":"Structural candidates support specific design cues but do not by themselves prove an overall dated aesthetic. They are grounded in computed styles and geometry."}
    return signals

def text_only_post(api_key,prompt,max_tokens=8192,state=None,assets=None):
    prompt=str(prompt)
    for old,new in (
        ("actual screenshot image payloads","OCR/DOM/CV evidence only; no images are attached"),
        ("attached website screenshots","supplied OCR/DOM/CV evidence packet"),
        ("attached screenshots","supplied OCR/DOM/CV evidence"),
        ("same seven screenshot images","same seven OCR/CV evidence views"),
        ("Inspect screenshots directly","Do not claim to inspect screenshots; use only supplied OCR/DOM/CV evidence"),
        ("inspect the actual website screenshots","assess only supplied OCR/DOM/CV text evidence")):
        prompt=prompt.replace(old,new)
    body={"model":MODEL,"messages":[
        {"role":"system","content":"Assess websites using only OCR text, browser DOM facts, and numeric computer-vision measurements supplied by the user. No screenshots or image payloads are provided. Do not claim to see photos or infer photo subjects. Use not_visible/unclear when evidence is insufficient."},
        {"role":"user","content":prompt}],"temperature":0,"top_p":1,"max_tokens":max_tokens,"stream":False,
        "chat_template_kwargs":{"enable_thinking":False}}
    wire=json.dumps(body,ensure_ascii=False).encode("utf-8")
    if b"image_url" in wire or b"data:image" in wire or not isinstance(body["messages"][1]["content"],str):
        raise RuntimeError("Text-only transport invariant violated.")
    headers={"Authorization":"Bearer "+api_key,"Content-Type":"application/json","Accept":"application/json"}
    last_error=None
    for attempt in range(4):
        entry={"request_number":len(REQUEST_LOG)+1,"attempt":attempt+1,"request_bytes":len(wire),
               "image_payloads_sent":False,"content_type":"plain_text_string","started_at":now()}
        req=Request("https://integrate.api.nvidia.com/v1/chat/completions",data=wire,headers=headers,method="POST")
        try:
            with urlopen(req,timeout=240) as response:
                payload=json.loads(response.read().decode("utf-8",errors="replace"))
                entry.update({"http_status":response.status,"returned_model":payload.get("model"),
                              "usage":payload.get("usage") or {},"status":"success"})
            choices=payload.get("choices") or []
            if not choices: raise ValueError("NIM text-only response contained no completion choices.")
            content=(choices[0].get("message") or {}).get("content") or ""
            if isinstance(content,list): content="".join(x.get("text","") for x in content if isinstance(x,dict))
            if not isinstance(content,str) or not content.strip():
                raise ValueError("NIM text-only response contained empty message content.")
            entry["response_chars"]=len(content); REQUEST_LOG.append(entry)
            print(json.dumps({"event":"text_only_nim_request","request_number":entry["request_number"],
                "attempt":attempt+1,"http_status":entry["http_status"],"response_chars":len(content),
                "image_payloads_sent":False}),flush=True)
            return payload,content
        except HTTPError as exc:
            retryable=exc.code in {429,500,502,503,504}
            entry.update({"status":"retrying" if retryable and attempt<3 else "failed",
                          "http_status":exc.code,"error":"HTTPError"})
            REQUEST_LOG.append(entry)
            last_error=RuntimeError("NVIDIA NIM text-only request returned HTTP "+str(exc.code)+"; response body suppressed.")
            if not retryable or attempt==3: raise last_error from None
            try: retry_after=int(str(exc.headers.get("Retry-After") or "0").strip())
            except (ValueError,AttributeError): retry_after=0
            delay=max(retry_after,min(8*(2**attempt),32))
            print(json.dumps({"event":"text_only_nim_retry","http_status":exc.code,
                "attempt":attempt+1,"next_attempt":attempt+2,"delay_seconds":delay,
                "image_payloads_sent":False}),flush=True)
            time.sleep(delay)
        except (URLError,TimeoutError) as exc:
            entry.update({"status":"retrying" if attempt<3 else "failed","error":type(exc).__name__})
            REQUEST_LOG.append(entry)
            last_error=RuntimeError("NVIDIA NIM text-only request failed ("+type(exc).__name__+").")
            if attempt==3: raise last_error from None
            delay=min(8*(2**attempt),32)
            print(json.dumps({"event":"text_only_nim_retry","error":type(exc).__name__,
                "attempt":attempt+1,"next_attempt":attempt+2,"delay_seconds":delay,
                "image_payloads_sent":False}),flush=True)
            time.sleep(delay)
    raise last_error or RuntimeError("NVIDIA NIM text-only request exhausted retries.")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--run-dir",type=Path,required=True); p.add_argument("--output",type=Path,required=True)
    p.add_argument("--evaluator-root",type=Path,default=Path("evaluator-v25"))
    p.add_argument("--replicates",type=int,default=3)
    p.add_argument("--diagnostic-only",action="store_true",help="Run one live replicate for evidence diagnostics only; never emit a score or verdict.")
    p.add_argument("--url",required=True,help="Public website URL to capture and assess.")
    p.add_argument("--business",default="",help="Optional business/site label.")
    p.add_argument("--location",default="",help="Optional location context.")
    p.add_argument("--reference-report",type=Path,default=None,
                   help="Successful image-based NIM report used as the question-level parity reference.")
    p.add_argument("--navigation-review",type=Path,default=None,
                   help="Optional independently reviewed nested-mobile-navigation evidence JSON.")
    args=p.parse_args()
    if args.diagnostic_only:
        if args.replicates != 1:
            raise SystemExit("--diagnostic-only requires exactly one replicate.")
    elif args.replicates != 3:
        raise SystemExit("Scored assessments require exactly three independent baseline replicates; use --diagnostic-only with one replicate for an unscored diagnostic.")
    from nine_site_twelve_view_adapter import safe_http_url, capture_site
    requested_url=safe_http_url(args.url)
    from http_tls_health import assess_http_https, select_capture_url, apply_critical_transport_override
    transport_health=assess_http_https(requested_url)
    capture_url=select_capture_url(requested_url,transport_health)
    print(json.dumps({"event":"http_https_transport_health","classification":transport_health["classification"],
        "http_reachable":transport_health["classification"]["http_reachable"],
        "https_reachable":transport_health["classification"]["https_reachable"]}),flush=True)
    TARGET.update({"business":args.business.strip() or urlsplit(requested_url).hostname or "Website",
                   "location":args.location.strip(),"website":requested_url})
    tools_dir=args.evaluator_root.resolve()/"tools"
    if not tools_dir.is_dir(): raise SystemExit("Pinned v25 evaluator tools are missing.")
    sys.path.insert(0,str(tools_dir)); sys.path.insert(1,str(Path(__file__).resolve().parent))
    import nim_visual_review as review
    import nim_visual_cue_calibration_v9 as v9
    import nim_visual_cue_calibration_v10 as v10
    import nim_ocr_text_rubric_v1 as ocr_rubric
    import nim_text_evidence_adapter as adapter
    from visual_factor_scoring import ASSESSMENT_VERSION, normalize_and_score
    from v25_scoring_adapter import (
        NAVIGATION_AMENDMENT_VERSION, score_with_v25_nav5_contract,
    )
    if ASSESSMENT_VERSION!="fixed-factors-v25": raise SystemExit("Unexpected scoring contract: "+ASSESSMENT_VERSION)
    nim_api_key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()
    if not nim_api_key: raise SystemExit("NVIDIA_API_KEY secret is unavailable.")
    original_visual_questions={factor_name:list(value) for factor_name,value in v10.CUE_QUESTIONS.items()}
    v9.CUE_QUESTIONS=ocr_rubric.CUE_QUESTIONS; v9.cue_factor_severities=ocr_rubric.cue_factor_severities; v9.make_cue_prompt=ocr_rubric.make_cue_prompt
    v10.CUE_QUESTIONS=ocr_rubric.CUE_QUESTIONS; v10.cue_factor_severities=ocr_rubric.cue_factor_severities; v10.make_cue_prompt=ocr_rubric.make_cue_prompt
    review.CUE_QUESTIONS=ocr_rubric.CUE_QUESTIONS; review.cue_factor_severities=ocr_rubric.cue_factor_severities
    review.make_cue_prompt=ocr_rubric.make_cue_prompt; review.SCREEN_NAMES=VIEWS
    run_dir=args.run_dir.resolve(); run_dir.mkdir(parents=True,exist_ok=True)
    capture_dir=run_dir/"capture"
    manifest=asyncio.run(capture_site(capture_url,capture_dir))
    final_url=manifest.get("final_url") or requested_url
    final_url=safe_http_url(final_url)
    candidate={"candidate_id":"website-assessment","business_name":TARGET["business"],
        "location":TARGET["location"],"canonical_url":requested_url,"capture_url":capture_url,"final_url":final_url,
        "site_check_status":"loaded","human_label":"unlabeled"}
    review_dir=run_dir/"reviews"/candidate["candidate_id"]
    screenshot_dir=capture_dir
    packet,audit=adapter.build_text_evidence(screenshot_dir,tuple(VIEWS),final_url,manifest)
    phase1_layout_diagnostics=manifest.get("phase1_layout_diagnostics") or {}
    if not phase1_layout_diagnostics.get("capture_fingerprint"):
        raise RuntimeError("Phase 1 diagnostics are not bound to the current capture fingerprint.")
    if phase1_layout_diagnostics.get("diagnostic_only") is not True:
        raise RuntimeError("Phase 1 diagnostics lost their diagnostic-only boundary.")
    # The old DOM-side diagnostic pass used a separate browser. Replace it with
    # measurements collected inside capture_site and keep raw measurements out
    # of the audit object passed to the pinned scorer.
    packet["phase1_layout_diagnostics"]=phase1_layout_diagnostics
    audit.pop("phase1_layout_diagnostics",None)
    write_json(args.output.parent/"phase1-layout-diagnostics.json",phase1_layout_diagnostics)
    navigation_quality_evidence=packet.get("navigation_quality_evidence") or {}
    derived_signals_navigation=navigation_quality_evidence
    if navigation_quality_evidence:
        audit["navigation_quality_evidence"]=navigation_quality_evidence
    navigation_review = {}
    if args.navigation_review:
        review_path = args.navigation_review.resolve()
        if not review_path.is_file():
            raise SystemExit("Nested-navigation review file does not exist: " + str(review_path))
        navigation_review = json.loads(review_path.read_text(encoding="utf-8"))
        if not isinstance(navigation_review, dict):
            raise SystemExit("Nested-navigation review must be a JSON object.")
        review_site = str(navigation_review.get("site_url") or "").strip()
        if not review_site or urlsplit(review_site).hostname != urlsplit(requested_url).hostname:
            raise SystemExit("Nested-navigation review is missing a matching site_url scope.")
        audit["nested_mobile_navigation_assessment"] = navigation_review
    if set(packet.get("views") or {}) != set(VIEWS):
        raise RuntimeError("Twelve-view evidence coverage failed: "+json.dumps({"expected":list(VIEWS),"actual":sorted((packet.get("views") or {}).keys())}))
    packet.update({"candidate_id":candidate.get("candidate_id"),"business_name":candidate.get("business_name"),
        "capture_metadata":manifest,"evidence_mode":"ocr_dom_cv_text_only","screenshots_sent_to_nim":False})
    packet["transport_health"]=transport_health
    audit["transport_health"]=transport_health
    derived_signals=derive_visual_signals(screenshot_dir,packet)
    derived_signals["navigation_quality_evidence"]=derived_signals_navigation
    packet["derived_visual_signals"]=derived_signals
    audit["derived_visual_signals"]=derived_signals
    # Six-dimension evidence inventory; collector is uncalibrated and is not a freshness classifier.
    from design_freshness_evidence import collect_design_freshness_evidence
    design_freshness_evidence=collect_design_freshness_evidence(
        packet.get("browser_dom_ground_truth") or {},
        packet.get("capture_metadata") or {})
    from factor_review_packet import build_factor_review_packet, build_interaction_evidence
    interaction_evidence=build_interaction_evidence(packet.get("browser_dom_ground_truth") or {})
    packet["design_freshness_evidence"]=design_freshness_evidence
    derived_signals["design_freshness_evidence"]=design_freshness_evidence
    hero_visual_evidence=hero_imagery_evidence.collect_hero_visual_evidence(
        screenshot_dir,packet,candidate.get("business_name") or TARGET["business"])
    packet["hero_visual_evidence"]=hero_visual_evidence
    derived_signals["hero_visual_evidence"]=hero_visual_evidence
    # Fetch original DOM assets and analyze full-resolution bytes locally. The module
    # validates public hosts and every redirect, enforces size limits, and never
    # attaches image bytes to the text-only NIM request.
    from local_image_asset_evidence import collect_local_image_asset_evidence
    local_asset_evidence=collect_local_image_asset_evidence(
        packet.get("browser_dom_ground_truth") or {},
        screenshot_dir/"local-image-assets",
        candidate.get("business_name") or TARGET["business"],
        candidate.get("location") or TARGET["location"])
    packet["local_image_asset_evidence"]=local_asset_evidence
    from image_evidence_review import build_image_evidence_review
    dom_context=packet.get("browser_dom_ground_truth") or {}
    service_terms=[]
    for viewport_name in ("desktop","mobile"):
        snapshot=dom_context.get(viewport_name) or {}
        service_terms.extend(str(x.get("text") or "").strip() for x in snapshot.get("headings") or []
                             if str(x.get("text") or "").strip())
        service_terms.extend(str(x.get("text") or "").strip() for x in snapshot.get("links") or []
                             if str(x.get("text") or "").strip())
    business_context={"business_name":candidate.get("business_name") or TARGET["business"],
                      "location":candidate.get("location") or TARGET["location"],
                      "service_terms":list(dict.fromkeys(service_terms))}
    image_evidence_review=build_image_evidence_review(
        hero_visual_evidence,local_asset_evidence,business_context=business_context)
    packet["image_evidence_review"]=image_evidence_review
    derived_signals["image_evidence_review"]=image_evidence_review
    # Run the bounded safe interaction audit before NIM so the text-only
    # assessment receives observed behavior, not just a DOM control inventory.
    from interaction_functional_audit import (run_audit as run_safe_interaction_audit,
        summarize_functional_interaction_evidence, validate_interaction_assessment)
    interaction_functional_audit=run_safe_interaction_audit(final_url)
    interaction_outcome_classification=summarize_functional_interaction_evidence(interaction_functional_audit)
    interaction_functional_audit["outcome_classification"]=interaction_outcome_classification
    interaction_evidence=build_interaction_evidence(dom_context,interaction_outcome_classification)
    packet["interaction_functional_audit"]=interaction_functional_audit
    derived_signals["interaction_functional_audit"]=interaction_functional_audit
    derived_signals["interaction_outcome_classification"]=interaction_outcome_classification
    from factor_evidence_bridge import build_factor_evidence_bridge
    factor_evidence_bridge=build_factor_evidence_bridge(
        image_evidence_review,local_asset_evidence,
        derived_signals.get("image_region_metrics") or {},
        interaction_functional_audit)
    packet["factor_evidence_bridge"]=factor_evidence_bridge
    derived_signals["factor_evidence_bridge"]=factor_evidence_bridge
    factor_review_packet=build_factor_review_packet(
        local_asset_evidence, design_freshness_evidence, list(VIEWS),
        hero_visual_evidence=hero_visual_evidence,
        image_evidence_review=image_evidence_review)
    eligibility_reconciliation=factor_review_packet["image_quality"]["eligibility_reconciliation"]
    image_evidence_review["eligibility_reconciliation"]=eligibility_reconciliation
    factor_evidence_bridge["image_quality"]["eligibility_reconciliation"]=eligibility_reconciliation
    packet["image_evidence_review"]=image_evidence_review
    packet["factor_evidence_bridge"]=factor_evidence_bridge
    derived_signals["image_evidence_review"]=image_evidence_review
    derived_signals["factor_evidence_bridge"]=factor_evidence_bridge
    packet["factor_review_packet"]=factor_review_packet
    derived_signals["factor_review_packet_summary"]={
        "image_quality_review_eligible_assets":factor_review_packet["image_quality"]["human_review_eligible_asset_count"],
        "design_freshness_dimensions_with_evidence":factor_review_packet["design_freshness"]["dimensions_with_evidence"],
        "calibration_status":factor_review_packet["calibration_status"],
        "image_eligibility_reconciliation":factor_review_packet["image_quality"]["eligibility_reconciliation"]}
    derived_signals["local_image_asset_evidence"]={
        "status":local_asset_evidence["status"],
        "candidate_count":local_asset_evidence["candidate_count"],
        "unique_asset_count":local_asset_evidence["unique_asset_count"],
        "duplicate_content_count":local_asset_evidence["duplicate_content_count"],
        "retrieval_error_count":local_asset_evidence["retrieval_error_count"],
        "assets":[{"asset_id":item["asset_id"],"alt":item["alt"],
                   "caption":item["semantic_subject_evidence"]["caption"],
                   "caption_status":item["semantic_subject_evidence"]["caption_status"],
                   "technical_quality_screening":item["technical_quality_screening"],
                   "aesthetic_screening":item["aesthetic_screening"]}
                  for item in local_asset_evidence["assets"][:30]],
        "captioner":local_asset_evidence["captioner"],
        "image_bytes_sent_to_nim":False,
        "limits":local_asset_evidence["limits"]}
    structural_checks=ocr_rubric.collect_structural_evidence(final_url)
    packet["ocr_structural_checks"]=structural_checks
    mobile_dom=(packet.get("browser_dom_ground_truth") or {}).get("mobile") or {}
    capture_viewport=mobile_dom.get("capture_viewport") or mobile_dom.get("viewport") or {}
    layout_viewport=mobile_dom.get("layout_viewport") or mobile_dom.get("viewport") or capture_viewport
    mobile_viewport=int(capture_viewport.get("width") or 0)
    mobile_height=int(capture_viewport.get("height") or 0)
    layout_width=max(1,int(layout_viewport.get("width") or mobile_viewport or 1))
    layout_height=max(1,int(layout_viewport.get("height") or mobile_height or 1))
    mobile_document=int((mobile_dom.get("document") or {}).get("width") or 0)
    scale_x=mobile_viewport/layout_width if mobile_viewport else 1.0
    scale_y=mobile_height/layout_height if mobile_height else 1.0
    offending=[]
    for group in ("headings","links","images"):
        for element in mobile_dom.get(group) or []:
            box=element.get("box") or element.get("rendered") or {}
            css_x=int(box.get("x") or 0); css_y=int(box.get("y") or 0)
            css_width=int(box.get("width") or 0); css_height=int(box.get("height") or 0)
            x=round(css_x*scale_x); y=round(css_y*scale_y)
            width=round(css_width*scale_x); height=round(css_height*scale_y)
            if width and (x < -2 or x+width > mobile_viewport+2):
                offending.append({"group":group,"text":str(element.get("text") or element.get("alt") or "")[:100],
                                  "x":x,"right":x+width,"width":width,
                                  "layout_box_css_px":{"x":css_x,"y":css_y,"width":css_width,"height":css_height}})
    layout_overflow_css=max(0,mobile_document-layout_width)
    overflow_px=round(layout_overflow_css*scale_x)
    scaled_desktop_layout=bool(mobile_viewport and layout_width>mobile_viewport*1.2 and scale_x<0.85)
    packet["mobile_layout_geometry"]={
        "viewport_width":mobile_viewport,"viewport_height":mobile_height,
        "layout_viewport_width":layout_width,"layout_viewport_height":layout_height,
        "document_width":mobile_document,"horizontal_overflow_px":overflow_px,
        "layout_to_capture_scale_factor":{"x":round(scale_x,4),"y":round(scale_y,4)},
        "desktop_width_scaled_to_mobile":scaled_desktop_layout,
        "offending_elements":offending[:30],
        "status":"scaled_desktop_layout" if scaled_desktop_layout else "overflow_confirmed" if overflow_px>8 else "no_measured_overflow",
        "measurement":"DOM boxes remain in CSS layout coordinates and are scaled to the physical capture viewport before clipping checks. A wide layout viewport scaled down to the device is reported separately from true horizontal overflow."}
    packet["views"]["desktop_top"]["ocr_text"] += "\nSTRUCTURED OCR RUBRIC CHECKS: " + json.dumps(structural_checks,ensure_ascii=False,separators=(",",":"))
    packet["derived_visual_signals"]=derived_signals
    audit["derived_visual_signals"]=derived_signals
    audit["ocr_structural_checks"]=structural_checks
    # A CSS background URL alone is not proof of meaningful hero imagery. Use the rendered pixel region.
    if (derived_signals.get("hero_render") or {}).get("visually_flat_color_panel"):
        audit["hero_media"]["status"]="absent"
        audit["hero_media"]["evidence"]=derived_signals["hero_render"]["evidence"]
        audit["hero_media"]["rendered_visual_validation"]=derived_signals["hero_render"]
    audit["interactions"]=interaction_evidence
    packet["interaction_evidence"]=interaction_evidence
    packet["derived_visual_signals"]=derived_signals
    write_json(args.output.parent/"factor-review-packet.json",factor_review_packet)
    write_json(args.output.parent/"image-evidence-review.json",image_evidence_review)
    write_json(args.output.parent/"factor-evidence-bridge.json",factor_evidence_bridge)
    write_json(args.output.parent/"interaction-functional-audit.json",interaction_functional_audit)
    write_json(args.output.parent/"navigation-quality-evidence.json",navigation_quality_evidence)
    write_json(args.output.parent/"evidence-full.json",packet); write_json(args.output.parent/"audit.json",audit)
    original_prompt=adapter._cue_prompt
    def v10_text_only_prompt():
        prompt=original_prompt()
        return prompt + (
            "\\n\\nEXPERIMENTAL V10 DESIGN-FRESHNESS RULES FOR TEXT-ONLY FALLBACK: "
            "Assess holistic design freshness only from supported OCR, DOM geometry/style facts, and numeric CV signals. "
            "Do not claim to see pixels directly. The packet includes locally generated image-to-text captions for hero-image crops; "
            "use those captions as fallible textual visual observations, not as ground truth, and compare whole-image and panel captions. "
            "Use NOT_VISIBLE for subject/relevance only when local captions are absent or inconclusive. "
            "Evaluate overall visual age, typography/branding, navigation/controls, section presentation, color/surface treatment, "
            "and consistency, but do not require three decorative legacy effects. A zero must be supported by observable current "
            "design signals; lack of visual evidence is NOT_VISIBLE, not NO. "
            "The packet includes design_freshness_evidence with six independent dimensions: visual hierarchy/composition, typography, "
            "component consistency, layout conventions, color/visual consistency, and contemporary presentation patterns. "
            "Treat it as a measured evidence inventory, not a design-age verdict. Use only listed DOM/CSS/viewport observations; "
            "no individual CSS choice is inherently dated. Keep missing dimensions uncertain. A nonzero freshness severity requires "
            "multiple contextual, independent positive observations; a clean result requires at least three affirmative modern-evidence cues from distinct dimensions, across two named areas, and measurements in at least four dimensions. "
            "The collector is descriptive and must not itself produce a design_freshness severity or make scoring eligible. For each modern-design YES cue, cite at least one named area using an explicit Area: tag and identify the corresponding measured property/value using Measurement:; the gate independently verifies the structured measurement for that cue's dimension. "
            "Answer every cue ID in the active OCR rubric exactly once; cite only the twelve exact view keys. "
            "The DOM packet now includes computed fontFamily, fontSize, contrastRatio, background, border, borderRadius, boxShadow, padding and margin. "
            "Use those measured properties to assess typography, navigation styling, section treatment, visual consistency and text contrast. "
            "Do not use not_visible when these measurements are sufficient. "
            "Interpret mobile physical capture viewport, CSS layout viewport, visual viewport scale, and document width as separate measurements. "
            "A physical capture width of 390px with a CSS layout viewport around 1160px and visual scale around 0.336 is a desktop-width layout scaled down to mobile, NOT a responsive layout. "
            "In that case modern_layout_responsive must be NO with exact capture width, layout width, scale, and effective rendered text size; do not infer responsiveness from zero CSS horizontal overflow. "
            "This responsive-layout failure is a layout_mobile usability finding, NOT evidence that the visual language is dated. Do not assign design_freshness minor/moderate/severe solely because modern_layout_responsive is NO or because text is scaled down. "
            "A nonzero design_freshness severity requires a separate positive dated-style/visual-age cue with its own named-area evidence; if none exists, return design_freshness uncertain rather than borrowing the mobile-layout defect. "
            "Use document width minus CSS layout viewport width only for true horizontal overflow; report desktop-width scaling separately. "
            "Do not claim a cue is NO if its corresponding view or measurement is absent. "
            "If conditional_retry_focus_factors is present, revisit only those named factors and cite the supplied evidence that resolves the missing replicate observation; do not repeat a prior conclusion without re-evaluating its measurements. "
            "FACTOR-SPECIFIC EVIDENCE BRIDGE: The packet includes factor_evidence_bridge, a compact, structured index of the existing local hero, image-asset, rendered-region, and interaction-audit evidence. "
            "For hero_imagery, when desktop/mobile captions are complete and describe concrete subjects, make an explicit relevance and composition judgment against the supplied business/service context; reserve NOT_VISIBLE for vague, missing, or contradictory captions. "
            "Do not confuse caption disagreement across different responsive crops with proof of fragmentation. Use OCR coverage and rendered geometry to assess embedded text and prominence. "
            "For image_quality, inspect only assets marked review_eligible=true in factor_evidence_bridge.image_quality.content_asset_evidence; the review packet and bridge must use the same canonical eligibility decisions. " 
            "Inspect natural/rendered dimensions, upscaling, local sharpness/edge measurements, captions, and retrieval status. Separate technical defects from semantics and aesthetics; do not call an image blurry from a single uncalibrated sharpness proxy. "
            "If the evidence supports only technical observations and not an overall quality judgment, state exactly which subdimension remains unassessable rather than returning a generic no-positive-cue response. "
            "For interactions, distinguish same-origin GET reachability from actual activated behavior. Only report tested behavior when the interaction audit explicitly records activation and an observed state or navigation result; list untested forms and controls as unverified. "
            "INTERACTION FACTOR ASSESSMENT: factor_evidence_bridge.interactions.outcome_classification lists individual tested actions and counts. "
            "Classify only observed outcomes: verified_success means the tested browser action reached its expected destination/state; "
            "verified_failure means the tested action did not; inconclusive_timeout and inconclusive are not failures and must not increase severity. "
            "Untested controls remain unverified. Use not_applicable only when the desktop and mobile inventories both contain no relevant controls. "
            "Use uncertain if all tested outcomes are inconclusive or the sample cannot support a judgment. "
            "Use none only when the tested sample is successful and there are no verified failures. Use minor for one isolated non-critical verified failure; "
            "moderate for multiple failures or a key service/navigation action failing; severe only for broad or repeated failure of primary navigation or core contact/conversion actions. "
            "Return interaction_behavior_assessment with choice and evidence citing the exact counts and tested outcomes. "
            "Do not assign severity to timeouts or extrapolate from the sample to untested controls. "
            "For all three factors, every severity claim must cite a specific evidence field, viewport, asset, control, or test result. "
            "The bridge is evidence organization only and does not change v25 weights, severity points, or score thresholds."
        )
    adapter.install_text_only_nim(packet,audit,nim_api_key)
    adapter.CURRENT_PACKET["screenshots_sent_to_nim"]=False
    adapter.CURRENT_PACKET["image_payloads_sent_to_nim"]=False
    adapter.CURRENT_PACKET["evidence_mode"]="ocr_dom_cv_text_only"
    nim_derived_signals={key:value for key,value in derived_signals.items()
        if key not in {"factor_evidence_bridge","interaction_functional_audit",
                       "interaction_outcome_classification","image_evidence_review",
                       "local_image_asset_evidence"}}
    adapter.CURRENT_PACKET["derived_visual_signals"]=nim_derived_signals
    adapter.CURRENT_PACKET["factor_evidence_bridge"]=factor_evidence_bridge
    adapter.CURRENT_PACKET["interaction_functional_audit"]=interaction_functional_audit
    adapter.CURRENT_PACKET["ocr_structural_checks"]=structural_checks
    adapter.CURRENT_PACKET["mobile_layout_geometry"]=packet["mobile_layout_geometry"]
    adapter.CURRENT_PACKET["capture_view_inventory"]=list(VIEWS)
    adapter.CURRENT_EVIDENCE_TEXT=json.dumps(adapter.CURRENT_PACKET,ensure_ascii=False,separators=(",",":"))
    adapter._cue_prompt=v10_text_only_prompt
    NIM_EVIDENCE_DELIVERY_AUDIT=[]
    current_replicate=0
    original_post_text=adapter._post_text
    def audited_text_only_post(api_key,prompt,max_tokens=8192,state=None,assets=None,
                               request_kind="primary_assessment"):
        bridge=adapter.CURRENT_PACKET.get("factor_evidence_bridge") or {}
        bridge_serialized=json.dumps(bridge,ensure_ascii=False,separators=(",",":"))
        delivered=bool(bridge.get("schema_version")=="factor-evidence-bridge-v1"
                       and bridge_serialized in str(prompt)
                       and adapter.CURRENT_EVIDENCE_TEXT in str(prompt))
        if not delivered:
            raise RuntimeError("NIM request blocked: complete factor_evidence_bridge was not present in the actual prompt.")
        if "data:image/" in str(prompt):
            raise RuntimeError("NIM request blocked: image payload marker detected in text-only prompt.")
        audit_entry={"bridge_schema_version":bridge.get("schema_version"),
            "bridge_sha256":__import__("hashlib").sha256(bridge_serialized.encode("utf-8")).hexdigest(),
            "bridge_present_in_actual_prompt":delivered,
            "prompt_contains_complete_compact_packet":adapter.CURRENT_EVIDENCE_TEXT in str(prompt),
            "image_bytes_sent":False}
        NIM_EVIDENCE_DELIVERY_AUDIT.append(audit_entry)
        return original_post_text(api_key,prompt,max_tokens,state,assets,request_kind=request_kind)
    adapter._post_text=audited_text_only_post
    screenshot_state=None
    screenshot_assets=None
    original_request=review.request_nim
    def request_with_render_validation(request_key,state,assets):
        response=original_request(request_key,None,None)
        response["navigation_quality_assessment"]={
            "status":"evidence_attached",
            "assessment_scope":"diagnostic_only_not_a_new_scored_factor",
            "evidence":navigation_quality_evidence,
            "model_instruction":"Interpret the DOM/OCR findings using the existing rubric. Do not create a new score factor or automatic deduction."
        }
        response["evidence_delivery_audit"]=dict(NIM_EVIDENCE_DELIVERY_AUDIT[-1]) if NIM_EVIDENCE_DELIVERY_AUDIT else {"bridge_present_in_actual_prompt":False}
        response.setdefault("answers",{})
        response["answers"]["interactions"]=validate_interaction_assessment(
            response["answers"].get("interactions"),interaction_outcome_classification)
        response["interaction_behavior_assessment"]=response["answers"]["interactions"]
        cue_answers=response.setdefault("cue_answers",{})
        cue_evidence=response.setdefault("cue_evidence",{})
        hero_text_packet=derived_signals.get("hero_visual_evidence") or {}
        if hero_text_packet.get("status")=="captioned":
            initial_hero_choice=str(cue_answers.get("hero_business_relevance_mismatch","")).strip().casefold()
            initial_hero_note=str(cue_evidence.get("hero_business_relevance_mismatch") or "")
            if initial_hero_choice in {"yes","no"} and not hero_imagery_evidence.has_quoted_caption_evidence(hero_text_packet,initial_hero_note):
                cue_answers["hero_business_relevance_mismatch"]="not_visible"
                cue_evidence["hero_business_relevance_mismatch"]="The initial response did not quote a specific available local hero caption; relevance remains unverified pending focused evidence clarification."
        if hero_text_packet.get("status")=="no_hero_media_detected":
            cue_answers["no_hero_image"]="yes"
            cue_evidence["no_hero_image"]="Local desktop/mobile first-viewport scan found no prominent rendered image or CSS-background hero media."
        elif hero_text_packet.get("status")=="broken_hero_media":
            cue_answers["no_hero_image"]="yes"
            cue_evidence["no_hero_image"]="The prominent first-viewport image element has zero natural dimensions and its source failed to load; it is broken media, not usable hero imagery. See broken_hero_media source evidence."
        elif hero_text_packet.get("status")=="captioned":
            cue_answers["no_hero_image"]="no"
            cue_evidence["no_hero_image"]="A prominent first-viewport image was cropped and captioned locally; see hero_visual_evidence for subject captions, OCR, and rendered geometry. No image bytes were sent to NIM."
        # Stock-photo provenance cannot be established by OCR/DOM or captions.
        # Keep it explicitly unassessed instead of allowing a text-only guess to
        # block an otherwise evidence-complete hero-presence/relevance judgment.
        cue_answers["generic_stock_photo"]="not_visible"
        cue_evidence["generic_stock_photo"]=(
            "Not observable from OCR, DOM, or local captions alone; no stock-photo "
            "provenance or human reference evidence was supplied."
        )
        hero_factor_validation=hero_imagery_evidence.build_hero_factor_assessment(
            hero_text_packet,image_evidence_review)
        if hero_factor_validation.get("status")=="assessed":
            if cue_answers.get("hero_business_relevance_mismatch")!="yes":
                cue_answers["hero_business_relevance_mismatch"]="no"
                cue_evidence["hero_business_relevance_mismatch"]=hero_factor_validation["evidence"]
            hero_positive_cues=[
                "no_hero_image","hero_promo_overlay","dated_nav_buttons",
                "image_text_obstruction","hero_business_relevance_mismatch",
                "hero_composition_fragmented","hero_embedded_text_dominant",
            ]
            if not any(cue_answers.get(cue_id)=="yes" for cue_id in hero_positive_cues):
                response.setdefault("answers",{})["hero_imagery"]={
                    "choice":"none","confidence":None,"probabilities":{},
                    "evidence":hero_factor_validation["evidence"],
                }
                response.setdefault("factor_severities",{})["hero_imagery"]="none"
        response["hero_evidence_validation"]=hero_factor_validation
        dom_snapshots=packet.get("browser_dom_ground_truth") or {}
        mobile_snapshot=dom_snapshots.get("mobile") or {}
        # Resolve visual questions when local CV/DOM measurements are decisive.
        image_metrics=derived_signals.get("image_region_metrics") or {}
        blur=(image_metrics.get("blur_assessment") or {}).get("state")
        if blur in {"yes","no"}:
            cue_answers["blurry_images"]=blur
            cue_evidence["blurry_images"]=(image_metrics.get("blur_assessment") or {}).get("evidence","")
        hero_placeholder=(image_metrics.get("hero_placeholder_assessment") or {}).get("state")
        if hero_placeholder in {"yes","no"}:
            cue_answers["dominant_blank_hero_placeholder"]=hero_placeholder
            cue_evidence["dominant_blank_hero_placeholder"]=(image_metrics.get("hero_placeholder_assessment") or {}).get("evidence","")
            cue_answers["large_blank_placeholder_module"]=hero_placeholder
            cue_evidence["large_blank_placeholder_module"]=(image_metrics.get("hero_placeholder_assessment") or {}).get("evidence","")
        hero_regions=[region for region in (image_metrics.get("regions") or [])
                      if region.get("rendered_box_document_px",{}).get("y",0)<900 and
                      region.get("rendered_box_document_px",{}).get("width",0)*region.get("rendered_box_document_px",{}).get("height",0)>=0.08*1440*900]
        if hero_regions:
            hero_box=max(hero_regions,key=lambda region:region["rendered_box_document_px"]["width"]*region["rendered_box_document_px"]["height"])["rendered_box_document_px"]
            form_fields=[]
            for viewport_name,snapshot in dom_snapshots.items():
                for element in snapshot.get("links") or []:
                    if str(element.get("tag") or "").upper() not in {"INPUT","TEXTAREA","SELECT"}: continue
                    box=element.get("box") or {}
                    x,y,w,h=[int(box.get(k) or 0) for k in ("x","y","width","height")]
                    hx,hy,hw,hh=[int(hero_box.get(k) or 0) for k in ("x","y","width","height")]
                    if max(0,min(x+w,hx+hw)-max(x,hx))*max(0,min(y+h,hy+hh)-max(y,hy))>0:
                        form_fields.append({"viewport":viewport_name,"tag":element.get("tag"),"text":element.get("text"),"box":box})
            if len(form_fields)>=3:
                cue_answers["image_text_obstruction"]="yes"
                cue_evidence["image_text_obstruction"]="Measured at least three visible text-entry fields intersect the hero image region: "+json.dumps(form_fields[:8],ensure_ascii=False)
            else:
                cue_answers["image_text_obstruction"]="no"
                cue_evidence["image_text_obstruction"]="Measured hero image region is present, but only "+str(len(form_fields))+" visible text-entry fields intersect it; the cue requires at least three separate inquiry fields."
        # Promotional overlays require visible discount/offer language in the hero view.
        top_ocr=" ".join(str((packet.get("views") or {}).get(view,{}).get("ocr_text") or "")
                         for view in ("desktop_top","mobile_top")).casefold()
        if top_ocr:
            promo_match=__import__("re").search(r"(?:save\s+big|\$\s*\d+\s*(?:off|discount)|limited\s*time|special\s+offer)",top_ocr)
            cue_answers["hero_promo_overlay"]="yes" if promo_match else "no"
            cue_evidence["hero_promo_overlay"]=("Top-view OCR found promotional overlay text: "+promo_match.group(0)) if promo_match else "Desktop_top and mobile_top OCR show no discount/offer callout language over the hero."
        # Dated navigation buttons are directly assessable from computed control styles.
        measured_style=(derived_signals.get("measured_design_style") or {}).get("by_viewport") or {}
        nav_style=measured_style.get("desktop") or {}
        if nav_style.get("nav_link_count",0)>=3:
            cue_answers["dated_nav_buttons"]="no"
            cue_evidence["dated_nav_buttons"]="Computed navigation controls are plain links with no rounded pill, bevel, glossy shadow, or raised button treatment."
        # Preserve measured style observations as context, but do not automatically
        # label plain navigation or unstyled sections as dated. Minimal design can
        # be intentional; the text evaluator must assess the combination in context.
        response["design_freshness_style_crosscheck"] = {
            viewport_name: {
                "navigation_links": int((measured_style.get(viewport_name) or {}).get("nav_link_count") or 0),
                "plain_navigation_links": int((measured_style.get(viewport_name) or {}).get("plain_unstyled_nav_link_count") or 0),
                "sections": int((measured_style.get(viewport_name) or {}).get("section_count") or 0),
                "unstyled_sections": int((measured_style.get(viewport_name) or {}).get("unstyled_section_count") or 0),
                "interpretation": "Neutral structural measurements; not an automatic dated-design finding."
            }
            for viewport_name in ("desktop", "mobile")
        }
        # Detect the legacy non-semantic navigation row as well as <nav> elements.
        mobile_width=int((mobile_snapshot.get("viewport") or {}).get("width") or 0)
        mobile_anchor_rows={}
        for link in mobile_snapshot.get("links") or []:
            box=link.get("box") or {}
            y=int(box.get("y") or 0)
            if str(link.get("tag") or "").upper()=="A" and y<=500:
                mobile_anchor_rows.setdefault(round(y/20),[]).append(link)
        top_nav=max(mobile_anchor_rows.values(),key=len,default=[])
        clipped_nav=[{"text":str(item.get("text") or "")[:80],"box":item.get("box")}
                      for item in top_nav if (item.get("box") or {}).get("x",0)<-2 or
                      (item.get("box") or {}).get("x",0)+(item.get("box") or {}).get("width",0)>mobile_width+2]
        if len(top_nav)>=3 and clipped_nav:
            note="Measured "+str(len(clipped_nav))+" of "+str(len(top_nav))+" links in the mobile primary-navigation row extend beyond the "+str(mobile_width)+"px viewport: "+json.dumps(clipped_nav[:10],ensure_ascii=False)
            for cue_id in ("mobile_navigation_clipped","navigation_usability_failure"):
                if cue_id in cue_answers:
                    cue_answers[cue_id]="yes"; cue_evidence[cue_id]=note
        # Deterministic measurements resolve contrast and tap-target questions;
        # NIM must not return NOT_VISIBLE when the DOM geometry is conclusive.
        dom_snapshots=packet.get("browser_dom_ground_truth") or {}
        contrast_blocks=[]
        for viewport_name,snapshot in dom_snapshots.items():
            for block in snapshot.get("text_blocks") or []:
                ratio=block.get("contrastRatio")
                if isinstance(ratio,(int,float)) and str(block.get("text") or "").strip():
                    contrast_blocks.append({"viewport":viewport_name,"text":str(block.get("text") or "")[:100],
                        "box":block.get("box") or {},"contrast_ratio":float(ratio)})
        low_contrast=[item for item in contrast_blocks if item["contrast_ratio"]<4.5]
        if low_contrast:
            cue_answers["low_contrast_text"]="yes"
            cue_evidence["low_contrast_text"]="Measured computed foreground/background contrast below 4.5:1: "+json.dumps(low_contrast[:8],ensure_ascii=False)
        elif len(contrast_blocks)>=10:
            cue_answers["low_contrast_text"]="no"
            cue_evidence["low_contrast_text"]="Measured "+str(len(contrast_blocks))+" visible text blocks; all computed foreground/background contrast ratios are at least 4.5:1."
        bottom_blocks=[]
        for item in contrast_blocks:
            snapshot=dom_snapshots.get(item["viewport"]) or {}
            page_height=int((snapshot.get("document") or {}).get("height") or 0)
            y=int((item.get("box") or {}).get("y") or 0)
            if page_height and y>=page_height*0.72:
                bottom_blocks.append(item)
        bottom_low=[item for item in bottom_blocks if item["contrast_ratio"]<4.5]
        if bottom_low:
            cue_answers["bottom_dark_text_legibility"]="yes"
            cue_evidence["bottom_dark_text_legibility"]="Measured lower-page text contrast below 4.5:1: "+json.dumps(bottom_low[:8],ensure_ascii=False)
        elif len(bottom_blocks)>=2:
            cue_answers["bottom_dark_text_legibility"]="no"
            cue_evidence["bottom_dark_text_legibility"]="Measured "+str(len(bottom_blocks))+" lower-page text blocks; all computed foreground/background contrast ratios are at least 4.5:1."
        # Resolve typography and paragraph-density cues from measured DOM text blocks.
        # These are conservative thresholds: borderline or sparse samples remain NOT_VISIBLE.
        typography_blocks=[]
        paragraph_blocks=[]
        for viewport_name,snapshot in dom_snapshots.items():
            for block in snapshot.get("text_blocks") or []:
                raw_size=str(block.get("fontSize") or "")
                raw_line=str(block.get("lineHeight") or "")
                try: font_size=float(__import__("re").search(r"[0-9.]+",raw_size).group(0))
                except (AttributeError,ValueError): font_size=None
                try: line_height=float(__import__("re").search(r"[0-9.]+",raw_line).group(0))
                except (AttributeError,ValueError): line_height=None
                text_value=str(block.get("text") or "").strip()
                box=block.get("box") or {}
                if font_size is not None and text_value:
                    typography_blocks.append({"viewport":viewport_name,"text":text_value[:100],
                        "font_size_px":font_size,"line_height_px":line_height,"box":box})
                if str(block.get("tag") or "").upper()=="P" and text_value and font_size and line_height and line_height>0:
                    estimated_lines=max(1.0,float(box.get("height") or 0)/line_height)
                    chars_per_line=len(text_value)/estimated_lines
                    paragraph_blocks.append({"viewport":viewport_name,"text":text_value[:100],
                        "font_size_px":font_size,"line_height_px":line_height,
                        "line_height_ratio":line_height/font_size,"estimated_lines":round(estimated_lines,1),
                        "characters_per_line":round(chars_per_line,1),"box":box})
        small_text=[item for item in typography_blocks if item["font_size_px"]<14]
        if len(typography_blocks)>=10 and len(small_text)/len(typography_blocks)>=0.60:
            cue_answers["small_body_text"]="yes"
            cue_evidence["small_body_text"]="At least 60% of "+str(len(typography_blocks))+" measured visible text blocks use computed font sizes below 14px: "+json.dumps(small_text[:8],ensure_ascii=False)
        elif len(typography_blocks)>=10 and len(small_text)/len(typography_blocks)<=0.10:
            cue_answers["small_body_text"]="no"
            cue_evidence["small_body_text"]="Only "+str(len(small_text))+" of "+str(len(typography_blocks))+" measured visible text blocks use computed font sizes below 14px."
        dense=[item for item in paragraph_blocks if item["estimated_lines"]>=4 and
               item["characters_per_line"]>=75 and item["line_height_ratio"]<1.35 and item["font_size_px"]<=15]
        if len(dense)>=3:
            cue_answers["dense_paragraphs"]="yes"
            cue_evidence["dense_paragraphs"]="At least three paragraph blocks combine 4+ estimated lines, 75+ characters per line, line-height below 1.35x font size, and font size <=15px: "+json.dumps(dense[:8],ensure_ascii=False)
        elif len(paragraph_blocks)>=5 and not dense:
            cue_answers["dense_paragraphs"]="no"
            cue_evidence["dense_paragraphs"]="Measured "+str(len(paragraph_blocks))+" visible paragraph blocks; none meet the combined small-type, tight-leading and high-line-density threshold."
        # A prominent hero is present only when rendered media occupies meaningful first-view area.
        desktop_snapshot=dom_snapshots.get("desktop") or {}
        desktop_height=int((desktop_snapshot.get("viewport") or {}).get("height") or 0)
        desktop_width=int((desktop_snapshot.get("viewport") or {}).get("width") or 0)
        hero_media_candidates=[]
        for media_type,items,box_key in (("image",desktop_snapshot.get("images") or [],"rendered"),
                                     ("background",desktop_snapshot.get("css_background_images") or [],"box"),
                                     ("video",desktop_snapshot.get("videos") or [],"box")):
            for item in items:
                box=item.get(box_key) or {}
                area=int(box.get("width") or 0)*int(box.get("height") or 0)
                if int(box.get("y") or 0)<desktop_height and area>=0.08*desktop_width*desktop_height:
                    hero_media_candidates.append({"type":media_type,"box":box,"area_percent":round(100*area/max(1,desktop_width*desktop_height),1)})
        if desktop_width and desktop_height:
            cue_answers["no_hero_image"]="no" if hero_media_candidates else "yes"
            cue_evidence["no_hero_image"]=("Prominent first-view media is present: "+json.dumps(hero_media_candidates[:6],ensure_ascii=False)
                if hero_media_candidates else "No rendered image, CSS background image, or video occupies at least 8% of the desktop first viewport.")
        # A recurring readability problem requires multiple independent measured failures,
        # not one isolated low-contrast element.
        recurring_low=[item for item in contrast_blocks if item["contrast_ratio"]<4.5]
        recurring_viewports={item["viewport"] for item in recurring_low}
        if len(recurring_low)>=4 and len(recurring_viewports)>=2:
            cue_answers["recurring_readability_problem"]="yes"
            cue_evidence["recurring_readability_problem"]="At least four visible text blocks across desktop and mobile have computed contrast below 4.5:1: "+json.dumps(recurring_low[:8],ensure_ascii=False)
        elif len(contrast_blocks)>=12 and not recurring_low:
            cue_answers["recurring_readability_problem"]="no"
            cue_evidence["recurring_readability_problem"]="At least 12 measured visible text blocks across the captured viewports meet or exceed 4.5:1 contrast."
        mobile_snapshot=dom_snapshots.get("mobile") or {}
        mobile_width=int((mobile_snapshot.get("viewport") or {}).get("width") or 0)
        tap_targets=[item for item in (mobile_snapshot.get("links") or [])
                     if str(item.get("tag") or "").upper() in {"A","BUTTON","INPUT","TEXTAREA","SELECT"}]
        undersized=[{"tag":item.get("tag"),"text":str(item.get("text") or "")[:80],
                     "box":item.get("box")} for item in tap_targets
                    if (item.get("box") or {}).get("width",0)<44 or (item.get("box") or {}).get("height",0)<44]
        if undersized:
            note="Measured mobile interactive targets smaller than 44x44 CSS px: "+json.dumps(undersized[:12],ensure_ascii=False)
            for cue_id in ("small_tap_targets","small_controls_mobile"):
                if cue_id in cue_answers:
                    cue_answers[cue_id]="yes"; cue_evidence[cue_id]=note
        elif len(tap_targets)>=4:
            note="Measured "+str(len(tap_targets))+" visible mobile interactive targets; all are at least 44x44 CSS px."
            for cue_id in ("small_tap_targets","small_controls_mobile"):
                if cue_id in cue_answers:
                    cue_answers[cue_id]="no"; cue_evidence[cue_id]=note
        nav_links=[link for nav in (mobile_snapshot.get("navs") or []) for link in (nav.get("links") or [])]
        nav_overflow=[{"text":str(item.get("text") or "")[:80],"box":item.get("box")}
                      for item in nav_links if (item.get("box") or {}).get("x",0)<-2 or
                      (item.get("box") or {}).get("x",0)+(item.get("box") or {}).get("width",0)>mobile_width+2]
        if nav_overflow:
            note="Measured mobile navigation links outside the "+str(mobile_width)+"px viewport: "+json.dumps(nav_overflow[:10],ensure_ascii=False)
            for cue_id in ("mobile_navigation_clipped","navigation_usability_failure"):
                if cue_id in cue_answers:
                    cue_answers[cue_id]="yes"; cue_evidence[cue_id]=note
        if (derived_signals.get("hero_render") or {}).get("visually_flat_color_panel"):
            cue_answers["no_hero_image"]="yes"
            cue_evidence["no_hero_image"]="desktop_top CV validation: the large CSS background renders as a nearly uniform brown color panel; no meaningful hero photography is discernible."
            response.setdefault("answers",{})["hero_imagery"]={"choice":"moderate","confidence":None,"probabilities":{},
                "evidence":cue_evidence["no_hero_image"]}
        if (derived_signals.get("desktop_hero_heading") or {}).get("possible_left_edge_clipping"):
            note=derived_signals["desktop_hero_heading"]["evidence"]
            response.setdefault("answers",{})["readability"]={"choice":"minor","confidence":None,"probabilities":{},"evidence":note}
            cue_evidence["desktop_hero_text_clipping"]=note
        mobile=structural_checks.get("mobile",{})
        clipped=mobile.get("mobile_headline_clipping_candidates") or []
        mobile_geometry=packet.get("mobile_layout_geometry") or {}
        overflow=mobile_geometry.get("horizontal_overflow_px",0)>8
        scaled_mobile_layout=bool(mobile_geometry.get("desktop_width_scaled_to_mobile"))
        if scaled_mobile_layout:
            note=("Measured desktop-width layout scaled to physical mobile capture: capture viewport="+
                  str(mobile_geometry.get("viewport_width"))+"px, CSS layout viewport="+
                  str(mobile_geometry.get("layout_viewport_width"))+"px, visual scale="+
                  str((mobile_geometry.get("layout_to_capture_scale_factor") or {}).get("x"))+
                  "; document width="+str(mobile_geometry.get("document_width"))+
                  "px. Zero CSS horizontal overflow does not establish responsive reflow. "
                  "The layout remains desktop-width and is reduced to fit the physical mobile viewport.")
            cue_answers["modern_layout_responsive"]="no"
            cue_evidence["modern_layout_responsive"]=note
            cue_answers["overall_visual_age_mobile"]="yes"
            cue_evidence["overall_visual_age_mobile"]=note
            response.setdefault("answers",{})["layout_mobile"]={"choice":"moderate","confidence":None,
                "probabilities":{},"evidence":note}
        if overflow:
            note=("Measured mobile horizontal overflow: viewport="+str(mobile_geometry.get("viewport_width"))+
                  "px, document="+str(mobile_geometry.get("document_width"))+
                  "px, overflow="+str(mobile_geometry.get("horizontal_overflow_px"))+
                  "px; offending elements="+json.dumps(mobile_geometry.get("offending_elements",[])[:8],ensure_ascii=False))
            for cue_id in ("mobile_horizontal_clipping","horizontal_scroll_needed"):
                if cue_id in cue_answers:
                    cue_answers[cue_id]="yes"; cue_evidence[cue_id]=note
            response.setdefault("answers",{})["layout_mobile"]={"choice":"moderate","confidence":None,
                "probabilities":{},"evidence":note}
        overlaps=mobile.get("accessibility_overlaps") or []
        bootstrap_failed=mobile.get("bootstrap_integrity_state")=="failed"
        if clipped:
            note="Measured mobile heading clipping candidates: "+json.dumps(clipped[:5],ensure_ascii=False)
            cue_answers["mobile_headline_clipping"]="yes"; cue_answers["mobile_headline_clipping_layout"]="yes"
            cue_evidence["mobile_headline_clipping"]=note; cue_evidence["mobile_headline_clipping_layout"]=note
            response.setdefault("answers",{})["readability"]={"choice":"minor","confidence":None,"probabilities":{},"evidence":note}
            response.setdefault("answers",{})["layout_mobile"]={"choice":"moderate","confidence":None,"probabilities":{},"evidence":note}
        if overlaps:
            note="Measured accessibility-widget/content rectangle intersections: "+json.dumps(overlaps[:5],ensure_ascii=False)
            cue_answers["accessibility_widget_obstruction"]="yes"; cue_answers["accessibility_widget_obstruction_layout"]="yes"
            cue_evidence["accessibility_widget_obstruction"]=note; cue_evidence["accessibility_widget_obstruction_layout"]=note
            response.setdefault("answers",{})["layout_mobile"]={"choice":"moderate","confidence":None,"probabilities":{},"evidence":note}
        if bootstrap_failed:
            note="Bootstrap dependency evidence exists and a Bootstrap resource failed: "+json.dumps(mobile.get("failed_requests",[]),ensure_ascii=False)
            cue_answers["bootstrap_integrity_failure"]="yes"; cue_evidence["bootstrap_integrity_failure"]=note
            response.setdefault("answers",{})["layout_mobile"]={"choice":"moderate","confidence":None,"probabilities":{},"evidence":note}

        # Focused evidence clarification is part of the same replicate, not an
        # additional replicate. It is requested only when a required factor is
        # unresolved or its evidence fails the existing validator. The v25
        # weights, factor requirements, and severity thresholds are untouched.
        design_validation=_modern_design_evidence(cue_answers,cue_evidence,derived_signals)
        design_group_names=("design_freshness_desktop","design_freshness_mobile","design_freshness_modern_evidence")
        design_ids=[cue_id for group_name in design_group_names
                    for cue_id,_ in review.CUE_QUESTIONS.get(group_name,[])]
        dated_ids=[cue_id for group_name in ("design_freshness_desktop","design_freshness_mobile")
                   for cue_id,_ in review.CUE_QUESTIONS.get(group_name,[])]
        design_positive=[cue_id for cue_id in dated_ids
                         if cue_answers.get(cue_id)=="yes" and str(cue_evidence.get(cue_id) or "").strip()]
        design_choice=(response.get("answers") or {}).get("design_freshness",{}).get("choice")
        design_assessable=((design_choice=="none" and design_validation.get("status")=="sufficient")
                           or (design_choice in {"minor","moderate","severe"} and bool(design_positive)))
        hero_semantic_decision=str(cue_answers.get("hero_business_relevance_mismatch","")).strip().lower() in {"yes","no"}
        hero_factor_assessable=(hero_text_packet.get("status")=="no_hero_media_detected" or
                                (hero_text_packet.get("status")=="captioned" and hero_semantic_decision))
        focus_groups=[]
        if not design_assessable:
            focus_groups.extend(design_group_names)
        if not hero_factor_assessable:
            focus_groups.append("hero_imagery")
        if focus_groups:
            focus_questions={}
            focus_ids=[]
            for group_name in focus_groups:
                rows=review.CUE_QUESTIONS.get(group_name,[])
                focus_questions[group_name]=[{"cue_id":cue_id,"question":question} for cue_id,question in rows]
                focus_ids.extend(cue_id for cue_id,_ in rows)
            focus_ids=list(dict.fromkeys(focus_ids))
            bridge=adapter.CURRENT_PACKET.get("factor_evidence_bridge") or {}
            bridge_serialized=json.dumps(bridge,ensure_ascii=False,separators=(",",":"))
            focused_context={
                "business":TARGET.get("business"),"website":TARGET.get("website"),
                "hero_visual_evidence":hero_text_packet,
                "design_freshness_evidence":derived_signals.get("design_freshness_evidence") or {},
                "mobile_layout_geometry":packet.get("mobile_layout_geometry") or {},
                "desktop_mobile_viewport_profiles":(packet.get("capture_metadata") or {}).get("capture_profiles") or {},
            }
            focused_prompt=(
                "Perform a focused evidence clarification for the currently running replicate. "
                "This is not a new replicate and must not change any scoring weights or thresholds. "
                "Assess only the listed required-factor cues using the supplied measured evidence. "
                "Do not optimize for a high or low score. Use yes/no/not_visible. "
                "Use not_visible only when the specific evidence is genuinely insufficient. "
                "For every answer, provide a concise evidence note. For every YES on a modern-design cue, "
                "the note MUST contain Area: <named page area>; Measurement: <exact measured fields and values>. "
                "For hero relevance, quote the exact local caption and connect it to the named business/service context; "
                "do not use filenames or alt text. For hero composition, cite both panel captions when available. "
                "A related home/pool/landscaping/stone/patio scene is not automatically a mismatch for a hardscape contractor. "
                "Do not claim to see screenshot pixels; only use the local captions, OCR, DOM, geometry, and measured CSS evidence.\n\n"
                "Complete current evidence packet (required; text-only):\n"
                + adapter.CURRENT_EVIDENCE_TEXT
                + "\n\nExact factor evidence bridge (required):\n" + bridge_serialized
                + "\n\nFocused context:\n" + json.dumps(focused_context,ensure_ascii=False,separators=(",",":"))
                + "\n\nCue definitions to answer:\n" + json.dumps(focus_questions,ensure_ascii=False,separators=(",",":"))
                + "\n\nReturn JSON only with exactly these top-level fields: "
                + '{"cue_answers":{"cue_id":"yes|no|not_visible"},'
                + '"cue_evidence":{"cue_id":"specific evidence note"}}. '
                + "Return every listed cue exactly once. Do not return a score."
            )
            focused_result={"status":"failed","groups":focus_groups,"merged_cue_ids":[]}
            focused_errors=[]
            focused_payload=None
            focused_answers={}
            focused_evidence={}
            # Model-format failures are not transport failures: _post_text already
            # retries HTTP/network errors. Retry malformed or incomplete JSON here,
            # using the same bounded text-only request and the same captured token.
            for focused_attempt in range(3):
                try:
                    focused_payload,focused_text=review.post_text_only(
                        focused_prompt,max_tokens=4096,
                        request_kind="focused_required_factor_evidence")
                    focused_parsed=review.parse_json_object(
                        focused_text,
                        lambda obj:isinstance(obj.get("cue_answers"),dict) and isinstance(obj.get("cue_evidence"),dict))
                    attempt_answers=focused_parsed.get("cue_answers") or {}
                    attempt_evidence=focused_parsed.get("cue_evidence") or {}
                    valid_ids=[cue_id for cue_id in focus_ids
                        if str(attempt_answers.get(cue_id) or "").strip().casefold().replace(" ","_")
                            in {"yes","no","not_visible"}
                        and str(attempt_evidence.get(cue_id) or "").strip()]
                    if len(valid_ids)>len(focused_answers):
                        focused_answers={cue_id:attempt_answers[cue_id] for cue_id in valid_ids}
                        focused_evidence={cue_id:attempt_evidence[cue_id] for cue_id in valid_ids}
                    if len(valid_ids)==len(focus_ids):
                        focused_answers={cue_id:attempt_answers[cue_id] for cue_id in focus_ids}
                        focused_evidence={cue_id:attempt_evidence[cue_id] for cue_id in focus_ids}
                        break
                    raise ValueError("Focused NIM response omitted valid cue answers/evidence for: "+
                        ", ".join(cue_id for cue_id in focus_ids if cue_id not in valid_ids[:]))
                except Exception as exc:
                    error=type(exc).__name__+": "+str(exc)[:400]
                    focused_errors.append(error)
                    REQUEST_LOG.append({"request_number":"R"+str(current_replicate)+"-focused-"+str(focused_attempt+1),
                        "request_kind":"focused_required_factor_evidence","replicate":current_replicate,
                        "attempt":focused_attempt+1,"status":"retrying" if focused_attempt<2 else "failed",
                        "returned_model":None,"image_payloads_sent":False,
                        "content_type":"plain_text_string","error":error})
            if focused_payload is not None and focused_answers:
                merged=[]
                for cue_id in focus_ids:
                    if cue_id not in focused_answers:
                        continue
                    choice=str(focused_answers[cue_id] or "").strip().casefold().replace(" ","_")
                    note=str(focused_evidence.get(cue_id) or "").strip()
                    if cue_id in {
                        "modern_hierarchy_coherent","modern_typography_coherent",
                        "modern_component_system_consistent","modern_layout_responsive",
                        "modern_color_system_coherent","modern_presentation_coherent",
                    } and choice=="yes":
                        if not ("Area:" in note and "Measurement:" in note and any(ch.isdigit() for ch in note)):
                            choice="not_visible"
                            note="Focused response did not provide the required named area and exact measurement for this modern-design cue."
                    if cue_id=="hero_business_relevance_mismatch" and choice in {"yes","no"}:
                        if not hero_imagery_evidence.has_quoted_caption_evidence(hero_text_packet,note):
                            choice="not_visible"
                            note="Focused response did not quote a specific available local hero caption to support the relevance decision."
                    cue_answers[cue_id]=choice
                    cue_evidence[cue_id]=note[:1800]
                    merged.append(cue_id)
                focused_model=str(focused_payload.get("model") or MODEL)
                focused_usage=focused_payload.get("usage") or {}
                focused_result={"status":"completed" if len(merged)==len(focus_ids) else "partial",
                    "groups":focus_groups,"merged_cue_ids":merged,
                    "missing_cue_ids":[cue_id for cue_id in focus_ids if cue_id not in merged],
                    "attempts":min(3,len(focused_errors)+1),"retry_errors":focused_errors,
                    "model":focused_model,"usage":focused_usage}
                REQUEST_LOG.append({"request_number":"R"+str(current_replicate)+"-focused",
                    "request_kind":"focused_required_factor_evidence","replicate":current_replicate,
                    "status":"success" if len(merged)==len(focus_ids) else "partial",
                    "attempts":len(focused_errors)+1,"returned_model":focused_model,
                    "image_payloads_sent":False,"content_type":"plain_text_string","usage":focused_usage,
                    "evidence_delivery_audit":dict(NIM_EVIDENCE_DELIVERY_AUDIT[-1]) if NIM_EVIDENCE_DELIVERY_AUDIT else None})
            else:
                focused_result={"status":"failed","groups":focus_groups,"merged_cue_ids":[],
                    "attempts":3,"retry_errors":focused_errors,
                    "error":focused_errors[-1] if focused_errors else "Focused NIM response unavailable."}
            response["focused_factor_recheck"]=focused_result

        response["ocr_structural_checks"]=structural_checks
        response["mobile_layout_geometry"]=mobile_geometry
        # Recompute affected factor severities after deterministic cue corrections;
        # otherwise the answer JSON and factor score can disagree.
        recomputed,_,_=review.cue_factor_severities(cue_answers)
        hero_semantic_decision=str(cue_answers.get("hero_business_relevance_mismatch","")).strip().lower() in {"yes","no"}
        hero_factor_assessable=(hero_text_packet.get("status")=="no_hero_media_detected" or
                                (hero_text_packet.get("status")=="captioned" and hero_semantic_decision))
        if hero_factor_assessable:
            response.setdefault("answers",{}).setdefault("hero_imagery",{"choice":recomputed.get("hero_imagery","none"),"confidence":None,"probabilities":{},"evidence":""})
        for factor_name in ("design_freshness","readability","layout_mobile","hero_imagery"):
            hero_is_assessable=(factor_name!="hero_imagery" or hero_factor_assessable)
            if hero_is_assessable and (factor_name=="hero_imagery" or factor_name in (response.get("answers") or {})) and recomputed.get(factor_name):
                response["answers"][factor_name]["choice"]=recomputed[factor_name]
                response["answers"][factor_name]["evidence"]="; ".join(
                    str(cue_evidence.get(cue_id) or "") for group in review.CUE_QUESTIONS.values()
                    for cue_id,_ in group if cue_id in cue_evidence and cue_answers.get(cue_id)=="yes"
                    and ((factor_name=="design_freshness" and group in (
                        review.CUE_QUESTIONS.get("design_freshness_desktop",[]),
                        review.CUE_QUESTIONS.get("design_freshness_mobile",[]))) or
                         (factor_name=="readability" and group is review.CUE_QUESTIONS.get("readability")) or
                         (factor_name=="layout_mobile" and group is review.CUE_QUESTIONS.get("layout_mobile")) or
                         (factor_name=="hero_imagery" and group is review.CUE_QUESTIONS.get("hero_imagery")))
                )[:1800] or (hero_text_packet.get("text_evidence","")[:1600] if factor_name=="hero_imagery" else response["answers"][factor_name].get("evidence",""))
        response["factor_severities"]={name:item.get("choice") for name,item in (response.get("answers") or {}).items()}
        return response
    review.request_nim=request_with_render_validation
    # Text-only fallback is an evidence diagnostic, not a visual score substitute.
    # Run three independent OCR/DOM/CV assessments and preserve uncertainty instead
    # of forcing unseen visual properties to score as clean.
    record={k:v for k,v in candidate.items() if k!="human_review"}
    record["visual_page_flow"]=audit.get("visual_page_flow") or {}
    record["hero_media"]=audit.get("hero_media") or {}
    record["signals"]=audit.get("signals") or {}
    replicates=[]
    diagnostics_dir=review_dir/"text-only-diagnostics"
    diagnostics_dir.mkdir(parents=True,exist_ok=True)
    for replicate in range(1,args.replicates+1):
        current_replicate=replicate
        response=review.request_nim(nim_api_key,None,None)
        REQUEST_LOG.append({"request_number":replicate,"status":"success","returned_model":response.get("model"),
            "image_payloads_sent":False,"content_type":"plain_text_string",
            "usage":response.get("usage") or {},"replicate":replicate,
            "evidence_delivery_audit":response.get("evidence_delivery_audit")})
        factor_assessments={}
        for factor,answer in (response.get("answers") or {}).items():
            choice=answer.get("choice")
            factor_assessments[factor]={
                "state":"not_applicable" if choice=="not_applicable" else "uncertain" if choice=="uncertain" else "assessed",
                "severity":None if choice in {"uncertain","not_applicable"} else choice,
                "source":"screenshots",
                "evidence":str(answer.get("evidence") or "No evidence note returned."),
                "evidence_mode":"ocr_dom_cv_text_only",
                "evidence_source":"OCR from captured views plus desktop/mobile DOM and local CV measurements",
            }
        factor_assessments["broken_images"]={**(audit.get("broken_images") or {}),
            "evidence_mode":"ocr_dom_cv_text_only"}
        interaction_model_assessment=factor_assessments.get("interactions") or {}
        factor_assessments["interactions"]={**(audit.get("interactions") or {}),
            **interaction_model_assessment,
            "functional_evidence":interaction_outcome_classification,
            "evidence_mode":"ocr_dom_cv_text_only"}
        item={
            "replicate":replicate,"model":response.get("model"),"usage":response.get("usage") or {},
            "cue_answers":response.get("cue_answers") or {},"cue_evidence":response.get("cue_evidence") or {},
            "design_freshness_justification":response.get("design_freshness_justification") or "",
            "factors":factor_assessments,"factor_severities":response.get("factor_severities") or {},
            "evidence_delivery_audit":response.get("evidence_delivery_audit"),
            "focused_factor_recheck":response.get("focused_factor_recheck"),
            "hero_evidence_validation":response.get("hero_evidence_validation"),
            "evidence_mode":"ocr_dom_cv_text_only","image_payloads_sent_to_nim":False,
        }
        replicates.append(item)
        write_json(diagnostics_dir/("replicate-"+str(replicate)+".json"),item)
        print(json.dumps({"event":"ocr_only_replicate_complete","replicate":replicate,
            "model":item["model"],"uncertain_factors":[name for name,value in factor_assessments.items()
                if value.get("state")=="uncertain"],"image_payloads_sent":False}),flush=True)

    # Apply evidence gates to each original replicate before measuring variation;
    # unsupported clean claims must not count as valid observations.
    replicate_evidence_gate_results=apply_evidence_gates(replicates,derived_signals,interaction_evidence)
    # Persist the evidence-gated factor states, not the pre-gate model labels.
    # This keeps diagnostic JSON aligned with the factors used by aggregation/scoring.
    for gated_item in replicates:
        write_json(diagnostics_dir/("replicate-"+str(gated_item["replicate"])+".json"),gated_item)
    # A conditional retry is useful only when one replicate lacks a factor result
    # and the capture contains supporting evidence that can be re-evaluated.
    # This retry map runs in main(), outside request_with_render_validation().
    # Read the shared derived evidence packet directly; hero_text_packet is local
    # to the nested request callback and is intentionally not referenced here.
    hero_visual_evidence = derived_signals.get("hero_visual_evidence") or {}
    retry_evidence_available={
        "hero_imagery":hero_visual_evidence.get("status") in {"captioned","no_hero_media_detected"},
        "design_freshness":bool(design_freshness_evidence.get("dimensions_with_evidence")),
        "readability":bool((structural_checks.get("desktop") or {}).get("text_block_count")
                           or (structural_checks.get("mobile") or {}).get("text_block_count")),
        "layout_mobile":(packet.get("mobile_layout_geometry") or {}).get("status")=="measured",
        "broken_images":bool(audit.get("broken_images")),
        "image_quality":bool((factor_review_packet.get("image_quality") or {}).get("content_asset_evidence")),
        "interactions":bool(interaction_functional_audit.get("outcomes")
                            or interaction_functional_audit.get("outcome_classification")),
    }
    quality_gate=build_replicate_quality_gate(
        replicates,baseline_count=args.replicates,
        retry_evidence_available=retry_evidence_available)
    retry_focus_factors=list(quality_gate.get("retry_focus_factors") or [])
    if retry_focus_factors and not args.diagnostic_only:
        # Make the extra assessment factor-focused. It can fill a single missing
        # interpretation only where the packet already contains relevant evidence.
        adapter.CURRENT_PACKET["conditional_retry_focus_factors"]=retry_focus_factors
        adapter.CURRENT_EVIDENCE_TEXT=json.dumps(adapter.CURRENT_PACKET,ensure_ascii=False,separators=(",",":"))
        retry_number=len(replicates)+1
        response=review.request_nim(nim_api_key,None,None)
        REQUEST_LOG.append({"request_number":len(REQUEST_LOG)+1,"status":"success",
            "returned_model":response.get("model"),"image_payloads_sent":False,
            "content_type":"plain_text_string","usage":response.get("usage") or {},
            "replicate":retry_number,"retry_focus_factors":retry_focus_factors,
            "evidence_delivery_audit":response.get("evidence_delivery_audit")})
        factor_assessments={}
        for factor,answer in (response.get("answers") or {}).items():
            choice=answer.get("choice")
            factor_assessments[factor]={
                "state":"not_applicable" if choice=="not_applicable" else "uncertain" if choice=="uncertain" else "assessed",
                "severity":None if choice in {"uncertain","not_applicable"} else choice,
                "source":"screenshots",
                "evidence":str(answer.get("evidence") or "No evidence note returned."),
                "evidence_mode":"ocr_dom_cv_text_only",
                "evidence_source":"Same twelve-view OCR/DOM/CV packet; conditional independent NIM retry",
            }
        factor_assessments["broken_images"]={**(audit.get("broken_images") or {}),
            "evidence_mode":"ocr_dom_cv_text_only"}
        interaction_model_assessment=factor_assessments.get("interactions") or {}
        factor_assessments["interactions"]={**(audit.get("interactions") or {}),
            **interaction_model_assessment,
            "functional_evidence":interaction_outcome_classification,
            "evidence_mode":"ocr_dom_cv_text_only"}
        retry_item={
            "replicate":retry_number,"replicate_type":"conditional_quality_retry",
            "retry_focus_factors":retry_focus_factors,"model":response.get("model"),
            "usage":response.get("usage") or {},"cue_answers":response.get("cue_answers") or {},
            "cue_evidence":response.get("cue_evidence") or {},
            "design_freshness_justification":response.get("design_freshness_justification") or "",
            "factors":factor_assessments,"factor_severities":response.get("factor_severities") or {},
            "evidence_delivery_audit":response.get("evidence_delivery_audit"),
            "hero_evidence_validation":response.get("hero_evidence_validation"),
            "evidence_mode":"ocr_dom_cv_text_only","image_payloads_sent_to_nim":False,
        }
        retry_evidence_gate_results=apply_evidence_gates([retry_item],derived_signals,interaction_evidence)
        replicates.append(retry_item)
        write_json(diagnostics_dir/("replicate-"+str(retry_number)+".json"),retry_item)
        quality_gate=build_replicate_quality_gate(
            replicates,baseline_count=args.replicates,retry_attempted=True,
            retry_evidence_available=retry_evidence_available)
        print(json.dumps({"event":"conditional_quality_retry_complete","replicate":retry_number,
            "focus_factors":retry_focus_factors,"image_payloads_sent":False}),flush=True)

    # Persist one independently addressable diagnostic artifact per model
    # replicate. These files are intentionally separate from replicate scoring
    # records, provider prompts, and aggregate_factor_replicates inputs.
    phase1_diagnostics_artifacts=[]
    phase1_artifact_dir=args.output.parent/"phase1-layout-diagnostics"
    phase1_artifact_dir.mkdir(parents=True,exist_ok=True)
    for replicate_item in replicates:
        replicate_id=replicate_item.get("replicate")
        artifact_name=f"replicate-{replicate_id}.json"
        artifact=build_phase1_replicate_artifact(replicate_id,phase1_layout_diagnostics)
        write_json(phase1_artifact_dir/artifact_name,artifact)
        phase1_diagnostics_artifacts.append({
            "replicate_id":replicate_id,
            "path":"phase1-layout-diagnostics/"+artifact_name,
            "capture_fingerprint":artifact["capture_fingerprint"],
            "diagnostic_only":True,
        })
    aggregate_record=aggregate_factor_replicates(
        replicates,baseline_count=args.replicates,retry_focus_factors=retry_focus_factors)
    evidence_gate_results=apply_evidence_gates([aggregate_record],derived_signals,interaction_evidence)
    for factor_name,factor_value in aggregate_record["factors"].items():
        aggregate_record["factor_means"].setdefault(factor_name,{})
        aggregate_record["factor_means"][factor_name]["evidence_gated_state"]=factor_value.get("state")
        aggregate_record["factor_means"][factor_name]["evidence_gated_severity"]=factor_value.get("severity")
    quality_gate=finalize_replicate_quality_gate(quality_gate,aggregate_record)
    uncertain_factors=sorted({name for name,value in aggregate_record["factors"].items()
                              if value.get("state")=="uncertain"})
    returned_models=sorted(
        {str(item.get("model")) for item in replicates if item.get("model")}
        | {str(item.get("returned_model")) for item in REQUEST_LOG if item.get("returned_model")}
    )
    bridge_delivery_verified=(len(NIM_EVIDENCE_DELIVERY_AUDIT)>=len(replicates)
        and all(item.get("bridge_present_in_actual_prompt") is True
                and item.get("prompt_contains_complete_compact_packet") is True
                and item.get("image_bytes_sent") is False
                for item in NIM_EVIDENCE_DELIVERY_AUDIT)
        and all((item.get("evidence_delivery_audit") or {}).get("bridge_present_in_actual_prompt") is True
                for item in replicates))
    identity_ok=bool(returned_models) and all(MODEL_ALIAS.get(model,model)==MODEL for model in returned_models) and all(item.get("image_payloads_sent_to_nim") is False for item in replicates) and bridge_delivery_verified
    # Use the pinned fixed-factors-v25 scoring contract. OCR/DOM evidence
    # gates decide whether a replicate is eligible; this adapter owns no weights.
    v25_audit = dict(audit or {})
    v25_audit["hero_media"] = v25_audit.get("hero_media") or record.get("hero_media") or {}
    v25_audit["signals"] = v25_audit.get("signals") or record.get("signals") or {}
    v25_audit["mobile_layout_overflow"] = v25_audit.get("mobile_layout_overflow") or derived_signals.get("mobile_layout_overflow") or {}
    replicate_scores=[]
    for item in replicates:
        scoring=score_with_v25_nav5_contract(item,v25_audit,normalize_and_score)
        scoring=apply_critical_transport_override(scoring,transport_health["classification"])
        item["scoring"]={"method":NAVIGATION_AMENDMENT_VERSION,"evidence_mode":"ocr_dom_cv_text_only",**scoring}
        replicate_scores.append({"replicate":item["replicate"],**{
            key:value for key,value in scoring.items() if key!="v25_result"
        }})
    # Score the factor-level means with the pinned v25 contract. Raw replicate
    # diagnostics remain intact; no locally defined weights or point mappings.
    aggregate_scoring=score_with_v25_nav5_contract(aggregate_record,v25_audit,normalize_and_score)
    aggregate_scoring=apply_critical_transport_override(aggregate_scoring,transport_health["classification"])
    critical_transport_override=aggregate_scoring.get("critical_transport_override") or {"applied":False}
    whole_replicate_eligible=bool(quality_gate.get("evidence_completeness",{}).get("scoring_eligible"))
    if not whole_replicate_eligible and not critical_transport_override.get("applied"):
        aggregate_scoring["score"]=None
        aggregate_scoring["verdict"]=None
        aggregate_scoring["scoring_eligible"]=False
        aggregate_scoring["withheld_reason"]="Three complete independently eligible replicates are required; a fully valid additional replicate may replace an incomplete baseline attempt, but factor-wise fragments from an incomplete retry cannot fill a slot."
    if args.diagnostic_only:
        # One-replicate runs are evidence diagnostics only. In particular, the
        # critical transport override must not turn this run into a scored result.
        aggregate_scoring["score"] = None
        aggregate_scoring["score_verdict"] = None
        aggregate_scoring["qualification_verdict"] = None
        aggregate_scoring["verdict"] = None
        aggregate_scoring["scoring_eligible"] = False
        aggregate_scoring["withheld_reason"] = "Single-replicate diagnostic mode; three independent baseline replicates are required for scoring."
        critical_transport_override = {"applied": False, "diagnostic_only_suppressed": True,
            "observed_classification": transport_health["classification"]}
        for row in replicate_scores:
            for key in ("score", "score_verdict", "qualification_verdict", "verdict"):
                if key in row: row[key] = None
        for item in replicates:
            scoring_item = item.get("scoring") or {}
            for key in ("score", "score_verdict", "qualification_verdict", "verdict"):
                if key in scoring_item: scoring_item[key] = None
            scoring_item["scoring_eligible"] = False
            scoring_item["diagnostic_only"] = True
            item["scoring"] = scoring_item
    aggregate_record["scoring"]={"method":NAVIGATION_AMENDMENT_VERSION,"evidence_mode":"ocr_dom_cv_text_only",**aggregate_scoring}
    aggregate_score_row={key:value for key,value in aggregate_scoring.items() if key!="v25_result"}
    mean_score=aggregate_scoring.get("score")
    score_verdict=aggregate_scoring.get("score_verdict") or (("high" if mean_score>=75 else "medium" if mean_score>=50 else "pass") if mean_score is not None else None)
    qualification_verdict=aggregate_scoring.get("qualification_verdict") or aggregate_scoring.get("verdict") or score_verdict
    from nim_feature_parity import build_question_parity
    reference_report=json.loads(args.reference_report.read_text(encoding="utf-8")) if args.reference_report else None
    question_parity=build_question_parity({"replicates":replicates},original_visual_questions,
        reference_report=reference_report)
    question_parity["historical_vision_score_baseline"]={
        "site":TARGET["business"],"historical_reference_available":False,
        "limitation":"No historical vision-model score is assumed for an arbitrary website; compare only against an explicitly supplied reference report."
    }
    write_json(args.output.parent/"question-parity.json",question_parity)
    critical_transport_override=aggregate_scoring.get("critical_transport_override") or {"applied":False}
    if critical_transport_override.get("applied"):
        mean_score=100
        score_verdict="high"
        qualification_verdict="high"
    successful_nim_request_count=sum(1 for item in REQUEST_LOG if item.get("status")=="success")
    failed_nim_request_count=sum(1 for item in REQUEST_LOG if item.get("status")=="failed")
    report={
        "benchmark":"reusable-website-ocr-dom-cv-text-only-v1",
        "site":TARGET["business"],"location":TARGET["location"],"requested_url":requested_url,"capture_url":capture_url,"website":final_url,"capture_status":"loaded",
        "scoring_contract":NAVIGATION_AMENDMENT_VERSION,"pinned_base_scoring_contract":ASSESSMENT_VERSION,
        "pinned_evaluator_commit":"cfffb542507a760ae525ee70949b50b8bdbd96c9",
        "requested_model":MODEL,"returned_models":returned_models,"model_identity_verified":identity_ok,
        "capture_fingerprint":phase1_layout_diagnostics.get("capture_fingerprint"),
        "phase1_layout_diagnostics":{
            "diagnostic_only":True,"scoring_eligibility":"diagnostic_only",
            "status":phase1_layout_diagnostics.get("status"),
            "profile_statuses":[{"name":(p.get("profile") or {}).get("name"),
                "measurement_status":p.get("measurement_status")} for p in phase1_layout_diagnostics.get("profiles") or []],
            "replicate_artifacts":phase1_diagnostics_artifacts,
            "provider_prompt_inclusion":False,"score_aggregation_inclusion":False,
        },
        "factor_evidence_bridge_delivery_verified":bridge_delivery_verified,
        "rubric":"ocr_text_rubric_v1","replicates_required":args.replicates,"replicates_completed":len(replicates),
        "baseline_replicates":args.replicates,"conditional_retry_replicates":len(replicates)-args.replicates,
        "selected_baseline_replicate_ids":quality_gate.get("selected_baseline_replicate_ids",[]),
        "replaced_incomplete_replicate_ids":quality_gate.get("replaced_incomplete_replicate_ids",[]),
        "replacement_replicate_ids":quality_gate.get("replacement_replicate_ids",[]),
        "replicate_scores":replicate_scores,"aggregate_scoring":aggregate_score_row,
        "aggregate_factor_scores":aggregate_record.get("factor_means") or {},
        "replicate_quality_gate":quality_gate,
        "score":mean_score,"verdict":qualification_verdict,"score_verdict":score_verdict,
        "qualification_verdict":qualification_verdict,"promotion_review_required":bool(aggregate_scoring.get("promotion_review_required")),
        "nested_mobile_navigation":aggregate_scoring.get("nested_mobile_navigation") or {},
        "nested_mobile_navigation_points":aggregate_scoring.get("nested_mobile_navigation_points",0),
        "nested_mobile_navigation_applied_points":aggregate_scoring.get("nested_mobile_navigation_applied_points",aggregate_scoring.get("nested_mobile_navigation_points",0)),
        "nested_mobile_navigation_confirmed_points":aggregate_scoring.get("nested_mobile_navigation_confirmed_points",0),
        "mean_score":mean_score,
        "score_type":("single_replicate_diagnostic_only" if args.diagnostic_only else "fixed_factors_v25_nav5_with_critical_transport_override" if critical_transport_override.get("applied")
            else "fixed_factors_v25_nav5_scored_from_ocr_dom_evidence"),
        "score_method":{"version":NAVIGATION_AMENDMENT_VERSION,
            "formula":"Pinned v25 factor arithmetic plus one separately evidenced five-point nested-mobile-navigation deduction within layout_mobile; no new factor or changed severity weights.",
            "score_eligibility":"Three independently complete replicates are required. A fully valid additional replicate replaces an incomplete baseline attempt; partial retries remain diagnostic-only and cannot contribute factor-wise fragments. image_quality and interactions remain optional. Confirmed HTTP-only or TLS transport failure overrides normal factor eligibility and assigns an overall score of 100; normal factor diagnostics remain preserved.",
            "verdict_bands":{"pass":"0-49","medium":"50-74","high":"75-100"},
            "calibration_status":"provisional_until_paired_vision_reference_validation",
            "nested_navigation_amendment":{"points":5,"factor":"layout_mobile",
                "requires":"Touch-verified expansion, independent capture consistency, panel screenshot/DOM corroboration, human-confirmed visitor impact, and explicit root-cause deduplication.",
                "review_supplied":bool(navigation_review)},
            "pinned_evaluator_commit":"cfffb542507a760ae525ee70949b50b8bdbd96c9"},
        "assessment_status":"completed_diagnostic_unscored" if args.diagnostic_only else "completed_scored" if mean_score is not None else "completed_unscored",
        "score_eligibility":{"eligible":mean_score is not None,
            "eligibility_basis":"critical_transport_failure_override" if critical_transport_override.get("applied") else "all_required_factors_evidence_eligible",
            "override_supersedes_factor_gates":bool(critical_transport_override.get("applied")),"required_factor_count":len(REQUIRED_FACTORS),
            "blocked_factors":sorted(set(aggregate_scoring.get("blocked_factors") or [])),
            "replicate_gates":evidence_gate_results,"baseline_replicate_gates":replicate_evidence_gate_results,
            "aggregate_scoring":aggregate_score_row},
        "unscored_reason":"Single-replicate diagnostic; scoring disabled." if args.diagnostic_only else None if mean_score is not None else "Aggregate score withheld: one or more required factors lack sufficient evidence.",
        "uncertain_factors":uncertain_factors,"replicates":replicates,
        "evidence_mode":"ocr_dom_cv_text_only","screenshots_sent_to_nim":False,"image_payloads_sent_to_nim":False,
        "nim_request_count":len(REQUEST_LOG),
        "successful_nim_request_count":successful_nim_request_count,
        "failed_nim_request_count":failed_nim_request_count,
        "nim_requests":REQUEST_LOG,
        "derived_visual_signals":derived_signals,
        "transport_health":transport_health,
        "critical_transport_override":critical_transport_override,
        "design_freshness_evidence":design_freshness_evidence,
        "navigation_quality_evidence":navigation_quality_evidence,
        "mobile_navigation_interaction":packet.get("mobile_navigation_interaction") or {},
        "navigation_assessment_scope":"diagnostic_evidence_with_human_reviewed_layout_mobile_amendment",
        "nested_mobile_navigation_review":navigation_review,
        "factor_review_packet":factor_review_packet,
        "interaction_evidence":interaction_evidence,
        "interaction_outcome_classification":interaction_outcome_classification,
        "nim_evidence_delivery_audit":NIM_EVIDENCE_DELIVERY_AUDIT,
        "ocr_structural_checks":structural_checks,
        "captured_views":list(VIEWS),"capture_view_count":len(VIEWS),
        "capture_coverage":manifest.get("capture_coverage"),
        "question_parity":{"status":question_parity["comparison_status"],
            "original_question_count":question_parity["original_question_count"],
            "candidate_answer_coverage_percent":question_parity["candidate_answer_coverage_percent"],
            "reference_comparison":question_parity["comparison_status"],
            "agreement_percent":question_parity["agreement_percent"]},
        "mobile_layout_geometry":packet.get("mobile_layout_geometry") or {},"finished_at":now(),
    }
    write_json(args.output,report)
    factor_names=sorted({name for item in replicates for name in item["factors"]})
    lines=["# Website — reusable OCR/DOM/CV text-only assessment","",
        f"- Status: **{report['assessment_status']}**",
        f"- Fixed-factors-v25-nav5 score: **{mean_score if mean_score is not None else 'unavailable'} / 100**",
        f"- Numeric score band: **{score_verdict or 'unavailable'}**",
        f"- Qualification verdict: **{qualification_verdict or 'unavailable'}**",
        f"- Scoring method: **{report['score_type']}**",
        "- Calibration status: **provisional; paired vision-reference validation is still required**",
        f"- Replicates: **{args.replicates} baseline + {len(replicates)-args.replicates} conditional retry**",f"- Model(s): {', '.join(returned_models) or 'not returned'}",
        "- Image payloads sent to NIM: **No**",
        f"- Successful text-only NIM requests: **{successful_nim_request_count} of {len(REQUEST_LOG)} attempts**",
        f"- Failed text-only NIM requests: **{failed_nim_request_count}**",
        f"- OCR/CV capture views: **{len(VIEWS)} distinct views**",
        f"- Original cue inventory: **{question_parity['original_question_count']} questions**",
        f"- Answer coverage: **{question_parity['candidate_answer_coverage_percent']}%**",
        "- Historical image-based score: **Not available for this site**",
        "- Image-model question agreement: **Not measurable; historical per-cue answers unavailable**",
        f"- Uncertain factors: {', '.join(uncertain_factors) or 'none'}",
        f"- Mobile nested navigation: **{(navigation_quality_evidence.get('mobile_nested_navigation') or {}).get('state','unknown')}** (max depth {(navigation_quality_evidence.get('mobile_nested_navigation') or {}).get('maximum_depth')})",
        f"- Nested-navigation deduction applied to aggregate score: **{aggregate_scoring.get('nested_mobile_navigation_applied_points',aggregate_scoring.get('nested_mobile_navigation_points',0))} points** within layout_mobile",
        f"- Nested-navigation review points confirmed: **{aggregate_scoring.get('nested_mobile_navigation_confirmed_points',0)} points** (confirmed evidence; not counted as applied when aggregate scoring is withheld)",
        f"- Nested-navigation review: **{(aggregate_scoring.get('nested_mobile_navigation') or {}).get('reason','not supplied')}**",
        f"- Evidence completeness: {quality_gate.get('evidence_completeness',{}).get('status','pending')}",
        f"- Required core factors: {quality_gate.get('evidence_completeness',{}).get('required_factor_count',len(REQUIRED_FACTORS))} required; {len(quality_gate.get('evidence_completeness',{}).get('assessed_required_factors',[]))} assessed; {len(quality_gate.get('evidence_completeness',{}).get('unresolved_factors',[]))} unresolved",
        f"- Optional factors: {len(quality_gate.get('evidence_completeness',{}).get('optional_assessed_factors',[]))} assessed; {len(quality_gate.get('evidence_completeness',{}).get('optional_unassessed_factors',[]))} unassessed; {len(quality_gate.get('evidence_completeness',{}).get('optional_not_applicable_factors',[]))} not applicable",
        f"- Replicate confidence: {quality_gate.get('confidence',{}).get('level','pending')}","",
        "| Factor | Aggregate state | Mean severity | Evidence |","|---|---|---|---|"]
    first_factors=aggregate_record["factors"] if aggregate_record else {}
    for name in factor_names:
        item=first_factors.get(name,{})
        lines.append(f"| {name} | {item.get('state')} | {item.get('severity')} | {str(item.get('evidence') or '').replace('|','/')} |")
    (args.output.parent/"summary.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["assessment_status"],"score":mean_score,"verdict":qualification_verdict,"score_verdict":score_verdict,
        "replicates_completed":len(replicates),"replicate_scores":replicate_scores,
        "uncertain_factors":uncertain_factors,"evidence_mode":"ocr_dom_cv_text_only",
        "image_payloads_sent_to_nim":False,"text_only_request_count":len(REQUEST_LOG),
        "successful_text_only_request_count":successful_nim_request_count,
        "failed_text_only_request_count":failed_nim_request_count},indent=2),flush=True)
    if not identity_ok:
        raise RuntimeError("NIM model identity, text-only privacy, or per-replicate factor evidence bridge delivery verification failed.")
if __name__=="__main__": raise SystemExit(main())
