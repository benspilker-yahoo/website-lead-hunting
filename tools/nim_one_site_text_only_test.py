#!/usr/bin/env python3
import json, os, statistics, sys, time
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from playwright.sync_api import sync_playwright
from PIL import Image
from pytesseract import image_to_data, Output
import pytesseract, cv2, numpy as np

MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
ENDPOINT = "https://integrate.api.nvidia.com/v1/chat/completions"
URL = os.environ.get("TARGET_URL", "https://lawsonflooringin.com/")
OUT = Path("nim-one-site-artifacts")
SEEDS = [113, 227, 349]

def stamp():
    return datetime.now(timezone.utc).isoformat()

def save(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def capture():
    OUT.mkdir(parents=True, exist_ok=True)
    shots, dom = {}, {}
    sizes = {"desktop": (1440, 900), "mobile": (390, 844)}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for device, size in sizes.items():
            page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
            response = page.goto(URL, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1800)
            page.evaluate("""async()=>{let step=Math.max(400,innerHeight*.7);for(let y=0;y<document.documentElement.scrollHeight;y+=step){scrollTo(0,y);await new Promise(r=>setTimeout(r,120))}scrollTo(0,0)}""")
            page.wait_for_timeout(500)
            dom[device] = page.evaluate("""()=>({
              title:document.title,url:location.href,description:document.querySelector('meta[name="description"]')?.content||'',
              viewport:{width:innerWidth,height:innerHeight},
              document:{width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight},
              body_text:(document.querySelector('main')||document.body).innerText.slice(0,14000),
              headings:[...document.querySelectorAll('h1,h2,h3,h4')].slice(0,80).map(x=>({tag:x.tagName,text:x.innerText.trim().slice(0,160)})),
              nav:[...document.querySelectorAll('nav,[role=navigation]')].slice(0,10).map(x=>x.innerText.trim().slice(0,500)),
              images:[...document.images].slice(0,80).map(x=>({alt:x.alt,loaded:x.complete&&x.naturalWidth>0,width:x.naturalWidth,height:x.naturalHeight})),
              links:[...document.querySelectorAll('a,button')].slice(0,100).map(x=>({tag:x.tagName,text:(x.innerText||x.getAttribute('aria-label')||'').trim().slice(0,90)})),
              horizontal_overflow:document.documentElement.scrollWidth>innerWidth
            })""")
            dom[device]["http_status"] = response.status if response else None
            max_y = max(0, dom[device]["document"]["height"] - size[1])
            for section, y in [("top", 0), ("mid", int(max_y*.48)), ("lower", max_y)]:
                page.evaluate("(y)=>scrollTo(0,y)", y)
                page.wait_for_timeout(250)
                name = device + "_" + section
                path = OUT / (name + ".png")
                page.screenshot(path=str(path), full_page=False, animations="disabled")
                shots[name] = path
            if device == "desktop":
                page.evaluate("()=>scrollTo(0,0)")
                page.screenshot(path=str(OUT/"desktop_scroll.png"), full_page=True, animations="disabled")
                shots["desktop_scroll"] = OUT/"desktop_scroll.png"
            page.close()
        browser.close()
    return shots, dom

def ocr_and_cv(name, path):
    with Image.open(path) as im:
        im = im.convert("RGB")
        w, h = im.size
        d = image_to_data(im, output_type=Output.DICT, config="--psm 11")
        words = []
        for i, raw in enumerate(d["text"]):
            token = raw.strip()
            try: conf = float(d["conf"][i])
            except Exception: conf = -1
            if token and conf >= 20:
                words.append({"text":token,"confidence":round(conf,1),"box":[int(d["left"][i]),int(d["top"][i]),int(d["width"][i]),int(d["height"][i])]})
        small = im.resize((min(600,w), max(1,int(h*min(600,w)/w))))
        arr = np.asarray(small)
        hsv = cv2.cvtColor(cv2.cvtColor(arr,cv2.COLOR_RGB2BGR),cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(arr,cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray,70,150)
        bands = []
        for j in range(6):
            a,b = j*arr.shape[0]//6,(j+1)*arr.shape[0]//6
            bands.append({"band":j+1,"edge_density":round(float(np.mean(edges[a:b]>0)),4),"saturation":round(float(np.mean(hsv[a:b,:,1])),1),"brightness":round(float(np.mean(hsv[a:b,:,2])),1)})
        return {"view":name,"dimensions":[w,h],"ocr_text":" ".join(x["text"] for x in words)[:4000],"ocr_word_count":len(words),"ocr_words":words[:220],"cv":{"edge_density":round(float(np.mean(edges>0)),4),"mean_saturation":round(float(np.mean(hsv[:,:,1])),1),"mean_brightness":round(float(np.mean(hsv[:,:,2])),1),"vertical_bands":bands}}

def assess(key, evidence, replicate, seed):
    prompt = ("Independently assess this website from textual evidence only. No screenshots or image data are included. "
      "Use OCR, browser DOM facts, and numeric image measurements. Do not claim to have seen images or infer unsupported visual details. "
      "Assess overall website quality, mobile usability, content clarity, hierarchy, navigation, trust, and contact/conversion paths. "
      "Return JSON only: website_quality_score integer 0-100 (higher is better quality), band (Low 0-49, Medium 50-74, High 75-100), "
      "confidence 0-1, strengths array, issues array with severity/finding/evidence, evidence_limits array, rationale string. "
      "Be concrete and distinguish evidence from uncertainty. Replicate " + str(replicate) + " of 3.\nEVIDENCE:\n" +
      json.dumps(evidence, ensure_ascii=False, separators=(",",":")))
    body = {"model":MODEL,"messages":[{"role":"user","content":prompt}],"temperature":0.2,"top_p":0.95,"max_tokens":8192,"stream":False,"seed":seed,"reasoning_effort":"high","response_format":{"type":"json_object"}}
    wire = json.dumps(body).encode("utf-8")
    assert isinstance(body["messages"][0]["content"], str)
    assert b"image_url" not in wire and b"data:image" not in wire
    result = {"replicate":replicate,"seed":seed,"requested_model":MODEL,"image_payloads_sent":False,"request_content_type":"plain_text_string","request_bytes":len(wire),"started_at":stamp(),"status":"failed"}
    req = Request(ENDPOINT,data=wire,headers={"Authorization":"Bearer "+key,"Content-Type":"application/json","Accept":"application/json"},method="POST")
    started=time.time()
    try:
        with urlopen(req,timeout=240) as response:
            result["http_status"]=response.status
            payload=json.loads(response.read().decode("utf-8"))
        result["returned_model"]=payload.get("model")
        result["request_id"]=payload.get("id")
        result["usage"]=payload.get("usage",{})
        choices=payload.get("choices") or []
        if not choices: raise ValueError("No completion choices")
        content=choices[0]["message"]["content"]
        result["raw_response_text"]=content[:40000] if isinstance(content,str) else str(content)[:40000]
        parsed=json.loads(content)
        score=parsed.get("website_quality_score")
        if isinstance(score,bool) or not isinstance(score,int) or score<0 or score>100: raise ValueError("Invalid integer score")
        band="Low" if score<50 else "Medium" if score<75 else "High"
        reported_band=parsed.get("band")
        if reported_band!=band:
            parsed["model_reported_band"]=reported_band
            parsed["band_validation_warning"]="Model band disagreed with numeric score; normalized band from the defined thresholds."
        parsed["band"]=band
        result.update({"status":"success","assessment":parsed,"finish_reason":choices[0].get("finish_reason")})
    except HTTPError as e:
        result.update({"http_status":e.code,"error":"HTTPError","response_body_suppressed":True})
    except URLError as e: result["error"]="URLError:"+type(e.reason).__name__
    except Exception as e: result["error"]=type(e).__name__+": "+str(e)[:350]
    result["duration_seconds"]=round(time.time()-started,2)
    result["finished_at"]=stamp()
    save("replicate-"+str(replicate)+".json",result)
    return result

def main():
    report={"test":"lawson-flooring-nemotron-3.5-super-text-only","business":"Lawson Flooring","candidate_id":"cal-001-lawsonflooringin_com","url":URL,"requested_model":MODEL,"endpoint":ENDPOINT,"required_replicates":3,"image_payloads_sent":False,"started_at":stamp()}
    try:
        shots,dom=capture()
        views=[ocr_and_cv(n,p) for n,p in shots.items()]
        evidence={"business":"Lawson Flooring","candidate_id":"cal-001-lawsonflooringin_com","url":URL,"dom":dom,"views":views,"image_payloads_sent_to_model":False}
        save("evidence.json",evidence)
        report.update({"capture_status":"success","captured_views":list(shots),"http_status":{k:v["http_status"] for k,v in dom.items()}})
    except Exception as e:
        report.update({"capture_status":"failed","capture_error":type(e).__name__+": "+str(e)[:500]})
        save("report.json",report)
        raise
    key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()
    if not key:
        report.update({"api_status":"blocked","error":"NVIDIA_API_KEY secret unavailable"})
        save("report.json",report)
        raise SystemExit(report["error"])
    # Exactly three calls, no retries, no supplemental calls, no fallback model.
    results=[assess(key,evidence,i,seed) for i,seed in enumerate(SEEDS,1)]
    good=[x for x in results if x["status"]=="success"]
    scores=[x["assessment"]["website_quality_score"] for x in good]
    report.update({"api_status":"complete" if len(good)==3 else "incomplete","replicates":results,"successful_replicates":len(good),"failed_replicates":3-len(good),"scores":scores,"mean_score":round(statistics.mean(scores),2) if scores else None,"score_range":[min(scores),max(scores)] if scores else None,"returned_models":sorted({str(x.get("returned_model")) for x in results if x.get("returned_model")}),"total_requests_attempted":len(results),"image_payloads_sent":False,"finished_at":stamp()})
    save("report.json",report)
    lines=["# Lawson Flooring — Nemotron 3.5 Super text-only diagnostic","", "Requested model: "+MODEL,"Returned model(s): "+", ".join(report["returned_models"] or ["not returned"]),"Successful replicates: "+str(len(good))+"/3","Requests attempted: 3; no retries","Images sent to model: No","Scores: "+str(scores),"Mean: "+str(report["mean_score"]),"Range: "+str(report["score_range"]),"","Replicate results:"]
    for x in results:
        lines.append("Replicate "+str(x["replicate"])+": "+x["status"]+"; HTTP "+str(x.get("http_status"))+"; returned model "+str(x.get("returned_model"))+"; score "+str((x.get("assessment") or {}).get("website_quality_score"))+"; "+str(x.get("error","no error")))
        print(json.dumps({"replicate":x["replicate"],"status":x["status"],"http_status":x.get("http_status"),"returned_model":x.get("returned_model"),"score":(x.get("assessment") or {}).get("website_quality_score"),"finish_reason":x.get("finish_reason"),"error":x.get("error")},ensure_ascii=False))
    (OUT/"summary.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"api_status":report["api_status"],"successful_replicates":len(good),"scores":scores,"requests":3,"images_sent":False},indent=2))
    if len(good)!=3: raise SystemExit("At least one replicate failed; inspect uploaded artifact")
    return 0

if __name__=="__main__": sys.exit(main())
