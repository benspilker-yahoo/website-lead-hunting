import unittest
from image_region_mapping import map_image_regions

class ImageRegionMappingTests(unittest.TestCase):
    def fixture(self):
        captures = {"views": [
            {"view":"desktop_top","file":"desktop_top.jpg","scroll_y_px":0,"viewport":{"width":1440,"height":900}},
            {"view":"desktop_mid","file":"desktop_mid.jpg","scroll_y_px":800,"viewport":{"width":1440,"height":900}},
            {"view":"mobile_top","file":"mobile_top.jpg","scroll_y_px":0,"viewport":{"width":390,"height":844}},
        ]}
        dom = {"desktop":{"images":[
            {"src":"hero.jpg","rendered":{"x":20,"y":850,"width":600,"height":300},"naturalWidth":1200,"naturalHeight":600},
            {"src":"lower.jpg","rendered":{"x":40,"y":1500,"width":400,"height":250},"naturalWidth":800,"naturalHeight":500},
        ]},"mobile":{"images":[
            {"src":"hero.jpg","rendered":{"x":10,"y":100,"width":300,"height":150},"naturalWidth":1200,"naturalHeight":600},
        ]}}
        return captures, dom

    def test_document_coordinates_are_offset_by_capture_scroll(self):
        captures, dom = self.fixture()
        records, _ = map_image_regions(captures, dom)
        desktop_lower = next(r for r in records if r["viewport"]=="desktop" and r["image_index"]==1)
        self.assertEqual(desktop_lower["view"], "desktop_mid")
        self.assertEqual(desktop_lower["visible_crop_px"]["y"], 700)

    def test_mobile_layout_css_geometry_is_scaled_to_physical_capture(self):
        captures = {"views": [
            {"view":"mobile_top","file":"mobile_top.jpg","scroll_y_px":0,
             "viewport":{"width":390,"height":844}},
        ]}
        dom = {"mobile":{
            "viewport":{"width":390,"height":844},
            "layout_viewport":{"width":1160,"height":2511},
            "images":[{"src":"hero.jpg","rendered":{"x":0,"y":53,"width":1160,"height":797}}],
        }}
        records, _ = map_image_regions(captures, dom)
        hero = records[0]
        self.assertEqual(hero["visible_crop_px"], {"x":0,"y":18,"width":390,"height":268})
        self.assertEqual(hero["rendered_box_layout_css_px"],
                         {"x":0,"y":53,"width":1160,"height":797})
        self.assertAlmostEqual(hero["visible_coverage_ratio"], 1.0, places=3)

    def test_repeated_image_across_viewports_is_not_double_counted_within_viewport(self):
        captures, dom = self.fixture()
        records, diagnostics = map_image_regions(captures, dom)
        desktop_hero = [r for r in records if r["viewport"]=="desktop" and r["image_index"]==0]
        self.assertEqual(len(desktop_hero), 1)
        self.assertEqual(diagnostics["deduplicated_reappearances"], 1)

    def test_same_asset_in_desktop_and_mobile_is_kept_as_distinct_rendering(self):
        captures, dom = self.fixture()
        records, _ = map_image_regions(captures, dom)
        hero = [r for r in records if r["image"]["src"]=="hero.jpg"]
        self.assertEqual({r["viewport"] for r in hero}, {"desktop","mobile"})

    def test_decorative_logo_and_utility_icons_are_excluded(self):
        captures, dom = self.fixture()
        dom["desktop"]["images"].extend([
            {"src":"logo.jpg","alt":"navbar logo","rendered":{"x":10,"y":10,"width":100,"height":100}},
            {"src":"https://site.test/accessibility_icon.png","alt":"","rendered":{"x":0,"y":300,"width":42,"height":60}},
        ])
        records, _ = map_image_regions(captures, dom)
        sources = {r["image"].get("src") for r in records}
        self.assertNotIn("logo.jpg", sources)
        self.assertFalse(any("accessibility" in str(src) for src in sources))

    def test_visible_coverage_ratio_is_reported(self):
        captures, dom = self.fixture()
        records, _ = map_image_regions(captures, dom)
        hero = next(r for r in records if r["viewport"]=="desktop" and r["image_index"]==0)
        self.assertGreaterEqual(hero["visible_coverage_ratio"], 0.0)
        self.assertLessEqual(hero["visible_coverage_ratio"], 1.0)

if __name__ == "__main__":
    unittest.main()
