import unittest

from design_freshness_evidence import DIMENSIONS, collect_design_freshness_evidence


def sample_snapshot(width=1440, document_width=1440):
    return {
        "viewport": {"width": width, "height": 900},
        "document": {"width": document_width, "height": 2400},
        "headings": [
            {"tag": "H1", "fontFamily": "Inter, sans-serif", "fontSize": "42px"},
            {"tag": "H2", "fontFamily": "Inter, sans-serif", "fontSize": "30px"},
            {"tag": "H3", "fontFamily": "Inter, sans-serif", "fontSize": "24px"},
        ],
        "text_blocks": [
            {"tag": "P", "fontFamily": "Inter, sans-serif", "fontSize": "16px",
             "lineHeight": "25px", "contrastRatio": 7.1}
            for _ in range(8)
        ],
        "navs": [{"links": [
            {"tag": "A", "background": "rgb(20, 20, 20)", "border": "0px",
             "borderRadius": "6px", "boxShadow": "none", "padding": "10px 16px"}
            for _ in range(4)
        ]}],
        "links": [
            {"tag": "BUTTON", "background": "rgb(20, 20, 20)", "border": "0px",
             "borderRadius": "6px", "boxShadow": "none", "padding": "10px 16px"}
            for _ in range(4)
        ],
        "sections": [{"box": {"width": 1100}} for _ in range(4)],
        "images": [{"rendered": {"width": 600, "height": 300}}],
    }


class DesignFreshnessEvidenceTests(unittest.TestCase):
    def test_collects_six_dimensions_without_assigning_a_score(self):
        result = collect_design_freshness_evidence(
            {"desktop": sample_snapshot(), "mobile": sample_snapshot(390, 390)},
            {"views": [{"name": "desktop_top"}, {"name": "mobile_top"}]},
        )
        self.assertEqual(result["dimension_count"], 6)
        self.assertEqual(set(result["dimensions"]), set(DIMENSIONS))
        self.assertEqual(result["assessment"], "not_scored")
        self.assertEqual(result["calibration"]["status"], "not_calibrated")
        self.assertGreaterEqual(result["dimensions_with_evidence"], 5)
        hierarchy = result["dimensions"]["visual_hierarchy_composition"]
        self.assertEqual(hierarchy["status"], "evidence_available")
        self.assertIn("heading_body_font_size_ratio",
                      hierarchy["observations"][0]["measurements"])
        inventory = result["dimensions"]["contemporary_presentation_patterns"]["observations"][0]["measurements"]
        self.assertIn("semantic_sections", inventory)
        self.assertIn("content_region_proxies", inventory)

    def test_reports_mobile_overflow_as_geometry_not_design_age(self):
        result = collect_design_freshness_evidence(
            {"mobile": sample_snapshot(390, 430)}
        )
        geometry = result["by_viewport"]["mobile"]
        self.assertEqual(geometry["horizontal_overflow_px"], 40)
        evidence = result["dimensions"]["layout_conventions"]["observations"][0]["evidence"]
        self.assertIn("40px", evidence)
        self.assertEqual(result["assessment"], "not_scored")

    def test_missing_dom_evidence_stays_insufficient(self):
        result = collect_design_freshness_evidence({})
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["dimensions_with_evidence"], 0)
        self.assertTrue(all(value["status"] == "insufficient_evidence"
                            for value in result["dimensions"].values()))


if __name__ == "__main__":
    unittest.main()
