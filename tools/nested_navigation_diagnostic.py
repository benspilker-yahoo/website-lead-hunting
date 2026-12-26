#!/usr/bin/env python3
"""Fast, scoring-independent mobile nested-navigation diagnostic."""
from __future__ import annotations
import argparse, asyncio, json, re
from pathlib import Path
from playwright.async_api import async_playwright
from PIL import Image
import pytesseract
from pytesseract import Output

def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()

def ocr_menu_region(image_path: Path, bounds: dict) -> dict:
    """OCR only the clipped navigation root, never the whole viewport."""
    image = Image.open(image_path)
    left=max(0,int(bounds["x"])); top=max(0,int(bounds["y"]))
    right=min(image.width,int(bounds["x"]+bounds["width"]))
    bottom=min(image.height,int(bounds["y"]+bounds["height"]))
    if right<=left or bottom<=top:
        return {"status":"no_menu_region","text":"","words":[],"mean_confidence":None}
    crop=image.crop((left,top,right,bottom))
    data=pytesseract.image_to_data(crop,output_type=Output.DICT)
    words=[]
    for i,raw in enumerate(data["text"]):
        word=(raw or "").strip()
        try: confidence=float(data["conf"][i])
        except (TypeError,ValueError): confidence=-1
        if word and confidence>=0:
            words.append({"text":word,"confidence":round(confidence,1),
              "box":{"x":int(data["left"][i]),"y":int(data["top"][i]),
                     "width":int(data["width"][i]),"height":int(data["height"][i])}})
    return {"status":"observed" if words else "no_text_detected","text":" ".join(x["text"] for x in words)[:3000],
      "words":words[:250],"crop_bounds":{"x":left,"y":top,"width":right-left,"height":bottom-top},
      "mean_confidence":round(sum(x["confidence"] for x in words)/len(words),1) if words else None}

