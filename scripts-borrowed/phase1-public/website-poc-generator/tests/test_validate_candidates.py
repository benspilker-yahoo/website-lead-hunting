from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validate_candidates import check, validate_candidate_image_set  # noqa: E402


BASE = '''<!doctype html><html lang="en"><head><title>Demo</title>
<meta name="viewport" content="width=device-width"><style>:focus-visible { outline: 2px solid; }</style></head>
<body><main><h1>Demo</h1><section id="contact"><h2>Contact</h2>
<label for="email">Email</label><input id="email" type="email"></section></main></body></html>'''

MENU = '''<header><button type="button" class="menu-toggle" aria-controls="mobile-nav"
aria-expanded="false" aria-label="Open navigation"><span aria-hidden="true"></span>
<span aria-hidden="true"></span><span aria-hidden="true"></span></button>
<nav id="mobile-nav" hidden></nav></header>'''


class ContactSendButtonTests(unittest.TestCase):
    def validate(self, html: str) -> list[str]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.html"
            path.write_text(html, encoding="utf-8")
            return check(path)

    def test_source_derived_contact_fields_require_send_button(self) -> None:
        issues = self.validate(BASE)
        self.assertTrue(any("no-op CTA" in issue for issue in issues), issues)

    def test_named_enabled_type_button_passes_cta_check(self) -> None:
        html = BASE.replace(
            "</section>",
            '<p>Preview only: nothing is sent or stored.</p>'
            '<button type="button">Send inquiry</button></section>',
        )
        issues = self.validate(html)
        self.assertFalse(any("no-op CTA" in issue for issue in issues), issues)

    def test_source_derived_contact_fields_require_no_send_disclosure(self) -> None:
        html = BASE.replace(
            "</section>",
            '<button type="button">Send inquiry</button></section>',
        )
        issues = self.validate(html)
        self.assertTrue(any("disclosure" in issue for issue in issues), issues)

    def test_disabled_button_fails_cta_check(self) -> None:
        html = BASE.replace(
            "</section>", '<button type="button" disabled>Send</button></section>'
        )
        issues = self.validate(html)
        self.assertTrue(any("no-op CTA" in issue for issue in issues), issues)

    def test_submit_default_does_not_count_as_safe_demo_button(self) -> None:
        html = BASE.replace("</section>", "<button>Send</button></section>")
        issues = self.validate(html)
        self.assertTrue(any("no-op CTA" in issue for issue in issues), issues)

    def test_accessible_name_without_visible_send_text_is_not_a_visible_cta(self) -> None:
        html = BASE.replace(
            "</section>",
            '<button type="button" aria-label="Send inquiry"><span aria-hidden="true">✉</span></button></section>',
        )
        issues = self.validate(html)
        self.assertTrue(any("no-op CTA" in issue for issue in issues), issues)

    def test_non_contact_page_does_not_require_form_button(self) -> None:
        html = BASE.replace(
            '<section id="contact"><h2>Contact</h2>',
            '<section id="services"><h2>Services</h2>',
        )
        issues = self.validate(html)
        self.assertFalse(any("no-op CTA" in issue for issue in issues), issues)

    def test_file_upload_control_is_always_rejected(self) -> None:
        html = BASE.replace(
            '</section>', '<input type="file" name="project-photo"></section>'
        )
        issues = self.validate(html)
        self.assertTrue(any("File upload options and controls are prohibited" in issue for issue in issues), issues)

    def test_upload_label_without_file_input_is_rejected(self) -> None:
        html = BASE.replace(
            '</section>', '<label for="project-photo">Upload project photos</label></section>'
        )
        issues = self.validate(html)
        self.assertTrue(any("upload options and controls are prohibited" in issue for issue in issues), issues)

    def test_upload_button_without_file_input_is_rejected(self) -> None:
        html = BASE.replace('</section>', '<button type="button">Attach a photo</button></section>')
        issues = self.validate(html)
        self.assertTrue(any("upload options and controls are prohibited" in issue for issue in issues), issues)

    def test_source_form_without_upload_ui_keeps_other_fields_valid(self) -> None:
        html = BASE.replace(
            '</section>', '<label for="phone">Phone</label><input id="phone" type="tel"></section>'
        )
        issues = self.validate(html)
        self.assertFalse(any("upload options and controls are prohibited" in issue for issue in issues), issues)

    def test_mobile_menu_matches_browser_runner_selector(self) -> None:
        html = BASE.replace("<body>", f"<body>{MENU}")
        issues = self.validate(html)
        self.assertFalse(any("Mobile menu must use" in issue for issue in issues), issues)

    def test_mobile_menu_with_two_bars_is_allowed(self) -> None:
        two_bars = MENU.replace('<span aria-hidden="true"></span>', '', 1)
        html = BASE.replace("<body>", f"<body>{two_bars}")
        issues = self.validate(html)
        self.assertFalse(any("Collapsed mobile navigation" in issue for issue in issues), issues)

    def test_mobile_menu_does_not_require_aria_hidden_spans(self) -> None:
        unlabeled_bars = MENU.replace(' aria-hidden="true"', '')
        html = BASE.replace("<body>", f"<body>{unlabeled_bars}")
        issues = self.validate(html)
        self.assertFalse(any("Collapsed mobile navigation" in issue for issue in issues), issues)


