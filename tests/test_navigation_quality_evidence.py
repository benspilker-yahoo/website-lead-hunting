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

    def test_verified_touch_nested_path_is_attached_to_mobile_navigation(self):
        interaction={
            "activation_method":"playwright_touchscreen_tap",
            "navigation_depth":2,
            "capture_fingerprint":"abc123",
            "capture_binding":"same mobile capture session",
            "ocr_dom_crosscheck":{"status":"observed","capture_fingerprint":"abc123",
              "screenshots":[
                {"screenshot":"mobile_navigation_submenu_1_1_Services.png","status":"matching",
                 "parent_path":[],"matching_label_count":2,"dom_only_label_count":0},
                {"screenshot":"mobile_navigation_submenu_2_2_Pavers.png","status":"matching",
                 "parent_path":["Services"],"matching_label_count":2,"dom_only_label_count":0}]},
            "replicate_observations":[
                {"replicate_id":1,"status":"completed","main_menu_opened":True,"capture_fingerprint":"rep-1","independent_capture":True,
                 "panel_ocr_reconciled":True,"verified_nested_paths":[
                   {"label":"Pavers","depth":2,"parent_path":["Services"],"controlled_panel_id":"pavers-panel"}]},
                {"replicate_id":2,"status":"completed","main_menu_opened":True,"capture_fingerprint":"rep-2","independent_capture":True,
                 "panel_ocr_reconciled":True,"verified_nested_paths":[
                   {"label":"Pavers","depth":2,"parent_path":["Services"],"controlled_panel_id":"pavers-panel"}]},
                {"replicate_id":3,"status":"completed","main_menu_opened":True,"capture_fingerprint":"rep-3","independent_capture":True,
                 "panel_ocr_reconciled":True,"verified_nested_paths":[
                   {"label":"Pavers","depth":2,"parent_path":["Services"],"controlled_panel_id":"pavers-panel"}]}],
            "submenu_states":[
                {"label":"Services","depth":1,"parent_path":[],"status":"expanded",
                 "visible_navigation_labels":["Pavers","Retaining walls"],
                 "controlled_panel":{"id":"services-panel","visible":True,
                   "labels":["Pavers","Retaining walls"],"bounds":{"x":0,"y":100,"width":390,"height":300}},
                 "screenshot":"mobile_navigation_submenu_1_1_Services.png",
                 "expansion_evidence":{"url_unchanged":True,"aria_expanded_transition":True,
                   "controlled_panel_visibility_transition":True,"page_wide_link_delta_used_as_proof":False}},
                {"label":"Pavers","depth":2,"parent_path":["Services"],"status":"expanded",
                 "visible_navigation_labels":["Permeable Pavers","Porcelain Pavers"],
                 "controlled_panel":{"id":"pavers-panel","visible":True,
                   "labels":["Permeable Pavers","Porcelain Pavers"],"bounds":{"x":0,"y":140,"width":390,"height":200}},
                 "expansion_evidence":{"url_unchanged":True,"aria_expanded_transition":True,
                   "controlled_panel_visibility_transition":True,"page_wide_link_delta_used_as_proof":False},
                 "screenshot":"mobile_navigation_submenu_2_2_Pavers.png"}]}
        result=collect_navigation_quality_evidence({}, {}, interaction)
        verified=result["mobile_nested_navigation"]["interaction_verification"]
        self.assertEqual(verified["status"],"verified")
        self.assertTrue(verified["touch_activation_verified"])
        self.assertTrue(verified["nested_expansion_verified"])
        self.assertEqual(verified["verified_nested_paths"][0]["parent_path"],["Services"])
        self.assertFalse(verified["score_aggregation_inclusion"])
        self.assertTrue(verified["provider_prompt_inclusion"])
        self.assertEqual(verified["replicate_consistency"]["status"],"consistent")
        self.assertEqual(verified["verified_nested_paths"][0]["controlled_panel_id"],"pavers-panel")
        self.assertEqual(verified["verified_nested_paths"][0]["panel_ocr_reconciliation"]["status"],"reconciled")

    def test_click_only_or_unverified_navigation_does_not_become_touch_verified(self):
        interaction={"activation_method":"playwright_locator_click",
                     "submenu_states":[{"label":"Services","depth":2,"status":"expanded"}]}
        result=collect_navigation_quality_evidence({}, {}, interaction)
        verified=result["mobile_nested_navigation"]["interaction_verification"]
        self.assertEqual(verified["status"],"inconclusive")
        self.assertFalse(verified["nested_expansion_verified"])


    def test_page_wide_link_delta_without_owned_panel_is_rejected(self):
        interaction={"activation_method":"playwright_touchscreen_tap","submenu_states":[{
            "label":"Services","depth":2,"parent_path":["Menu"],"status":"expanded",
            "visible_navigation_labels":["New page link"]}]}
        result=collect_navigation_quality_evidence({}, {}, interaction)
        verified=result["mobile_nested_navigation"]["interaction_verification"]
        self.assertEqual(verified["status"],"inconclusive")
        self.assertFalse(verified["nested_expansion_verified"])
        self.assertEqual(verified["rejected_unverified_expanded_state_count"],1)

    def test_duplicate_verified_panel_observations_are_deduplicated(self):
        panel={"id":"child-panel","visible":True,"labels":["Child A","Child B"]}
        evidence={"url_unchanged":True,"aria_expanded_transition":True,
                  "controlled_panel_visibility_transition":True,
                  "page_wide_link_delta_used_as_proof":False}
        states=[]
        ocr_screenshots=[]
        observations=[]
        for replicate_id in (1,2,3):
            filename=f"nested-{replicate_id}.png"
            directory=f"replicate-{replicate_id}"
            state={"label":"Pavers","depth":2,"parent_path":["Services"],"status":"expanded",
                   "controlled_panel":panel,"expansion_evidence":evidence,
                   "screenshot":filename,"screenshot_directory":directory,
                   "replicate_id":replicate_id}
            states.extend([dict(state),dict(state)])
            ocr_screenshots.append({"screenshot":filename,"screenshot_directory":directory,
                "status":"matching","parent_path":["Services"],"matching_label_count":2,
                "dom_only_label_count":0})
            observations.append({"replicate_id":replicate_id,"status":"completed",
                "main_menu_opened":True,"capture_fingerprint":f"fp-{replicate_id}","independent_capture":True,
                "panel_ocr_reconciled":True,"verified_nested_paths":[{
                    "label":"Pavers","depth":2,"parent_path":["Services"],
                    "controlled_panel_id":"child-panel"}]})
        interaction={"activation_method":"playwright_touchscreen_tap","capture_fingerprint":"overall",
            "ocr_dom_crosscheck":{"status":"observed","capture_fingerprint":"overall",
                "screenshots":ocr_screenshots},
            "replicate_observations":observations,"submenu_states":states}
        result=collect_navigation_quality_evidence({}, {}, interaction)
        verified=result["mobile_nested_navigation"]["interaction_verification"]
        self.assertEqual(verified["expanded_disclosure_count"],3)
        self.assertEqual(len(verified["verified_nested_paths"]),3)
        self.assertEqual(verified["replicate_consistency"]["status"],"consistent")

    def test_url_change_and_missing_panel_cannot_verify_expansion(self):
        interaction={"activation_method":"playwright_touchscreen_tap","submenu_states":[{
            "label":"Services","depth":2,"status":"expanded","controlled_panel":{
                "id":"panel","visible":True,"labels":["Child"]},
            "expansion_evidence":{"url_unchanged":False,"aria_expanded_transition":True,
                "controlled_panel_visibility_transition":True,
                "page_wide_link_delta_used_as_proof":False}}]}
        result=collect_navigation_quality_evidence({}, {}, interaction)
        verified=result["mobile_nested_navigation"]["interaction_verification"]
        self.assertEqual(verified["status"],"inconclusive")
        self.assertFalse(verified["nested_expansion_verified"])


    def test_nested_path_disagreement_across_replicates_is_inconclusive(self):
        observations=[
            {"replicate_id":1,"status":"completed","capture_fingerprint":"a",
             "independent_capture":True,"panel_ocr_reconciled":True,
             "verified_nested_paths":[{"label":"Pavers","parent_path":["Services"],
                 "controlled_panel_id":"pavers-panel"}]},
            {"replicate_id":2,"status":"completed","capture_fingerprint":"b",
             "independent_capture":True,"panel_ocr_reconciled":True,
             "verified_nested_paths":[{"label":"Pavers","parent_path":["Services"],
                 "controlled_panel_id":"pavers-panel"}]},
            {"replicate_id":3,"status":"completed","capture_fingerprint":"c",
             "independent_capture":True,"panel_ocr_reconciled":True,
             "verified_nested_paths":[]},
        ]
        interaction={"activation_method":"playwright_touchscreen_tap",
                     "replicate_observations":observations}
        result=collect_navigation_quality_evidence({}, {}, interaction)
        verified=result["mobile_nested_navigation"]["interaction_verification"]
        self.assertEqual(verified["replicate_consistency"]["status"],"inconsistent")
        self.assertEqual(verified["status"],"inconclusive")
        self.assertFalse(verified["nested_expansion_verified"])

    def test_panel_ocr_mismatch_keeps_touch_expansion_inconclusive(self):
        interaction={
            "activation_method":"playwright_touchscreen_tap","capture_fingerprint":"fp",
            "ocr_dom_crosscheck":{"status":"observed","capture_fingerprint":"fp",
              "screenshots":[{"screenshot":"nested.png","status":"partial_match",
                "parent_path":["Services"]}]},
            "submenu_states":[{"label":"Pavers","depth":2,"parent_path":["Services"],
              "status":"expanded","screenshot":"nested.png",
              "controlled_panel":{"id":"pavers-panel","visible":True,"labels":["Permeable Pavers"]},
              "expansion_evidence":{"url_unchanged":True,"aria_expanded_transition":True,
                "controlled_panel_visibility_transition":True,
                "page_wide_link_delta_used_as_proof":False}}]}
        result=collect_navigation_quality_evidence({}, {}, interaction)
        verified=result["mobile_nested_navigation"]["interaction_verification"]
        self.assertEqual(verified["status"],"inconclusive")
        self.assertFalse(verified["nested_expansion_verified"])
        self.assertEqual(verified["rejected_unreconciled_panel_ocr_count"],1)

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
        self.assertIn("capture_manifest: dict | None = None",adapter)
        self.assertIn("collect_navigation_quality_evidence(\n        dom, per_view, mobile_navigation_interaction",adapter)
        self.assertIn("adapter.build_text_evidence(screenshot_dir,tuple(VIEWS),final_url,manifest)",runner)
        self.assertIn('"mobile_navigation_interaction":packet.get("mobile_navigation_interaction") or {}',runner)
        self.assertIn("collect_navigation_quality_evidence(\n        dom, per_view, mobile_navigation_interaction",adapter)
        self.assertIn('"navigation_quality_evidence": packet.get("navigation_quality_evidence") or {}',adapter)
        self.assertIn("NAVIGATION QUALITY DIAGNOSTIC",adapter)
        self.assertIn('"navigation_quality_evidence":navigation_quality_evidence',runner)
        self.assertIn('"navigation_assessment_scope":"diagnostic_evidence_with_human_reviewed_layout_mobile_amendment"',runner)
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