def compare_ocr_dom(ocr: dict, labels: list[str]) -> dict:
    tokens={normalize(x["text"]) for x in ocr.get("words",[]) if normalize(x["text"])}
    matches=[]; dom_only=[]
    for label in dict.fromkeys(x for x in labels if x):
        parts=[normalize(t) for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9'&-]*",label)]
        if parts and sum(t in tokens for t in parts)/len(parts)>=.5: matches.append(label)
        else: dom_only.append(label)
    matched={normalize(t) for label in matches for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9'&-]*",label)}
    return {"status":"compared" if tokens or labels else "inconclusive",
      "matching_dom_labels":matches,"dom_only_labels":dom_only,
      "ocr_only_tokens":sorted(tokens-matched)[:100],"matched_label_count":len(matches),"dom_only_count":len(dom_only)}

async def nav_snapshot(page) -> dict:
    return await page.evaluate("""() => {
      const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        return r.width>1&&r.height>1&&r.right>0&&r.left<innerWidth&&r.bottom>0&&r.top<innerHeight&&
          s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!e.hidden;};
      const roots=[...document.querySelectorAll('nav,[role="navigation"],[aria-label*="menu" i]')].filter(vis);
      const root=roots.sort((a,b)=>b.querySelectorAll('a,button,li').length-a.querySelectorAll('a,button,li').length)[0];
      if(!root)return {url:location.href,root:null,labels:[],bounds:null};
      const label=e=>(e.innerText||e.getAttribute('aria-label')||e.title||'').replace(/\\s+/g,' ').trim().slice(0,140);
      const labels=[...root.querySelectorAll('a[href],[role="menuitem"],button')].filter(vis).map(label).filter(Boolean);
      const r=root.getBoundingClientRect();
      return {url:location.href,root:root.tagName+'#'+(root.id||'')+'.'+String(root.className||'').slice(0,100),
        labels:[...new Set(labels)],bounds:{x:r.x,y:r.y,width:r.width,height:r.height}};
    }""")

async def discover_candidates(page) -> list[dict]:
    return await page.evaluate("""() => {
      const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        return r.width>2&&r.height>2&&r.right>0&&r.left<innerWidth&&r.bottom>0&&r.top<innerHeight&&
          s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!e.hidden&&!e.disabled;};
      const roots=[...document.querySelectorAll('nav,[role="navigation"],[aria-label*="menu" i]')].filter(vis);
      const root=roots.sort((a,b)=>b.querySelectorAll('a,button,li').length-a.querySelectorAll('a,button,li').length)[0];
      if(!root)return [];
      const label=e=>(e.innerText||e.getAttribute('aria-label')||e.title||'').replace(/\\s+/g,' ').trim().slice(0,120);
      const out=[];
      for(const el of root.querySelectorAll('button,[role="button"],summary,[aria-expanded],[aria-controls],[aria-haspopup],[onclick],li,a[href^="#"]')){
        if(!vis(el)||el.hasAttribute('data-navdiag-probe'))continue;
        const href=el.getAttribute('href')||'';
        const raw=el.getAttribute('aria-controls')||el.getAttribute('data-target')||el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||href;
        let panel=null,relation='';
        const id=raw.trim().replace(/^#/,'');
        if(id) {panel=document.getElementById(id);if(panel)relation='explicit_target';}
        if(!panel&&el.tagName==='LI'){
          panel=[...el.children].find(x=>x.matches('ul,ol,[role="group"],[role="menu"]'))||null;
          if(panel)relation='owned_child_list';
        }
        if(!panel&&el.parentElement){
          panel=[...el.parentElement.children].find(x=>x!==el&&x.matches('ul,ol,[role="group"],[role="menu"]'))||null;
          if(panel)relation='sibling_child_list';
        }
        if(!panel)continue;
        const text=label(el);
        if(!text||/^(back|previous|return|close|dismiss|menu)$/i.test(text))continue;
        if(el.tagName==='A'&&!href.startsWith('#')&&!el.hasAttribute('aria-controls'))continue;
        const probe='navdiag-'+out.length+'-'+Math.round(el.getBoundingClientRect().x)+'-'+Math.round(el.getBoundingClientRect().y);
        el.setAttribute('data-navdiag-probe',probe);
        const r=el.getBoundingClientRect();
        out.push({probe,label:text,relation,panel_id:panel.id||'',panel_tag:panel.tagName,
          panel_class:String(panel.className||'').slice(0,100),
          panel_key:panel.id?'id:'+panel.id:'rel:'+relation+':'+label(el),
          panel_visible:vis(panel),bounds:{x:r.x,y:r.y,width:r.width,height:r.height}});
      }
      return out;
    }""")

async def panel_snapshot(page, probe: str) -> dict:
    return await page.evaluate("""probe=>{
      const el=document.querySelector('[data-navdiag-probe="'+CSS.escape(probe)+'"]');
      if(!el)return {exists:false};
      const raw=el.getAttribute('aria-controls')||el.getAttribute('data-target')||
        el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||el.getAttribute('href')||'';
      const id=raw.trim().replace(/^#/,'');
      let panel=id?document.getElementById(id):null;
      if(!panel&&el.tagName==='LI')panel=[...el.children].find(x=>x.matches('ul,ol,[role="group"],[role="menu"]'))||null;
      if(!panel&&el.parentElement)panel=[...el.parentElement.children].find(x=>x!==el&&x.matches('ul,ol,[role="group"],[role="menu"]'))||null;
      if(!panel)return {exists:true,related:false,visible:false,labels:[]};
      const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&
          Number(s.opacity||1)>0&&!e.hidden&&e.getAttribute('aria-hidden')!=='true';};
      const labels=[...panel.querySelectorAll('a[href],[role="menuitem"],button,li')].filter(vis)
        .map(e=>(e.innerText||e.getAttribute('aria-label')||e.title||'').replace(/\\s+/g,' ').trim()).filter(Boolean);
      const r=panel.getBoundingClientRect();
      return {exists:true,related:true,visible:vis(panel),labels:[...new Set(labels)],
        bounds:{x:r.x,y:r.y,width:r.width,height:r.height},key:panel.id?'id:'+panel.id:
          panel.tagName+':'+(panel.className?.baseVal||panel.className||'')};
    }""",probe)

def classify_observation(before_url: str, after_url: str, before_root: str, after_root: str,
                         before_panel: dict, after_panel: dict, seen_panels: set[str]) -> dict:
    if after_url != before_url:
        return {"status":"rejected_navigation","reason":"URL changed after click; treated as ordinary navigation."}
    if after_root != before_root:
        return {"status":"inconclusive","reason":"Navigation root changed; cannot attribute expansion."}
    if not after_panel.get("related"):
        return {"status":"inconclusive","reason":"Clicked control no longer resolves to its associated panel."}
    newly_visible=sorted(set(after_panel.get("labels",[]))-set(before_panel.get("labels",[])))
    if not before_panel.get("visible") and after_panel.get("visible") and newly_visible:
        key=after_panel.get("key") or ""
        if key in seen_panels:
            return {"status":"duplicate_panel_observation","reason":"This controlled submenu panel was already recorded."}
        seen_panels.add(key)
        return {"status":"expanded","newly_visible_panel_labels":newly_visible}
    return {"status":"inconclusive","reason":"No newly visible labels inside the associated submenu panel."}


async def run(args) -> dict:
    outdir=Path(args.output_dir);outdir.mkdir(parents=True,exist_ok=True)
    report={"schema_version":"nested-navigation-diagnostic-v2","diagnostic_only":True,
      "scoring_eligibility":"diagnostic_only","provider_prompt_inclusion":False,
      "score_aggregation_inclusion":False,"url":args.url,"submenu_states":[],"candidate_inventory":[],
      "status":"inconclusive","limits":["Destination URL changes are rejected as ordinary navigation.",
      "Expansion requires a verified control-to-panel relationship and newly visible labels inside that panel.",
      "OCR is cropped to the navigation root or controlled panel.","Repeated observations of the same panel are deduplicated."]}
    async with async_playwright() as p:
      browser=await p.chromium.launch()
      context=await browser.new_context(viewport={"width":390,"height":844},device_scale_factor=1,is_mobile=True,has_touch=True)
      page=await context.new_page()
      try:
        await page.goto(args.url,wait_until="domcontentloaded",timeout=args.navigation_timeout*1000)
        await page.wait_for_timeout(1000)
        report["base_capture"]=await __import__("mobile_navigation_interaction_capture").capture_mobile_navigation_interaction(page,outdir/"base-capture")
        control=report["base_capture"].get("menu_control") or {}
        probe=next((c.get("probeId") for c in control.get("candidate_inventory",[]) if c.get("probeId")),None)
        if not probe: report["status"]="main_menu_not_opened";return report
        main=page.locator('[data-chatgpt-nav-probe='+json.dumps(probe)+']')
        if await main.count()!=1: report["status"]="main_menu_control_unavailable";return report
        snap=await nav_snapshot(page)
        if not snap.get("labels") and await main.get_attribute("aria-expanded") not in {"true","1"}:
          await main.click(timeout=2500);await page.wait_for_timeout(250)
        tested=0;seen_panels=set();seen_controls=set()
        async def inspect(depth:int,parent_path:list[str]):
          nonlocal tested
          if depth>args.max_depth or tested>=args.max_candidates:return
          candidates=await discover_candidates(page)
          for c in candidates:
            if tested>=args.max_candidates:return
            control_key=(c["probe"],c["label"])
            if control_key in seen_controls:continue
            seen_controls.add(control_key);tested+=1
            before=await nav_snapshot(page)
            panel_before=await panel_snapshot(page,c["probe"])
            loc=page.locator('[data-navdiag-probe='+json.dumps(c["probe"])+']')
            state={"label":c["label"],"depth":depth,"parent_path":parent_path,
              "panel_key":c["panel_key"],"control_relation":c["relation"]}
            try:
              await loc.click(timeout=2200);await page.wait_for_timeout(250)
              after=await nav_snapshot(page);panel_after=await panel_snapshot(page,c["probe"])
              decision=classify_observation(before.get("url"),after.get("url"),before.get("root"),
                after.get("root"),panel_before,panel_after,seen_panels)
              state.update(decision)
              if decision["status"]=="expanded":
                safe=re.sub(r"[^a-zA-Z0-9_-]+","_",c["label"])[:30] or "submenu"
                shot=outdir/f"submenu_{depth}_{tested}_{safe}.png"
                await page.screenshot(path=str(shot),full_page=False,animations="disabled")
                bounds=panel_after.get("bounds") or after.get("bounds")
                ocr=ocr_menu_region(shot,bounds)
                state.update(panel_visible_labels=panel_after["labels"],screenshot=shot.name,ocr=ocr,
                  ocr_dom_comparison=compare_ocr_dom(ocr,panel_after["labels"]))
                await inspect(depth+1,parent_path+[c["label"]])
            except Exception as exc:
              state.update(status="inconclusive",reason="interaction_error:"+type(exc).__name__)
            report["submenu_states"].append(state)
            # Restore only a verified, same-URL disclosure state.
            try:
              now=await nav_snapshot(page)
              if now.get("url")==before.get("url") and state.get("status")=="expanded":
                await loc.click(timeout=1800);await page.wait_for_timeout(120)
            except Exception: pass
        await inspect(1,[])
        expanded=sum(x.get("status")=="expanded" for x in report["submenu_states"])
        uncertain=sum(x.get("status")=="inconclusive" for x in report["submenu_states"])
        rejected=sum(x.get("status")=="rejected_navigation" for x in report["submenu_states"])
        report["summary"]={"candidates_tested":tested,"expanded_panels":expanded,
          "inconclusive_candidates":uncertain,"ordinary_navigation_rejected":rejected,
          "duplicate_panel_observations":sum(x.get("status")=="duplicate_panel_observation" for x in report["submenu_states"]),
          "ocr_states":sum(bool(x.get("ocr")) for x in report["submenu_states"])}
        report["status"]="completed" if expanded and not uncertain else "partial" if expanded or uncertain or rejected else "no_submenu_verified"
        return report
      finally: await context.close();await browser.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",required=True);parser.add_argument("--output-dir",default="nested-navigation-artifacts")
    parser.add_argument("--max-candidates",type=int,default=12);parser.add_argument("--max-depth",type=int,default=4)
    parser.add_argument("--navigation-timeout",type=int,default=35)
    args=parser.parse_args()
    if not args.url.startswith(("https://","http://")):parser.error("--url must be HTTP(S)")
    report=asyncio.run(run(args))
    out=Path(args.output_dir)/"nested-navigation-diagnostic.json";out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"summary":report.get("summary"),"report":str(out)}))
if __name__=="__main__":main()
