import unittest
from unittest.mock import patch
from tools.fetch_source_facts import PageParser, fetch_source_facts, same_site
from tools.image_inventory import inventory_from_facts, parse_srcset

class ExtractorTests(unittest.TestCase):
    def test_parser_extracts_contact_forms_and_assets(self):
        p=PageParser("https://example.com/")
        p.feed('<title>Garage Doors</title><h1>Garage Doors</h1><a href="tel:3178675309">Call</a><p>info@garage-example.com</p><address>Fishers, IN</address><form><input name="email" required></form><img data-src="/hero.jpg" alt="Garage door"><picture><source srcset="/a.webp 1x, /b.webp 2x"></picture><div style="background-image:url(/bg.jpg)"></div>')
        self.assertEqual(p.headings[0]["text"],"Garage Doors")
        self.assertIn("3178675309",p.contact["phones"])
        self.assertIn("info@garage-example.com",p.contact["emails"])
        self.assertIn("info@garage-example.com",p.contact["emails"])
        self.assertEqual(len(p.forms),1)
        self.assertGreaterEqual(len(p.images),3)
        self.assertEqual(p.images[0]["url"],"https://example.com/hero.jpg")
    def test_bounded_same_site_crawl_and_prioritization(self):
        first={"url":"https://example.com/","final_url":"https://example.com/","status":"ok","links":["https://example.com/contact","https://example.com/about","https://other.com/"],"facts":[],"contact":{},"forms":[],"source_assets":[]}
        second={"url":"https://example.com/about","final_url":"https://example.com/about","status":"ok","links":[],"facts":[],"contact":{},"forms":[],"source_assets":[]}
        with patch("tools.fetch_source_facts.extract_page",side_effect=[first,second]) as mocked:
            result=fetch_source_facts("https://example.com",max_pages=2)
        self.assertEqual(mocked.call_count,2)
        self.assertEqual(result["pages_reviewed"][1]["url"],"https://example.com/about")
        self.assertTrue(same_site("https://www.example.com","https://example.com/about"))
    def test_image_inventory_deduplicates_and_expands_srcset(self):
        facts={"source_url":"https://example.com","page_records":[{"url":"https://example.com","source_assets":[{"kind":"img","url":"https://example.com/a.jpg","srcset":"/a-small.jpg 480w, /a-large.jpg 1200w","alt":"front door","discovery":"img"}]}]}
        result=inventory_from_facts(facts)
        self.assertEqual(result["asset_count"],3)
        self.assertEqual(parse_srcset("x.jpg 1x")[0]["descriptor"],"1x")
    def test_page_parser_collects_external_stylesheet_and_lazy_background(self):
        p=PageParser("https://example.com/")
        p.feed('<link rel="stylesheet" href="/site.css"><div data-bg="/lazy.jpg"></div>')
        self.assertEqual(p.stylesheets,["https://example.com/site.css"])
        self.assertEqual(p.images[0]["url"],"https://example.com/lazy.jpg")

if __name__=="__main__":unittest.main()
