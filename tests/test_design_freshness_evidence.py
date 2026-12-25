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


    def test_scaled_desktop_layout_is_not_misreported_as_responsive_mobile(self):
        mobile = sample_snapshot(1160, 1160)
        mobile["capture_viewport"] = {"width": 390, "height": 844}
        mobile["layout_viewport"] = {"width": 1160, "height": 2511}
        mobile["visual_viewport"] = {"width": 390, "height": 844, "scale": 0.3362}
        mobile["headings"][0]["fontSize"] = "37px"
        mobile["text_blocks"] = [
            {"tag": "P", "fontFamily": "Arial", "fontSize": "16px",
             "lineHeight": "26px", "contrastRatio": 5.0}
            for _ in range(8)
        ]
        result = collect_design_freshness_evidence({"mobile": mobile})
        geometry = result["by_viewport"]["mobile"]
        self.assertEqual(geometry["viewport_width"], 390)
        self.assertEqual(geometry["layout_viewport_width"], 1160)
        self.assertTrue(geometry["desktop_width_scaled_to_mobile"])
        self.assertEqual(geometry["horizontal_overflow_px"], 0)
        self.assertAlmostEqual(geometry["effective_font_size_median_px"], 5.38, places=2)
        findings = result["dimensions"]["layout_conventions"]["observations"]
        scaled = next(item for item in findings
                      if item["finding"] == "desktop_layout_scaled_to_physical_mobile_viewport")
        self.assertIn("1160px", scaled["evidence"])
        self.assertIn("390px", scaled["evidence"])

    def test_profiles_six_design_dimensions_with_measured_css_details(self):
        desktop = sample_snapshot()
        desktop["headings"][0].update({"fontWeight": "700", "letterSpacing": "-1px", "textTransform": "none"})
        desktop["text_blocks"][0].update({"fontWeight": "400", "letterSpacing": "0px"})
        desktop["sections"][0]["computedStyle"] = {
            "display": "grid", "gap": "24px", "padding": "32px",
            "backgroundImage": "linear-gradient(rgb(0,0,0), rgb(255,255,255))",
            "borderRadius": "12px", "boxShadow": "0px 2px 8px rgba(0,0,0,.1)"
        }
        desktop["links"][0]["computedStyle"] = {
            "display": "flex", "position": "static", "padding": "12px 18px",
            "borderRadius": "8px", "backgroundColor": "rgb(20,20,20)"
        }
        result = collect_design_freshness_evidence({"desktop": desktop})
        profile = result["by_viewport"]["desktop"]["measured_style_profile"]
        self.assertEqual(profile["layout_technique_counts"]["css_grid_elements"], 1)
        self.assertEqual(profile["layout_technique_counts"]["flex_elements"], 1)
        self.assertEqual(profile["background_treatment_counts"]["gradient_backgrounds"], 1)
        self.assertGreater(profile["spacing_value_sample_count"], 0)
        self.assertIn("fontWeight", profile["groups"]["headings"])
        self.assertIn("borderRadius", profile["groups"]["sections"])
        self.assertIn("interpretation_guard", profile)

    def test_style_inventory_is_descriptive_not_a_freshness_verdict(self):
        result = collect_design_freshness_evidence(
            {"desktop": sample_snapshot(), "mobile": sample_snapshot(390, 390)}
        )
        self.assertEqual(result["assessment"], "not_scored")
        self.assertEqual(result["calibration"]["status"], "not_calibrated")
        self.assertIn("six independent", result["limits"])

    def test_missing_dom_evidence_stays_insufficient(self):
        result = collect_design_freshness_evidence({})
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["dimensions_with_evidence"], 0)
        self.assertTrue(all(value["status"] == "insufficient_evidence"
                            for value in result["dimensions"].values()))


if __name__ == "__main__":
    unittest.main()
