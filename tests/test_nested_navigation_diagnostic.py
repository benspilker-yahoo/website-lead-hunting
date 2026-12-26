import unittest
from nested_navigation_diagnostic import (
    compare_ocr_dom, classify_observation, reconcile_panel_evidence, validate_viewport, classify_main_menu_attempt, validate_panel_capture_stability, visible_capture_bounds, classify_mobile_layout,
)

class ViewportCompatibilityTests(unittest.TestCase):
    def test_standard_mobile_layout_is_observed(self):
        result=validate_viewport({"width":390,"height":844})
        self.assertTrue(result["matches"])
        self.assertEqual(result["status"],"observed")
    def test_wide_fixed_layout_is_observed_not_rejected(self):
        result=validate_viewport({"width":1160,"height":2511})
        self.assertTrue(result["matches"])
        self.assertEqual(result["status"],"observed")
        self.assertEqual(result["actual_layout"],{"width":1160,"height":2511})
    def test_unavailable_dimensions_are_reported(self):
        result=validate_viewport({"width":0,"height":None})
        self.assertFalse(result["matches"])
        self.assertEqual(result["status"],"unavailable")

class MobileLayoutClassificationTests(unittest.TestCase):
    def test_desktop_horizontal_navigation_is_classified_separately(self):
        result=classify_mobile_layout({"root":"NAV.primary","bounds":{"x":0,"y":0,"width":1100,"height":70},
            "scroll_width":1100,"client_width":1100,"container_overflowing":False,
            "visual_viewport_clipped":True,"clipped_item_count":3,
            "items":[{"rect":{"y":20}},{"rect":{"y":22}},{"rect":{"y":19}}]},
            {"width":390,"height":844})
        self.assertEqual(result["status"],"mobile_layout_not_adapted")
        self.assertFalse(result["container_overflowing"])
        self.assertTrue(result["visual_viewport_clipped"])
        self.assertEqual(result["clipped_item_count"],3)

    def test_container_can_fit_items_while_visual_viewport_clips_them(self):
        result=classify_mobile_layout({"root":"NAV.primary","bounds":{"x":0,"y":0,"width":1100,"height":70},
            "container_overflowing":False,"visual_viewport_clipped":True,"clipped_item_count":4,
            "items":[{"rect":{"y":20}},{"rect":{"y":22}},{"rect":{"y":19}}]},
            {"width":390,"height":844})
        self.assertEqual(result["status"],"mobile_layout_not_adapted")
        self.assertTrue(result["visual_viewport_clipped"])
        self.assertEqual(result["clipped_item_count"],4)

    def test_clipping_inventory_counts_plain_top_level_links_not_only_submenu_candidates(self):
        result=classify_mobile_layout({
            "root":"NAV.primary","bounds":{"x":0,"y":0,"width":1100,"height":70},
            "container_overflowing":False,"visual_viewport_clipped":True,"clipped_item_count":3,
            "top_level_items":[
                {"label":"Home","rect":{"x":10,"y":20,"width":50,"height":30}},
                {"label":"About","rect":{"x":70,"y":20,"width":60,"height":30}},
                {"label":"Services","rect":{"x":140,"y":20,"width":70,"height":30}},
                {"label":"Projects","rect":{"x":900,"y":20,"width":80,"height":30}},
                {"label":"Contact","rect":{"x":1000,"y":20,"width":90,"height":30}}],
            "top_level_item_clipping":[{"label":"Contact","clipped":True}],
            "items":[{"label":"Services","rect":{"y":20}}],
        }, {"width":390,"height":844})
        self.assertEqual(result["status"],"mobile_layout_not_adapted")
        self.assertEqual(result["visible_horizontal_items"],5)
        self.assertEqual(result["submenu_candidate_count"],1)
        self.assertEqual(result["clipped_item_count"],3)
        self.assertEqual(result["top_level_item_clipping"][0]["label"],"Contact")

    def test_no_toggle_without_horizontal_evidence_stays_unverified(self):
        result=classify_mobile_layout({"root":None,"bounds":None,"items":[],"visual_viewport_clipped":False},
            {"width":390,"height":844})
        self.assertEqual(result["status"],"mobile_layout_unverified")

    def test_multiline_navigation_is_not_misclassified_as_desktop_single_row(self):
        result=classify_mobile_layout({"root":"NAV.primary","bounds":{"height":220},
            "items":[{"rect":{"y":10}},{"rect":{"y":100}}]},
            {"width":390,"height":844})
        self.assertEqual(result["status"],"mobile_layout_unverified")


