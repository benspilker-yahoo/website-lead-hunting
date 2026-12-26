from playwright.sync_api import sync_playwright

from nim_text_evidence_adapter import _dom_snapshot


def test_dom_snapshot_script_compiles_and_captures_gradient_navigation():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.set_content("""
              <html><head><meta name="viewport" content="width=device-width, initial-scale=1">
              <style>
                nav a { display:inline-block; padding:12px 18px;
                  background-image:linear-gradient(#fff,#ddd); }
              </style></head><body>
                <header><nav><a href="/">Home</a><a href="/services">Services</a></nav></header>
                <main><h1>Fixture</h1><p>Visible content for the DOM snapshot.</p></main>
              </body></html>
            """)
            snapshot = _dom_snapshot(page, {"width": 1440, "height": 1000})
            assert snapshot["viewport"]["width"] == 1440
            assert snapshot["navs"]
            assert snapshot["navs"][0]["links"]
        finally:
            browser.close()
