"""Phase 1 responsive/occlusion/touch diagnostics bound to a website capture run."""
from __future__ import annotations

from datetime import datetime, timezone


async def collect_phase1_layout_diagnostics(page, profile: dict) -> dict:
    """Measure layout on the live capture page; never classify or score findings."""
    raw = await page.evaluate("""(profile) => {
      const round = n => Math.round(Number(n || 0) * 100) / 100;
      const visible = el => {
        const r = el.getBoundingClientRect(), s = getComputedStyle(el);
        // Inventory the whole rendered document, not only the initial viewport.
        // Hit testing below is restricted to points that are currently in view.
        return r.width > 0 && r.height > 0 && s.display !== 'none' &&
          s.visibility !== 'hidden' && Number(s.opacity) > 0;
      };
      const rect = el => {
        const r = el.getBoundingClientRect();
        return {x:round(r.left),y:round(r.top),right:round(r.right),bottom:round(r.bottom),
          width:round(r.width),height:round(r.height)};
      };
      const viewportMeta = document.querySelector('head meta[name="viewport"]');
      const candidates = [...document.querySelectorAll(
        'a[href],button,input,select,textarea,[role="button"],[role="link"],[role="menuitem"],[tabindex],[onclick],label'
      )];
      const seen = new Set(candidates);
      for (const el of document.querySelectorAll('body *')) {
        if (seen.has(el) || !visible(el)) continue;
        if (getComputedStyle(el).cursor === 'pointer') { candidates.push(el); seen.add(el); }
      }
      const visibleCandidates = candidates.filter(visible);
      const targets = visibleCandidates.slice(0,500).map((el,index) => {
        const r = rect(el), x = r.x + r.width/2, y = r.y + r.height/2;
        const centerInViewport=x>=0&&x<innerWidth&&y>=0&&y<innerHeight;
        const hit = centerInViewport?document.elementFromPoint(x,y):null;
        const insetX=Math.min(3,Math.max(0,r.width/4)), insetY=Math.min(3,Math.max(0,r.height/4));
        const points=[[x,y],[r.x+insetX,r.y+insetY],[r.right-insetX,r.y+insetY],
          [r.x+insetX,r.bottom-insetY],[r.right-insetX,r.bottom-insetY]];
        const hitTests=points.map(([px,py])=>{
          const inViewport=px>=0&&px<innerWidth&&py>=0&&py<innerHeight;
          const node=inViewport?document.elementFromPoint(px,py):null;
          return {x:round(px),y:round(py),in_viewport:inViewport,
            reaches_target:!!node&&(node===el||el.contains(node)),hit_tag:node?.tagName||null};
        });
        const ancestors = [];
        for (let p=el.parentElement;p && p!==document.documentElement;p=p.parentElement) {
          const s=getComputedStyle(p);
          if (/(hidden|clip|auto|scroll)/.test(s.overflow+s.overflowX+s.overflowY)||s.clipPath!=="none")
            ancestors.push({tag:p.tagName,id:p.id||null,overflow:s.overflow,
              overflowX:s.overflowX,overflowY:s.overflowY,clipPath:s.clipPath,box:rect(p)});
        }
        return {index,tag:el.tagName,role:el.getAttribute('role'),text:(el.innerText||el.getAttribute('aria-label')||el.value||'').trim().replace(/\\s+/g,' ').slice(0,100),
          box:r,hitbox_at_least_44x44:r.width>=44&&r.height>=44,
          center_hit_test_reachable:!!hit&&(hit===el||el.contains(hit)),
          hit_test_reachable:hitTests.some(p=>p.in_viewport&&p.reaches_target),
          hit_test_status:!hitTests.some(p=>p.in_viewport)?"offscreen_not_tested":
            hitTests.some(p=>p.in_viewport&&p.reaches_target)?"reachable_at_sampled_point":"blocked_at_sampled_points",
          hit_test_tag:hit?.tagName||null,hit_test_samples:hitTests,
          blocked_hit_test_point_count:hitTests.filter(p=>p.in_viewport&&!p.reaches_target).length,
          clipping_ancestors:ancestors.slice(0,6)};
      });
      targets.forEach((target,index)=>{
        let nearest=null;
        for(let otherIndex=0;otherIndex<targets.length;otherIndex++){
          if(index===otherIndex)continue;
          const a=target.box,b=targets[otherIndex].box;
          const dx=Math.max(0,Math.max(a.x-b.right,b.x-a.right));
          const dy=Math.max(0,Math.max(a.y-b.bottom,b.y-a.bottom));
          const gap=Math.hypot(dx,dy);
          if(nearest===null||gap<nearest)nearest=gap;
        }
        target.nearest_target_edge_gap_px=nearest===null?null:round(nearest);
      });
      const overlaps=[];
      for(let i=0;i<targets.length;i++) for(let j=i+1;j<targets.length;j++) {
        const a=targets[i].box,b=targets[j].box;
        const w=Math.max(0,Math.min(a.right,b.right)-Math.max(a.x,b.x));
        const h=Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y));
        if(w>1&&h>1) overlaps.push({a:targets[i].index,b:targets[j].index,
          intersection_px:{width:round(w),height:round(h),area:round(w*h)}});
      }
      const gaps=[];
      for(let i=0;i<targets.length;i++) for(let j=i+1;j<targets.length;j++) {
        const a=targets[i].box,b=targets[j].box;
        const dx=Math.max(0,Math.max(a.x-b.right,b.x-a.right));
        const dy=Math.max(0,Math.max(a.y-b.bottom,b.y-a.bottom));
        if(dx<8&&dy<8) gaps.push({a:targets[i].index,b:targets[j].index,
          edge_gap_px:round(Math.hypot(dx,dy))});
      }
      const landmarks=[...document.querySelectorAll('header,nav,main,footer,h1,h2,form')].filter(visible).slice(0,80)
        .map(el=>({tag:el.tagName,text:(el.innerText||'').trim().replace(/\\s+/g,' ').slice(0,100),box:rect(el)}));
      return {
        profile:{name:profile.name,form_factor:profile.form_factor,expected_viewport:profile.expected_viewport,
          actual:{inner_width:innerWidth,inner_height:innerHeight,client_width:document.documentElement.clientWidth,
            visual_width:visualViewport?.width||null,visual_height:visualViewport?.height||null,
            visual_scale:visualViewport?.scale||null,device_pixel_ratio:devicePixelRatio,
            screen_width:screen.width,screen_height:screen.height,has_touch:('ontouchstart' in window)||navigator.maxTouchPoints>0,
            user_agent:navigator.userAgent}},
        viewport_meta:{present:!!viewportMeta,content:viewportMeta?.content||null},
        document:{scroll_width:document.documentElement.scrollWidth,scroll_height:document.documentElement.scrollHeight,
          horizontal_overflow_px:Math.max(0,document.documentElement.scrollWidth-innerWidth)},
        landmarks,interactive_target_count:targets.length,
        interactive_target_inventory_total:visibleCandidates.length,
        interactive_target_sample_truncated:visibleCandidates.length>500,
        interactive_target_inventory_scope:"all_rendered_document_controls",
        interactive_targets:targets,
        overlap_count:overlaps.length,overlap_samples:overlaps.slice(0,160),
        close_spacing_count:gaps.length,close_spacing_samples:gaps.slice(0,160),
        touch_target_summary:{at_least_44x44:targets.filter(x=>x.hitbox_at_least_44x44).length,
          below_44x44:targets.filter(x=>!x.hitbox_at_least_44x44).length,
          unreachable:targets.filter(x=>x.hit_test_status==="blocked_at_sampled_points").length,
          offscreen_not_tested:targets.filter(x=>x.hit_test_status==="offscreen_not_tested").length,
          clipping_ancestor_targets:targets.filter(x=>x.clipping_ancestors.length).length,
          inventory_coverage:'partial_known_limitations',
          limitation:'Listener-only custom controls without semantic attributes, tabindex, inline handlers, or pointer cursor may not be discovered.'}
      };
    }""", profile)
    expected = profile.get("expected_viewport") or {}
    actual = raw.get("profile", {}).get("actual", {})
    expected_width = int(expected.get("width") or 0)
    actual_width = float(actual.get("client_width") or 0)
    meta_required = profile.get("form_factor") in {"mobile", "tablet"}
    valid = bool(expected_width and abs(actual_width-expected_width)<=2 and
                 (not meta_required or raw.get("viewport_meta",{}).get("present")))
    raw.update({
        "measurement_status":"observed" if valid else "inconclusive",
        "diagnostic_only":True,
        "scoring_eligibility":"diagnostic_only",
        "independent_verification":"pending",
        "validation":{"expected_css_width":expected_width,"actual_css_client_width":actual_width,
          "viewport_width_matches":bool(expected_width and abs(actual_width-expected_width)<=2),
          "viewport_meta_required":meta_required,"viewport_meta_present":raw.get("viewport_meta",{}).get("present",False)},
    })
    return raw


