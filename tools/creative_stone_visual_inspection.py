#!/usr/bin/env python3
"""Independent responsive visual inspection; read-only, no form submissions."""
import asyncio, json, os, re
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from playwright.async_api import async_playwright

BASE = "https://www.creativestoneandwoodwork.com/"
PAGES = {
    "home": BASE,
    "services": urljoin(BASE, "services"),
    "portfolio": urljoin(BASE, "portfolio"),
    "estimate": urljoin(BASE, "free-estimate"),
}
VIEWPORTS = {
    "desktop_1440": {"width": 1440, "height": 1000, "is_mobile": False},
    "tablet_768": {"width": 768, "height": 1024, "is_mobile": False},
    "mobile_390": {"width": 390, "height": 844, "is_mobile": True},
}

def context_options(browser, viewport):
    """Match the reusable assessment's exact Android mobile profile."""
    if viewport.get("is_mobile"):
        match = re.search(r"\\b(\\d+)\\.\\d+\\.\\d+\\.\\d+\\b", browser.version)
        if not match:
            raise RuntimeError(f"Could not determine Chromium major version from {browser.version!r}")
        major = match.group(1)
        return {
            "viewport": {"width": viewport["width"], "height": viewport["height"]},
            "screen": {"width": viewport["width"], "height": viewport["height"]},
            "device_scale_factor": 1,
            "is_mobile": True,
            "has_touch": True,
            "user_agent": (
                "Mozilla/5.0 (Linux; Android 14; SM-S921U) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                f"Chrome/{major}.0.0.0 Mobile Safari/537.36"
            ),
            "ignore_https_errors": False,
        }
    return {
        "viewport": {"width": viewport["width"], "height": viewport["height"]},
        "ignore_https_errors": False,
    }


async def inspect_page(page, name, viewport):
    return await page.evaluate("""({name, viewport}) => {
      const rect = el => { const r=el.getBoundingClientRect(); return {
        x:Math.round(r.x), y:Math.round(r.y), width:Math.round(r.width), height:Math.round(r.height),
        top:Math.round(r.top), right:Math.round(r.right), bottom:Math.round(r.bottom), left:Math.round(r.left)
      }; };
      const visible = el => { const r=el.getBoundingClientRect(), s=getComputedStyle(el);
        return r.width>0 && r.height>0 && s.display!=='none' && s.visibility!=='hidden' && Number(s.opacity||1)>0; };
      const root=document.scrollingElement||document.documentElement;
      const controls=[...document.querySelectorAll('a[href],button,input,select,textarea,[role=button],[role=link],summary')]
        .filter(visible).map(el=>({tag:el.tagName.toLowerCase(),type:el.getAttribute('type')||'',
          label:(el.innerText||el.getAttribute('aria-label')||el.getAttribute('title')||
            el.labels?.[0]?.innerText||el.getAttribute('placeholder')||'').trim().replace(/\\s+/g,' ').slice(0,100),
          href:el.getAttribute('href')||'', box:rect(el),
          under44:rect(el).width<44 || rect(el).height<44,
          position:getComputedStyle(el).position})).slice(0,500);
      const images=[...document.images].map(img=>({alt:img.alt||'',src:img.currentSrc||img.src,
        complete:img.complete,naturalWidth:img.naturalWidth,naturalHeight:img.naturalHeight,
        rendered:rect(img),objectFit:getComputedStyle(img).objectFit,
        loaded:img.complete&&img.naturalWidth>0}));
      const forms=[...document.forms].map((form,i)=>({index:i,action:form.action,method:form.method,
        fields:[...form.querySelectorAll('input,select,textarea,button')].map(el=>({
          tag:el.tagName.toLowerCase(),type:el.type||'',name:el.name||'',id:el.id||'',
          label:(el.labels?.[0]?.innerText||el.getAttribute('aria-label')||el.placeholder||'').trim().slice(0,120),
          required:!!el.required,disabled:el.disabled,box:rect(el),
          valid:el.willValidate?el.checkValidity():null,
          validationMessage:el.willValidate&&!el.checkValidity()?el.validationMessage:''}))}));
      const navs=[...document.querySelectorAll('nav,[role=navigation],header')].filter(visible)
        .map(el=>({tag:el.tagName.toLowerCase(),label:(el.innerText||'').trim().replace(/\\s+/g,' ').slice(0,400),box:rect(el)}));
      const menuCandidates=[...document.querySelectorAll('button,[role=button],summary')]
        .filter(visible).filter(el=>/menu|navigation|nav/i.test([
          el.innerText,el.getAttribute('aria-label'),el.title,el.className,el.id,
          el.getAttribute('aria-controls')].filter(Boolean).join(' ')))
        .map(el=>({label:(el.innerText||el.getAttribute('aria-label')||el.title||'').trim().slice(0,100),
          expanded:el.getAttribute('aria-expanded'),controls:el.getAttribute('aria-controls'),box:rect(el)}));
      return {page:name,url:location.href,title:document.title,viewport:{width:innerWidth,height:innerHeight,
        requestedWidth:viewport.width,requestedHeight:viewport.height,devicePixelRatio,
        visualViewport:window.visualViewport?{width:visualViewport.width,height:visualViewport.height,
          scale:visualViewport.scale,offsetLeft:visualViewport.offsetLeft,offsetTop:visualViewport.offsetTop}:null,
        screen:{width:screen.width,height:screen.height},
        userAgent:navigator.userAgent,
        userAgentData:navigator.userAgentData?{mobile:navigator.userAgentData.mobile,platform:navigator.userAgentData.platform}:null},
        document:{scrollWidth:root.scrollWidth,scrollHeight:root.scrollHeight,
        clientWidth:root.clientWidth,clientHeight:root.clientHeight,
        horizontalOverflowPx:Math.max(0,root.scrollWidth-root.clientWidth),
        overflowAgainstRequestedViewportPx:Math.max(0,root.scrollWidth-viewport.width)},
        viewportMeta:!!document.querySelector('meta[name=viewport]'),
        viewportMetaContent:document.querySelector('meta[name=viewport]')?.content||null,navs,menuCandidates,
        controls,undersizedControlCount:controls.filter(x=>x.under44).length,
        undersizedControls:controls.filter(x=>x.under44).slice(0,100),
        images,imageSummary:{count:images.length,loaded:images.filter(x=>x.loaded).length,
          failed:images.filter(x=>!x.loaded).length},forms};
    }""", {"name":name,"viewport":viewport})

