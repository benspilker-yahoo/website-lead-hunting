#!/usr/bin/env python3
"""Download public image assets for local-only visual inspection and text evidence generation."""
from __future__ import annotations
import argparse, io, json, re, statistics
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from PIL import Image, ImageStat, ImageFilter

MAX_IMAGE_BYTES=8_000_000
USER_AGENT="Mozilla/5.0 (compatible; LeadImageInspector/1.0)"

def fetch_image(url,timeout=15,max_bytes=MAX_IMAGE_BYTES):
    if urlsplit(url).scheme not in ("http","https"):raise ValueError("unsupported_image_scheme")
    request=Request(url,headers={"User-Agent":USER_AGENT})
    with urlopen(request,timeout=timeout) as response:
        content_type=response.headers.get("Content-Type","").split(";")[0].lower()
        data=response.read(max_bytes+1)
        if len(data)>max_bytes:raise ValueError("image_exceeds_byte_limit")
        if not content_type.startswith("image/"):raise ValueError("response_not_image")
        return data,{"content_type":content_type,"http_status":response.status,"bytes":len(data),"final_url":response.geturl()}

def technical_features(image):
    image=image.convert("RGB")
    width,height=image.size
    sample=image.copy()
    sample.thumbnail((512,512))
    stats=ImageStat.Stat(sample)
    gray=sample.convert("L")
    edges=gray.filter(ImageFilter.FIND_EDGES)
    edge_mean=ImageStat.Stat(edges).mean[0]
    hsv=sample.convert("HSV")
    saturation=ImageStat.Stat(hsv).mean[1]
    return {"width_px":width,"height_px":height,"aspect_ratio":round(width/max(1,height),4),
      "megapixels":round(width*height/1_000_000,3),"mean_rgb":[round(x,1) for x in stats.mean],
      "mean_brightness":round(ImageStat.Stat(gray).mean[0],1),
      "mean_saturation":round(saturation,1),"edge_strength_proxy":round(edge_mean,2),
      "format":image.format,"mode":image.mode}

def caption_local(image,model_id="Salesforce/blip-image-captioning-base"):
    import torch
    from transformers import BlipForConditionalGeneration,BlipProcessor
    if not hasattr(caption_local,"model"):
        torch.set_num_threads(max(1,min(4,__import__("os").cpu_count() or 1)))
        caption_local.processor=BlipProcessor.from_pretrained(model_id)
        caption_local.model=BlipForConditionalGeneration.from_pretrained(model_id)
        caption_local.model.eval()
    inputs=caption_local.processor(images=image.convert("RGB"),return_tensors="pt")
    with torch.inference_mode():
        tokens=caption_local.model.generate(**inputs,max_new_tokens=40,num_beams=3)
    return caption_local.processor.decode(tokens[0],skip_special_tokens=True).strip()

def inspect_inventory(inventory,caption=False,limit=40,timeout=15,captioner=None):
    assets=inventory.get("assets",[])[:max(0,limit)]
    results=[]
    for index,asset in enumerate(assets):
        url=asset.get("url")
        item={"url":url,"discovered_on":asset.get("discovered_on",[]),"kinds":asset.get("kinds",[]),
              "alt_texts":asset.get("alt_texts",[]),"variants":asset.get("variants",[])}
        try:
            raw,fetch=fetch_image(url,timeout)
            with Image.open(io.BytesIO(raw)) as opened:
                opened.verify()
            with Image.open(io.BytesIO(raw)) as opened:
                opened.load()
                item["technical"]=technical_features(opened)
                if caption or captioner:
                    try:item["local_caption"]=(captioner or caption_local)(opened)[:500]
                    except Exception as exc:item["caption_error_type"]=type(exc).__name__
            item["fetch"]=fetch
            item["status"]="inspected"
        except Exception as exc:
            item["status"]="unavailable"
            item["error_type"]=type(exc).__name__
            item["error"]=str(exc)[:160]
        results.append(item)
    # Candidate ranking is intentionally heuristic: dimensions and page context only.
    ranked=[]
    for item in results:
        tech=item.get("technical") or {}
        w,h=tech.get("width_px",0),tech.get("height_px",0)
        aspect=tech.get("aspect_ratio",0)
        score=0
        if w>=900:score+=2
        if h>=300:score+=1
        if 1.3<=aspect<=3.2:score+=2
        if "video_poster" in item.get("kinds",[]):score+=1
        if any("hero" in str(x).lower() or "banner" in str(x).lower() for x in item.get("alt_texts",[])):score+=2
        item["hero_candidate_score"]=score
        item["hero_candidate_basis"]="Heuristic ranking from dimensions, aspect ratio, discovery type, and alt text; not proof of hero placement or business relevance."
        ranked.append(item)
    ranked.sort(key=lambda x:x.get("hero_candidate_score",0),reverse=True)
    return {"schema_version":"1.0","source_url":inventory.get("source_url"),
      "asset_count_requested":len(assets),"assets_inspected":sum(x["status"]=="inspected" for x in results),
      "assets":ranked,"visual_semantics_status":"captioned_locally" if any(x.get("local_caption") for x in results) else "not_assessed",
      "privacy":{"image_bytes_sent_to_nim":False,"image_bytes_persisted_in_output":False,
        "description":"Image bytes are fetched and decoded in this local process only. Output contains derived text and measurements, never image bytes."}}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory_json");parser.add_argument("--caption",action="store_true")
    parser.add_argument("--limit",type=int,default=40);parser.add_argument("--timeout",type=int,default=15);parser.add_argument("--output")
    args=parser.parse_args()
    with open(args.inventory_json,encoding="utf-8") as stream:inventory=json.load(stream)
    result=inspect_inventory(inventory,args.caption,args.limit,args.timeout)
    rendered=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:
        with open(args.output,"w",encoding="utf-8") as stream:stream.write(rendered+"\\n")
    else:print(rendered)
if __name__=="__main__":main()