class CandidateImageSetTests(unittest.TestCase):
    def make_candidate(self, directory: Path, filename: str, ids: list[str], hero: str) -> Path:
        import json
        entries = []
        elements = []
        for image_id in ids:
            url = f"https://images.pexels.com/photos/{image_id}/photo.jpg?auto=compress&w=1400"
            entries.append({
                "image_id": image_id, "url": url, "section": "hero" if image_id == hero else "gallery",
                "source_type": "pexels", "source_page": "https://www.pexels.com/",
                "photo_page": f"https://www.pexels.com/photo/{image_id}/",
                "creator": "Photographer credited on photo page", "terms_url": "https://www.pexels.com/license/",
                "license_summary": "Commercial-use terms reviewed", "rights_basis": "Pexels license reviewed",
                "attribution_required": False, "alt": "Relevant business-category photograph"
            })
            role = ' data-image-role="hero"' if image_id == hero else ""
            elements.append(f'<img data-image-id="{image_id}"{role} src="{url}" alt="Relevant photograph">')
        ledger = json.dumps({"version": 1, "images": entries}, separators=(",", ":"))
        path = directory / filename
        path.write_text(
            f'<!doctype html><!-- IMAGE-ASSET-LEDGER: {ledger} --><html><head></head><body>{"".join(elements)}</body></html>',
            encoding="utf-8"
        )
        return path

    def test_two_candidates_pass_with_three_exclusive_images_and_unique_heroes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self.make_candidate(root, "candidate-forty.html", ["a1", "a2", "a3", "s1", "s2", "s3"], "a1")
            second = self.make_candidate(root, "candidate-story.html", ["b1", "b2", "b3", "s1", "s2", "s3"], "b1")
            self.assertEqual(validate_candidate_image_set([first, second]), [])

    def test_duplicate_hero_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self.make_candidate(root, "candidate-forty.html", ["a1", "a2", "a3", "s1", "s2", "s3"], "a1")
            second = self.make_candidate(root, "candidate-story.html", ["a1", "b2", "b3", "s1", "s2", "s3"], "a1")
            self.assertTrue(any("different hero" in issue for issue in validate_candidate_image_set([first, second])))

    def test_fewer_than_three_exclusive_photos_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self.make_candidate(root, "candidate-forty.html", ["a1", "a2", "a3", "s1", "s2", "s3"], "a1")
            second = self.make_candidate(root, "candidate-story.html", ["a1", "a2", "a3", "s1", "s2", "b1"], "b1")
            self.assertTrue(any("candidate-exclusive" in issue for issue in validate_candidate_image_set([first, second])))

    def test_missing_image_ledger_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "candidate-forty.html"
            second = root / "candidate-story.html"
            first.write_text("<html><body></body></html>", encoding="utf-8")
            second.write_text("<html><body></body></html>", encoding="utf-8")
            self.assertTrue(any("missing valid" in issue for issue in validate_candidate_image_set([first, second])))


if __name__ == "__main__":
    unittest.main()
