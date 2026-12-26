from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from playwright.async_api import async_playwright

from mobile_navigation_interaction_capture import capture_mobile_navigation_interaction


class MobileNavigationInteractionCaptureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=True)
        self.context = await self.browser.new_context(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
        self.page = await self.context.new_page()

    async def asyncTearDown(self):
        await self.context.close()
        await self.browser.close()
        await self.playwright.stop()

    async def test_captures_collapsed_expanded_and_nested_submenu_states(self):
        await self.page.set_content("""
        <header><button id="menu-toggle" aria-label="Menu" aria-controls="mobile-menu"
          aria-expanded="false">☰</button></header>
        <nav id="mobile-menu" hidden>
          <a href="#home">Home</a>
          <button id="services-toggle" aria-controls="services-menu" aria-expanded="false">Services</button>
          <div id="services-menu" hidden><a href="#pavers">Pavers</a><button id="hardscape-toggle" aria-controls="hardscape-menu" aria-expanded="false">Hardscape</button><div id="hardscape-menu" hidden><a href="#retaining">Retaining walls</a></div></div>
          <button id="close-menu" aria-label="Close menu">Close</button>
        </nav>
        <script>
          const menu=document.querySelector('#mobile-menu'), toggle=document.querySelector('#menu-toggle');
          toggle.addEventListener('click',()=>{menu.hidden=!menu.hidden;toggle.setAttribute('aria-expanded',String(!menu.hidden));});
          const services=document.querySelector('#services-menu'), st=document.querySelector('#services-toggle');
          st.addEventListener('click',()=>{services.hidden=!services.hidden;st.setAttribute('aria-expanded',String(!services.hidden));});
          const hardscape=document.querySelector('#hardscape-menu'), ht=document.querySelector('#hardscape-toggle');
          ht.addEventListener('click',()=>{hardscape.hidden=!hardscape.hidden;ht.setAttribute('aria-expanded',String(!hardscape.hidden));});
          document.querySelector('#close-menu').addEventListener('click',()=>{menu.hidden=true;toggle.setAttribute('aria-expanded','false');});
          document.addEventListener('keydown',e=>{if(e.key==='Escape'){menu.hidden=true;toggle.setAttribute('aria-expanded','false');}});
        </script>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result = await capture_mobile_navigation_interaction(self.page, Path(tmp))
            names = {item["file"] for item in result["screenshots"]}
            self.assertIn("mobile_navigation_collapsed.png", names)
            self.assertIn("mobile_navigation_expanded.png", names)
            self.assertTrue(any(name.startswith("mobile_navigation_submenu_") for name in names))
            self.assertEqual(result["submenu_states"][0]["label"], "Services")
            self.assertEqual(result["submenu_states"][0]["status"], "expanded")
            self.assertEqual(result["submenu_states"][0]["controlled_panel"]["id"], "services-menu")
            self.assertTrue(result["submenu_states"][0]["controlled_panel"]["visible"])
            self.assertEqual(result["submenu_states"][0]["expansion_evidence"]["url_unchanged"], True)
            self.assertFalse(result["submenu_states"][0]["expansion_evidence"]["page_wide_link_delta_used_as_proof"])
            self.assertEqual(result["submenu_states"][1]["label"], "Hardscape")
            self.assertEqual(result["navigation_depth"], 2)
            self.assertIn("touch_target_geometry", result["menu_control"])
            target_geometry=result["submenu_states"][0]["touch_target_geometry"]
            self.assertGreater(target_geometry["physical_screen_bounds"]["width"],0)
            self.assertIn("hit_test_grid",target_geometry)
            self.assertEqual(result["close_behavior"]["status"], "dismissed")
            self.assertEqual(result["close_behavior"]["method"], "explicit_control")
            self.assertTrue(result["diagnostic_only"])
            self.assertFalse(result["provider_prompt_inclusion"])
            self.assertFalse(result["score_aggregation_inclusion"])

    def test_capture_is_integrated_and_fingerprint_bound_without_scoring(self):
        root = Path(__file__).resolve().parents[1]
        adapter = (root / "tools/nine_site_twelve_view_adapter.py").read_text(encoding="utf-8")
        workflow = (root / ".github/workflows/website-ocr-assessment.yml").read_text(encoding="utf-8")
        self.assertIn("capture_mobile_navigation_interaction(", adapter)
        self.assertIn('output / "mobile-navigation" / f"replicate-{navigation_replicate}"', adapter)
        self.assertIn("for navigation_replicate in range(1, 4)", adapter)
        self.assertIn('page, output / "mobile-navigation" / f"replicate-{navigation_replicate}"', adapter)
        self.assertIn("navigation_audit[\"capture_fingerprint\"] = capture_fingerprint", adapter)
        self.assertIn("navigation_screenshots", adapter)
        self.assertIn('"mobile_navigation_interaction":navigation_audit', adapter)
        self.assertIn('snapshot["capture_fingerprint"] = capture_fingerprint', adapter)
        self.assertIn('"same_session_as_mobile_navigation_interaction": True', adapter)
        self.assertIn("tools/mobile_navigation_interaction_capture.py", workflow)
        self.assertIn("tests/test_mobile_navigation_interaction_capture.py", workflow)
        self.assertIn('visual_viewport:{width:visualViewport?.width||innerWidth', source)
        adapter_source=(root / "tools/nine_site_twelve_view_adapter.py").read_text(encoding="utf-8")
        self.assertIn('visual.get("scale")', adapter_source)
        self.assertIn('"panel_crop_bounds_px"', adapter_source)
        source = (root / "tools/mobile_navigation_interaction_capture.py").read_text(encoding="utf-8")
        self.assertIn('"provider_prompt_inclusion": False', source)
        self.assertIn('"activation_method": "playwright_touchscreen_tap"', source)
        self.assertIn(".tap(timeout=", source)
        self.assertNotIn(".click(timeout=", source)
        self.assertIn('"score_aggregation_inclusion": False', source)
        self.assertIn('"positive": [], "negative": [], "inconclusive": []', source)

    async def test_successful_noop_menu_click_is_negative_only_when_no_navigation_is_visible(self):
        await self.page.set_content("""
        <header><button id="menu-toggle" aria-label="Menu" aria-controls="mobile-menu"
          aria-expanded="false">☰</button></header>
        <nav id="mobile-menu" hidden><a href="#home">Home</a></nav>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result = await capture_mobile_navigation_interaction(self.page, Path(tmp))
            self.assertEqual(result["status"], "confirmed_unusable")
            self.assertEqual(result["outcomes"]["negative"][0]["code"], "menu_did_not_open")
            self.assertFalse(result["outcomes"]["inconclusive"])

    async def test_hash_navigation_with_global_link_delta_is_not_a_verified_submenu(self):
        await self.page.set_content("""
        <header><button id="menu-toggle" aria-label="Menu" aria-controls="mobile-menu"
          aria-expanded="false">Menu</button></header>
        <nav id="mobile-menu" hidden>
          <a id="services" href="#services-panel" onclick="document.querySelector('#services-panel').hidden=false">Services</a>
          <div id="services-panel" hidden><a href="#detail">Detail</a></div>
        </nav>
        <script>
          const menu=document.querySelector('#mobile-menu');
          document.querySelector('#menu-toggle').addEventListener('click',()=>{
            menu.hidden=false; document.querySelector('#menu-toggle').setAttribute('aria-expanded','true');
          });
        </script>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result=await capture_mobile_navigation_interaction(self.page,Path(tmp))
        self.assertFalse(any(x.get("status")=="expanded" and x.get("label")=="Services"
                             for x in result["submenu_states"]))
        self.assertTrue(any(x.get("status")=="inconclusive" and x.get("label")=="Services"
                            for x in result["submenu_states"]))
        self.assertTrue(any(x.get("code")=="submenu_expansion_not_verified"
                            for x in result["outcomes"]["inconclusive"]))

    async def test_missing_toggle_is_inconclusive_not_a_defect(self):
        await self.page.set_content("<nav><a href='#home'>Home</a></nav>")
        with tempfile.TemporaryDirectory() as tmp:
            result = await capture_mobile_navigation_interaction(self.page, Path(tmp))
            self.assertEqual(result["status"], "no_toggle_detected")
            self.assertTrue(result["outcomes"]["inconclusive"])
            self.assertFalse(result["outcomes"]["negative"])
            self.assertTrue((Path(tmp) / "mobile_navigation_collapsed.png").is_file())


    async def test_discovers_custom_div_svg_menu_control_and_captures_panel(self):
        await self.page.set_content("""
        <header>
          <div id="custom-menu-trigger" data-target="#custom-mobile-menu"
               onclick="document.querySelector('#custom-mobile-menu').hidden = !document.querySelector('#custom-mobile-menu').hidden"
               style="cursor:pointer;width:48px;height:48px">
            <svg width="24" height="24" viewBox="0 0 24 24"><path d="M2 5h20M2 12h20M2 19h20"/></svg>
          </div>
        </header>
        <div id="custom-mobile-menu" hidden>
          <a href="#services">Services</a>
          <button id="custom-submenu" aria-controls="custom-submenu-panel" aria-expanded="false">More services</button>
          <div id="custom-submenu-panel" hidden><a href="#detail">Detail</a></div>
        </div>

        <script>
          const nested=document.querySelector('#custom-submenu');
          const nestedPanel=document.querySelector('#custom-submenu-panel');
          nested.addEventListener('click',()=>{nestedPanel.hidden=!nestedPanel.hidden;
            nested.setAttribute('aria-expanded',String(!nestedPanel.hidden));});
        </script>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result = await capture_mobile_navigation_interaction(self.page, Path(tmp))
            self.assertEqual(result["menu_control"]["tag"], "DIV")
            self.assertTrue(result["menu_control"]["signals"]["hasHandler"])
            self.assertEqual(result["status"], "completed")
            self.assertIsNotNone(result["expanded_state"])
            self.assertIn("mobile_navigation_expanded.png",
                          {item["file"] for item in result["screenshots"]})
            self.assertTrue(result["diagnostic_only"])
            self.assertFalse(result["score_aggregation_inclusion"])

    async def test_discovers_legacy_anchor_disclosure_without_aria_attributes(self):
        await self.page.set_content("""
        <header><button id="menu-toggle" aria-label="Menu" aria-controls="mobile-menu"
          aria-expanded="false">☰</button></header>
        <nav id="mobile-menu" hidden>
          <a id="legacy-services" href="#services-panel"
             onclick="event.preventDefault(); document.querySelector('#services-panel').hidden = !document.querySelector('#services-panel').hidden">Services</a>
          <div id="services-panel" hidden><a href="#pavers">Pavers</a></div>
        </nav>
        <script>
          const menu=document.querySelector('#mobile-menu');
          document.querySelector('#menu-toggle').addEventListener('click',()=>{
            menu.hidden=!menu.hidden;
            document.querySelector('#menu-toggle').setAttribute('aria-expanded',String(!menu.hidden));
          });
        </script>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result=await capture_mobile_navigation_interaction(self.page,Path(tmp))
        self.assertTrue(any(x.get("label")=="Services" and x.get("status")=="expanded"
                            for x in result["submenu_states"]))
        self.assertTrue(result["diagnostic_only"])
        self.assertFalse(result["score_aggregation_inclusion"])

    async def test_ambiguous_icon_only_noop_is_inconclusive_not_negative(self):
        await self.page.set_content("""
        <header><div id="decorative-icon" style="cursor:pointer;width:48px;height:48px">
          <svg width="24" height="24" viewBox="0 0 24 24"><path d="M2 5h20M2 12h20M2 19h20"/></svg>
        </div></header>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result = await capture_mobile_navigation_interaction(self.page, Path(tmp))
            self.assertEqual(result["status"], "toggle_state_unverified")
            self.assertTrue(result["outcomes"]["inconclusive"])
            self.assertFalse(result["outcomes"]["negative"])


    async def test_collapsing_disclosure_is_not_reported_as_expanded(self):
        await self.page.set_content("""
        <header><button id="menu-toggle" aria-label="Menu" aria-controls="mobile-menu"
          aria-expanded="false">☰</button></header>
        <nav id="mobile-menu" hidden>
          <a href="#home">Home</a>
          <button id="services-toggle" aria-controls="services-panel">Services</button>
          <div id="services-panel"><a href="#detail">Detail</a></div>
        </nav>
        <script>
          const menu=document.querySelector('#mobile-menu');
          document.querySelector('#menu-toggle').addEventListener('click',()=>{
            menu.hidden=!menu.hidden;
            document.querySelector('#menu-toggle').setAttribute('aria-expanded',String(!menu.hidden));
          });
          document.querySelector('#services-toggle').addEventListener('click',()=>{
            document.querySelector('#services-panel').hidden=true;
          });
        </script>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result=await capture_mobile_navigation_interaction(self.page,Path(tmp))
        self.assertFalse(any(x.get("label")=="Services" and x.get("status")=="expanded"
                             for x in result["submenu_states"]))
        self.assertTrue(any(x.get("label")=="Services" and x.get("status")=="inconclusive"
                            for x in result["submenu_states"]))
        self.assertTrue(any(x["code"]=="submenu_expansion_not_verified"
                            for x in result["outcomes"]["inconclusive"]))
        self.assertFalse(result["outcomes"]["negative"])

    async def test_back_control_is_not_treated_as_a_submenu_disclosure(self):
        await self.page.set_content("""
        <header><button id="menu-toggle" aria-label="Menu" aria-controls="mobile-menu"
          aria-expanded="false">☰</button></header>
        <nav id="mobile-menu" hidden>
          <button id="back-control" aria-controls="mobile-menu" aria-expanded="false">Back</button>
          <a href="#home">Home</a>
        </nav>
        <script>
          const menu=document.querySelector('#mobile-menu');
          document.querySelector('#menu-toggle').addEventListener('click',()=>{
            menu.hidden=!menu.hidden;
            document.querySelector('#menu-toggle').setAttribute('aria-expanded',String(!menu.hidden));
          });
          document.querySelector('#back-control').addEventListener('click',()=>{
            menu.hidden=true;
          });
        </script>
        """)
        with tempfile.TemporaryDirectory() as tmp:
            result=await capture_mobile_navigation_interaction(self.page,Path(tmp))
        self.assertFalse(any(x.get("label","").lower()=="back" for x in result["submenu_states"]))
        self.assertFalse(any(x.get("label","").lower()=="menu" for x in result["submenu_states"]))
        self.assertTrue(result["diagnostic_only"])
        self.assertFalse(result["outcomes"]["negative"])


if __name__ == "__main__":
    unittest.main()
