# -*- coding: utf-8 -*-
import math
import unittest

from production_visual_profile import as_int, box_values, body_safe_area, title_spec, confirm_profile, title_bottom, use_project_layout
from rule_execution import anchor_layout_nodes


class BoxValuesTests(unittest.TestCase):
    def test_accepts_string_ints_and_whole_floats(self):
        self.assertEqual(box_values(['100', '120', 380, 200.0], '全屏标题区域'),
                         {'x': 100, 'y': 120, 'w': 380, 'h': 200})
        self.assertEqual(as_int('8', '圆角'), 8)
        self.assertEqual(as_int(8.0, '圆角'), 8)

    def test_rounds_non_integer_floats(self):
        self.assertEqual(box_values('100.4, 200.6, 300.0, 80.2', '侧板底部位置'),
                         {'x': 100, 'y': 201, 'w': 300, 'h': 80})
        self.assertEqual(as_int('8.4', '圆角'), 8)
        self.assertEqual(as_int(8.6, '圆角'), 9)

    def test_clamps_to_canvas(self):
        self.assertEqual(box_values([-20, 2000, 50, 60], '安全框'),
                         {'x': 0, 'y': 1076, 'w': 50, 'h': 4})
        self.assertEqual(box_values({'x': 1900.2, 'y': -3.2, 'w': 80.4, 'h': 10.6}, '装饰条区域'),
                         {'x': 1900, 'y': 0, 'w': 20, 'h': 11})

    def test_optional_empty_or_placeholder(self):
        self.assertIsNone(box_values('', '侧板底板显示区域', optional=True))
        self.assertIsNone(box_values('  ', '侧板底板显示区域', optional=True))
        self.assertIsNone(box_values('x,y,宽,高', '侧板底板显示区域', optional=True))
        self.assertIsNone(box_values(None, '侧板底板显示区域', optional=True))

    def test_rejects_empty_and_names_field(self):
        with self.assertRaisesRegex(ValueError, '侧板标题区域'):
            box_values([0], '侧板标题区域')
        with self.assertRaisesRegex(ValueError, '全屏正文安全框'):
            box_values('1,2,3', '全屏正文安全框')
        with self.assertRaisesRegex(ValueError, '无法识别侧板底板显示区域'):
            box_values('abc,2,3,4', '侧板底板显示区域', optional=True)

    def test_title_spec_labels(self):
        with self.assertRaisesRegex(ValueError, '侧板标题区域'):
            title_spec({'box': None}, '侧板标题区域')

    def test_confirm_profile_skips_empty_side_board_and_rounds(self):
        from decision_engine import digest
        source={'path':'sample.mp4'}
        project={
            'shared':{'sample':{'fingerprint':source}},
            'sample_design_rules':{'source':source,'generated_at':'t0'},
            'visual_profile':{},
            'lessons':[{'scenes':[]}],
        }
        token=digest([source,'t0'])
        title={'box':'100.4,200.6,300.0,80.2','color':'#123456','background':'','align':'left','weight':700,'radius':0}
        project['regions']={
            'full':{'x':180,'y':160,'w':1560,'h':710,'confirmed':True},
            'side':{'x':180,'y':335,'w':830,'h':360,'confirmed':True},
        }
        raw={'full':dict(title),'side':dict(title)}
        confirm_profile(project, raw, token)
        profile=project['visual_profile']
        self.assertNotIn('side_board', profile)
        self.assertEqual((profile['titles']['side']['x'], profile['titles']['side']['y'],
                          profile['titles']['side']['w'], profile['titles']['side']['h']),
                         (100, 201, 300, 80))

        self.assertEqual(profile['body_regions']['full'], {'color': None, 'source': 'unobserved'})
        self.assertNotIn('x', profile['body_regions']['full'])
        self.assertNotIn('y', profile['body_regions']['side'])

        confirm_profile(project, {**raw, 'full_body_color': '#35495B'}, token)
        regions = project['visual_profile']['body_regions']
        self.assertEqual(regions['full'], {'color': '#35495B', 'source': 'user_setting'})
        self.assertEqual(regions['side'], {'color': None, 'source': 'unobserved'})

    def _confirm_project(self, regions, raw_extra=None):
        from decision_engine import digest
        source={'path':'sample.mp4'}
        project={
            'shared':{'sample':{'fingerprint':source}},
            'sample_design_rules':{'source':source,'generated_at':'t0'},
            'visual_profile':{},
            'regions':regions,
            'lessons':[{'scenes':[]}],
        }
        token=digest([source,'t0'])
        title={'box':'180,180,800,80','color':'#123456','background':'','align':'left','weight':700,'radius':0}
        raw={'full':dict(title),'side':dict(title),'full_body_color':'#224319','side_body_color':'#233b42'}
        if raw_extra:
            raw.update(raw_extra)
        confirm_profile(project, raw, token)
        return project

    def test_confirm_profile_uses_saved_regions_without_body_boxes(self):
        project=self._confirm_project({
            'full':{'x':180,'y':160,'w':1560,'h':710,'confirmed':True},
            'side':{'x':180,'y':335,'w':830,'h':360,'confirmed':True},
        })
        profile=project['visual_profile']
        self.assertEqual(profile['titles']['full']['y'], 180)
        self.assertEqual(profile['body_regions']['full']['color'], '#224319')
        self.assertNotIn('w', profile['body_regions']['full'])
        self.assertEqual(body_safe_area(project,'full'), (180,160,1560,870))
        self.assertEqual(body_safe_area(project,'side'), (180,335,830,695))

    def test_confirm_profile_requires_confirmed_regions(self):
        with self.assertRaisesRegex(ValueError, '底板文字安全框'):
            self._confirm_project({})
        with self.assertRaisesRegex(ValueError, '底板文字安全框'):
            self._confirm_project({'full':{'x':180,'y':160,'w':1560,'h':710},
                                   'side':{'x':180,'y':335,'w':830,'h':360,'confirmed':True}})
        with self.assertRaisesRegex(ValueError, '侧板区域'):
            self._confirm_project({'full':{'x':180,'y':160,'w':1560,'h':710,'confirmed':True}})

    def test_confirm_profile_ignores_leftover_body_boxes_when_title_sits_in_safe_area(self):
        leftover={'full_body':[180,500,1560,400],'side_body':[180,500,830,300]}
        project=self._confirm_project({
            'full':{'x':180,'y':160,'w':1560,'h':710,'confirmed':True},
            'side':{'x':180,'y':160,'w':830,'h':710,'confirmed':True},
        }, leftover)
        self.assertNotIn('y', project['visual_profile']['body_regions']['full'])
        self.assertEqual(body_safe_area(project,'full'), (180,160,1560,870))


