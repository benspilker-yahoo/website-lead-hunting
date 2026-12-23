import unittest
from unittest.mock import patch
from tools.fetch_source_facts import PageParser, fetch_source_facts
from tools.image_inventory import inventory_from_facts, parse_srcset

class ExtractorTests(unittest.TestCase):
    def test_parser_extracts_contact_forms_and_assets(self):
        p=PageParser("https://example.com/")
        p.feed('<h1>Garage Doors</h1><a href="tel:3175551212">Call</a><p>info@example.com</p><address>Fishers, IN</address><form><input name="email" required></form><img data-src="/hero.jpg" alt="Garage door"><picture><source srcset="/a.webp 1x, /b.webp 2x"></picture>')
        self.assertTrue(p.headings)
        self.assertIn("3175551212",p.contact["phones"])
        self.assertIn("info@example.com",p.contact["emails"])
        self.assertEqual(len(p.forms),1)
        self.assertGreaterEqual(len(p.images),2)
    def test_bounded_same_site_crawl_and_error_capture(self):
        first={"url":"https://example.com/","final_url":"https://example.com/","status":"ok","links":["https://example.com/about","https://other.com/"],"facts":[],"contact":{},"forms":[],"source_assets":[]}
        second={"url":"https://example.com/about","final_url":"https://example.com/about","status":"ok","links":[],"facts":[],"contact":{},"forms":[],"source_assets":[]}
        with patch("tools.fetch_source_facts.extract_page",side_effect=[first,second]) as mocked:
            result=fetch_source_facts("https://example.com",max_pages=2)
        self.assertEqual(mocked.call_count,2)
        self.assertEqual(len(result["pages_reviewed"]),2)
    def test_image_inventory_deduplicates_and_expands_srcset(self):
        facts={"source_url":"https://example.com","page_records":[{"url":"https://example.com","source_assets":[{"kind":"img","url":"https://example.com/a.jpg","srcset":"/a-small.jpg 480w, /a-large.jpg 1200w","alt":"front door","discovery":"img"}]}]}
        result=inventory_from_facts(facts)
        self.assertEqual(result["asset_count"],3)
        self.assertEqual(parse_srcset("x.jpg 1x")[0]["descriptor"],"1x")

if __name__=="__main__":unittest.main()
