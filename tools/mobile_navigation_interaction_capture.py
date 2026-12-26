"""Interaction-driven mobile navigation screenshots and diagnostic evidence.

Runs on the existing mobile Playwright page/context. It never follows navigation
links, never treats automation failures as site defects, and never feeds images
or navigation findings into the scoring prompt.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


async def capture_mobile_navigation_interaction(page, output_dir: Path) -> dict:
    """Capture collapsed, expanded, and discoverable nested menu states."""
    output_dir.mkdir(parents=True, exist_ok=True)
    result = {
        "schema_version": "mobile-navigation-interaction-v2",
        "activation_method": "playwright_touchscreen_tap",
        "status": "inconclusive",
        "diagnostic_only": True,
        "scoring_eligibility": "diagnostic_only",
        "provider_prompt_inclusion": False,
        "score_aggregation_inclusion": False,
        "viewport": await page.evaluate("() => ({width:innerWidth,height:innerHeight,visual_viewport:{width:visualViewport?.width||innerWidth,height:visualViewport?.height||innerHeight,scale:visualViewport?.scale||1,offsetLeft:visualViewport?.offsetLeft||0,offsetTop:visualViewport?.offsetTop||0}})"),
        "initial_state": None,
        "menu_control": None,
        "expanded_state": None,
        "submenu_states": [],
        "navigation_depth": None,
        "labels": [],
        "disclosure_behavior": [],
        "back_behavior": {"status": "not_tested"},
        "close_behavior": {"status": "not_tested"},
        "outcomes": {"positive": [], "negative": [], "inconclusive": []},
        "screenshots": [],
        "limits": [
            "Only visible, enabled, high-confidence controls in the mobile header/navigation region are activated.",
            "Discovery includes semantic controls, inline handlers, pointer-cursor controls, icon-only SVG controls, and common target attributes.",
            "Navigation links are never followed; ambiguous candidates remain inconclusive.",
            "A click/selector/automation failure is inconclusive, not a site defect.",
        ],
    }

    def record_outcome(kind: str, code: str, detail: str) -> None:
        result["outcomes"][kind].append({"code": code, "detail": detail})

    async def touch_target_geometry(locator) -> dict:
        """Measure a control in CSS and physical-screen coordinates before touch."""
        return await locator.evaluate("""el => {
          const r=el.getBoundingClientRect(),v=visualViewport,scale=v?.scale||1;
          const ox=v?.offsetLeft||0,oy=v?.offsetTop||0;
          const full={x:(r.x-ox)*scale,y:(r.y-oy)*scale,width:r.width*scale,height:r.height*scale};
          const screen={width:(v?.width||innerWidth)*scale,height:(v?.height||innerHeight)*scale};
          const x=Math.max(0,full.x),y=Math.max(0,full.y);
          const right=Math.min(screen.width,full.x+full.width),bottom=Math.min(screen.height,full.y+full.height);
          const visible={x,y,width:Math.max(0,right-x),height:Math.max(0,bottom-y)};
          const points=[];
          for(let row=0;row<5;row++)for(let col=0;col<5;col++){
            if(visible.width<=0||visible.height<=0)continue;
            const px=visible.x+visible.width*(col+.5)/5,py=visible.y+visible.height*(row+.5)/5;
            const hit=document.elementFromPoint(px/scale+ox,py/scale+oy);
            points.push({row,col,target_or_descendant:!!hit&&(hit===el||el.contains(hit)),
              hit_tag:hit?.tagName?.toLowerCase()||null});
          }
          const hits=points.filter(p=>p.target_or_descendant).length;
          return {css_bounds:{x:r.x,y:r.y,width:r.width,height:r.height},
            physical_screen_bounds:Object.fromEntries(["x","y","width","height"].map(k=>[k,+full[k].toFixed(2)])),
            viewport_visible_physical_bounds:Object.fromEntries(["x","y","width","height"].map(k=>[k,+visible[k].toFixed(2)])),
            device_screen:{width:+screen.width.toFixed(2),height:+screen.height.toFixed(2)},
            visual_viewport:{width:v?.width||innerWidth,height:v?.height||innerHeight,scale,offsetLeft:ox,offsetTop:oy},
            viewport_clipped_fraction:full.width*full.height?+(1-visible.width*visible.height/(full.width*full.height)).toFixed(4):null,
            hit_test_grid:{rows:5,columns:5,target_hits:hits,total_points:points.length,
              target_hit_fraction:points.length?+(hits/points.length).toFixed(2):null,points}};
        }""")

    async def screenshot(name: str) -> None:
        path = output_dir / name
        await page.screenshot(path=str(path), type="png", full_page=False,
                              animations="disabled", timeout=20000)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result["screenshots"].append({
            "state": name.removesuffix(".png"),
            "file": name,
            "directory": output_dir.name,
            "sha256": digest,
            "bytes": path.stat().st_size,
        })

    async def inventory():
        return await page.evaluate("""() => {
          const visible = el => {
            const r=el.getBoundingClientRect(),s=getComputedStyle(el);
            return r.width>1&&r.height>1&&r.right>0&&r.left<innerWidth&&
              r.bottom>0&&r.top<innerHeight&&s.display!=='none'&&
              s.visibility!=='hidden'&&Number(s.opacity||1)>0;
          };
          const label = el => (el.innerText||el.getAttribute('aria-label')||
            el.getAttribute('title')||el.id||'').replace(/\\s+/g,' ').trim().slice(0,120);
          const navRoots=[...document.querySelectorAll('nav,[role="navigation"],[aria-label*="menu" i]')];
          const toggles=[...document.querySelectorAll(
            'button,[role="button"],summary,[aria-expanded],[aria-haspopup]'
          )].filter(visible).map((el,index)=>{
            const text=label(el), controls=el.getAttribute('aria-controls')||
              el.getAttribute('data-bs-target')||el.getAttribute('data-target')||'';
            const targetIds=controls.split(',').map(x=>x.trim().replace(/^#/,'')).filter(Boolean);
            const target=targetIds.map(id=>document.getElementById(id)).find(Boolean);
            const inNav=!!el.closest('header,nav,[role="navigation"],[role="banner"]');
            const semantic=/menu|navigation|submenu|back|close|return/i.test(
              [text,controls,el.className,el.id].join(' ')) ||
              el.hasAttribute('aria-expanded') || el.hasAttribute('aria-controls') ||
              el.hasAttribute('aria-haspopup') || el.tagName==='SUMMARY';
            const r=el.getBoundingClientRect();
            return {index,el,label:text,controls,target,expanded:el.getAttribute('aria-expanded'),
              hasPopup:el.getAttribute('aria-haspopup'),inNav,semantic,
              rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)}};
          }).filter(x=>x.semantic);
          // Count all currently visible links so custom menu panels without a nav role
          // still produce an observable link delta when they open.
          const visibleLinks=[...document.querySelectorAll('a[href],[role="link"],[role="menuitem"]')]
            .filter(visible).map(el=>label(el)).filter(Boolean);
          const items=navRoots.flatMap(root=>[...root.querySelectorAll('a,button,[role="menuitem"],li')]
            .map(el=>({label:label(el),tag:el.tagName,visible:visible(el),
              depth:(()=>{let d=0;for(let p=el.parentElement;p&&p!==root;p=p.parentElement)
                if(p.matches('ul,ol,[role="menu"],[role="group"]'))d++;return d+1;})()})));
          return {title:document.title,url:location.href,navRootCount:navRoots.length,
            visibleLinks:[...new Set(visibleLinks)],items,toggles:toggles.map(({el,target,...x})=>x),
            toggleElements:toggles.map(x=>x.el)};
        }""")

    try:
        await page.evaluate("() => window.scrollTo({top:0,left:0,behavior:'instant'})")
        await page.wait_for_timeout(200)
        before = await inventory()
        await screenshot("mobile_navigation_collapsed.png")
        result["initial_state"] = {
            "visible_navigation_labels": before["visibleLinks"],
            "navigation_item_count": len(before["items"]),
            "navigation_root_count": before["navRootCount"],
            "url": before["url"],
        }
        candidates = await page.evaluate("""() => {
          const visible=el=>{const r=el.getBoundingClientRect(),s=getComputedStyle(el);
            return r.width>2&&r.height>2&&r.right>0&&r.left<innerWidth&&
              r.bottom>0&&r.top<innerHeight&&s.display!=='none'&&s.visibility!=='hidden'&&
              Number(s.opacity||1)>0&&!el.disabled&&s.pointerEvents!=='none';};
          const headerRegion=el=>{const r=el.getBoundingClientRect();
            return !!el.closest('header,[role="banner"],nav,[role="navigation"]') ||
              (r.top>=-4&&r.top<Math.min(220,innerHeight*.4));};
          const label=el=>(el.innerText||el.getAttribute('aria-label')||el.title||
            el.getAttribute('data-testid')||el.id||'').replace(/\\s+/g,' ').trim().slice(0,180);
          const selector='button,[role="button"],summary,[aria-expanded],[aria-haspopup],[aria-controls],[onclick],[tabindex],a';
          const pool=[...document.querySelectorAll(selector)];
          // Icon-only controls are often a styled span/div around SVG paths. Include
          // pointer/handler-bearing wrappers, but never click a plain destination link.
          for(const el of document.querySelectorAll('header *,[role="banner"] *,nav *,[role="navigation"] *')){
            if(el.querySelector('svg') || getComputedStyle(el).cursor==='pointer') pool.push(el);
          }
          const seen=new Set(),out=[];
          for(const el of pool){
            if(seen.has(el)||!visible(el)||!headerRegion(el)) continue; seen.add(el);
            const tag=el.tagName, text=label(el), cls=String(el.className?.baseVal||el.className||'');
            const controls=el.getAttribute('aria-controls')||el.getAttribute('data-target')||
              el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||'';
            const hasHandler=typeof el.onclick==='function'||el.hasAttribute('onclick')||
              [...el.attributes].some(a=>/^on(click|pointerup|touchend)$/i.test(a.name));
            const svg=tag==='SVG'||!!el.querySelector('svg');
            const pointer=getComputedStyle(el).cursor==='pointer';
            const explicit=/menu|navigation|hamburger|nav[-_ ]?(toggle|trigger)|drawer/i
              .test([text,controls,cls,el.id].join(' '));
            const semantic=el.hasAttribute('aria-expanded')||el.hasAttribute('aria-controls')||
              el.hasAttribute('aria-haspopup')||tag==='SUMMARY'||el.getAttribute('role')==='button';
            const iconOnly=svg&&text.length<24;
            // Anchors are eligible only when they explicitly disclose a controlled panel;
            // ordinary navigation links are never activated by this probe.
            if(tag==='A'&&!semantic&&!controls) continue;
            let score=explicit?6:semantic?5:hasHandler?4:(pointer&&iconOnly)?3:
              (pointer&&el.closest('header,[role="banner"],nav,[role="navigation"]'))?2:0;
            if(iconOnly&&headerRegion(el)) score=Math.max(score,3);
            if(score<2) continue;
            const r=el.getBoundingClientRect();
            const probeId='nav-probe-'+out.length+'-'+Math.round(r.x)+'-'+Math.round(r.y);
            el.setAttribute('data-chatgpt-nav-probe',probeId);
            out.push({probeId,label:text||'[icon-only control]',tag,role:el.getAttribute('role'),
              id:el.id||'',controls,score,signals:{explicit,semantic,hasHandler,pointer,svg,iconOnly},
              rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)}});
          }
          return out.sort((a,b)=>b.score-a.score||a.rect.y-b.rect.y||a.rect.x-b.rect.x).slice(0,12);
        }""")
        if not candidates:
            native = await page.locator('nav select,header select,[role="navigation"] select').count()
            if native:
                result["status"]="native_select_only"
                record_outcome("inconclusive","native_select_picker",
                    "Navigation uses a native select; the OS/browser picker is not represented by page screenshots.")
            else:
                result["status"]="no_toggle_detected"
                record_outcome("inconclusive","no_semantic_toggle",
                    "No visible semantic mobile-menu control could be identified.")
            return result
        chosen = candidates[0]
        toggle=page.locator('[data-chatgpt-nav-probe='+json.dumps(chosen["probeId"])+']')
        result["menu_control"]={"label":chosen["label"],"selection_score":chosen["score"],
            "tag":chosen.get("tag"),"role":chosen.get("role"),"id":chosen.get("id"),
            "controls":chosen.get("controls"),"signals":chosen.get("signals"),
            "candidate_count":len(candidates),"candidate_inventory":candidates}
        result["menu_control"]["touch_target_geometry"]=await touch_target_geometry(toggle)
        if toggle is None or await toggle.count()!=1:
            result["status"]="toggle_resolution_inconclusive"
            record_outcome("inconclusive","toggle_not_unique",
                "The selected menu control could not be uniquely resolved for a safe click.")
            return result
        target_id=(chosen.get("controls") or "").strip().replace("#","")
        target_visible_before=False
        if target_id and await page.locator("#"+target_id).count()==1:
            target_visible_before=await page.locator("#"+target_id).evaluate("""el=>{
              const r=el.getBoundingClientRect(),s=getComputedStyle(el);
              return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&
                Number(s.opacity||1)>0&&!el.hidden;
            }""")
        try:
            await toggle.tap(timeout=3000)
            await page.wait_for_timeout(350)
        except Exception as exc:
            record_outcome("inconclusive","menu_click_failed",
                "Menu control click did not complete ("+type(exc).__name__+").")
            return result

        opened = await inventory()
        target_visible_after=False
        if target_id and await page.locator("#"+target_id).count()==1:
            target_visible_after=await page.locator("#"+target_id).evaluate("""el=>{
              const r=el.getBoundingClientRect(),s=getComputedStyle(el);
              return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&
                Number(s.opacity||1)>0&&!el.hidden;
            }""")
        # Main-menu activation follows the same strict rule as nested controls:
        # only a newly visible control-owned panel with an unchanged URL counts.
        state_change = bool(opened["url"]==before["url"] and target_id and
                            target_visible_after and not target_visible_before)
        if not state_change:
            if opened["url"]==before["url"] and not before["visibleLinks"] and not opened["visibleLinks"] and chosen.get("score",0)>=5 and (
                chosen.get("signals",{}).get("semantic") or chosen.get("signals",{}).get("explicit")):
                result["status"]="confirmed_unusable"
                record_outcome("negative","menu_did_not_open",
                    "A high-confidence semantic menu control was clicked successfully, but no navigation state or link became visible.")
            else:
                result["status"]="toggle_state_unverified"
                record_outcome("inconclusive","expanded_state_unverified",
                    "The control was clicked but no reliable expanded navigation state was observed.")
            return result
        await screenshot("mobile_navigation_expanded.png")
        result["expanded_state"]={"visible_navigation_labels":opened["visibleLinks"],
            "navigation_item_count":len(opened["items"])}
        result["labels"]=list(dict.fromkeys(opened["visibleLinks"]))
        record_outcome("positive","menu_expanded",
            "The menu control exposed an observable expanded navigation state.")
        
        # Traverse disclosure branches recursively while each parent remains open.
        # This makes deeper nested controls visible before their own screenshots.
        seen=set()
        async def expand_branch(item, depth, parent_labels):
            if depth > 8:
                record_outcome("inconclusive","maximum_depth_guard",
                    "Navigation traversal stopped at the eight-level safety limit.")
                return
            identity=(item.get("id",""),item.get("controls",""),item.get("label",""),item.get("cls",""))
            if identity in seen: return
            seen.add(identity)
            if item.get("probe_id"):
                locator=page.locator('[data-chatgpt-submenu-probe='+json.dumps(item["probe_id"])+']')
            elif item.get("id"):
                locator=page.locator("[id="+json.dumps(item["id"])+"]")
            elif item.get("controls"):
                locator=page.locator("[aria-controls="+json.dumps(item["controls"])+"]")
            elif item.get("label"):
                locator=page.get_by_role("button",name=item["label"],exact=True)
            else:
                locator=None
            if locator is None or await locator.count()!=1:
                result["submenu_states"].append({"label":item.get("label"),"depth":depth,
                    "parent_path":parent_labels,"status":"inconclusive",
                    "reason":"Disclosure control could not be uniquely resolved."})
                return
            try:
                state_before=await inventory()
                state_before_url=state_before["url"]
                state_before_links=state_before["visibleLinks"]
                aria_before=await locator.get_attribute("aria-expanded")
                handle=await locator.element_handle()
                async def controlled_panel_snapshot(element_handle):
                    """Return only the panel explicitly owned by this disclosure control."""
                    if not element_handle:
                        return {"id":None,"visible":False,"labels":[],"bounds":None}
                    return await page.evaluate("""el=>{
                      const raw=el.getAttribute('aria-controls')||el.getAttribute('data-target')||
                        el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||
                        (el.getAttribute('href')||'').replace(/^#/,'');
                      const id=raw.trim().replace(/^#/,'');
                      const target=id?document.getElementById(id):null;
                      if(!target)return {id:null,visible:false,labels:[],bounds:null};
                      const st=getComputedStyle(target),r=target.getBoundingClientRect();
                      const visible=!target.hidden&&st.display!=='none'&&st.visibility!=='hidden'&&
                        Number(st.opacity||1)>0&&r.width>0&&r.height>0&&r.bottom>0&&r.top<innerHeight;
                      const label=el=>(el.innerText||el.getAttribute('aria-label')||
                        el.getAttribute('title')||'').replace(/\\s+/g,' ').trim().slice(0,120);
                      const labels=visible?[...target.querySelectorAll('a,button,[role="menuitem"],[role="link"]')]
                        .filter(child=>{const cr=child.getBoundingClientRect(),cs=getComputedStyle(child);
                          return cr.width>1&&cr.height>1&&cr.bottom>0&&cr.top<innerHeight&&
                            cs.display!=='none'&&cs.visibility!=='hidden'&&Number(cs.opacity||1)>0;})
                        .map(label).filter(Boolean):[];
                      return {id,visible,labels:[...new Set(labels)],
                        bounds:{x:r.x,y:r.y,width:r.width,height:r.height}};
                    }""",element_handle)
                panel_before=await controlled_panel_snapshot(handle)
                target_geometry=await touch_target_geometry(locator)
                await locator.tap(timeout=2500)
                await page.wait_for_timeout(300)
                expanded=await locator.get_attribute("aria-expanded")
                panel_after=await controlled_panel_snapshot(handle)
                after_click=await inventory()
                url_unchanged=after_click["url"]==state_before_url
                aria_transition=(aria_before not in {"true","1"} and expanded in {"true","1"})
                panel_transition=(not panel_before["visible"] and panel_after["visible"])
                # A page-wide link delta is corroboration only, never proof. The
                # control must expose its own explicitly associated visible panel.
                verified_expanded=bool(url_unchanged and panel_after["id"] and
                    panel_after["visible"] and (panel_transition or aria_transition))
                if not verified_expanded:
                    reason=("URL changed during activation; ordinary navigation is not a submenu expansion."
                            if not url_unchanged else
                            "The activated control did not reveal its own identifiable, visible controlled panel with a directional expansion transition.")
                    result["submenu_states"].append({"label":item.get("label"),"depth":depth,
                        "parent_path":parent_labels,"status":"inconclusive",
                        "reason":reason,"url_before":state_before_url,"url_after":after_click["url"],
                        "controlled_panel":panel_after})
                    record_outcome("inconclusive","submenu_expansion_not_verified",
                        "No control-owned panel expansion was verified; page-wide link changes and hidden DOM descendants were not accepted as proof.")
                    return
                safe_label=re.sub(r"[^a-zA-Z0-9_-]+","_",item.get("label","")).strip("_")[:36] or "submenu"
                filename=f"mobile_navigation_submenu_{depth}_{len(result['submenu_states'])+1}_{safe_label}.png"
                await screenshot(filename)
                state=await inventory()
                result["submenu_states"].append({"label":item.get("label"),"depth":depth,
                    "parent_path":parent_labels,"status":"expanded",
                    "visible_navigation_labels":panel_after["labels"],
                    "page_visible_navigation_labels":state["visibleLinks"],
                    "visible_item_count":len(panel_after["labels"]),
                    "controlled_panel":panel_after,
                    "touch_target_geometry":target_geometry,
                    "screenshot":filename,"screenshot_directory":output_dir.name,
                    "replicate_id":result.get("replicate_id"),
                    "aria_expanded":expanded,
                    "panel_visible":panel_after["visible"],
                    "expansion_evidence":{"url_unchanged":url_unchanged,
                        "aria_expanded_transition":aria_transition,
                        "controlled_panel_visibility_transition":panel_transition,
                        "page_wide_link_delta_used_as_proof":False}})
                result["labels"]=list(dict.fromkeys(result["labels"]+state["visibleLinks"]))
                result["disclosure_behavior"].append({"label":item.get("label"),
                    "parent_path":parent_labels,"aria_expanded_after_click":expanded,
                    "panel_visible":panel_after["visible"],"controlled_panel_id":panel_after["id"],
                    "screenshot":filename,"screenshot_directory":output_dir.name,
                    "replicate_id":result.get("replicate_id"),"result":"expanded"})
                # Record an explicit back control when the menu exposes one.
                backs=await page.evaluate("""() => [...document.querySelectorAll(
                  'button,[role="button"],a[role="button"]')].filter(el=>{
                    const r=el.getBoundingClientRect(),s=getComputedStyle(el);
                    const text=(el.innerText||el.getAttribute('aria-label')||el.title||'').trim();
                    return r.width>1&&r.height>1&&r.bottom>0&&r.top<innerHeight&&
                      s.display!=='none'&&s.visibility!=='hidden'&&/^(back|previous|return)(\\b|\\s)/i.test(text);
                  }).map(el=>({label:(el.getAttribute('aria-label')||el.title||el.innerText||'').trim()}))""")
                if backs and result["back_behavior"].get("status")=="not_tested":
                    back=page.get_by_role("button",name=backs[0]["label"],exact=True)
                    try:
                        prior=state["visibleLinks"]
                        await back.tap(timeout=2000); await page.wait_for_timeout(180)
                        after_back=await inventory()
                        changed=after_back["url"]==state["url"] and after_back["visibleLinks"]!=prior
                        result["back_behavior"]={"status":"returned_to_prior_menu" if changed else "clicked_no_observable_return",
                            "label":backs[0]["label"],"visible_links_after":after_back["visibleLinks"]}
                        if changed: record_outcome("positive","back_navigation","Back control returned to a different visible menu state.")
                        else: record_outcome("inconclusive","back_navigation_unverified","Back control click did not establish a return transition.")
                    except Exception as exc:
                        result["back_behavior"]={"status":"inconclusive","label":backs[0]["label"],"error":type(exc).__name__}
                        record_outcome("inconclusive","back_click_failed","Back control could not be verified.")
                # Recursively inspect controls revealed by this submenu.
                children=await page.evaluate("""() => {
                  const visible=el=>{const r=el.getBoundingClientRect(),s=getComputedStyle(el);
                    return r.width>1&&r.height>1&&r.right>0&&r.left<innerWidth&&
                      r.bottom>0&&r.top<innerHeight&&s.display!=='none'&&s.visibility!=='hidden'&&
                      Number(s.opacity||1)>0&&!el.disabled;};
                  return [...document.querySelectorAll('button,[role="button"],summary,[aria-expanded="false"],[aria-haspopup],[aria-controls],[onclick],[tabindex],a[href^="#"],a[data-target],a[data-bs-target]')]
                    .filter(el=>visible(el)&&!el.hasAttribute('data-chatgpt-nav-probe')&&
                      !el.hasAttribute('data-chatgpt-submenu-probe')&&el.getAttribute('aria-expanded')!=='true')
                    .filter(el=>{
                      const tag=el.tagName,href=el.getAttribute('href')||'';
                      const raw=el.getAttribute('aria-controls')||el.getAttribute('data-target')||
                        el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||'';
                      const handler=typeof el.onclick==='function'||el.hasAttribute('onclick')||
                        [...el.attributes].some(a=>/^on(click|pointerup|touchend)$/i.test(a.name));
                      const label=(el.innerText||el.getAttribute('aria-label')||el.title||'').trim();
                      const targetId=(raw||href).trim().replace(/^#/,'');
                      const target=targetId?document.getElementById(targetId):null;
                      const hiddenTarget=!!target&&(target.hidden||getComputedStyle(target).display==='none'||
                        getComputedStyle(target).visibility==='hidden');
                      const legacyAnchor=tag==='A'&&(!!raw||handler||hiddenTarget)&&
                        /menu|back|previous|return|more|submenu|services|portfolio|projects|about/i.test(label);
                      return el.hasAttribute('aria-controls')||el.hasAttribute('aria-expanded')||
                        el.hasAttribute('aria-haspopup')||tag==='SUMMARY'||
                        (handler&&tag!=='A')||(tag!=='A'&&getComputedStyle(el).cursor==='pointer')||legacyAnchor;
                    })
                    .map((el,index)=>{
                      const r=el.getBoundingClientRect(),probeId='submenu-probe-'+index+'-'+Math.round(r.x)+'-'+Math.round(r.y);
                      el.setAttribute('data-chatgpt-submenu-probe',probeId);
                      return {probe_id:probeId,label:(el.innerText||el.getAttribute('aria-label')||el.title||'')
                        .replace(/\\s+/g,' ').trim().slice(0,120),id:el.id||'',
                        controls:el.getAttribute('aria-controls')||el.getAttribute('data-target')||
                          el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||'',
                        cls:String(el.className||'').slice(0,100)};
                    });
                }""")
                for child in children:
                    child_key=(child.get("id",""),child.get("controls",""),child.get("label",""),child.get("cls",""))
                    if child_key not in seen:
                        await expand_branch(child,depth+1,parent_labels+[item.get("label","")])
                # Restore the parent state after all descendants have been inspected.
                current=await locator.get_attribute("aria-expanded")
                if current in {"true","1"} or verified_expanded:
                    await locator.tap(timeout=2500); await page.wait_for_timeout(150)
            except Exception as exc:
                result["submenu_states"].append({"label":item.get("label"),"depth":depth,
                    "parent_path":parent_labels,"status":"inconclusive",
                    "reason":"Interaction probe failed ("+type(exc).__name__+")."})
                record_outcome("inconclusive","submenu_interaction_failed",
                    "Nested disclosure interaction could not be completed.")
        first_level=await page.evaluate("""() => [...document.querySelectorAll(
          'button,[role="button"],summary,[aria-expanded="false"],[aria-haspopup],[aria-controls],[onclick],[tabindex],a[href^="#"],a[data-target],a[data-bs-target]')].filter(el=>{
            const r=el.getBoundingClientRect(),s=getComputedStyle(el);
            const label=(el.innerText||el.getAttribute('aria-label')||el.title||'').trim();
            const href=el.getAttribute('href')||'';
            const target=href.startsWith('#')?document.getElementById(href.slice(1)):null;
            const hiddenTarget=!!target&&(target.hidden||getComputedStyle(target).display==='none'||
              getComputedStyle(target).visibility==='hidden');
            const legacyAnchor=el.tagName==='A'&&hiddenTarget&&
              /menu|back|previous|return|more|submenu|services|portfolio|projects|about/i.test(label);
            return r.width>1&&r.height>1&&r.bottom>0&&r.top<innerHeight&&
              s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>0&&
              !el.disabled&&!el.hasAttribute('data-chatgpt-nav-probe')&&el.getAttribute('aria-expanded')!=='true'&&
              (el.hasAttribute('aria-controls')||el.hasAttribute('aria-expanded')||
               el.hasAttribute('aria-haspopup')||el.tagName==='SUMMARY'||el.hasAttribute('onclick')||
               getComputedStyle(el).cursor==='pointer'||legacyAnchor);
          }).filter(el=>{
            const tag=el.tagName,href=el.getAttribute('href')||'';
            const raw=el.getAttribute('aria-controls')||el.getAttribute('data-target')||
              el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||'';
            const handler=typeof el.onclick==='function'||el.hasAttribute('onclick')||
              [...el.attributes].some(a=>/^on(click|pointerup|touchend)$/i.test(a.name));
            const label=(el.innerText||el.getAttribute('aria-label')||el.title||'').trim();
            if (/^(back|previous|return|close|dismiss|menu)(\\b|\\s)/i.test(label)) return false;
            const target=href.startsWith('#')?document.getElementById(href.slice(1)):null;
            const hiddenTarget=!!target&&(target.hidden||getComputedStyle(target).display==='none'||
              getComputedStyle(target).visibility==='hidden');
            const legacyAnchor=tag==='A'&&(!!raw||handler||hiddenTarget)&&
              /menu|back|previous|return|more|submenu|services|portfolio|projects|about/i.test(label);
            return el.hasAttribute('aria-controls')||el.hasAttribute('aria-expanded')||
              el.hasAttribute('aria-haspopup')||el.tagName==='SUMMARY'||
              (handler&&tag!=='A')||(tag!=='A'&&getComputedStyle(el).cursor==='pointer')||legacyAnchor;
          }).map((el,index)=>{
            const r=el.getBoundingClientRect(),probeId='submenu-probe-first-'+index+'-'+Math.round(r.x);
            el.setAttribute('data-chatgpt-submenu-probe',probeId);
            return {probe_id:probeId,label:(el.innerText||el.getAttribute('aria-label')||el.title||'')
              .replace(/\\s+/g,' ').trim().slice(0,120),id:el.id||'',
              controls:el.getAttribute('aria-controls')||el.getAttribute('data-target')||
                el.getAttribute('data-bs-target')||el.getAttribute('data-menu')||'',
              cls:String(el.className||'').slice(0,100)};
          })""")
        for item in first_level:
            await expand_branch(item,1,[])
        result["navigation_depth"]=max((int(x.get("depth") or 0)
            for x in result["submenu_states"] if x.get("status")=="expanded"),default=1)
        if result["back_behavior"].get("status")=="not_tested":
            back_labels=[x for x in result["labels"] if re.search(r"back|previous|return",x,re.I)]
            result["back_behavior"]={"status":"not_exposed" if not back_labels else "label_detected_not_tested",
                "labels":back_labels}
        result["observed_dom_max_depth"]=max((int(x.get("depth") or 0)
            for x in opened["items"]),default=0)
        result["navigation_depth"]=max(result["navigation_depth"] or 1,
            result["observed_dom_max_depth"] or 1)
        # Prefer an explicit close/dismiss control when exposed; otherwise test Escape.
        close_controls=await page.evaluate("""() => [...document.querySelectorAll(
          'button,[role="button"],a[role="button"]')].filter(el=>{
            const r=el.getBoundingClientRect(),st=getComputedStyle(el);
            const label=(el.getAttribute('aria-label')||el.title||el.innerText||'').trim();
            return r.width>1&&r.height>1&&r.bottom>0&&r.top<innerHeight&&
              st.display!=='none'&&st.visibility!=='hidden'&&
              /^(close|dismiss|collapse)(\\b|\\s)/i.test(label);
          }).map(el=>({label:(el.getAttribute('aria-label')||el.title||el.innerText||'').trim()}))""")
        if close_controls:
            try:
                close=page.get_by_role("button",name=close_controls[0]["label"],exact=True)
                if await close.count()==1:
                    await close.tap(timeout=2000); await page.wait_for_timeout(180)
                    after_close=await inventory()
                    dismissed=len(after_close["visibleLinks"])<=len(before["visibleLinks"])
                    result["close_behavior"]={"method":"explicit_control","label":close_controls[0]["label"],
                        "status":"dismissed" if dismissed else "still_expanded",
                        "visible_links_after":after_close["visibleLinks"]}
                    if dismissed:
                        record_outcome("positive","explicit_close_control","Visible close control returned the menu to its collapsed link state.")
                    else:
                        record_outcome("inconclusive","explicit_close_unverified","Close control click did not establish a collapsed state.")
                else:
                    result["close_behavior"]={"method":"explicit_control","status":"inconclusive",
                        "reason":"Close control was not uniquely resolvable."}
                    record_outcome("inconclusive","close_control_not_unique","Close control could not be uniquely resolved.")
            except Exception as exc:
                result["close_behavior"]={"method":"explicit_control","status":"inconclusive","error":type(exc).__name__}
                record_outcome("inconclusive","close_control_failed","Explicit close control could not be verified.")
        # Escape remains a fallback when there is no explicit close control.
        if result["close_behavior"].get("status")=="not_tested":
            try:
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(200)
                after_escape=await inventory()
                result["close_behavior"]={"method":"Escape",
                    "status":"dismissed" if len(after_escape["visibleLinks"])<=len(before["visibleLinks"])
                    else "still_expanded",
                    "visible_links_after":after_escape["visibleLinks"]}
                if result["close_behavior"]["status"]=="dismissed":
                    record_outcome("positive","escape_dismissal","Escape returned the menu to its collapsed link state.")
                else:
                    record_outcome("inconclusive","escape_dismissal_unverified",
                        "Escape did not produce a reliable collapsed state.")
            except Exception as exc:
                result["close_behavior"]={"method":"Escape","status":"inconclusive","error":type(exc).__name__}
                record_outcome("inconclusive","escape_probe_failed","Escape dismissal could not be verified.")
        result["status"]="completed" if all(
            x.get("status")=="expanded" for x in result["submenu_states"]) else "partial"
        if not result["submenu_states"]:
            record_outcome("positive","no_nested_submenus_detected",
                "The opened mobile menu exposed no additional semantic disclosure controls.")
        if result["submenu_states"] and any(x.get("status")=="inconclusive" for x in result["submenu_states"]):
            record_outcome("inconclusive","submenu_coverage_partial",
                "At least one discoverable disclosure could not be expanded and verified.")
        return result
    except Exception as exc:
        result["status"]="probe_error"
        record_outcome("inconclusive","capture_error",
            "Mobile navigation capture failed ("+type(exc).__name__+").")
        return result