class ProjectRegionLayoutTests(unittest.TestCase):
    def _project_plan(self, mode, regions, body_regions=None):
        plan={
            'mode':mode,
            'scene':{'title':'测试标题','points':['第一点说明内容','第二点说明内容'],'figure':None,'ppt_pages':[]},
            'layout':{'font_size':40,'line_height':1.3,'box':{},'nodes':[],'pages':[[]],'issues':[],'image':None},
            'blockers':[],
            'rule_trace':[],
        }
        project={
            'shared':{'sample':{'fingerprint':{'bytes':1}}},
            'visual_profile':{
                'sample_source':{'bytes':1},
                'title_theme':'project_sample',
                'titles':{
                    'full':{'x':180,'y':180,'w':800,'h':80,'color':'#14382d','background':'','align':'left','weight':700,'radius':0},
                    'side':{'x':180,'y':200,'w':700,'h':80,'color':'#14382d','background':'','align':'center','weight':700,'radius':0},
                },
                'body_regions': body_regions or {'full':{'color':'#224319'},'side':{'color':'#233b42'}},
            },
            'regions':regions,
            'lessons':[{'media_library':[]}],
        }
        return project, project['lessons'][0], plan

    def test_layout_uses_confirmed_regions_for_side_and_full(self):
        regions={
            'full':{'x':180,'y':160,'w':1560,'h':710,'confirmed':True},
            'side':{'x':180,'y':335,'w':830,'h':360,'confirmed':True},
        }
        stale={'full':{'x':10,'y':10,'w':400,'h':400,'color':'#111111'},'side':{'x':20,'y':20,'w':400,'h':400,'color':'#222222'}}
        for mode, expected in (('full',(180,160,1560,870)),('side',(180,335,830,695))):
            project,lesson,plan=self._project_plan(mode,regions,stale)
            use_project_layout(project,lesson,plan,{})
            box=plan['layout']['box']
            safe_x,safe_y,safe_w,safe_bottom=expected
            title_limit=title_bottom(plan)+24
            self.assertEqual(box['x'], safe_x)
            self.assertEqual(box['w'], safe_w)
            self.assertEqual(box['y'], max(safe_y, title_limit))
            self.assertEqual(box['h'], safe_bottom-box['y'])
            self.assertGreaterEqual(box['y'], title_limit)
            color='#224319' if mode=='full' else '#222222'
            if mode=='full':
                color=stale['full']['color']
            self.assertEqual(plan['layout']['nodes'][0]['color'], stale[mode]['color'])

    def test_layout_falls_back_to_legacy_body_box_when_regions_missing(self):
        legacy={'full':{'x':200,'y':400,'w':1500,'h':500,'color':'#224319'}}
        project,lesson,plan=self._project_plan('full',{},legacy)
        use_project_layout(project,lesson,plan,{})
        self.assertEqual(plan['layout']['box']['x'], 200)
        self.assertEqual(plan['layout']['box']['w'], 1500)
        self.assertEqual(plan['layout']['box']['y']+plan['layout']['box']['h'], 900)