async def collect_intermediate_profiles(browser, url: str, public_guard, profiles: list[dict]) -> list[dict]:
    """Collect extra responsive widths in the same browser/run as the scored capture."""
    from mobile_emulation import mobile_context_options, mobile_emulation_metadata
    results=[]
    for profile in profiles:
        width,height=profile["expected_viewport"]["width"],profile["expected_viewport"]["height"]
        if profile["form_factor"]=="mobile":
            options=mobile_context_options(browser.version,ignore_https_errors=False)
            options["viewport"]={"width":width,"height":height}
        else:
            options={"viewport":{"width":width,"height":height},"has_touch":True,"ignore_https_errors":False}
        context=await browser.new_context(**options)
        try:
            await public_guard(context)
            page=await context.new_page()
            await page.goto(url,wait_until="domcontentloaded",timeout=30000)
            await page.wait_for_timeout(900)
            await page.evaluate("async () => { if(document.fonts) await document.fonts.ready; return true; }")
            result=await collect_phase1_layout_diagnostics(page,profile)
            if profile["form_factor"]=="mobile":
                emulation=mobile_emulation_metadata(browser.version)
                emulation["viewport"]={"width":width,"height":height}
            else:
                emulation={"device":"tablet_touch","viewport":{"width":width,"height":height},
                  "mobile_form_factor":False,"touch_emulation":True,"device_scale_factor":1}
            result["profile"]["emulation"]=emulation
            results.append(result)
        except Exception as exc:
            results.append({"profile":{"name":profile["name"],"expected_viewport":profile["expected_viewport"]},
              "measurement_status":"inconclusive","diagnostic_only":True,"scoring_eligibility":"diagnostic_only",
              "independent_verification":"pending","error":str(exc)[:400]})
        finally:
            await context.close()
    return results


def build_phase1_replicate_artifact(replicate_id: int, diagnostics: dict) -> dict:
    """Create a replicate-addressable wrapper without adding diagnostics to score records."""
    fingerprint = str(diagnostics.get("capture_fingerprint") or "")
    if not fingerprint or diagnostics.get("diagnostic_only") is not True:
        raise ValueError("A diagnostic-only artifact with a capture fingerprint is required.")
    return {
        "schema_version":"phase1-layout-diagnostics-replicate-v1",
        "replicate_id":replicate_id,
        "capture_fingerprint":fingerprint,
        "diagnostic_only":True,
        "scoring_eligibility":"diagnostic_only",
        "independent_verification":"pending",
        "profiles":diagnostics.get("profiles") or [],
        "capture_binding":diagnostics.get("capture_binding"),
        "note":"Replicate-specific wrapper around the exact capture-session diagnostic artifact. Measurements are not provider or scoring inputs.",
    }