class MainMenuActivationTests(unittest.TestCase):
    def test_aria_expanded_alone_is_not_observable_menu_expansion(self):
        self.assertEqual(classify_main_menu_attempt("u","u",[],[],"true",False)["status"],"not_verified")
    def test_expansion_is_verified_by_visible_controlled_menu_panel(self):
        self.assertEqual(classify_main_menu_attempt("u","u",[],[],None,True)["status"],"opened")
    def test_expansion_is_verified_by_new_navigation_labels(self):
        result=classify_main_menu_attempt("u","u",["Home"],["Home","Services"],None,False)
        self.assertEqual(result["newly_visible_labels"],["Services"])
    def test_url_change_is_rejected(self):
        self.assertEqual(classify_main_menu_attempt("u","v",[],[],"true",True)["status"],"rejected_navigation")
    def test_no_evidence_is_not_verified(self):
        self.assertEqual(classify_main_menu_attempt("u","u",["Home"],["Home"],None,False)["status"],"not_verified")

class NavigationOcrDomComparisonTests(unittest.TestCase):
    def test_matching_labels_are_reported(self):
        result=compare_ocr_dom({"words":[{"text":"Services"},{"text":"About"},{"text":"Us"}]},["Services","About Us"])
        self.assertEqual(result["matching_dom_labels"],["Services","About Us"])
    def test_dom_only_and_ocr_only_are_separated(self):
        result=compare_ocr_dom({"words":[{"text":"Contact"},{"text":"Unexpected"}]},["Services","Contact"])
        self.assertEqual(result["matching_dom_labels"],["Contact"])
        self.assertEqual(result["dom_only_labels"],["Services"])
        self.assertIn("unexpected",result["ocr_only_tokens"])
    def test_empty_evidence_is_inconclusive(self):
        self.assertEqual(compare_ocr_dom({"words":[]},[])["status"],"inconclusive")

