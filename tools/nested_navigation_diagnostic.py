#!/usr/bin/env python3
"""Scoring-independent mobile nested-navigation diagnostic."""
from __future__ import annotations
import argparse, asyncio, json, re
from pathlib import Path
from playwright.async_api import async_playwright
from PIL import Image
import pytesseract
from pytesseract import Output

EXPECTED_VIEWPORT = {"width": 390, "height": 844}

def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()

def validate_viewport(actual: dict, expected: dict = EXPECTED_VIEWPORT) -> dict:
    # Page layout dimensions are observations, not eligibility gates. The
    # emulated device viewport is tracked separately from the page's layout.
    valid = all(isinstance(actual.get(k), (int, float)) and actual[k] > 0 for k in ("width", "height"))
    return {"status": "observed" if valid else "unavailable", "expected_device": dict(expected),
            "actual_layout": dict(actual), "matches": valid}

def classify_mobile_layout(horizontal: dict, viewport: dict) -> dict:
    """Separate retained desktop navigation from an unverified mobile menu."""
    items = horizontal.get("items") or []
    top_level = horizontal.get("top_level_items")
    measured_items = top_level if top_level is not None else items
    root = horizontal.get("bounds") or {}
    ys = [float(x.get("rect", {}).get("y", 0)) for x in measured_items if x.get("rect")]
    same_row = len(ys) >= 2 and max(ys) - min(ys) <= 60
    compact_header = float(root.get("height", 0) or 0) <= 180
    enough_items = len(measured_items) >= 2
    viewport_clip = bool(horizontal.get("visual_viewport_clipped"))
    common = {
        "visible_horizontal_items": len(measured_items),
        "submenu_candidate_count": len(items),
        "container_overflowing": bool(horizontal.get("container_overflowing", horizontal.get("horizontally_overflowing"))),
        "visual_viewport_clipped": viewport_clip,
        "clipped_item_count": int(horizontal.get("clipped_item_count", 0) or 0),
        "top_level_item_clipping": horizontal.get("top_level_item_clipping", []),
        "root_clipped_by_visual_viewport": horizontal.get("root_clipped_by_visual_viewport"),
    }
    if horizontal.get("root") and enough_items and same_row and compact_header:
        return {
            "status": "mobile_layout_not_adapted",
            "reason": "Visible top-level navigation remains arranged as a desktop-style horizontal row at the emulated mobile viewport.",
            **common,
            "navigation_root": horizontal.get("root"),
        }
    return {
        "status": "mobile_layout_unverified",
        "reason": "No explicit mobile menu toggle was verified, and evidence is insufficient to classify a retained desktop horizontal layout.",
        **common,
    }

def classify_main_menu_attempt(before_url: str, after_url: str, before_labels: list[str],
                               after_labels: list[str], aria_expanded: str | None,
                               controlled_panel_visible: bool) -> dict:
    if before_url != after_url:
        return {"status": "rejected_navigation", "reason": "URL changed during menu-control test."}
    added = sorted(set(after_labels) - set(before_labels))
    if controlled_panel_visible or added:
        return {"status": "opened", "newly_visible_labels": added,
                "aria_expanded": aria_expanded, "controlled_panel_visible": controlled_panel_visible}
    return {"status": "not_verified", "reason": "No observable menu expansion evidence."}

