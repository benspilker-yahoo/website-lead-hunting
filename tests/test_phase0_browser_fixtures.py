"""Deterministic Playwright fixtures defining Phase 1 evidence expectations.

These tests are a test-side reference oracle, not production scoring or a second
site crawler. They exercise synthetic HTML only and never alter the active scorer.
"""
from playwright.sync_api import sync_playwright


def _page(browser, html, width=768, height=900, mobile=False):
    context = browser.new_context(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
    page = context.new_page()
    page.set_content(html)
    return context, page


def _breakpoint_state(page):
    return page.evaluate("""() => ({
      viewportMeta: !!document.querySelector('meta[name=viewport]'),
      layoutWidth: document.documentElement.clientWidth,
      visualWidth: window.visualViewport ? window.visualViewport.width : null,
      documentWidth: document.documentElement.scrollWidth,
      overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
    })""")


def _overlap_state(page):
    return page.evaluate("""() => {
      const a=document.querySelector('#target'), b=document.querySelector('#overlay');
      if(!a || !b) return {status:'inconclusive',reason:'fixture_element_missing'};
      const x=a.getBoundingClientRect(), y=b.getBoundingClientRect();
      if(x.width<=0 || x.height<=0 || y.width<=0 || y.height<=0)
        return {status:'inconclusive',reason:'no_rendered_geometry'};
      const intersection=Math.max(0,Math.min(x.right,y.right)-Math.max(x.left,y.left))*
        Math.max(0,Math.min(x.bottom,y.bottom)-Math.max(x.top,y.top));
      const px=x.left+x.width/2, py=x.top+x.height/2;
      const top=document.elementFromPoint(px,py);
      return {status:intersection>0?'overlap':'no_overlap',intersection_area:intersection,
        hitTarget:!!top && (top===a || a.contains(top)),pointerObstructed:!!top && !(top===a || a.contains(top))};
    }""")


def _touch_inventory(page):
    return page.evaluate("""() => {
      const selector='a,button,input,textarea,select,[role=button],[role=link],[role=menuitem]';
      const items=[...document.querySelectorAll(selector)].filter(e=>{
        const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        return r.width>0 && r.height>0 && s.display!=='none' && s.visibility!=='hidden' &&
          Number(s.opacity)>0 && !e.disabled && e.getAttribute('aria-disabled')!=='true';
      }).map(e=>{const r=e.getBoundingClientRect();return {id:e.id,width:r.width,height:r.height,
        x:r.x,y:r.y,right:r.right,bottom:r.bottom};});
      return {items,semanticCount:items.length};
    }""")


def test_breakpoint_positive_fixed_width_overflows_at_intermediate_width():
    html='''<meta name="viewport" content="width=device-width, initial-scale=1">
      <style>body{margin:0}.canvas{width:1000px;height:120px;background:#ddd}</style>
      <main class="canvas">Fixed-width content</main>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,768)
        state=_breakpoint_state(page)
        assert state["viewportMeta"] is True
        assert state["layoutWidth"] == 768
        assert state["overflow"] is True
        assert state["documentWidth"] >= 1000
        context.close();browser.close()


def test_breakpoint_negative_fluid_layout_fits_supported_widths():
    html='''<meta name="viewport" content="width=device-width, initial-scale=1">
      <style>*{box-sizing:border-box}body{margin:0}.grid{width:100%;max-width:1100px;
      margin:auto;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));}
      .card{min-width:0;height:80px}</style>
      <main class="grid"><div class="card"></div><div class="card"></div><div class="card"></div></main>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        for width in (390,768,1024,1440):
            context,page=_page(browser,html,width)
            state=_breakpoint_state(page)
            assert state["viewportMeta"] is True
            assert state["layoutWidth"] == width
            assert state["overflow"] is False
            context.close()
        browser.close()


def test_breakpoint_inconclusive_when_mobile_viewport_metadata_is_missing():
    html='<style>body{margin:0}</style><div>Missing viewport declaration</div>'
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,390,mobile=True)
        state=_breakpoint_state(page)
        assert state["viewportMeta"] is False
        assert state["layoutWidth"] != 390
        # The 980px fallback is not a valid 390px mobile layout measurement.
        context.close();browser.close()


def test_overlap_positive_overlay_blocks_pointer_target():
    html='''<style>body{margin:0}#target{position:absolute;left:10px;top:10px;width:100px;height:44px}
      #overlay{position:absolute;left:40px;top:0;width:60px;height:60px;background:#888;z-index:2}</style>
      <button id="target">Target</button><div id="overlay"></div>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,200,100)
        state=_overlap_state(page)
        assert state["status"] == "overlap"
        assert state["intersection_area"] > 0
        assert state["pointerObstructed"] is True
        context.close();browser.close()


def test_overlap_negative_noninteractive_overlay_does_not_block_pointer_target():
    html='''<style>body{margin:0}#target{position:absolute;left:10px;top:10px;width:100px;height:44px}
      #overlay{position:absolute;left:40px;top:0;width:60px;height:60px;background:#888;z-index:2;pointer-events:none}</style>
      <button id="target">Target</button><div id="overlay"></div>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,200,100)
        state=_overlap_state(page)
        assert state["status"] == "overlap"
        assert state["pointerObstructed"] is False
        context.close();browser.close()


def test_overlap_inconclusive_when_candidate_has_no_rendered_geometry():
    html='''<style>#target{width:100px;height:44px}#overlay{display:none}</style>
      <button id="target">Target</button><div id="overlay"></div>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,200,100)
        state=_overlap_state(page)
        assert state["status"] == "inconclusive"
        assert state["reason"] == "no_rendered_geometry"
        context.close();browser.close()


def test_touch_targets_positive_undersized_button_is_measured():
    html='''<meta name="viewport" content="width=device-width, initial-scale=1">
      <button id="small" style="width:24px;height:24px;padding:0">x</button>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,390,844)
        result=_touch_inventory(page)
        assert result["semanticCount"] == 1
        assert result["items"][0]["width"] < 44
        assert result["items"][0]["height"] < 44
        context.close();browser.close()


def test_touch_targets_negative_standard_targets_meet_size_floor():
    html='''<meta name="viewport" content="width=device-width, initial-scale=1">
      <button id="one" style="width:48px;height:48px">One</button>
      <button id="two" style="width:48px;height:48px;margin-left:8px">Two</button>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,390,844)
        result=_touch_inventory(page)
        assert result["semanticCount"] == 2
        assert all(x["width"] >= 44 and x["height"] >= 44 for x in result["items"])
        context.close();browser.close()


def test_touch_targets_inconclusive_for_listener_only_custom_control():
    html='''<meta name="viewport" content="width=device-width, initial-scale=1">
      <div id="custom" style="width:24px;height:24px;background:#ddd">Custom action</div>
      <script>window.customClicked=false;document.querySelector('#custom').addEventListener('click',
      ()=>window.customClicked=true);</script>'''
    with sync_playwright() as p:
        browser=p.chromium.launch()
        context,page=_page(browser,html,390,844)
        result=_touch_inventory(page)
        assert result["semanticCount"] == 0
        page.locator('#custom').click()
        assert page.evaluate('window.customClicked') is True
        # Clickability is proven, but the semantic collector cannot enumerate it.
        context.close();browser.close()