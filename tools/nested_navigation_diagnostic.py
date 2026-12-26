#!/usr/bin/env python3
"""Fast, scoring-independent mobile nested-navigation diagnostic."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from playwright.async_api import async_playwright
from PIL import Image
import pytesseract
from pytesseract import Output

from mobile_navigation_interaction_capture import capture_mobile_navigation_interaction


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def ocr_screenshot(path: Path) -> dict:
    data = pytesseract.image_to_data(Image.open(path), output_type=Output.DICT)
    words = []
    for i, raw in enumerate(data["text"]):
        word = (raw or "").strip()
        if not word:
            continue
        try:
            confidence = float(data["conf"][i])
        except (TypeError, ValueError):
            confidence = -1
        if confidence >= 0:
            words.append({
                "text": word, "confidence": round(confidence, 1),
                "box": {"x": int(data["left"][i]), "y": int(data["top"][i]),
                        "width": int(data["width"][i]), "height": int(data["height"][i])},
            })
    text = " ".join(x["text"] for x in words)
    return {"status": "observed" if words else "no_text_detected", "text": text[:3000],
            "words": words[:250],
            "mean_confidence": round(sum(x["confidence"] for x in words) / len(words), 1) if words else None}


def compare_ocr_dom(ocr: dict, dom_labels: list[str]) -> dict:
    ocr_tokens = {normalize(x["text"]) for x in ocr.get("words", []) if normalize(x["text"])}
    matches, dom_only = [], []
    for label in dict.fromkeys(x for x in dom_labels if x):
        tokens = [normalize(t) for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9'&-]*", label)]
        matched = [t for t in tokens if t in ocr_tokens]
        if tokens and len(matched) / len(tokens) >= 0.5:
            matches.append(label)
        else:
            dom_only.append(label)
    matched_tokens = {normalize(t) for label in matches for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9'&-]*", label)}
    ocr_only = sorted(ocr_tokens - matched_tokens)
    return {"status": "compared" if ocr_tokens or dom_labels else "inconclusive",
            "matching_dom_labels": matches, "dom_only_labels": dom_only,
            "ocr_only_tokens": ocr_only[:100],
            "matched_label_count": len(matches), "dom_only_count": len(dom_only)}


async def visible_menu_snapshot(page) -> dict:
    return await page.evaluate("""() => {
      const visible = el => { const r=el.getBoundingClientRect(),s=getComputedStyle(el);
        return r.width>1&&r.height>1&&r.right>0&&r.left<innerWidth&&r.bottom>0&&r.top<innerHeight&&
          s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!el.hidden; };
      const label = el => (el.innerText||el.getAttribute('aria-label')||el.title||'')
        .replace(/\\s+/g,' ').trim().slice(0,140);
      const roots=[...document.querySelectorAll('nav,[role="navigation"],[aria-label*="menu" i]')].filter(visible);
      const root=roots.sort((a,b)=>b.querySelectorAll('a,button,li').length-a.querySelectorAll('a,button,li').length)[0]
        || document.querySelector('body');
      const links=[...root.querySelectorAll('a[href],[role="menuitem"],[role="link"]')].filter(visible).map(label).filter(Boolean);
      const items=[...root.querySelectorAll('li,a,button,[role="menuitem"],[role="button"]')].filter(visible)
        .map(el=>({label:label(el),tag:el.tagName,depth:(()=>{let n=0;for(let p=el.parentElement;p&&p!==root;p=p.parentElement)
          if(p.matches('ul,ol,[role="menu"],[role="group"]'))n++;return n+1;})()}));
      return {url:location.href,links:[...new Set(links)],items,rootCount:roots.length};
    }""")


async def discover_candidates(page, depth: int) -> list[dict]:
    return await page.evaluate("""(depth) => {
      const visible=el=>{const r=el.getBoundingClientRect(),s=getComputedStyle(el);
        return r.width>2&&r.height>2&&r.right>0&&r.left<innerWidth&&r.bottom>0&&r.top<innerHeight&&
          s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!el.hidden&&!el.disabled;};
      const label=el=>(el.innerText||el.getAttribute('aria-label')||el.title||'')
        .replace(/\\s+/g,' ').trim().slice(0,120);
      const roots=[...document.querySelectorAll('nav,[role="navigation"],[aria-label*="menu" i]')].filter(visible);
      const root=roots.sort((a,b)=>b.querySelectorAll('a,button,li').length-a.querySelectorAll('a,button,li').length)[0]
        || document.body;
      const pool=[...root.querySelectorAll('button,[role="button"],summary,[aria-expanded],[aria-haspopup],[aria-controls],[onclick],[tabindex],li')];
      const out=[],seen=new Set();
      for(const el of pool){
        if(!visible(el)||seen.has(el)||el.closest('[data-nested-probe-active="true"]')) continue;
        seen.add(el);
        const tag=el.tagName, text=label(el), cls=String(el.className?.baseVal||el.className||'');
        const href=el.getAttribute('href')||'';
        const handler=typeof el.onclick==='function'||el.hasAttribute('onclick')||
          [...el.attributes].some(a=>/^on(click|pointerup|touchend)$/i.test(a.name));
        const pointer=getComputedStyle(el).cursor==='pointer';
        const svg=!!el.querySelector('svg')||el.tagName==='SVG';
        const cue=/chevron|caret|arrow|expand|dropdown|submenu|sub-menu|toggle|accordion/i.test(cls+' '+el.id+' '+text);
        const childPanels=[...el.querySelectorAll(':scope > ul,:scope > ol,:scope > [role="menu"],:scope > [role="group"]')];
        const sibling=el.parentElement?.querySelector(':scope > ul,:scope > ol,:scope > [role="menu"],:scope > [role="group"]');
        const panels=[...childPanels,...(sibling?[sibling]:[])];
        const hiddenPanel=panels.some(p=>p.hidden||getComputedStyle(p).display==='none'||
          getComputedStyle(p).visibility==='hidden'||p.getAttribute('aria-hidden')==='true');
        const semantic=el.hasAttribute('aria-expanded')||el.hasAttribute('aria-controls')||
          el.hasAttribute('aria-haspopup')||tag==='SUMMARY';
        const likely=semantic||handler||pointer&&svg||cue||hiddenPanel||
          (tag==='LI'&&panels.length>0);
        if(!likely||!text||/^(back|previous|return|close|dismiss|menu)$/i.test(text)) continue;
        if(tag==='A'&&!href.startsWith('#')&&!handler&&!hiddenPanel&&!semantic) continue;
        let target=el;
        if(tag==='LI'){
          target=el.querySelector('button,[role="button"],summary,[aria-expanded],[aria-haspopup],[onclick],[tabindex],a[href^="#"]')||el;
        }
        if(target.tagName==='A' && !(target.getAttribute('href')||'').startsWith('#') && !handler && !semantic) continue;
        const probe='nested-probe-'+out.length+'-'+Math.round(target.getBoundingClientRect().x)+'-'+Math.round(target.getBoundingClientRect().y);
        target.setAttribute('data-nested-probe',probe);
        const r=target.getBoundingClientRect();
        out.push({probe,label:text,tag,depth,signals:{semantic,handler,pointer,svg,chevron_or_toggle_class:cue,
          hidden_child_panel:hiddenPanel,nested_list_owner:tag==='LI'},
          rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)}});
      }
      return out.slice(0,20);
    }""", depth)


async def run(args) -> dict:
    outdir=Path(args.output_dir); outdir.mkdir(parents=True,exist_ok=True)
    report={"schema_version":"nested-navigation-diagnostic-v1","diagnostic_only":True,
      "scoring_eligibility":"diagnostic_only","provider_prompt_inclusion":False,
      "score_aggregation_inclusion":False,"url":args.url,"viewport":{"width":390,"height":844},
      "base_capture":None,"submenu_states":[],"candidate_inventory":[],"status":"inconclusive",
      "limits":["Ordinary destination links are never followed.","A click without directional expansion evidence is inconclusive.",
        "OCR/DOM observations are diagnostic and do not affect site scores."]}
    async with async_playwright() as p:
      browser=await p.chromium.launch()
      context=await browser.new_context(viewport={"width":390,"height":844},device_scale_factor=1,
        is_mobile=True,has_touch=True)
      page=await context.new_page()
      try:
        await page.goto(args.url,wait_until="domcontentloaded",timeout=args.navigation_timeout*1000)
        await page.wait_for_timeout(1200)
        report["base_capture"]=await capture_mobile_navigation_interaction(page,outdir/"base-capture")
        control=report["base_capture"].get("menu_control") or {}
        probe=None
        for c in control.get("candidate_inventory",[]):
          if c.get("probeId"):
            probe=c["probeId"];break
        if not probe:
          report["status"]="main_menu_not_opened"
          return report
        main=page.locator('[data-chatgpt-nav-probe='+json.dumps(probe)+']')
        if await main.count()!=1:
          report["status"]="main_menu_control_unavailable"
          return report
        expanded_attr=await main.get_attribute("aria-expanded")
        current_state=await visible_menu_snapshot(page)
        if expanded_attr not in {"true","1"} and not current_state["links"]:
          await main.click(timeout=3000);await page.wait_for_timeout(300)
        seen=set();tested=0
        async def walk(path:list[str],depth:int):
          nonlocal tested
          if depth>args.max_depth or tested>=args.max_candidates:return
          candidates=await discover_candidates(page,depth)
          report["candidate_inventory"].extend(candidates)
          for candidate in candidates:
            if tested>=args.max_candidates:return
            key=(tuple(path),candidate["label"],candidate["tag"])
            if key in seen:continue
            seen.add(key);tested+=1
            locator=page.locator('[data-nested-probe='+json.dumps(candidate["probe"])+']')
            if await locator.count()!=1:continue
            before=await visible_menu_snapshot(page)
            try:
              await locator.click(timeout=2200);await page.wait_for_timeout(250)
              after=await visible_menu_snapshot(page)
              new_links=sorted(set(after["links"])-set(before["links"]))
              expanded=bool(new_links) or (before["url"]==after["url"] and len(after["items"])>len(before["items"]))
              if expanded:
                safe=re.sub(r"[^a-zA-Z0-9_-]+","_",candidate["label"])[:30] or "submenu"
                filename=f"submenu_{depth}_{tested}_{safe}.png";shot=outdir/filename
                await page.screenshot(path=str(shot),full_page=False,animations="disabled")
                ocr=ocr_screenshot(shot)
                state={"label":candidate["label"],"depth":depth,"parent_path":path,
                  "status":"expanded","new_visible_links":new_links,"dom_visible_labels":after["links"],
                  "screenshot":filename,"ocr":ocr,"ocr_dom_comparison":compare_ocr_dom(ocr,after["links"]),
                  "candidate_signals":candidate["signals"]}
                report["submenu_states"].append(state)
                await walk(path+[candidate["label"]],depth+1)
              else:
                report["submenu_states"].append({"label":candidate["label"],"depth":depth,
                  "parent_path":path,"status":"inconclusive",
                  "reason":"No directional DOM expansion evidence followed the click.",
                  "candidate_signals":candidate["signals"]})
            except Exception as exc:
              report["submenu_states"].append({"label":candidate["label"],"depth":depth,
                "parent_path":path,"status":"inconclusive","reason":"interaction_error:"+type(exc).__name__})
            # Restore this branch before testing its sibling. Click again only when still visible.
            try:
              if await locator.count()==1:
                current=await visible_menu_snapshot(page)
                if current["url"]==before["url"] and current["links"]!=before["links"]:
                  await locator.click(timeout=1800);await page.wait_for_timeout(150)
            except Exception:
              pass
        await walk([],1)
        expanded=sum(x.get("status")=="expanded" for x in report["submenu_states"])
        uncertain=sum(x.get("status")=="inconclusive" for x in report["submenu_states"])
        report["status"]="completed" if expanded and not uncertain else "partial" if expanded or uncertain else "no_submenu_verified"
        report["summary"]={"candidates_tested":tested,"expanded_states":expanded,
          "inconclusive_candidates":uncertain,"ocr_states":sum(bool(x.get("ocr")) for x in report["submenu_states"])}
        return report
      finally:
        await context.close();await browser.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",required=True)
    parser.add_argument("--output-dir",default="nested-navigation-artifacts")
    parser.add_argument("--max-candidates",type=int,default=12)
    parser.add_argument("--max-depth",type=int,default=4)
    parser.add_argument("--navigation-timeout",type=int,default=35)
    args=parser.parse_args()
    if not args.url.startswith(("https://","http://")):parser.error("--url must be HTTP(S)")
    report=__import__("asyncio").run(run(args))
    out=Path(args.output_dir)/"nested-navigation-diagnostic.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"summary":report.get("summary"),
      "report":str(out)},ensure_ascii=False))


if __name__=="__main__":main()
