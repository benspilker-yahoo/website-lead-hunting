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
          <div id="services-menu" hidden><a href="#pavers">Pavers</a><a href="#walls">Walls</a></div>
        </nav>
        <script>
          const menu=document.querySelector('#mobile-menu'), toggle=document.querySelector('#menu-toggle');
          toggle.addEventListener('click',()=>{menu.hidden=!menu.hidden;toggle.setAttribute('aria-expanded',String(!menu.hidden));});
          const services=document.querySelector('#services-menu'), st=document.querySelector('#services-toggle');
          st.addEventListener('click',()=>{services.hidden=!services.hidden;st.setAttribute('aria-expanded',String(!services.hidden));});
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
            self.assertEqual(result["navigation_depth"], 1)
            self.assertEqual(result["close_behavior"]["status"], "dismissed")
            self.assertTrue(result["diagnostic_only"])
            self.assertFalse(result["provider_prompt_inclusion"])
            self.assertFalse(result["score_aggregation_inclusion"])

    async def test_missing_toggle_is_inconclusive_not_a_defect(self):
        await self.page.set_content("<nav><a href='#home'>Home</a></nav>")
        with tempfile.TemporaryDirectory() as tmp:
            result = await capture_mobile_navigation_interaction(self.page, Path(tmp))
            self.assertEqual(result["status"], "no_toggle_detected")
            self.assertTrue(result["outcomes"]["inconclusive"])
            self.assertFalse(result["outcomes"]["negative"])
            self.assertTrue((Path(tmp) / "mobile_navigation_collapsed.png").is_file())


if __name__ == "__main__":
    unittest.main()
