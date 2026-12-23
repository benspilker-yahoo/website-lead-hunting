import unittest
from unittest.mock import patch
from email.message import Message
from tools.fetch_source_facts import PageParser, extract_page, valid_email, valid_phone
from tools.image_inventory import inventory_from_facts

class RefinedExtractorTests(unittest.TestCase):
    def test_excludes_nonvisible_payload_and_keeps_jsonld_separate(self):
        p=PageParser("https://example.com/")
        p.feed("""<h1>Visible heading</h1><p>Visible body</p>
        <script>fake@example.com 317-867-5309</script><style>Monday 9am</style>
        <div hidden>Hidden text</div><div style="display:none">Invisible</div>
        <template>Template text</template>
        <script type="application/ld+json">{"@type":"LocalBusiness","name":"Business"}</script>
        <img src="/hero.jpg" alt="Hero">""")
        visible=" ".join(p.text)
        self.assertIn("Visible body",visible)
        for term in ("fake@example.com","317-867-5309","Monday 9am","Hidden text","Invisible","Template text"):
            self.assertNotIn(term,visible)
        self.assertEqual(p.jsonld[0]["name"],"Business")
        self.assertEqual(p.images[0]["url"],"https://example.com/hero.jpg")
    def test_contact_candidates_are_validated(self):
        self.assertEqual(valid_email("Sales@Business.com"),"sales@business.com")
        self.assertIsNone(valid_email("user@domain.com"))
        self.assertIsNone(valid_email("fake@sentry.wixpress.com"))
        self.assertEqual(valid_phone("(317) 867-5309"),"3178675309")
        self.assertIsNone(valid_phone("(317) 555-6789"))
        self.assertIsNone(valid_phone("1234567890"))
    def test_offdomain_redirect_is_rejected(self):
        headers=Message();headers["Content-Type"]="text/html; charset=utf-8"
        with patch("tools.fetch_source_facts.fetch_bytes",return_value=("https://other.example/",headers,b"<h1>Wrong</h1>")):
            result=extract_page("https://example.com/",expected_site="https://example.com/")
        self.assertEqual(result["status"],"off_domain_redirect_rejected")
        self.assertTrue(result["redirect_rejected"])
    def test_metadata_and_images_remain_separate_from_text_filter(self):
        p=PageParser("https://example.com/")
        p.feed('<meta property="og:title" content="Business title"><p>Call (317) 867-5309</p><img src="/one.jpg">')
        self.assertEqual(p.meta[0]["content"],"Business title")
        self.assertEqual(p.images[0]["url"],"https://example.com/one.jpg")
        self.assertNotIn("Business title", " ".join(p.text))
        inv=inventory_from_facts({"source_url":"https://example.com/","page_records":[{"url":"https://example.com/","source_assets":p.images}]})
        self.assertEqual(inv["asset_count"],1)

if __name__=="__main__":unittest.main()