class ScreenshotPanelReconciliationTests(unittest.TestCase):
    def test_matching_panel_identity_and_dimensions_reconcile(self):
        result=reconcile_panel_evidence("panel-pavers","panel-pavers",
            {"width":120,"height":80},(120,80),
            {"words":[{"text":"Pavers"},{"text":"Retaining"},{"text":"Walls"},{"text":"Outdoor"},{"text":"Living"}]},["Pavers","Retaining Walls","Outdoor Living"],["Services","About Us"],True)
        self.assertEqual(result["status"],"reconciled")
        self.assertTrue(result["identity_matches"])
        self.assertTrue(result["bounds_match"])

    def test_parent_panel_screenshot_cannot_verify_child_panel_dom(self):
        result=reconcile_panel_evidence("panel-pavers","panel-services",
            {"width":120,"height":80},(120,80),
            {"words":[{"text":"Services"}]},["Pavers","Retaining Walls"],["Services"],True)
        self.assertEqual(result["status"],"inconclusive")
        self.assertFalse(result["identity_matches"])

    def test_screenshot_bounds_must_match_panel(self):
        result=reconcile_panel_evidence("panel-pavers","panel-pavers",
            {"width":120,"height":80},(240,160),
            {"words":[{"text":"Pavers"},{"text":"Retaining"},{"text":"Walls"}]},["Pavers","Retaining Walls"],["Services"],True)
        self.assertEqual(result["status"],"inconclusive")
        self.assertFalse(result["bounds_match"])

    def test_ocr_must_match_at_least_one_dom_label(self):
        result=reconcile_panel_evidence("panel-pavers","panel-pavers",
            {"width":120,"height":80},(120,80),
            {"words":[{"text":"Services"}]},["Pavers"])
        self.assertEqual(result["status"],"inconclusive")

    def test_single_shared_label_is_not_enough(self):
        result=reconcile_panel_evidence("panel-pavers","panel-pavers",{"width":120,"height":80},(120,80),{"words":[{"text":"Pavers"}]},["Pavers","Retaining Walls"],["Services","Pavers"],True)
        self.assertEqual(result["status"],"inconclusive")

    def test_parent_panel_dominance_is_rejected(self):
        result=reconcile_panel_evidence("panel-pavers","panel-pavers",{"width":120,"height":80},(120,80),{"words":[{"text":"Services"},{"text":"About"},{"text":"Us"},{"text":"Pavers"}]},["Pavers","Retaining Walls","Outdoor Living"],["Services","About Us"],True)
        self.assertEqual(result["status"],"inconclusive")
        self.assertTrue(result["parent_panel_dominates"])

    def test_two_distinctive_child_labels_can_reconcile(self):
        result=reconcile_panel_evidence("panel-pavers","panel-pavers",{"width":120,"height":80},(120,80),{"words":[{"text":"Retaining"},{"text":"Walls"},{"text":"Outdoor"},{"text":"Living"}]},["Pavers","Retaining Walls","Outdoor Living"],["Services","About Us"],True)
        self.assertEqual(result["status"],"reconciled")
        self.assertEqual(len(result["distinctive_child_labels"]),2)

    def test_unverified_control_association_is_inconclusive(self):
        result=reconcile_panel_evidence("panel-pavers","panel-pavers",{"width":120,"height":80},(120,80),{"words":[{"text":"Retaining"},{"text":"Walls"},{"text":"Outdoor"},{"text":"Living"}]},["Retaining Walls","Outdoor Living"],["Services"],False)
        self.assertEqual(result["status"],"inconclusive")

    def test_capture_stability_requires_same_visible_child_panel(self):
        panel={"probe":"child-pavers","association_verified":True,"visible":True,
               "bounds":{"x":120,"y":80,"width":180,"height":140}}
        result=validate_panel_capture_stability(panel,dict(panel))
        self.assertTrue(result["stable"])

    def test_capture_that_collapses_to_parent_is_inconclusive(self):
        before={"probe":"child-pavers","association_verified":True,"visible":True,
                "bounds":{"x":120,"y":80,"width":180,"height":140}}
        after={"probe":"parent-services","association_verified":True,"visible":True,
               "bounds":{"x":0,"y":0,"width":300,"height":237}}
        result=validate_panel_capture_stability(before,after)
        self.assertFalse(result["stable"])
        self.assertFalse(result["same_panel_probe"])

    def test_capture_that_hides_child_panel_is_inconclusive(self):
        panel={"probe":"child-pavers","association_verified":True,"visible":True,
               "bounds":{"x":120,"y":80,"width":180,"height":140}}
        result=validate_panel_capture_stability(panel,dict(panel,visible=False))
        self.assertFalse(result["stable"])

    def test_capture_bounds_use_visible_intersection_of_offscreen_panel(self):
        result=visible_capture_bounds({"x":184.5,"y":53,"width":300,"height":237},
                                     {"x":0,"y":0,"width":390,"height":844})
        self.assertEqual(result,{"x":184.5,"y":53.0,"width":205.5,"height":237.0})

    def test_capture_bounds_reject_panel_outside_viewport(self):
        result=visible_capture_bounds({"x":500,"y":53,"width":100,"height":100},
                                     {"x":0,"y":0,"width":390,"height":844})
        self.assertIsNone(result)


class SubmenuEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.before={"related":True,"visible":False,"labels":[]}
        self.after={"related":True,"visible":True,"labels":["Residential","Commercial"],"key":"id:services-panel"}
    def test_destination_url_change_is_rejected(self):
        self.assertEqual(classify_observation("a","b","NAV","NAV",self.before,self.after,set())["status"],"rejected_navigation")
    def test_unrelated_page_content_does_not_count(self):
        self.assertEqual(classify_observation("a","a","NAV","NAV",self.before,{"related":True,"visible":False,"labels":[]},set())["status"],"inconclusive")
    def test_control_must_resolve_to_associated_panel(self):
        self.assertEqual(classify_observation("a","a","NAV","NAV",self.before,dict(self.after,related=False),set())["status"],"inconclusive")
    def test_newly_visible_panel_labels_confirm_expansion(self):
        result=classify_observation("a","a","NAV","NAV",self.before,self.after,set())
        self.assertEqual(result["status"],"expanded")
        self.assertEqual(result["newly_visible_panel_labels"],["Commercial","Residential"])
    def test_repeated_panel_is_deduplicated(self):
        self.assertEqual(classify_observation("a","a","NAV","NAV",self.before,self.after,{"id:services-panel"})["status"],"duplicate_panel_observation")

if __name__=="__main__":unittest.main()