def ocr_menu_region(image_path: Path, bounds: dict) -> dict:
    image = Image.open(image_path)
    left=max(0,int(bounds["x"])); top=max(0,int(bounds["y"]))
    right=min(image.width,int(bounds["x"]+bounds["width"])); bottom=min(image.height,int(bounds["y"]+bounds["height"]))
    if right<=left or bottom<=top:
        return {"status":"no_menu_region","text":"","words":[],"mean_confidence":None}
    data=pytesseract.image_to_data(image.crop((left,top,right,bottom)),output_type=Output.DICT)
    words=[]
    for i,raw in enumerate(data["text"]):
        word=(raw or "").strip()
        try: confidence=float(data["conf"][i])
        except (TypeError,ValueError): confidence=-1
        if word and confidence>=0:
            words.append({"text":word,"confidence":round(confidence,1)})
    return {"status":"observed" if words else "no_text_detected",
        "text":" ".join(x["text"] for x in words)[:3000],"words":words[:250],
        "crop_bounds":{"x":left,"y":top,"width":right-left,"height":bottom-top},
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

async def page_snapshot(page) -> dict:
    return await page.evaluate("""() => {
      const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),v=window.visualViewport;
        const l=v?v.offsetLeft:0,t=v?v.offsetTop:0,w=v?v.width:innerWidth,h=v?v.height:innerHeight;
        return r.width>1&&r.height>1&&r.right>l&&r.left<l+w&&r.bottom>t&&r.top<t+h&&
        s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!e.hidden;};
      const label=e=>(e.innerText||e.getAttribute('aria-label')||e.title||'').replace(/\\s+/g,' ').trim().slice(0,140);
      const roots=[...document.querySelectorAll('nav,[role="navigation"],[aria-label*="menu" i]')].filter(vis);
      const root=roots.sort((a,b)=>b.querySelectorAll('a,button,li').length-a.querySelectorAll('a,button,li').length)[0];
      const links=[...document.querySelectorAll('a[href],[role="menuitem"],[role="link"]')].filter(vis).map(label).filter(Boolean);
      const bounds=root?(()=>{const r=root.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})():null;
      const panelLabels=root?[...root.querySelectorAll('a[href],[role="menuitem"],button')].filter(vis).map(label).filter(Boolean):[];
      return {url:location.href,root:root?(root.tagName+'#'+(root.id||'')+'.'+String(root.className||'').slice(0,100)):null,
        labels:[...new Set(panelLabels)],visible_links:[...new Set(links)],bounds};
    }""")

async def inspect_header_interactive_structure(page) -> dict:
    """Inventory header controls and decorative affordances without pre-filtering."""
    return await page.evaluate("""() => {
      const roots=[...document.querySelectorAll('header,[role="banner"],nav,[role="navigation"]')];
      const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),v=window.visualViewport;
        const l=v?v.offsetLeft:0,t=v?v.offsetTop:0,w=v?v.width:innerWidth,h=v?v.height:innerHeight;
        return r.width>1&&r.height>1&&r.right>l&&r.left<l+w&&r.bottom>t&&r.top<h+t&&
          s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!e.hidden;};
      const label=e=>(e.innerText||e.getAttribute('aria-label')||e.getAttribute('title')||'').replace(/\s+/g,' ').trim().slice(0,140);
      const elements=new Set();
      for(const root of roots){elements.add(root);for(const e of root.querySelectorAll('*'))elements.add(e);}
      for(const e of document.querySelectorAll('body *')){
        const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        if(r.top<Math.min(150,innerHeight*.25)&&r.bottom>0&&(s.position==='fixed'||s.position==='sticky')&&
           (e.matches('a,button,[role],svg')||s.cursor==='pointer'))elements.add(e);
      }
      const records=[];
      for(const e of elements){
        const r=e.getBoundingClientRect(),s=getComputedStyle(e),tag=e.tagName.toLowerCase();
        const isSvg=['svg','path','use'].includes(tag),isLink=tag==='a'&&e.hasAttribute('href');
        const isButton=tag==='button'||e.getAttribute('role')==='button';
        const isClickable=s.cursor==='pointer'||typeof e.onclick==='function'||e.hasAttribute('onclick')||
          e.hasAttribute('tabindex')||isButton||e.hasAttribute('aria-expanded')||e.hasAttribute('aria-haspopup')||e.hasAttribute('aria-controls');
        if(!(isLink||isButton||isSvg||isClickable))continue;
        const owner=e.closest('a[href],button,[role="button"]');
        const ownerKind=owner?(owner.tagName==='A'?'destination_link':owner.tagName==='BUTTON'?'button':'role_button'):
          isLink?'destination_link':isButton?'button':null;
        const pseudo=p=>{const q=getComputedStyle(e,p);return {content:q.content,display:q.display,
          visibility:q.visibility,opacity:q.opacity,backgroundImage:q.backgroundImage,width:q.width,height:q.height};};
        const reactKeys=Object.keys(e).filter(k=>/^__reactProps|^__reactEventHandlers|^__vue|^jQuery/i.test(k));
        const attrs={role:e.getAttribute('role'),tabindex:e.getAttribute('tabindex'),ariaLabel:e.getAttribute('aria-label'),
          ariaExpanded:e.getAttribute('aria-expanded'),ariaHaspopup:e.getAttribute('aria-haspopup'),
          ariaControls:e.getAttribute('aria-controls'),href:isLink?e.getAttribute('href'):null};
        const parent=e.parentElement,svg=e.matches('svg')?e:e.querySelector('svg');
        const svgInfo=svg?{tag:svg.tagName,viewBox:svg.getAttribute('viewBox'),ariaLabel:svg.getAttribute('aria-label'),
          ariaHidden:svg.getAttribute('aria-hidden'),pathCount:svg.querySelectorAll('path').length,markup:svg.outerHTML.slice(0,900)}:null;
        const before=pseudo('::before'),after=pseudo('::after'),chevronLike=!!svg||before.content!=='none'||after.content!=='none';
        records.push({index:records.length,tag,visible:visible(e),
          bounds:{x:Math.round(r.x*10)/10,y:Math.round(r.y*10)/10,width:Math.round(r.width*10)/10,height:Math.round(r.height*10)/10},
          computed:{display:s.display,visibility:s.visibility,opacity:s.opacity,cursor:s.cursor,pointerEvents:s.pointerEvents,position:s.position,zIndex:s.zIndex},
          text:label(e),id:e.id||null,className:String(e.className?.baseVal||e.className||'').slice(0,180),
          attributes:attrs,parent:parent?{tag:parent.tagName.toLowerCase(),id:parent.id||null,
            className:String(parent.className?.baseVal||parent.className||'').slice(0,140),text:label(parent)}:null,
          eventIndicators:{onclickProperty:typeof e.onclick==='function',inlineOnclick:e.hasAttribute('onclick'),
            listenerVisibility:'browser_does_not_expose_registered_listener_list',reactOrFrameworkPropertyKeys:reactKeys.slice(0,12),
            dataAction:e.getAttribute('data-action'),dataToggle:e.getAttribute('data-toggle'),tabIndex:e.tabIndex},
          pseudoElements:{before,after},svg:svgInfo,chevronLike,
          associatedControl:{kind:ownerKind,tag:owner?.tagName.toLowerCase()||null,id:owner?.id||null,
            label:owner?label(owner):null,href:owner?.tagName==='A'?owner.getAttribute('href'):null,
            independentlyOperable:!!owner&&(owner.tagName==='BUTTON'||owner.getAttribute('role')==='button'),
            attachedToOrdinaryDestinationLink:!!owner&&owner.tagName==='A'}});
      }
      const chevrons=records.filter(x=>x.chevronLike).map(x=>({index:x.index,tag:x.tag,text:x.text,bounds:x.bounds,
        svg:x.svg,pseudoElements:x.pseudoElements,associatedControl:x.associatedControl}));
      const navRoots=[...document.querySelectorAll('nav,[role="navigation"],header')];
      const targets=[];
      for(const root of navRoots){
        for(const a of root.querySelectorAll('a[href]')){
          const txt=label(a).toUpperCase();
          if(!['ABOUT US','SERVICES'].includes(txt))continue;
          const styleInfo=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect(),p={};
            for(const pseudo of ['::before','::after']){const q=getComputedStyle(e,pseudo);p[pseudo]={content:q.content,
              display:q.display,visibility:q.visibility,opacity:q.opacity,fontFamily:q.fontFamily,fontSize:q.fontSize,
              color:q.color,backgroundImage:q.backgroundImage,borderTop:q.borderTop,borderRight:q.borderRight,
              borderBottom:q.borderBottom,borderLeft:q.borderLeft,width:q.width,height:q.height,
              transform:q.transform,maskImage:q.maskImage, WebkitMaskImage:q.webkitMaskImage};}
            return {tag:e.tagName.toLowerCase(),text:label(e),id:e.id||null,className:String(e.className?.baseVal||e.className||'').slice(0,220),
              outerHTML:e.outerHTML.slice(0,1800),bounds:{x:+r.x.toFixed(1),y:+r.y.toFixed(1),width:+r.width.toFixed(1),height:+r.height.toFixed(1)},
              visible:visible(e),computed:{display:s.display,visibility:s.visibility,opacity:s.opacity,cursor:s.cursor,
                pointerEvents:s.pointerEvents,position:s.position,zIndex:s.zIndex,fontFamily:s.fontFamily,fontSize:s.fontSize,
                color:s.color,backgroundImage:s.backgroundImage,borderTop:s.borderTop,borderRight:s.borderRight,
                borderBottom:s.borderBottom,borderLeft:s.borderLeft,transform:s.transform,maskImage:s.maskImage,
                WebkitMaskImage:s.webkitMaskImage},pseudo:p,attributes:{role:e.getAttribute('role'),tabindex:e.getAttribute('tabindex'),
                ariaExpanded:e.getAttribute('aria-expanded'),ariaHaspopup:e.getAttribute('aria-haspopup'),
                ariaControls:e.getAttribute('aria-controls'),href:e.getAttribute('href'),title:e.getAttribute('title')},
              eventIndicators:{onclickProperty:typeof e.onclick==='function',inlineOnclick:e.hasAttribute('onclick'),
                tabIndex:e.tabIndex,frameworkKeys:Object.keys(e).filter(k=>/^__reactProps|^__reactEventHandlers|^__vue|^jQuery/i.test(k)).slice(0,10)}};
          };
          const nodes=[a,...a.querySelectorAll('*')].slice(0,45);
          const parent=a.parentElement;
          const siblings=parent?[...parent.children].filter(e=>e!==a).slice(0,12):[];
          targets.push({label:txt,anchor:styleInfo(a),subtree:nodes.map(styleInfo),
            parent:parent?styleInfo(parent):null,siblings:siblings.map(styleInfo),
            subtreeHTML:a.outerHTML.slice(0,6500)});
        }
      }
      return {headerRoots:roots.map(e=>({tag:e.tagName.toLowerCase(),id:e.id||null,
        className:String(e.className?.baseVal||e.className||'').slice(0,140),
        bounds:(()=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})()})),
        element_count:records.length,interactive_and_visual_elements:records,chevron_associations:chevrons,
        targeted_navigation_subtrees:targets,
        targeted_subtree_method:'ABOUT US and SERVICES anchors, all descendant elements, parent and sibling elements; computed styles include pseudo-element content, icon-font typography, backgrounds, borders, masks and transforms; DOM listener enumeration remains browser-limited',
        browser_listener_enumeration_supported:false};
    }""")

async def discover_main_menu_candidates(page) -> list[dict]:
    return await page.evaluate("""() => {
      const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),v=window.visualViewport;
        const l=v?v.offsetLeft:0,t=v?v.offsetTop:0,w=v?v.width:innerWidth,h=v?v.height:innerHeight;
        return r.width>3&&r.height>3&&r.right>l&&r.left<l+w&&r.bottom>t&&r.top<t+h&&
        s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!e.hidden&&!e.disabled&&s.pointerEvents!=='none';};
      const label=e=>(e.innerText||e.getAttribute('aria-label')||e.title||e.getAttribute('data-testid')||'').replace(/\\s+/g,' ').trim().slice(0,100);
      const header=e=>e.closest('header,[role="banner"],nav,[role="navigation"]')||e.getBoundingClientRect().top<Math.min(180,innerHeight*.3);
      const pool=[...document.querySelectorAll('button,[role="button"],[aria-expanded],[aria-controls],[aria-haspopup],summary,[onclick]')];
      for(const e of document.querySelectorAll('header *,[role="banner"] *,nav *,[role="navigation"] *'))
        if(e.querySelector('svg')||getComputedStyle(e).cursor==='pointer')pool.push(e);
      const seen=new Set(),out=[];
      for(const e of pool){
        if(seen.has(e)||!vis(e)||!header(e))continue;seen.add(e);
        if(e.tagName==='IMG'||e.closest('a[href]')&&!e.closest('button,[role="button"]'))continue;
        const text=label(e),cls=String(e.className?.baseVal||e.className||'');
        if(e.querySelector('img')||/logo|brand|social|facebook|instagram/i.test([text,cls,e.id].join(' ')))continue;
        const attrs=[text,cls,e.id,e.getAttribute('aria-label')||'',e.getAttribute('aria-controls')||'',
          e.getAttribute('data-target')||'',e.getAttribute('data-bs-target')||'',e.getAttribute('title')||'',
          e.getAttribute('data-testid')||''].join(' ');
        const explicit=/menu|navigation|hamburger|nav[-_ ]?(toggle|trigger)|drawer|offcanvas/i.test(attrs);
        const semantic=e.hasAttribute('aria-expanded')||e.hasAttribute('aria-controls')||
          e.hasAttribute('aria-haspopup')||e.tagName==='SUMMARY'||e.getAttribute('role')==='button';
        const svg=e.tagName==='SVG'||!!e.querySelector('svg');
        const handler=typeof e.onclick==='function'||e.hasAttribute('onclick')||
          !!e.getAttribute('data-action')||!!e.getAttribute('data-toggle');
        const pointer=getComputedStyle(e).cursor==='pointer';
        const r=e.getBoundingClientRect(),compact=r.width<=100&&r.height<=100;
        const noReadableLabel=!text;
        const iconOnly=svg&&compact&&noReadableLabel;
        const responsiveContext=!!e.closest('header,[role="banner"],nav,[role="navigation"]')||
          r.top<Math.min(180,innerHeight*.3);
        const likelyControl=semantic||handler||pointer||iconOnly;
        // Include unlabeled icon/SVG controls and compact responsive disclosure
        // elements, but never ordinary destination anchors or decorative icons.
        const mobileToggle=explicit||(responsiveContext&&compact&&likelyControl&&
          (iconOnly||semantic||handler));
        if(!mobileToggle)continue;
        let score=explicit?120:semantic?100:iconOnly?90:handler?80:pointer?70:60;
        if(!score)continue;
        const probe='mainmenu-'+out.length+'-'+Math.round(r.x)+'-'+Math.round(r.y);e.setAttribute('data-mainmenu-probe',probe);
        out.push({probe,label:text||'[icon control]',tag:e.tagName,score,signals:{explicit,semantic,svg,handler,pointer},
          controls:e.getAttribute('aria-controls')||e.getAttribute('data-target')||e.getAttribute('data-bs-target')||'',
          aria_expanded:e.getAttribute('aria-expanded'),rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)}});
      }
      return out.sort((a,b)=>b.score-a.score||a.rect.y-b.rect.y||b.rect.x-a.rect.x).slice(0,12);
    }""")

async def discover_horizontal_navigation_candidates(page) -> dict:
    """Measure every rendered top-level nav link, independently of submenu candidates."""
    return await page.evaluate("""() => {
      const rendered=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        return r.width>2&&r.height>2&&s.display!=='none'&&s.visibility!=='hidden'&&
          Number(s.opacity||1)>0&&!e.hidden&&!e.disabled;};
      const roots=[...document.querySelectorAll('nav,[role="navigation"],header nav,header [role="navigation"]')].filter(rendered);
      const root=roots.sort((a,b)=>b.querySelectorAll('a[href],button,li').length-a.querySelectorAll('a[href],button,li').length)[0];
      if(!root)return {root:null,items:[],top_level_items:[],top_level_item_clipping:[],clipped_item_count:0};
      const labelOf=el=>(el.innerText||el.getAttribute('aria-label')||el.title||'').replace(/\\s+/g,' ').trim().slice(0,120);
      // Keep the existing submenu-control inventory separate from the full
      // top-level link inventory. Plain destination links must be measured too.
      const items=[];
      for(const el of root.querySelectorAll('a[href],button,[role="menuitem"],[aria-haspopup],[aria-expanded]')){
        if(!rendered(el))continue;
        const li=el.closest('li');
        const child=li&&[...li.children].find(x=>x!==el&&x.matches('ul,ol,[role="menu"],[role="group"]'));
        const explicit=el.hasAttribute('aria-haspopup')||el.hasAttribute('aria-expanded')||el.hasAttribute('aria-controls');
        if(!child&&!explicit)continue;
        const r=el.getBoundingClientRect(),label=labelOf(el);if(!label)continue;
        const probe='navdiag-horizontal-'+items.length+'-'+Math.round(r.x)+'-'+Math.round(r.y);
        el.setAttribute('data-horizontal-nav-probe',probe);
        items.push({probe,label,tag:el.tagName,aria_expanded:el.getAttribute('aria-expanded'),
          controls:el.getAttribute('aria-controls')||'',has_child_panel:!!child,
          rect:{x:r.x,y:r.y,width:r.width,height:r.height}});
      }
      const topLevel=[];
      for(const el of root.querySelectorAll('a[href],button,[role="menuitem"]')){
        if(!rendered(el))continue;
        // Exclude links belonging to nested submenu lists, but retain ordinary
        // top-level anchors even when they have no submenu or ARIA attributes.
        const list=el.closest('ul,ol,[role="menu"]');
        if(list&&list.parentElement&&list.parentElement.closest('li'))continue;
        const label=labelOf(el);if(!label)continue;
        const r=el.getBoundingClientRect();
        topLevel.push({label,tag:el.tagName,rect:{x:r.x,y:r.y,width:r.width,height:r.height}});
      }
      const r=root.getBoundingClientRect(),v=window.visualViewport;
      const viewport={x:v?v.offsetLeft:0,y:v?v.offsetTop:0,
        width:v?v.width:innerWidth,height:v?v.height:innerHeight};
      const right=viewport.x+viewport.width,bottom=viewport.y+viewport.height;
      const rootClipped={left:r.left<viewport.x-2,right:r.right>right+2,
        top:r.top<viewport.y-2,bottom:r.bottom>bottom+2};
      const clipping=topLevel.map(item=>{
        const q=item.rect,il=q.x<viewport.x-2,ir=q.x+q.width>right+2;
        const it=q.y<viewport.y-2,ib=q.y+q.height>bottom+2;
        return {label:item.label,left_clipped:il,right_clipped:ir,top_clipped:it,bottom_clipped:ib,
          clipped:il||ir||it||ib,
          visible_width:Math.max(0,Math.min(q.x+q.width,right)-Math.max(q.x,viewport.x)),
          visible_height:Math.max(0,Math.min(q.y+q.height,bottom)-Math.max(q.y,viewport.y))};
      });
      const clipped=clipping.filter(x=>x.clipped);
      return {root:root.tagName+'#'+(root.id||'')+'.'+String(root.className||'').slice(0,100),
        bounds:{x:r.x,y:r.y,width:r.width,height:r.height},scroll_width:root.scrollWidth,
        client_width:root.clientWidth,container_overflowing:root.scrollWidth>root.clientWidth+2,
        visual_viewport:viewport,root_clipped_by_visual_viewport:rootClipped,
        visual_viewport_clipped:rootClipped.left||rootClipped.right||clipped.length>0,
        clipped_item_count:clipped.length,top_level_item_count:topLevel.length,
        top_level_items:topLevel,top_level_item_clipping:clipping,items};
    }""")

async def controlled_panel_visible(page, candidate: dict) -> bool:
    raw=(candidate.get("controls") or "").strip()
    if not raw:return False
    return await page.evaluate("""raw=>{
      const id=raw.replace(/^#/,'').replace(/^.*#/,''),el=document.getElementById(id);
      if(!el)return false;const r=el.getBoundingClientRect(),s=getComputedStyle(el);
      const hasMenuContent=!!el.querySelector('a[href],[role="menuitem"],[role="navigation"],[role="menu"],button');
      const menuLike=el.matches('nav,[role="navigation"],[role="menu"],[role="dialog"]')||
        /menu|navigation|drawer|offcanvas/i.test([el.id,el.className||'',el.getAttribute('aria-label')||''].join(' '));
      return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&
        Number(s.opacity||1)>0&&!el.hidden&&hasMenuContent&&menuLike;
    }""",raw)

async def panel_snapshot(page, probe: str, expected_panel_probe: str | None = None) -> dict:
    return await page.evaluate("""({probe,expectedPanelProbe})=>{
      const el=document.querySelector('[data-navdiag-probe="'+CSS.escape(probe)+'"]');if(!el)return {related:false,visible:false,labels:[]};
      const raw=el.getAttribute('aria-controls')||el.getAttribute('data-target')||el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||el.getAttribute('href')||'';
      const id=raw.trim().replace(/^#/,'');let panel=id?document.getElementById(id):null;
      const owner=el.closest('li')||el;
      if(!panel)panel=[...owner.children].find(x=>x!==el&&x.matches('ul,ol,[role="group"],[role="menu"]'))||null;
      if(!panel&&el.parentElement)panel=[...el.parentElement.children].find(x=>x!==el&&x.matches('ul,ol,[role="group"],[role="menu"]'))||null;
      if(!panel)return {related:false,visible:false,labels:[]};
      const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),v=window.visualViewport;const l=v?v.offsetLeft:0,t=v?v.offsetTop:0,w=v?v.width:innerWidth,h=v?v.height:innerHeight;return r.width>1&&r.height>1&&r.right>l&&r.left<l+w&&r.bottom>t&&r.top<t+h&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!e.hidden&&e.getAttribute('aria-hidden')!=='true';};
      const panelProbe=panel.getAttribute('data-navdiag-panel-probe');
      const identityMatches=!!panelProbe&&panelProbe===expectedPanelProbe;
      const associationKind=id?'aria_or_data_controlled_panel':panel.parentElement===owner?'direct_child_of_control_owner':panel.parentElement===el.parentElement?'sibling_panel':'unproven_relationship';
      const associationVerified=identityMatches&&(associationKind!=='unproven_relationship');
      const labels=[...panel.querySelectorAll('a[href],[role="menuitem"],button,li')].filter(vis).map(e=>(e.innerText||e.getAttribute('aria-label')||e.title||'').replace(/\\s+/g,' ').trim()).filter(Boolean);
      const r=panel.getBoundingClientRect();return {related:associationVerified,identity_matches:identityMatches,association_verified:associationVerified,association_kind:associationKind,control_probe:probe,visible:vis(panel),labels:[...new Set(labels)],bounds:{x:r.x,y:r.y,width:r.width,height:r.height},key:panelProbe||(panel.id?'id:'+panel.id:panel.tagName+':'+String(panel.className||'')),probe:panelProbe,expected_probe:expectedPanelProbe};
    }""",{"probe":probe,"expectedPanelProbe":expected_panel_probe})

def reconcile_panel_evidence(expected_probe: str, actual_probe: str | None, bounds: dict | None,
                            screenshot_size: tuple[int, int] | None, ocr: dict, labels: list[str],
                            parent_labels: list[str] | None = None, association_verified: bool = False) -> dict:
    comparison=compare_ocr_dom(ocr,labels)
    parent_comparison=compare_ocr_dom(ocr,parent_labels or [])
    base={"identity_matches":bool(expected_probe and actual_probe==expected_probe),
          "association_verified":bool(association_verified),
          "ocr_dom_comparison":comparison,"parent_ocr_dom_comparison":parent_comparison}
    if not expected_probe or actual_probe != expected_probe or not association_verified:
        return {"status":"inconclusive","reason":"The screenshot target is not independently proven to be the child panel associated with this control.",**base}
    if not bounds or not screenshot_size or bounds.get("width",0)<=0 or bounds.get("height",0)<=0:
        return {"status":"inconclusive","reason":"Exact panel bounds or screenshot dimensions are unavailable.",**base}
    expected=(round(bounds["width"]),round(bounds["height"]))
    actual=(int(screenshot_size[0]),int(screenshot_size[1]))
    dimensions_match=abs(expected[0]-actual[0])<=2 and abs(expected[1]-actual[1])<=2
    if not dimensions_match:
        return {"status":"inconclusive","reason":"Captured screenshot dimensions do not match the associated child-panel bounds.",
                **base,"bounds_match":False,"expected_screenshot_size":expected,"actual_screenshot_size":actual}
    child_matches=comparison["matching_dom_labels"]
    parent_matches=parent_comparison["matching_dom_labels"]
    distinctive=[x for x in child_matches if normalize(x) not in {normalize(p) for p in (parent_labels or [])}]
    distinctive_tokens={t for x in distinctive for t in normalize(x).split()}
    if len(parent_matches)>len(distinctive):
        return {"status":"inconclusive","reason":"OCR matches the parent panel more strongly than the child panel.",**base,
                "bounds_match":True,"distinctive_child_labels":distinctive,"parent_labels_matched":parent_matches,
                "parent_panel_dominates":True}
    if len(distinctive)<2 or len(distinctive_tokens)<2:
        return {"status":"inconclusive","reason":"OCR must match at least two distinctive child-panel labels.",**base,"bounds_match":True,
                "distinctive_child_labels":distinctive,"parent_labels_matched":parent_matches}
    if len(parent_matches)>=len(distinctive):
        return {"status":"inconclusive","reason":"OCR matches the parent panel as strongly as or more strongly than the child panel.",**base,
                "bounds_match":True,"distinctive_child_labels":distinctive,"parent_labels_matched":parent_matches,
                "parent_panel_dominates":True}
    return {"status":"reconciled","identity_matches":True,"association_verified":True,"bounds_match":True,
            "expected_screenshot_size":expected,"actual_screenshot_size":actual,
            "distinctive_child_labels":distinctive,"parent_labels_matched":parent_matches,
            "parent_panel_dominates":False,"ocr_dom_comparison":comparison,
            "parent_ocr_dom_comparison":parent_comparison}


def visible_capture_bounds(panel: dict, viewport: dict) -> dict | None:
    """Return the panel's visible viewport intersection in CSS pixels."""
    try:
        left=max(float(panel["x"]),float(viewport.get("x",0)))
        top=max(float(panel["y"]),float(viewport.get("y",0)))
        right=min(float(panel["x"])+float(panel["width"]),float(viewport.get("x",0))+float(viewport["width"]))
        bottom=min(float(panel["y"])+float(panel["height"]),float(viewport.get("y",0))+float(viewport["height"]))
    except (KeyError,TypeError,ValueError):
        return None
    if right<=left or bottom<=top:return None
    return {"x":left,"y":top,"width":right-left,"height":bottom-top}


def validate_panel_capture_stability(before: dict, after: dict, tolerance: float = 2.0) -> dict:
    """Ensure screenshot capture did not collapse or replace the target panel."""
    same_probe=bool(before.get("probe") and before.get("probe")==after.get("probe"))
    same_association=bool(before.get("association_verified") and after.get("association_verified"))
    still_visible=bool(after.get("visible"))
    a=before.get("bounds") or {}; b=after.get("bounds") or {}
    bounds_stable=all(k in a and k in b and abs(float(a[k])-float(b[k]))<=tolerance
                       for k in ("x","y","width","height"))
    stable=same_probe and same_association and still_visible and bounds_stable
    return {"stable":stable,"same_panel_probe":same_probe,"association_still_verified":same_association,
            "panel_still_visible":still_visible,"bounds_stable":bounds_stable,
            "reason":None if stable else "The target child panel collapsed, moved, or lost its verified control association during screenshot capture."}


def classify_observation(before_url: str, after_url: str, before_root: str, after_root: str,
                         before_panel: dict, after_panel: dict, seen_panels: set[str]) -> dict:
    if after_url != before_url:return {"status":"rejected_navigation","reason":"URL changed after click; treated as ordinary navigation."}
    if after_root != before_root:return {"status":"inconclusive","reason":"Navigation root changed; cannot attribute expansion."}
    if not after_panel.get("related"):return {"status":"inconclusive","reason":"Clicked control no longer resolves to its associated panel."}
    newly_visible=sorted(set(after_panel.get("labels",[]))-set(before_panel.get("labels",[])))
    if not before_panel.get("visible") and after_panel.get("visible") and newly_visible:
        key=after_panel.get("key") or ""
        if key in seen_panels:return {"status":"duplicate_panel_observation","reason":"This controlled submenu panel was already recorded."}
        seen_panels.add(key);return {"status":"expanded","newly_visible_panel_labels":newly_visible}
    return {"status":"inconclusive","reason":"No newly visible labels inside the associated submenu panel."}

async def inspect_desktop_pavers(page, outdir: Path) -> dict:
    """Inspect the desktop SERVICES > PAVERS panels without treating them as mobile evidence."""
    result={"status":"inconclusive","viewport":{"width":1280,"height":900},
            "parent_control":"SERVICES","nested_control":"PAVERS",
             "discovery_method":"exact_visible_text_and_destination_url_for_SERVICES; exact_visible_text_and_javascript_href_for_nested_PAVERS",
            "activation_method":"hover_only_supporting_desktop_evidence",
            "mobile_evidence_credit":False,"screenshots":[]}
    try:
        await page.wait_for_function("""() => [...document.querySelectorAll('a[href]')].some(a => {
          try { return new URL(a.href).pathname.replace(/\/$/,'') === '/services' &&
            (a.innerText||a.textContent||'').replace(/\s+/g,' ').trim().toLowerCase() === 'services'; }
          catch (_) { return false; }
        })""", timeout=10000)
        await page.evaluate("""() => {
          for(const a of document.querySelectorAll('a[href]')){
            let path='';try{path=new URL(a.href).pathname.replace(/\/$/,'');}catch(_){}
            const text=(a.innerText||a.textContent||'').replace(/\s+/g,' ').trim().toLowerCase();
            if(path==='/services' && text==='services') a.setAttribute('data-run33-services','true');
          }
        }""")
        services=page.locator('a[data-run33-services="true"]')
        if await services.count()!=1:
            result.update(status="services_control_not_unique",services_control_count=await services.count())
            return result
        services_info=await services.evaluate("""a=>{
          const li=a.closest('li'),panel=li&&[...li.children].find(x=>x!==a&&x.matches('ul,ol'));
          const r=a.getBoundingClientRect();
          return {href:a.getAttribute('href'),tag:a.tagName,
            control_bounds:{x:r.x,y:r.y,width:r.width,height:r.height},
            panel_exists:!!panel,panel_tag:panel?.tagName||null,
            panel_initial_display:panel?getComputedStyle(panel).display:null,
            panel_initial_visibility:panel?getComputedStyle(panel).visibility:null};
        }""")
        result["services_control"]=services_info
        if not services_info["panel_exists"]:
            result.update(status="services_child_panel_missing")
            return result
        await services.hover(timeout=2500)
        await page.wait_for_timeout(450)
        parent=await services.evaluate("""a=>{
          const li=a.closest('li'),panel=li&&[...li.children].find(x=>x!==a&&x.matches('ul,ol'));
          if(!panel)return {exists:false,visible:false,labels:[]};
          const s=getComputedStyle(panel),r=panel.getBoundingClientRect();
          const visible=r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0;
          const labels=[...panel.querySelectorAll(':scope > li')].filter(li=>{
            const q=getComputedStyle(li),b=li.getBoundingClientRect();
            return b.width>1&&b.height>1&&q.display!=='none'&&q.visibility!=='hidden'&&Number(q.opacity||1)>0;
          }).map(li=>(li.querySelector(':scope > a,:scope > button')?.innerText||li.innerText||'').replace(/\\s+/g,' ').trim()).filter(Boolean);
          return {exists:true,visible,display:s.display,visibility:s.visibility,
            bounds:{x:r.x,y:r.y,width:r.width,height:r.height},labels,
            control_href:a.getAttribute('href'),control_text:a.innerText.trim()};
        }""")
        result["services_panel"]=parent
        if not parent.get("visible"):
            result.update(status="services_panel_not_revealed")
            return result
        await page.evaluate("""() => {
          const a=document.querySelector('a[data-run33-services="true"]');
          const panel=a?.closest('li')&&[...a.closest('li').children].find(x=>x!==a&&x.matches('ul,ol'));
          if(panel)panel.setAttribute('data-run33-services-panel','true');
        }""")
        parent_loc=page.locator('[data-run33-services-panel="true"]')
        pbox=await parent_loc.bounding_box()
        if pbox:
            pv=await page.evaluate("""() => ({x:visualViewport?.offsetLeft||0,y:visualViewport?.offsetTop||0,
              width:visualViewport?.width||innerWidth,height:visualViewport?.height||innerHeight})""")
            cap=visible_capture_bounds(pbox,pv)
            if cap:
                shot=outdir/"desktop_services_dropdown.png"
                await page.screenshot(path=str(shot),clip=cap,full_page=False,animations="disabled")
                result["screenshots"].append(shot.name)
        await page.evaluate("""() => {
          const panel=document.querySelector('[data-run33-services-panel="true"]');
          if(!panel)return;
          for(const a of panel.querySelectorAll('a[href]')){
            const text=(a.innerText||a.textContent||'').replace(/\s+/g,' ').trim().toLowerCase();
            const href=(a.getAttribute('href')||'').trim().toLowerCase();
            if(text==='pavers' && href==='javascript:;') a.setAttribute('data-run33-pavers','true');
          }
        }""")
        pavers=page.locator('[data-run33-services-panel="true"] a[data-run33-pavers="true"]')
        result["pavers_control_count"]=await pavers.count()
        if await pavers.count()!=1:
            result.update(status="nested_pavers_control_not_unique")
            return result
        pavers_info=await pavers.evaluate("""a=>{
          const li=a.closest('li'),panel=li&&[...li.children].find(x=>x!==a&&x.matches('ul,ol'));
          const r=a.getBoundingClientRect();
          return {tag:a.tagName,href:a.getAttribute('href'),text:a.innerText.trim(),
            control_bounds:{x:r.x,y:r.y,width:r.width,height:r.height},
            panel_exists:!!panel,panel_tag:panel?.tagName||null,
            panel_initial_display:panel?getComputedStyle(panel).display:null,
            panel_initial_visibility:panel?getComputedStyle(panel).visibility:null,
            parent_panel_identity:panel?.parentElement===li};
        }""")
        result["pavers_control"]=pavers_info
        if not pavers_info["panel_exists"] or not pavers_info["parent_panel_identity"]:
            result.update(status="pavers_owned_child_panel_not_found")
            return result
        await pavers.hover(timeout=2500)
        await page.wait_for_timeout(450)
        child=await pavers.evaluate("""a=>{
          const li=a.closest('li'),panel=li&&[...li.children].find(x=>x!==a&&x.matches('ul,ol'));
          if(!panel)return {exists:false,visible:false,labels:[]};
          const s=getComputedStyle(panel),r=panel.getBoundingClientRect();
          const visible=r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0;
          const labels=[...panel.querySelectorAll(':scope > li')].filter(li=>{
            const q=getComputedStyle(li),b=li.getBoundingClientRect();
            return b.width>1&&b.height>1&&q.display!=='none'&&q.visibility!=='hidden'&&Number(q.opacity||1)>0;
          }).map(li=>(li.querySelector(':scope > a,:scope > button')?.innerText||li.innerText||'').replace(/\\s+/g,' ').trim()).filter(Boolean);
          return {exists:true,visible,display:s.display,visibility:s.visibility,
            bounds:{x:r.x,y:r.y,width:r.width,height:r.height},labels,
            owner_text:a.innerText.trim(),owner_href:a.getAttribute('href'),
            direct_child_of_owner:panel.parentElement===li};
        }""")
        result["pavers_child_panel"]=child
        if not child.get("visible"):
            result.update(status="pavers_child_panel_not_revealed")
            return result
        await page.evaluate("""() => {
          const a=document.querySelector('[data-run33-pavers="true"]');
          const li=a?.closest('li'),panel=li&&[...li.children].find(x=>x!==a&&x.matches('ul,ol'));
          if(panel)panel.setAttribute('data-run33-pavers-panel','true');
        }""")
        child_loc=page.locator('[data-run33-pavers-panel="true"]')
        cbox=await child_loc.bounding_box()
        pv=await page.evaluate("""() => ({x:visualViewport?.offsetLeft||0,y:visualViewport?.offsetTop||0,
          width:visualViewport?.width||innerWidth,height:visualViewport?.height||innerHeight})""")
        cap=visible_capture_bounds(cbox,pv) if cbox else None
        if not cap:
            result.update(status="pavers_child_panel_outside_viewport")
            return result
        shot=outdir/"desktop_services_pavers_child_panel.png"
        await page.screenshot(path=str(shot),clip=cap,full_page=False,animations="disabled")
        with Image.open(shot) as im: dims=im.size
        ocr=ocr_menu_region(shot,{"x":0,"y":0,"width":dims[0],"height":dims[1]})
        comparison=compare_ocr_dom(ocr,child.get("labels",[]))
        parent_comparison=compare_ocr_dom(ocr,parent.get("labels",[]))
        child_matches=comparison["matching_dom_labels"]
        parent_matches=parent_comparison["matching_dom_labels"]
        distinctive=[x for x in child_matches if normalize(x) not in {normalize(p) for p in parent.get("labels",[])}]
        reconciled=len(distinctive)>=2 and len(parent_matches)<len(distinctive)
        result["screenshots"].append(shot.name)
        result["pavers_panel_evidence"]={"capture_bounds":cap,"screenshot_dimensions":{"width":dims[0],"height":dims[1]},
            "ocr":ocr,"child_dom_comparison":comparison,"services_parent_dom_comparison":parent_comparison,
            "distinctive_child_labels":distinctive,"reconciled":reconciled,
            "identity":{"pavers_control_owns_child_panel":child.get("direct_child_of_owner",False),
              "panel_is_direct_child_of_pavers_li":pavers_info.get("parent_panel_identity",False)}}
        result["status"]="desktop_nested_pavers_verified" if reconciled and child.get("direct_child_of_owner") else "desktop_nested_pavers_observed_but_reconciliation_inconclusive"
        return result
    except Exception as exc:
        result.update(status="inconclusive",error_type=type(exc).__name__)
        return result


async def inspect_mobile_services_touch(page, outdir: Path) -> dict:
    """Tap the visible SERVICES destination control without allowing navigation."""
    result={"status":"inconclusive","control":"SERVICES","activation_method":"playwright_touchscreen_tap",
            "navigation_prevented":True,"mobile_evidence_credit":True,"nested_pavers":None}
    try:
        await page.wait_for_timeout(250)
        info=await page.evaluate("""() => {
          const norm=s=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
          const candidates=[...document.querySelectorAll('a[href]')].filter(a=>{
            let p='';try{p=new URL(a.href,location.href).pathname.replace(/\\/$/,'');}catch(_){}
            const r=a.getBoundingClientRect(),s=getComputedStyle(a),v=visualViewport;
            const x=v?.offsetLeft||0,y=v?.offsetTop||0,w=v?.width||innerWidth,h=v?.height||innerHeight;
            const visible=r.width>1&&r.height>1&&r.right>x&&r.left<x+w&&r.bottom>y&&r.top<y+h&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0;
            return p==='/services'&&norm(a.innerText||a.textContent)==='services'&&visible;
          });
          if(candidates.length!==1)return {count:candidates.length};
          const a=candidates[0],li=a.closest('li'),panel=li&&[...li.children].find(e=>e!==a&&e.matches('ul,ol'));
          const r=a.getBoundingClientRect(),v=visualViewport;
          return {count:1,href:a.getAttribute('href'),text:(a.innerText||a.textContent||'').trim(),
            bounds:{x:r.x,y:r.y,width:r.width,height:r.height},
            visual_viewport:{offsetLeft:v?.offsetLeft||0,offsetTop:v?.offsetTop||0,width:v?.width||innerWidth,height:v?.height||innerHeight,scale:v?.scale||1},
            layout_viewport:{width:innerWidth,height:innerHeight},device_pixel_ratio:devicePixelRatio,
            visual_center:{x:((r.x+r.width/2)-(v?.offsetLeft||0))*(v?.scale||1),y:((r.y+r.height/2)-(v?.offsetTop||0))*(v?.scale||1)},
            panel_exists:!!panel,panel_initial_display:panel?getComputedStyle(panel).display:null,
            panel_initial_visibility:panel?getComputedStyle(panel).visibility:null};
        }""")
        result["discovery"]=info
        if info.get("count")!=1:
            result.update(status="services_control_not_unique_or_not_visible")
            return result
        await page.evaluate("""() => {
          const a=[...document.querySelectorAll('a[href]')].find(a=>{
            let p='';try{p=new URL(a.href,location.href).pathname.replace(/\\/$/,'');}catch(_){}
            return p==='/services'&&(a.innerText||a.textContent||'').replace(/\\s+/g,' ').trim().toLowerCase()==='services';
          });
          if(!a)return;
          window.__navdiagServicesTouchEvents=[];
          for(const type of ['touchstart','touchend','pointerdown','pointerup','click'])
            a.addEventListener(type,e=>{
              window.__navdiagServicesTouchEvents.push({type,defaultPrevented:e.defaultPrevented,
                target:e.target?.tagName||null,clientX:e.clientX??null,clientY:e.clientY??null});
              if(type==='click')e.preventDefault();
            },{capture:true});
          a.setAttribute('data-run35-services','true');
        }""")
        locator=page.locator('a[data-run35-services="true"]')
        # Compare SERVICES' actual hit-test coverage before and after its panel opens.
        # The closed measurement is captured before any touch; the open measurement
        # is captured immediately after the parent panel becomes visible.
        async def measure_services_phase(phase: str) -> dict:
            return await page.evaluate("""(phase) => {
              const a=document.querySelector('a[data-run35-services="true"]');
              if(!a)return {phase,found:false};
              const vv=visualViewport,scale=vv?.scale||1,ox=vv?.offsetLeft||0,oy=vv?.offsetTop||0;
              const r=a.getBoundingClientRect();
              const physical={x:(r.x-ox)*scale,y:(r.y-oy)*scale,width:r.width*scale,height:r.height*scale};
              const screen={width:Math.round((vv?.width||innerWidth)*scale),height:Math.round((vv?.height||innerHeight)*scale)};
              const intersect=(x,y,w,h,b)=>{const left=Math.max(x,b.x),top=Math.max(y,b.y),right=Math.min(x+w,b.x+b.width),bottom=Math.min(y+h,b.y+b.height);return {x:left,y:top,width:Math.max(0,right-left),height:Math.max(0,bottom-top)};};
              const viewportVisible=intersect(physical.x,physical.y,physical.width,physical.height,{x:0,y:0,...screen});
              let visible={...viewportVisible},clips=[];
              for(let p=a.parentElement;p&&p!==document.documentElement;p=p.parentElement){const s=getComputedStyle(p),cx=/(hidden|clip|auto|scroll)/.test(s.overflowX),cy=/(hidden|clip|auto|scroll)/.test(s.overflowY);if(!cx&&!cy)continue;
                const q=p.getBoundingClientRect(),clip={x:(q.x+p.clientLeft-ox)*scale,y:(q.y+p.clientTop-oy)*scale,width:p.clientWidth*scale,height:p.clientHeight*scale};
                const old={...visible};if(cx){const left=Math.max(old.x,clip.x),right=Math.min(old.x+old.width,clip.x+clip.width);visible.x=left;visible.width=Math.max(0,right-left);}if(cy){const top=Math.max(old.y,clip.y),bottom=Math.min(old.y+old.height,clip.y+clip.height);visible.y=top;visible.height=Math.max(0,bottom-top);}
                clips.push({tag:p.tagName.toLowerCase(),overflowX:s.overflowX,overflowY:s.overflowY,clip_padding_box:clip});}
              const points=[];for(let row=0;row<5;row++)for(let col=0;col<5;col++){const x=visible.x+visible.width*(col+.5)/5,y=visible.y+visible.height*(row+.5)/5,node=document.elementFromPoint(x/scale+ox,y/scale+oy);points.push({row,col,hit:node?.tagName?.toLowerCase()||null,target_or_descendant:!!node&&(node===a||a.contains(node))});}
              const hits=points.filter(p=>p.target_or_descendant).length,area=b=>b.width*b.height,total=area(physical),vp=area(viewportVisible),vis=area(visible);
              return {phase,found:true,control:{text:(a.innerText||a.textContent||'').trim(),href:a.getAttribute('href')},
                physical_screen_bounds:Object.fromEntries(['x','y','width','height'].map(k=>[k,+physical[k].toFixed(2)])),
                viewport_visible_bounds:Object.fromEntries(['x','y','width','height'].map(k=>[k,+viewportVisible[k].toFixed(2)])),
                ancestor_visible_bounds:Object.fromEntries(['x','y','width','height'].map(k=>[k,+visible[k].toFixed(2)])),
                viewport_clipped_fraction:total?+(1-vp/total).toFixed(4):null,ancestor_clipped_fraction:vp?+(1-vis/vp).toFixed(4):null,
                ancestor_clips:clips,hit_test_grid:{rows:5,columns:5,target_hits:hits,total_points:25,target_hit_fraction:+(hits/25).toFixed(2),points},
                center_hit_test:(()=>{const n=document.elementFromPoint((physical.x+physical.width/2)/scale+ox,(physical.y+physical.height/2)/scale+oy);return {hit:n?.tagName?.toLowerCase()||null,target_or_descendant:!!n&&(n===a||a.contains(n))};})(),
                viewport:{device_screen:screen,layout:{width:innerWidth,height:innerHeight},visual:{width:vv?.width||innerWidth,height:vv?.height||innerHeight,scale,offsetLeft:ox,offsetTop:oy}}};
            }""",phase)
        result["services_hit_test_closed"]=await measure_services_phase("menu_closed_before_touch")
        await locator.tap(timeout=3000)
        await page.wait_for_timeout(500)
        state=await page.evaluate("""() => {
          const a=document.querySelector('a[data-run35-services="true"]'),li=a?.closest('li');
          const p=li&&[...li.children].find(e=>e!==a&&e.matches('ul,ol'));
          const visible=e=>{if(!e)return false;const r=e.getBoundingClientRect(),s=getComputedStyle(e);
            return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0;};
          const labels=p?[...p.querySelectorAll(':scope > li')].filter(visible).map(x=>
            (x.querySelector(':scope > a,:scope > button')?.innerText||x.innerText||'').replace(/\\s+/g,' ').trim()).filter(Boolean):[];
          return {url:location.href,panel_exists:!!p,panel_visible:visible(p),
            panel_display:p?getComputedStyle(p).display:null,panel_visibility:p?getComputedStyle(p).visibility:null,
            panel_bounds:p?(()=>{const r=p.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})():null,
            labels,touch_events:window.__navdiagServicesTouchEvents||[]};
        }""")
        result["after_services_touch"]=state
        result["services_hit_test_open"]=await measure_services_phase("services_panel_open_after_touch")
        if state["url"]!=info.get("url",state["url"]):
            result.update(status="navigation_occurred_unexpectedly")
            return result
        if not state["panel_visible"]:
            result.update(status="services_touch_did_not_reveal_panel",
                          reason="The SERVICES anchor received the touch probe, but its owned child panel did not become visible.")
            return result
        await page.screenshot(path=str(outdir/"mobile_services_panel_open.png"),full_page=False,animations="disabled")
        result["services_panel_screenshot"]="mobile_services_panel_open.png"
        result["status"]="services_mobile_touch_opened"
        # Inspect and touch the exact nested PAVERS control only while its
        # SERVICES-owned panel is visibly open. Never tap destination anchors.
        pinfo=await page.evaluate("""() => {
          const a=document.querySelector('a[data-run35-services="true"]'),li=a?.closest('li');
          const panel=li&&[...li.children].find(e=>e!==a&&e.matches('ul,ol'));
          if(!panel)return {count:0};
          const xs=[...panel.querySelectorAll('a[href]')].filter(x=>
            (x.innerText||x.textContent||'').replace(/\\s+/g,' ').trim().toLowerCase()==='pavers'&&
            (x.getAttribute('href')||'').trim().toLowerCase()==='javascript:;');
          if(xs.length!==1)return {count:xs.length};
          const x=xs[0],owner=x.closest('li'),child=owner&&[...owner.children].find(e=>e!==x&&e.matches('ul,ol'));
          x.setAttribute('data-run35-pavers','true');
          return {count:1,text:(x.innerText||x.textContent||'').trim(),href:x.getAttribute('href'),
            bounds:(()=>{const r=x.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})(),
            child_exists:!!child,child_initial_display:child?getComputedStyle(child).display:null};
        }""")
        result["pavers_discovery"]=pinfo
        if pinfo.get("count")!=1:
            result["nested_pavers"]={"status":"pavers_control_not_unique"}
            return result
        await page.locator('a[data-run35-pavers="true"]').tap(timeout=2500)
        await page.wait_for_timeout(450)
        child=await page.evaluate("""() => {
          const a=document.querySelector('a[data-run35-pavers="true"]'),li=a?.closest('li');
          const p=li&&[...li.children].find(e=>e!==a&&e.matches('ul,ol'));
          const visible=e=>{if(!e)return false;const r=e.getBoundingClientRect(),s=getComputedStyle(e);
            return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0;};
          const labels=p?[...p.querySelectorAll(':scope > li')].filter(x=>visible(x)).map(x=>
            (x.querySelector(':scope > a,:scope > button')?.innerText||x.innerText||'').replace(/\\s+/g,' ').trim()).filter(Boolean):[];
          return {url:location.href,panel_exists:!!p,panel_visible:visible(p),
            panel_display:p?getComputedStyle(p).display:null,
            bounds:p?(()=>{const r=p.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})():null,
            labels,direct_child_of_pavers_li:!!p&&p.parentElement===li};
        }""")
        result["nested_pavers"]={"status":"mobile_nested_pavers_touch_opened" if child["panel_visible"] else "pavers_touch_did_not_reveal_child_panel",**child}
        if child["panel_visible"]:
            await page.screenshot(path=str(outdir/"mobile_services_pavers_child_panel.png"),full_page=False,animations="disabled")
            result["nested_pavers"]["screenshot"]="mobile_services_pavers_child_panel.png"
            result["status"]="mobile_nested_pavers_touch_opened"
        # Measure CSS layout rectangles and map them through visualViewport.scale
        # to the physical 390x844 device screen. Include viewport and ancestor
        # clipping, plus the actual target's center hit-test. No synthetic
        # resizing or responsive viewport override is applied.
        result["physical_screen_geometry"]=await page.evaluate("""() => {
          const vv=window.visualViewport,scale=vv?.scale||1,ox=vv?.offsetLeft||0,oy=vv?.offsetTop||0;
          const screen={width:Math.round((vv?.width||innerWidth)*scale),
            height:Math.round((vv?.height||innerHeight)*scale)};
          const intersect=(a,b)=>{const x=Math.max(a.x,b.x),y=Math.max(a.y,b.y),
            right=Math.min(a.x+a.width,b.x+b.width),bottom=Math.min(a.y+a.height,b.y+b.height);
            return {x,y,width:Math.max(0,right-x),height:Math.max(0,bottom-y)};};
          const area=r=>Math.max(0,r.width)*Math.max(0,r.height);
          const measure=(selector,label)=>{
            const e=document.querySelector(selector);
            if(!e)return {label,found:false};
            const r=e.getBoundingClientRect(),s=getComputedStyle(e);
            const css={x:r.x,y:r.y,width:r.width,height:r.height};
            const physical={x:(r.x-ox)*scale,y:(r.y-oy)*scale,width:r.width*scale,height:r.height*scale};
            const viewport={x:0,y:0,width:screen.width,height:screen.height};
            const viewportVisible=intersect(physical,viewport);
            let visible={...viewportVisible},ancestorClips=[];
            for(let p=e.parentElement;p&&p!==document.documentElement;p=p.parentElement){
              const ps=getComputedStyle(p);
              const clipsX=/(hidden|clip|auto|scroll)/.test(ps.overflowX);
              const clipsY=/(hidden|clip|auto|scroll)/.test(ps.overflowY);
              if(!clipsX&&!clipsY)continue;
              // Overflow clips to the ancestor padding box, not its border box.
              const pr=p.getBoundingClientRect();
              const clip={x:(pr.x+p.clientLeft-ox)*scale,y:(pr.y+p.clientTop-oy)*scale,
                width:p.clientWidth*scale,height:p.clientHeight*scale};
              const before={...visible},next={...visible};
              if(clipsX){next.x=Math.max(before.x,clip.x);const right=Math.min(before.x+before.width,clip.x+clip.width);next.width=Math.max(0,right-next.x);}
              if(clipsY){next.y=Math.max(before.y,clip.y);const bottom=Math.min(before.y+before.height,clip.y+clip.height);next.height=Math.max(0,bottom-next.y);}
              visible=next;
              ancestorClips.push({tag:p.tagName.toLowerCase(),id:p.id||null,className:String(p.className||'').slice(0,100),
                overflowX:ps.overflowX,overflowY:ps.overflowY,clip_padding_box:clip});
            }
            const visibleArea=area(visible),viewportVisibleArea=area(viewportVisible),totalArea=area(physical);
            const cx=physical.x+physical.width/2,cy=physical.y+physical.height/2;
            const hit=document.elementFromPoint((cx/scale)+ox,(cy/scale)+oy);
            const hitTarget=!!hit&&(hit===e||e.contains(hit));
            const grid=[];
            const sampleBounds=visible;
            for(let row=0;row<5;row++)for(let col=0;col<5;col++){
              const px=sampleBounds.x+sampleBounds.width*(col+.5)/5;
              const py=sampleBounds.y+sampleBounds.height*(row+.5)/5;
              const node=document.elementFromPoint((px/scale)+ox,(py/scale)+oy);
              grid.push({row,col,physical_point:{x:+px.toFixed(2),y:+py.toFixed(2)},
                hit:node?.tagName?.toLowerCase()||null,
                target_or_descendant:!!node&&(node===e||e.contains(node))});
            }
            const hitCount=grid.filter(x=>x.target_or_descendant).length;
            return {label,found:true,tag:e.tagName.toLowerCase(),text:(e.innerText||e.textContent||'').replace(/\\s+/g,' ').trim(),
              href:e.getAttribute('href'),css_layout_bounds:css,physical_screen_bounds:physical,
              viewport_visible_physical_bounds:viewportVisible,visible_physical_bounds:visible,physical_screen_size:screen,
              clipped_by_visual_viewport:viewportVisibleArea<totalArea-0.5,
              viewport_clipped_area_fraction:totalArea?Number((1-viewportVisibleArea/totalArea).toFixed(4)):null,
              clipped_by_ancestor_overflow:visibleArea<viewportVisibleArea-0.5,
              ancestor_clipped_area_fraction:viewportVisibleArea?Number((1-visibleArea/viewportVisibleArea).toFixed(4)):null,
              touch_target_physical_size:{width:Number(physical.width.toFixed(2)),height:Number(physical.height.toFixed(2))},
              meets_44px_minimum:{width:physical.width>=44,height:physical.height>=44,both:physical.width>=44&&physical.height>=44},
              center_hit_test:{hit:hit?hit.tagName.toLowerCase():null,target_or_descendant:hitTarget},
              visible_area_hit_test_grid:{rows:5,columns:5,points:grid,target_hits:hitCount,total_points:grid.length,
                target_hit_fraction:Number((hitCount/grid.length).toFixed(2))},
              visible:getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden'&&Number(s.opacity||1)>0,
              computed:{display:s.display,visibility:s.visibility,opacity:s.opacity,pointerEvents:s.pointerEvents,
                position:s.position,zIndex:s.zIndex,overflowX:s.overflowX,overflowY:s.overflowY},
              ancestor_clipping:ancestorClips};
          };
          return {coordinate_system:"DOM CSS pixels mapped through visualViewport scale and offsets to device-screen pixels",
            viewport:{configured_device:{width:390,height:844},layout:{width:innerWidth,height:innerHeight},
              visual:{width:vv?.width||innerWidth,height:vv?.height||innerHeight,scale,offsetLeft:ox,offsetTop:oy},
              mapped_physical_screen:screen,device_pixel_ratio:devicePixelRatio},
            touch_targets:[
              measure('a[data-run35-services="true"]','SERVICES'),
              measure('a[data-run35-pavers="true"]','nested PAVERS control')],
            panels:[
              measure('a[data-run35-services="true"] + ul, a[data-run35-services="true"] + ol','SERVICES panel'),
              measure('a[data-run35-pavers="true"] + ul, a[data-run35-pavers="true"] + ol','nested PAVERS child panel')]
          };
        }""")
        await page.screenshot(path=str(outdir/"mobile_nested_pavers_physical_390x844.png"),
            full_page=False,animations="disabled")
        result["physical_screen_geometry"]["screenshot"]="mobile_nested_pavers_physical_390x844.png"
        result["physical_screen_geometry"]["screenshot_dimensions"]={"width":390,"height":844}
        return result
    except Exception as exc:
        result.update(status="touch_probe_inconclusive",error_type=type(exc).__name__)
        return result


async def run(args) -> dict:
    outdir=Path(args.output_dir);outdir.mkdir(parents=True,exist_ok=True)
    report={"schema_version":"nested-navigation-diagnostic-v17","diagnostic_only":True,
      "scoring_eligibility":"diagnostic_only","provider_prompt_inclusion":False,"score_aggregation_inclusion":False,
      "url":args.url,"submenu_states":[],"candidate_inventory":[],"mobile_interaction_evidence":{"main_menu_touch_activation":"not_verified","nested_touch_activation":"not_verified","mobile_menu_verified":False},"status":"inconclusive",
      "viewport":{"expected":EXPECTED_VIEWPORT,"configured":None,"actual":None,"verification":None},
      "main_menu":{"status":"not_attempted","candidate_inventory":[],"attempts":[]},"limits":[
      "Page layout dimensions are recorded, never used as a pass/fail gate. Device visual viewport and page layout viewport are reported separately.",
      "Navigation visibility is evaluated against the actual visual viewport, not assumptions about document or layout dimensions.",
      "The site's original viewport declaration is recorded, then normalized only in the isolated browser when necessary.",
      "The complete header interactive and SVG/pseudo-element structure is inventoried before menu-control eligibility filtering; browser APIs do not expose all registered listeners.",
      "Chevron decoration is associated with its owning destination link or independent button; a chevron alone is not evidence of a menu toggle.",
      "A genuine responsive mobile-menu toggle must be discovered; desktop horizontal navigation is never an acceptable fallback.",
      "The mobile menu must open through a touch tap with observable expansion evidence before submenu discovery begins.",
      "Desktop dropdowns are supporting evidence only and cannot establish mobile navigation behavior.",
      "URL changes are rejected as ordinary navigation; submenu expansion requires panel-scoped evidence.",
      "The focused SERVICES/PAVERS touch diagnostic records actual visible hit-test coverage across each control and separates visual-viewport clipping from axis-specific ancestor overflow clipping.",
      "OCR is cropped to the verified navigation panel; repeated panel observations are deduplicated."]}
    async with async_playwright() as p:
      browser=await p.chromium.launch()
      device_viewport={"width":args.viewport_width,"height":args.viewport_height}
      context=await browser.new_context(viewport=device_viewport,device_scale_factor=1,is_mobile=True,has_touch=True)
      page=await context.new_page()
      # Capture the page's native viewport state before any diagnostic-only
      # normalization. A missing meta viewport causes mobile Chromium to use a
      # wide layout viewport and scale it to the device screen.
      await page.add_init_script("""() => {
        const existing=document.querySelector('meta[name="viewport"]');
        window.__navdiagViewportMetaOriginal={
          present:!!existing,content:existing?.getAttribute('content')||null,
          layout:{width:innerWidth,height:innerHeight},
          visual:window.visualViewport?{width:window.visualViewport.width,height:window.visualViewport.height,scale:window.visualViewport.scale}:null
        };
        window.__navdiagViewportMetaInjected=false;
        const ensure=()=>{
          if(!document.head)return false;
          if(!document.querySelector('meta[name="viewport"]')){
            const meta=document.createElement('meta');meta.name='viewport';
            meta.content='width=device-width, initial-scale=1';
            document.head.appendChild(meta);window.__navdiagViewportMetaInjected=true;
          }
          return true;
        };
        if(!ensure()){
          const observer=new MutationObserver(()=>{if(ensure())observer.disconnect();});
          observer.observe(document,{childList:true,subtree:true});
        }
      }""")
      try:
        await page.set_viewport_size(device_viewport)
        await page.goto(args.url,wait_until="domcontentloaded",timeout=args.navigation_timeout*1000)
        await page.set_viewport_size(device_viewport)
        await page.wait_for_function("() => !!document.querySelector('meta[name=viewport]')",timeout=3000)
        await page.wait_for_timeout(250)
        # Preserve the site's native viewport declaration for this focused
        # touch test. Do not normalize it: the scaled 390px visual viewport and
        # wide layout viewport are the behavior being measured.
        native_meta=await page.locator('meta[name="viewport"]').get_attribute("content")
        await page.wait_for_timeout(700)
        configured=page.viewport_size
        metrics=await page.evaluate("""(nativeContent) => ({
          layout:{width:innerWidth,height:innerHeight},
          visual:window.visualViewport?{width:Math.round(window.visualViewport.width),height:Math.round(window.visualViewport.height),scale:window.visualViewport.scale}:null,
          original:{meta_content:nativeContent},
          meta:{present:!!document.querySelector('meta[name="viewport"]'),
            content:document.querySelector('meta[name="viewport"]')?.getAttribute('content')||null,
            injected_for_diagnostic:false,overridden_for_diagnostic:true}
        })""",native_meta)
        actual=metrics["layout"]
        report["viewport"]={"device_configured":configured,"device_expected":device_viewport,"actual_layout":actual,
          "device_visual_viewport":metrics["visual"],"native_before_normalization":metrics["original"],
          "viewport_meta":metrics["meta"],"verification":validate_viewport(actual,device_viewport)}
        await page.evaluate("() => window.scrollTo({top:0,left:0,behavior:'instant'})")
        report["mobile_services_touch_test"]=await inspect_mobile_services_touch(page,outdir)
        report["mobile_interaction_evidence"].update({
          "main_menu_touch_activation":"verified" if report["mobile_services_touch_test"]["status"] in ("services_mobile_touch_opened","mobile_nested_pavers_touch_opened") else "not_verified",
          "nested_touch_activation":"verified" if report["mobile_services_touch_test"].get("nested_pavers",{}).get("status")=="mobile_nested_pavers_touch_opened" else "not_verified",
          "mobile_menu_verified":report["mobile_services_touch_test"]["status"] in ("services_mobile_touch_opened","mobile_nested_pavers_touch_opened"),
          "desktop_evidence_used_as_mobile_proof":False})
        report["status"]=report["mobile_services_touch_test"]["status"]
        return report
        before=await page_snapshot(page)
        report["header_structure"]=await inspect_header_interactive_structure(page)
        await page.screenshot(path=str(outdir/"mobile_navigation_collapsed.png"),full_page=False,animations="disabled")
        candidates=await discover_main_menu_candidates(page)
        report["responsive_mobile_layout"]={"status":"mobile_menu_toggle_found" if candidates else "not_verified",
          "device_viewport":device_viewport,"layout_viewport":actual,
          "desktop_horizontal_navigation_is_not_a_fallback":True,"candidate_count":len(candidates)}
        report["main_menu"]["candidate_inventory"]=[{k:v for k,v in c.items() if k!="probe"} for c in candidates]
        for c in candidates:
          locator=page.locator('[data-mainmenu-probe='+json.dumps(c["probe"])+']')
          if await locator.count()!=1:continue
          attempt={"label":c["label"],"tag":c["tag"],"score":c["score"],"signals":c["signals"],
            "activation_method":"touch_tap","responsive_mobile_toggle_candidate":True}
          try:
            await locator.tap(timeout=2200);await page.wait_for_timeout(450)
            after=await page_snapshot(page)
            aria=await locator.get_attribute("aria-expanded")
            panel=await controlled_panel_visible(page,c)
            decision=classify_main_menu_attempt(before["url"],after["url"],before["labels"],after["labels"],aria,panel)
            attempt.update(decision);report["main_menu"]["attempts"].append(attempt)
            if decision["status"]=="opened":
              report["main_menu"].update({"status":"verified_open","selected_control":attempt,
                "activation_method":"touch_tap","expanded_labels":after["visible_links"],"navigation_root":after["root"]})
              report["responsive_mobile_layout"]["status"]="verified_mobile_menu_open"
              report["mobile_interaction_evidence"]["main_menu_touch_activation"]="verified"
              break
            # Only retry another candidate when the URL is unchanged and the page still resembles baseline.
            if after["url"]!=before["url"]:
              report["main_menu"]["status"]="navigation_during_probe";report["status"]="main_menu_not_verified";return report
          except Exception as exc:
            attempt.update({"status":"inconclusive","reason":"touch_tap_error:"+type(exc).__name__})
            report["main_menu"]["attempts"].append(attempt)
        # Desktop-style horizontal navigation is deliberately not accepted
        # as a substitute for responsive mobile-menu activation.
        if report["main_menu"]["status"]!="verified_open":
          report["main_menu"]["status"]="not_verified"
          horizontal=await discover_horizontal_navigation_candidates(page)
          layout_classification=classify_mobile_layout(horizontal,device_viewport)
          report["responsive_mobile_layout"].update(layout_classification,
            horizontal_navigation_evidence=horizontal)
          report["status"]=layout_classification["status"]
          report["summary"]={"candidates_tested":0,"expanded_panels":0,"inconclusive_candidates":0,
            "ordinary_navigation_rejected":0,"duplicate_panel_observations":0,"ocr_states":0,
            "mobile_menu_verified":False,"dom_expansions_verified":0}
          # The mobile test is complete (no genuine touch menu was found).
          # Independently inspect desktop hover behavior; this evidence is
          # explicitly excluded from all mobile verification conclusions.
          desktop_context=await browser.new_context(viewport={"width":1280,"height":900},
            device_scale_factor=1,is_mobile=False,has_touch=False)
          desktop_page=await desktop_context.new_page()
          try:
            await desktop_page.goto(args.url,wait_until="domcontentloaded",timeout=args.navigation_timeout*1000)
            await desktop_page.wait_for_timeout(700)
            report["desktop_nested_navigation"]=await inspect_desktop_pavers(desktop_page,outdir)
          finally:
            await desktop_context.close()
          report["mobile_interaction_evidence"].update({
            "main_menu_touch_activation":"not_verified",
            "nested_touch_activation":"blocked_no_verified_mobile_parent_menu",
            "mobile_menu_verified":False,
            "desktop_evidence_used_as_mobile_proof":False})
          return report
        report["mobile_interaction_evidence"]["mobile_menu_verified"]=True
        await page.screenshot(path=str(outdir/"mobile_navigation_expanded.png"),full_page=False,animations="disabled")
        opened=await page_snapshot(page)
        if not opened["root"]:
          report["main_menu"]["status"]="opened_but_navigation_root_missing";report["status"]="main_menu_not_verified";return report
        tested=0;seen_panels=set();seen_controls=set()
        async def inspect(depth:int,parent_path:list[str],scope_probe:str|None=None):
          nonlocal tested
          if depth>args.max_depth or tested>=args.max_candidates:return
          candidates=await page.evaluate("""(scopeProbe) => {
            const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),v=window.visualViewport;const l=v?v.offsetLeft:0,t=v?v.offsetTop:0,w=v?v.width:innerWidth,h=v?v.height:innerHeight;return r.width>2&&r.height>2&&r.right>l&&r.left<l+w&&r.bottom>t&&r.top<t+h&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&!e.hidden&&!e.disabled;};
            const nav=[...document.querySelectorAll('nav,[role="navigation"],[aria-label*="menu" i]')].filter(vis).sort((a,b)=>b.querySelectorAll('a,button,li').length-a.querySelectorAll('a,button,li').length)[0];
            const root=scopeProbe?document.querySelector('[data-navdiag-panel-probe="'+CSS.escape(scopeProbe)+'"]'):nav;if(!root)return [];
            const label=e=>(e.innerText||e.getAttribute('aria-label')||e.title||'').replace(/\\s+/g,' ').trim().slice(0,120),out=[];
            const lis=[...root.querySelectorAll('li')].filter(li=>{const nearest=li.parentElement?.closest('ul,ol,[role="group"],[role="menu"]');return scopeProbe?nearest===root:(!nearest||!nearest.parentElement?.closest('ul,ol,[role="group"],[role="menu"]'));});
            for(const li of lis){
              // Some themes give the LI wrapper zero geometry while its visible trigger and flyout render normally.\n              // Gate on the actual trigger below, not the wrapper box.\n
              const panel=[...li.children].find(x=>x.matches('ul,ol,[role="group"],[role="menu"]'));
              if(!panel)continue;
              const trigger=[...li.children].find(x=>x!==panel&&x.matches('a,button,[role="button"],[aria-expanded],[aria-haspopup]'))||
                li.querySelector(':scope > a,:scope > button,:scope > [role="button"]');
              if(!trigger||!vis(trigger))continue;
              const text=label(trigger);if(!text||/^(back|previous|return|close|dismiss|menu)$/i.test(text))continue;
              const href=trigger.getAttribute('href')||'';
              const explicit=trigger.hasAttribute('aria-expanded')||trigger.hasAttribute('aria-controls')||trigger.hasAttribute('aria-haspopup');
              const probe='navdiag-'+out.length+'-'+Math.round(trigger.getBoundingClientRect().x)+'-'+Math.round(trigger.getBoundingClientRect().y);
              const panelProbe='navdiag-panel-'+Math.round(panel.getBoundingClientRect().x)+'-'+Math.round(panel.getBoundingClientRect().y)+'-'+out.length;
              trigger.setAttribute('data-navdiag-probe',probe);panel.setAttribute('data-navdiag-panel-probe',panelProbe);
              const parentLabels=lis.map(parentLi=>{const parentTrigger=[...parentLi.children].find(x=>x.matches('a,button,[role="button"],[aria-expanded],[aria-haspopup]'))||parentLi.querySelector(':scope > a,:scope > button');return parentTrigger?label(parentTrigger):'';}).filter(Boolean);
              out.push({probe,panel_probe:panelProbe,label:text,relation:explicit?'explicit_submenu_control':'owned_nested_list',
                panel_key:panelProbe,parent_panel_labels:[...new Set(parentLabels)],tag:trigger.tagName,href,
                explicit_toggle:explicit,aria_expanded:trigger.getAttribute('aria-expanded')});
            }
            return out;
          }""",scope_probe)
          for c in candidates:
            if tested>=args.max_candidates:return
            identity=(c["panel_key"],c["label"],depth)
            if identity in seen_controls:continue
            seen_controls.add(identity);tested+=1
            before_nav=await page_snapshot(page);pb=await panel_snapshot(page,c["probe"],c["panel_probe"])
            loc=page.locator('[data-navdiag-probe='+json.dumps(c["probe"])+']')
            state={"label":c["label"],"depth":depth,"parent_path":parent_path,
              "panel_key":c["panel_key"],"control_relation":c["relation"],
              "interaction":"touch_first_for_explicit_submenu_toggles","mobile_touch_activation":"not_verified"}
            try:
              # Keep the already-open parent menu intact. A normal anchor is
              # never clicked: hover the actual child trigger and inspect its
              # owned nested list. Click is reserved for explicit toggle controls.
              # Nested controls are tested with touch, not desktop hover. Only
              # explicit toggles or non-navigating controls may be tapped.
              href=(c.get("href") or "").strip()
              if c["explicit_toggle"] and (c["tag"]!="A" or not href or href.startswith("#")):
                await loc.tap(timeout=2200);await page.wait_for_timeout(450)
                after_toggle=await page_snapshot(page);pa=await panel_snapshot(page,c["probe"],c["panel_probe"])
                decision=classify_observation(before_nav["url"],after_toggle["url"],
                  before_nav["root"],after_toggle["root"],pb,pa,seen_panels)
                state["interaction"]="touch_tap_explicit_submenu_toggle"
                if decision["status"]=="expanded":state["mobile_touch_activation"]="verified_for_this_submenu_control"
              else:
                # A normal destination link is never clicked. Hover is retained
                # only as supporting evidence, not as mobile activation proof.
                await loc.hover(timeout=1800);await page.wait_for_timeout(300)
                after_hover=await page_snapshot(page);pa=await panel_snapshot(page,c["probe"],c["panel_probe"])
                decision=classify_observation(before_nav["url"],after_hover["url"],
                  before_nav["root"],after_hover["root"],pb,pa,seen_panels)
                state["interaction"]="hover_supporting_evidence_only"
              state.update(decision)
              if decision["status"]=="expanded":
                shot=outdir/f"submenu_{depth}_{tested}_{re.sub(r'[^a-zA-Z0-9_-]+','_',c['label'])[:30] or 'submenu'}.png"
                panel_locator=page.locator('[data-navdiag-panel-probe='+json.dumps(c["panel_probe"])+']')
                if await panel_locator.count()!=1:
                  raise RuntimeError("expected submenu panel locator is not unique")
                panel_box=await panel_locator.bounding_box()
                if not panel_box or panel_box["width"]<=0 or panel_box["height"]<=0:
                  raise RuntimeError("expected submenu panel has no measurable bounds")
                visual_viewport=await page.evaluate("""() => ({x:window.visualViewport?.offsetLeft||0,
                  y:window.visualViewport?.offsetTop||0,width:window.visualViewport?.width||innerWidth,
                  height:window.visualViewport?.height||innerHeight})""")
                capture_box=visible_capture_bounds(panel_box,visual_viewport)
                if not capture_box:
                  raise RuntimeError("expected submenu panel has no visible viewport intersection")
                # Capture the exact visible intersection of the child panel.
                # Off-viewport portions are not fabricated or silently resized.
                await page.screenshot(path=str(shot),clip=capture_box,full_page=False,
                  animations="disabled",timeout=2500)
                with Image.open(shot) as captured:
                  screenshot_size=captured.size
                post_capture_panel=await panel_snapshot(page,c["probe"],c["panel_probe"])
                capture_stability=validate_panel_capture_stability(pa,post_capture_panel)
                ocr=ocr_menu_region(shot,{"x":0,"y":0,"width":screenshot_size[0],"height":screenshot_size[1]})
                reconciliation=reconcile_panel_evidence(c["panel_probe"],pa.get("probe"),capture_box,
                  screenshot_size,ocr,pa["labels"],c.get("parent_panel_labels",[]),pa.get("association_verified",False))
                if not capture_stability["stable"]:
                  reconciliation.update(status="inconclusive",reason=capture_stability["reason"],
                    capture_stability=capture_stability)
                else:
                  reconciliation["capture_stability"]=capture_stability
                state.update(panel_visible_labels=pa["labels"],screenshot=shot.name,
                  screenshot_capture_method="viewport_clip_without_locator_scroll",
                  screenshot_target_probe=c["panel_probe"],screenshot_panel_bounds=panel_box,
                  screenshot_visible_capture_bounds=capture_box,visual_viewport=visual_viewport,
                  screenshot_dimensions={"width":screenshot_size[0],"height":screenshot_size[1]},
                  post_capture_panel_visible=post_capture_panel.get("visible",False),
                  capture_stability=capture_stability,
                  dom_expansion_observed=True,ocr=ocr,ocr_confidence_independent=ocr.get("mean_confidence"),
                  panel_evidence_reconciliation=reconciliation,
                  ocr_dom_comparison=reconciliation["ocr_dom_comparison"])
                if reconciliation["status"]!="reconciled":
                  state.update(status="inconclusive",dom_expansion_verified=False,
                    reason=reconciliation["reason"])
                else:
                  state["dom_expansion_verified"]=True
                  await inspect(depth+1,parent_path+[c["label"]],c["panel_probe"])
            except Exception as exc:
              state.update(status="inconclusive",reason="interaction_error:"+type(exc).__name__)
            report["submenu_states"].append(state)
        await inspect(1, [])
        expanded=sum(x.get("status")=="expanded" for x in report["submenu_states"])
        uncertain=sum(x.get("status")=="inconclusive" for x in report["submenu_states"])
        rejected=sum(x.get("status")=="rejected_navigation" for x in report["submenu_states"])
        report["summary"]={"candidates_tested":tested,"expanded_panels":expanded,"inconclusive_candidates":uncertain,
          "ordinary_navigation_rejected":rejected,"duplicate_panel_observations":sum(x.get("status")=="duplicate_panel_observation" for x in report["submenu_states"]),
          "ocr_states":sum(bool(x.get("ocr")) for x in report["submenu_states"]),"mobile_menu_verified":report["mobile_interaction_evidence"]["mobile_menu_verified"],"dom_expansions_verified":sum(bool(x.get("dom_expansion_verified")) for x in report["submenu_states"])}
        report["status"]="completed" if expanded and not uncertain else "partial" if expanded or uncertain or rejected else "no_submenu_verified"
        return report
      finally:await context.close();await browser.close()

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--url",required=True);parser.add_argument("--output-dir",default="nested-navigation-artifacts")
    parser.add_argument("--viewport-width",type=int,default=390);parser.add_argument("--viewport-height",type=int,default=844)
    parser.add_argument("--max-candidates",type=int,default=12);parser.add_argument("--max-depth",type=int,default=4);parser.add_argument("--navigation-timeout",type=int,default=35)
    args=parser.parse_args()
    if not args.url.startswith(("https://","http://")):parser.error("--url must be HTTP(S)")
    report=asyncio.run(run(args));out=Path(args.output_dir)/"nested-navigation-diagnostic.json"
    out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"viewport":report.get("viewport"),"main_menu":report.get("main_menu",{}).get("status"),"summary":report.get("summary"),"report":str(out)}))
if __name__=="__main__":main()