async def main():
    out=Path("creative-stone-visual-inspection")
    shots=out/"screenshots"; shots.mkdir(parents=True,exist_ok=True)
    report={"record_type":"independent_visual_mobile_inspection","schema_version":"1.1",
      "subject_url":BASE,"run_type":"non_scoring_read_only_browser_inspection",
      "capture_profile_alignment":"Matches tools/mobile_emulation.py used by the reusable assessment",
      "no_forms_submitted":True,"no_score_computed":True,"viewports":VIEWPORTS,"pages":{}}
    async with async_playwright() as p:
      browser=await p.chromium.launch(headless=True)
      try:
       for vp_name,vp in VIEWPORTS.items():
        context=await browser.new_context(**context_options(browser,vp))
        for page_name,url in PAGES.items():
         page=await context.new_page()
         async def guard(route):
          u=urlsplit(route.request.url)
          if u.scheme in ("http","https") and u.hostname:
           await route.continue_()
          else: await route.abort()
         await page.route("**/*",guard)
         entry={"requested_url":url,"status":"unknown"}
         try:
          response=await page.goto(url,wait_until="domcontentloaded",timeout=45000)
          if response is None: raise RuntimeError("No main document response")
          try: await page.wait_for_load_state("networkidle",timeout=7000)
          except Exception: pass
          await page.evaluate("() => Promise.race([document.fonts.ready, new Promise(resolve => setTimeout(resolve, 2500))])")
          await page.wait_for_timeout(800)
          await page.evaluate("""async()=>{const imgs=[...document.images]; for(const img of imgs){ if(img.loading==='lazy') img.loading='eager'; } await Promise.race([Promise.all(imgs.map(img=>img.decode?.().catch(()=>{})||Promise.resolve())), new Promise(resolve=>setTimeout(resolve,5000))]);}""")
          metrics=await inspect_page(page,page_name,vp)
          metrics["http_status"]=response.status
          safe=f"{page_name}_{vp_name}"
          await page.screenshot(path=str(shots/f"{safe}_viewport.png"),full_page=False,
            animations="disabled",timeout=60000)
          await page.screenshot(path=str(shots/f"{safe}_full.png"),full_page=True,
            animations="disabled",timeout=60000)
          metrics["screenshots"]={"viewport":f"screenshots/{safe}_viewport.png",
            "full_page":f"screenshots/{safe}_full.png"}
          if vp_name=="mobile_390" and page_name=="home" and metrics["menuCandidates"]:
            before=metrics["menuCandidates"][0]
            candidates=page.locator("button,[role=button],summary")
            clicked=False
            for i in range(await candidates.count()):
             el=candidates.nth(i)
             label=((await el.inner_text())+" "+str(await el.get_attribute("aria-label") or "")+" "+str(await el.get_attribute("class") or "")).lower()
             if any(k in label for k in ("menu","navigation","nav-toggle")):
              try:
               await el.click(timeout=3000)
               await page.wait_for_timeout(350)
               metrics["mobile_menu_after_toggle"]={"clicked":True,
                 "visible_navigation_links":await page.locator("nav a:visible,[role=navigation] a:visible").all_text_contents()}
               clicked=True;break
              except Exception as e:
               metrics["mobile_menu_after_toggle"]={"clicked":False,"reason":str(e)[:240]}
            if not clicked: metrics["mobile_menu_after_toggle"]={"clicked":False,"reason":"No safe identifiable menu toggle"}
          entry={"status":"captured","metrics":metrics}
         except Exception as e:
          entry={"status":"capture_error","error":f"{type(e).__name__}: {e}"[:500]}
         report["pages"].setdefault(page_name,{})[vp_name]=entry
         await page.close()
        await context.close()
       (out/"inspection.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
       print(json.dumps({"status":"complete","output":str(out),"pages":len(report["pages"]),
        "captures":sum(len(x) for x in report["pages"].values()),
        "capture_profile_alignment":report["capture_profile_alignment"]},indent=2))
      finally: await browser.close()
if __name__=="__main__": asyncio.run(main())
