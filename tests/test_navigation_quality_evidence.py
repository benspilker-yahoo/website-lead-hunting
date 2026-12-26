import unittest
from pathlib import Path
from navigation_quality_evidence import collect_navigation_quality_evidence

class NavigationQualityEvidenceTests(unittest.TestCase):
    def test_detects_nested_mobile_menu_depth_without_scoring_it(self):
        dom={"mobile":{"viewport":{"width":390,"height":844},"navigation_inventory":[{
            "tag":"NAV","visible":True,"bounds":{"x":0,"y":0,"width":390,"height":720},
            "items":[
                {"text":"Services","menu_depth":1,"visible":True},
                {"text":"Pavers","menu_depth":2,"visible":True},
                {"text":"Retaining walls","menu_depth":2,"visible":True},
                {"text":"Outdoor kitchens","menu_depth":2,"visible":True}],
            "disclosure_controls":[{"text":"Services","aria_expanded":"true"}],
            "style_signals":{"gradient_item_count":8,"full_width_item_count":4}}]}}
        result=collect_navigation_quality_evidence(dom,{})
        mobile=result["by_viewport"]["mobile"]
        self.assertEqual(mobile["has_nested_submenus"],"yes")
        self.assertEqual(mobile["max_menu_depth"],2)
        self.assertEqual(mobile["nested_menu_item_count"],3)
        self.assertEqual(mobile["disclosure_control_count"],1)
        self.assertEqual(result["assessment_scope"],"diagnostic_only_not_a_new_scored_factor")
        self.assertIn("5-point additional deduction target",result["scoring_policy"])
        self.assertIn("proposed calibration guidance only",result["scoring_policy"])
        self.assertIn("until the pinned v25 scorer is explicitly updated and tested",result["scoring_policy"])

    def test_flat_menu_is_not_automatically_flagged_as_nested_or_dated(self):
        dom={"mobile":{"viewport":{"width":390,"height":844},"navigation_inventory":[{
            "tag":"NAV","visible":True,"bounds":{"x":0,"y":0,"width":390,"height":240},
            "items":[{"text":"Home","menu_depth":1,"visible":True},
                     {"text":"Services","menu_depth":1,"visible":True}],
            "disclosure_controls":[],"style_signals":{}}]}}
        result=collect_navigation_quality_evidence(dom,{})
        self.assertEqual(result["mobile_nested_navigation"]["state"],"no")
        self.assertEqual(result["by_viewport"]["mobile"]["dated_style_candidates"],[])


    def test_collector_is_wired_into_reusable_nim_packet_without_scoring_changes(self):
        root=Path(__file__).resolve().parents[1]
        adapter=(root/"tools"/"nim_text_evidence_adapter.py").read_text(encoding="utf-8")
        runner=(root/"tools"/"run_website_ocr_assessment.py").read_text(encoding="utf-8")
        workflow=(root/".github"/"workflows"/"website-ocr-assessment.yml").read_text(encoding="utf-8")
        self.assertIn("navigation_inventory:navigationInventory",adapter)
        self.assertIn("collect_navigation_quality_evidence(dom, per_view)",adapter)
        self.assertIn('"navigation_quality_evidence": packet.get("navigation_quality_evidence") or {}',adapter)
        self.assertIn("NAVIGATION QUALITY DIAGNOSTIC",adapter)
        self.assertIn('"navigation_quality_evidence":navigation_quality_evidence',runner)
        self.assertIn('"navigation_assessment_scope":"diagnostic_only_not_a_new_scored_factor"',runner)
        self.assertIn("tools/navigation_quality_evidence.py",workflow)
        self.assertIn("tests/test_navigation_quality_evidence.py",workflow)

    def test_header_ocr_is_attached_as_supporting_evidence(self):
        views={"mobile_top":{"regional_crops":[{
            "crop_id":"header_navigation","parent_view":"mobile_top",
            "ocr_text":"MENU HOME ABOUT SERVICES","ocr_word_count":4,
            "ocr_mean_confidence":91.5,"bounds_px":[0,0,390,200]}]}}
        result=collect_navigation_quality_evidence({},views)
        ocr=result["ocr_crosscheck"]["mobile_header_navigation"]
        self.assertEqual(ocr["status"],"observed")
        self.assertIn("SERVICES",ocr["text"])
        self.assertEqual(ocr["mean_confidence"],91.5)

if __name__=="__main__":
    unittest.main()
