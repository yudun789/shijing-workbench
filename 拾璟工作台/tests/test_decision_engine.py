import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from planning_fixtures import planning_engine
from decision_engine import clean_scene,plan_defect_coverages,render_plan_svg


class ConditionalPlanningTests(unittest.TestCase):
    def setUp(self):
        self.engine=planning_engine()
        self.scene={'title':'概念说明','points':['一条简短说明'],'start':1,'end':20}

    def test_definition_is_not_a_fixed_layout_label(self):
        side=self.engine.evaluate(self.scene,facts={'teacher_led':True,'side_legible':True})
        full=self.engine.evaluate(self.scene,facts={'needs_relationship':True})
        self.assertEqual(side['mode'],'side');self.assertEqual(full['mode'],'full')
        self.assertIn('G08',[r['id'] for r in full['rule_trace']])

    def test_confirmed_project_sizes_drive_each_mode_without_trial_floor(self):
        from production_rules import project_profile
        project={'name':'运动学','typography':{'confirmed':True,'roles':{'side.body':41,'full.body':24}}}
        profile=project_profile(project)
        full=self.engine.evaluate(self.scene,profile,facts={'visual_primary':True})
        side=self.engine.evaluate(self.scene,profile,facts={'visual_supporting':True,'side_legible':True})
        self.assertEqual((full['mode'],full['layout']['font_size']),('full',24))
        self.assertEqual((side['mode'],side['layout']['font_size']),('side',41))
        with self.assertRaisesRegex(ValueError,'28—80'):
            self.engine.evaluate(self.scene,{'body_font_size':24})

    def test_visual_role_is_distinct_from_image_presence_or_word_count(self):
        primary=self.engine.evaluate(self.scene,facts={'visual_primary':True})
        supporting=self.engine.evaluate(self.scene,facts={'visual_supporting':True,'side_legible':True})
        self.assertEqual(primary['mode'],'full');self.assertEqual(supporting['mode'],'side')

    def test_unfinished_task_stays_full_until_it_has_completed(self):
        keep=self.engine.evaluate(self.scene,facts={'continuing_visual_task':True,'current_mode':'full','visual_task_complete':False})
        finish=self.engine.evaluate(self.scene,facts={'continuing_visual_task':False,'current_mode':'full','visual_task_complete':True,'teacher_transition':True})
        self.assertEqual(keep['mode'],'full');self.assertEqual(finish['mode'],'side')

    def test_verified_defect_covers_presenter_and_inset(self):
        result=self.engine.evaluate(self.scene,facts={'presenter_defect_verified':True,'style_allows_inset':True})
        self.assertEqual(result['mode'],'full');self.assertFalse(result['presenter_inset'])
        self.assertIn('G11',[r['id'] for r in result['rule_trace']])

    def test_defect_without_relevant_material_is_blocked(self):
        result=self.engine.evaluate(self.scene,facts={'presenter_defect_verified':True,'relevant_full_content':False})
        self.assertTrue(any('缺少相关全屏' in x for x in result['blockers']))

    def test_namebar_asset_with_name_does_not_require_typing_name_again(self):
        profile={'namebar':{'role':'project_namebar','contains_name_verified':True,'path':'provided.mov'}}
        result=self.engine.evaluate(self.scene,profile,facts={'first_presenter_appearance':True})
        self.assertEqual(result['namebar']['action'],'reuse_provided_asset')
        self.assertFalse(any('需用户提供' in x for x in result['blockers']))

    def test_reference_name_and_unverified_ppt_name_do_not_fill_identity(self):
        profile={'instructor':{'name':'PPT候选姓名','verified':False},'namebar':{'role':'reference_only','contains_name_verified':True}}
        result=self.engine.evaluate(self.scene,profile,facts={'first_presenter_appearance':True})
        self.assertEqual(result['namebar']['status'],'needs_information')
        self.assertTrue(any('需用户提供' in x for x in result['blockers']))

    def test_verified_user_name_produces_namebar_preview(self):
        result=self.engine.evaluate(self.scene,{'instructor':{'name':'测试讲师','verified':True}},facts={'first_presenter_appearance':True})
        self.assertEqual(result['namebar']['action'],'render_text')
        self.assertIn('测试讲师',render_plan_svg(result))

    def test_priority_and_same_rank_conflict(self):
        profile={'project':'测试项目','style':'测试风格'}
        overrides=[{'scope':'style','scope_key':'测试风格','mode':'full'},{'scope':'project','scope_key':'测试项目','mode':'side'},{'scope':'manual','scope_key':'测试项目','mode':'presenter'}]
        result=self.engine.evaluate(self.scene,profile,overrides=overrides)
        self.assertEqual(result['mode'],'presenter');self.assertEqual(result['override']['scope'],'manual')
        conflict=self.engine.evaluate(self.scene,profile,overrides=[{'scope':'manual','scope_key':'测试项目','mode':'full'},{'scope':'manual','scope_key':'测试项目','mode':'side'}])
        self.assertTrue(any('同优先级' in x for x in conflict['blockers']))

    def test_higher_priority_cannot_silently_hide_defect_or_lock_issues(self):
        result=self.engine.evaluate(self.scene,{'project':'P'},facts={'presenter_defect_verified':True,'locked':True},overrides=[{'scope':'manual','scope_key':'P','mode':'side'}])
        self.assertEqual(result['mode'],'side')
        self.assertTrue(any('异常' in x for x in result['blockers']));self.assertTrue(any('锁定' in x for x in result['blockers']))

    def test_soft_leading_and_body_not_subject_to_subtitle_character_limit(self):
        scene={**self.scene,'points':['这是超过十五个字但可以正常放入正文区域的一条课程说明']}
        result=self.engine.evaluate(scene,{'line_height':1.7})
        self.assertEqual(result['layout']['line_height'],1.7)
        self.assertTrue(any(len(line)>15 for node in result['layout']['nodes'] for line in node['lines']))

    def test_capacity_uses_font_measurement_and_pagination_preserves_content(self):
        scene={**self.scene,'points':['需要保留的解释内容'*15 for _ in range(8)]}
        result=self.engine.evaluate(scene)
        self.assertEqual(result['mode'],'full');self.assertTrue(result['layout']['split_review_required'])
        self.assertEqual(''.join(n['text'] for n in result['layout']['nodes']),''.join(scene['points']))
        self.assertEqual(result['layout']['font_size'],44)

    def test_disabled_or_edited_mapping_is_not_silently_used(self):
        result=self.engine.evaluate(self.scene,facts={'needs_relationship':True},rule_states={'G02':{'status':'disabled'}})
        self.assertIsNone(result['mode'])
        changed=self.engine.evaluate(self.scene,facts={'needs_relationship':True},rule_states={'G02':{'binding_changed':True}})
        self.assertTrue(any('映射' in x for x in changed['blockers']))

    def test_production_and_trial_are_separate(self):
        trial=self.engine.evaluate(self.scene,trial=True)
        production=self.engine.evaluate(self.scene,trial=False)
        self.assertEqual(trial['mode'],production['mode'])
        self.assertTrue(any('尚为候选' in x for x in production['blockers']))
        self.assertFalse(trial['formal_design_approved'])

    def test_old_layout_cannot_feed_new_decision(self):
        a=self.engine.evaluate({**self.scene,'mode':'full','layout_v2':'photo'})
        b=self.engine.evaluate({**self.scene,'mode':'presenter','layout_v2':'anything'})
        self.assertEqual(a['mode'],b['mode']);self.assertEqual(a['features'],b['features'])
        self.assertNotIn('mode',clean_scene(self.scene))

    def test_input_types_and_svg_custom_content_are_safe(self):
        with self.assertRaises(ValueError):self.engine.evaluate(self.scene,trial='false')
        with self.assertRaises(ValueError):self.engine.evaluate(self.scene,facts=[])
        result=self.engine.evaluate({**self.scene,'id':'\"/><script>bad()</script>','title':'<script>bad()</script>','figure':'X/3/1'})
        svg=render_plan_svg(result)
        self.assertNotIn('<script>',svg);self.assertNotIn('/api/decision-assets/figure/',svg)

    def test_source_mapping_retained_deleted_and_cut_boundary(self):
        scenes=[{'id':'X-S01','course':'X','start':0,'end':20,'source_kept_spans':[{'source_start':0,'source_end':10},{'source_start':20,'source_end':30}]}]
        kept=plan_defect_coverages(scenes,[{'source_id':'C9549','start':22,'end':24,'verified':True}])[0]
        self.assertEqual(kept['mapped_ranges'],[[12.,14.]]);self.assertEqual([kept['cover_start'],kept['cover_end']],[0,20])
        deleted=plan_defect_coverages(scenes,[{'source_id':'C9549','start':12,'end':14,'verified':True}])[0]
        self.assertEqual(deleted['status'],'not_in_retained_material')
        junction=plan_defect_coverages(scenes,[{'kind':'cut_boundary','course':'X','output_time':10,'verified':True}])[0]
        self.assertEqual(junction['status'],'coverage_planned');self.assertTrue(junction['hide_presenter_inset'])
        unknown=plan_defect_coverages(scenes,[{'kind':'cut_boundary','course':'X','output_time':10,'verified':False}])[0]
        self.assertEqual(unknown['status'],'unverified_not_used')

    @unittest.skip("历史校准夹具退役：人工标注 JSON 已按批准删除，上次回放结果为 FileNotFoundError；保留回放代码。")
    def test_reference_case_replay_is_calibration_not_accuracy_claim(self):
        path=Path(__file__).resolve().parents[1]/'参考提炼/条件判定对照案例.json'
        examples=json.loads(path.read_text(encoding='utf-8'))
        for example in examples:
            with self.subTest(case=example['id']):
                result=self.engine.evaluate(example['scene'],facts=example['facts'])
                self.assertEqual(result['mode'],example['expected_mode'])
                self.assertEqual(example['evaluation_role'],'calibration_not_unseen_accuracy')


if __name__=='__main__':unittest.main(verbosity=2)