class AnchorLayoutNodesTests(unittest.TestCase):
    def test_lexical_and_label_inheritance(self):
        scene = {'start': 0.0, 'end': 10.0, 'points': []}
        words = [
            {'text': '兴', 'start': 1.0, 'end': 1.1, 'kept_span': 1},
            {'text': '奋', 'start': 1.1, 'end': 1.2, 'kept_span': 1},
            {'text': '时', 'start': 1.2, 'end': 1.3, 'kept_span': 1},
            {'text': '发', 'start': 1.3, 'end': 1.4, 'kept_span': 1},
            {'text': '生', 'start': 1.4, 'end': 1.5, 'kept_span': 1},
            {'text': '什', 'start': 1.5, 'end': 1.6, 'kept_span': 1},
            {'text': '么', 'start': 1.6, 'end': 1.7, 'kept_span': 1},
            {'text': '电', 'start': 4.0, 'end': 4.1, 'kept_span': 1},
            {'text': '从', 'start': 4.1, 'end': 4.2, 'kept_span': 1},
            {'text': '哪', 'start': 4.2, 'end': 4.3, 'kept_span': 1},
            {'text': '里', 'start': 4.3, 'end': 4.4, 'kept_span': 1},
            {'text': '来', 'start': 4.4, 'end': 4.5, 'kept_span': 1},
        ]
        nodes = [
            {'id': 0, 'text': '01', 'x': 10, 'y': 10},
            {'id': 1, 'text': '兴奋时发生什么', 'x': 10, 'y': 40},
            {'id': 2, 'text': '02', 'x': 200, 'y': 10},
            {'id': 3, 'text': '电从哪里来', 'x': 200, 'y': 40},
        ]
        timing = anchor_layout_nodes(scene, words, nodes)
        self.assertEqual(timing['unmatched_count'], 0)
        self.assertFalse(timing['whole_page_fallback'])
        by_id = {item['point_id']: item for item in timing['items']}
        self.assertIsNotNone(by_id[1]['reveal_at'])
        self.assertIsNotNone(by_id[3]['reveal_at'])
        self.assertGreaterEqual(by_id[3]['reveal_at'], by_id[1]['reveal_at'])
        self.assertEqual(by_id[0]['reveal_at'], by_id[1]['reveal_at'])
        self.assertEqual(by_id[2]['reveal_at'], by_id[3]['reveal_at'])

    def test_whole_page_fallback_when_no_lex(self):
        scene = {'start': 0.0, 'end': 5.0, 'points': []}
        words = [{'text': '完', 'start': 0.2, 'end': 0.3, 'kept_span': 1},
                 {'text': '全', 'start': 0.3, 'end': 0.4, 'kept_span': 1},
                 {'text': '不', 'start': 0.4, 'end': 0.5, 'kept_span': 1},
                 {'text': '相', 'start': 0.5, 'end': 0.6, 'kept_span': 1},
                 {'text': '关', 'start': 0.6, 'end': 0.7, 'kept_span': 1}]
        nodes = [{'id': 7, 'text': '细胞膜电位风云', 'x': 0, 'y': 0}]
        timing = anchor_layout_nodes(scene, words, nodes)
        self.assertTrue(timing['whole_page_fallback'])
        self.assertEqual(timing['items'][0]['reveal_at'], 0.0)


if __name__ == '__main__':
    unittest.main()
