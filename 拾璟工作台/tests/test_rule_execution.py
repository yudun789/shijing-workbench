import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rule_execution import anchor_points, safe_layout, overlap, boundary_check, execution_rule_bindings
from decision_engine import digest
from execution_review import ExecutionReview


class TimingAndRegionTests(unittest.TestCase):
    def rules(self):
        rules=[{'origin':'semantic-review:v1:'+rid,'condition':'原条件','action':{},'status':'pending','version':1} for rid in ['G06','G09','P07']]
        compiled={'catalog_hash':'test','bindings':{r['origin'].rsplit(':',1)[1]:{'text_action_hash':digest({'condition':r['condition'],'action':r['action']})} for r in rules}}
        return rules,compiled

    def test_disabled_rule_is_not_executed(self):
        rules,compiled=self.rules();rules[0]['status']='disabled'
        with self.assertRaisesRegex(ValueError,'已停用'):execution_rule_bindings(rules,compiled,'test')

    def test_rule_rewording_requires_a_new_execution_binding(self):
        rules,compiled=self.rules();rules[0]['condition']='用户修改的条件'
        with self.assertRaisesRegex(ValueError,'内容已变更'):execution_rule_bindings(rules,compiled,'test')

    def test_timing_uses_words_and_does_not_distribute_missing_point(self):
        scene = {'start': 10, 'end': 30, 'points': ['性能', '可靠性', '不存在']}
        words = [{'text': '性能', 'start': 12, 'end': 13, 'kept_span': 1}, {'text': '可靠性', 'start': 21, 'end': 22, 'kept_span': 1}]
        r = anchor_points(scene, words, terms=[['性能'], ['可靠性'], ['不存在']])
        self.assertEqual([i['reveal_at'] for i in r['items']], [2, 11, None])
        self.assertFalse(r['equal_time_distribution_used'])

    def test_phrase_cannot_cross_deleted_span_or_long_silence(self):
        scene = {'start': 0, 'end': 20, 'points': ['可靠性']}
        words = [{'text': '可', 'start': 1, 'end': 2, 'kept_span': 1}, {'text': '靠性', 'start': 8, 'end': 9, 'kept_span': 2}]
        self.assertEqual(anchor_points(scene, words, terms=[['可靠性']])['unmatched_count'], 1)

    def test_decorations_reflow_without_dropping_or_shrinking(self):
        p = {'mode': 'side', 'layout': {'kind': 'image_explanation', 'font_size': 44, 'line_height': 1.3,
            'nodes': [{'id': i, 'text': t} for i,t in enumerate(['性能','可靠性','安全性','测量、验证与评价'])]}}
        regions = {
            'id': 'fixture-side',
            'safe_box': {'x': 160, 'y': 410, 'w': 790, 'h': 300},
            'text_regions': [{'x': 510, 'y': 410, 'w': 420, 'h': 220},
                             {'x': 160, 'y': 648, 'w': 610, 'h': 62}],
            'image': {'x': 160, 'y': 410, 'w': 330, 'h': 210},
            'reserved': [{'x': 785, 'y': 645, 'w': 165, 'h': 65}],
        }
        r = safe_layout(p, regions)
        self.assertEqual([n['text'] for n in r['nodes']], [n['text'] for n in p['layout']['nodes']])
        self.assertEqual(r['font_size'], 44)
        self.assertFalse(r['issues'])
        self.assertEqual(r['nodes'][-1]['x'], regions['text_regions'][1]['x'])
        self.assertEqual(r['image'], regions['image'])
        self.assertEqual(r['reserved_regions'], regions['reserved'])
        for node in r['nodes']:
            self.assertFalse(any(overlap(node, mask) for mask in regions['reserved']))
            self.assertFalse(overlap(node, r['image']))

    def test_boundary_rejects_cutting_an_unfinished_clause(self):
        before={'start':0};after={'start':10}
        r=boundary_check(before,after,[{'start':8,'end':11,'text':'未讲完'},{'start':10,'end':12,'text':'下一句'}])
        self.assertTrue(r['visual_task_cut_short'])

    def test_text_only_side_never_uses_area_below_actual_safe_box(self):
        safe = {'x': 165, 'y': 426, 'w': 720, 'h': 274}
        reserved = [{'x': 930, 'y': 430, 'w': 200, 'h': 260}]
        p = {'mode': 'side', 'layout': {'kind': 'sequence', 'font_size': 44, 'line_height': 1.3,
             'issues': [], 'box': safe, 'reserved_regions': reserved,
             'nodes': [{'id': i, 'text': t} for i, t in enumerate(
                 ['明确目的','制定方案','试验准备','试验实施','数据处理与分析'])]}}
        a = safe_layout(p)
        self.assertEqual(len(a['nodes']), 5)
        self.assertTrue(a['split_review_required'])
        self.assertEqual(a['reserved_regions'], reserved)
        for node in a['nodes']:
            self.assertGreaterEqual(node['y'], safe['y'])
            self.assertLessEqual(node['y'] + node['h'], safe['y'] + safe['h'] + .1)
            self.assertFalse(any(overlap(node, region) for region in reserved))
        self.assertEqual(a, safe_layout({**p, 'layout': a}))

    def test_full_relationship_diagram_gets_room_without_caption_overlap(self):
        p={'mode':'full','features':{'needs_relationship':True},'layout':{'box':{'x':188,'y':300,'w':1470,'h':550},'image':{'x':188,'y':300,'w':830,'h':550},
           'nodes':[{'id':0,'text':'若干相互联系、相互作用的子系统','lines':['旧行'], 'x':1058,'y':300,'w':588,'h':114.4}], 'pages':[[0]],'font_size':44,'line_height':1.3}}
        a=safe_layout(p);self.assertEqual(a['image']['w'],1470);self.assertFalse(overlap(a['image'],a['nodes'][0]));self.assertEqual(a,safe_layout({**p,'layout':a}))


class PartialReviewTests(unittest.TestCase):
    def setUp(self):
        base=Path(__file__).resolve().parents[1]/'核验记录';base.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='review-test-',dir=base)
        self.root=Path(self.temp.name).resolve();self.assertTrue(self.root.is_relative_to(base.resolve()))
        self.project=self.root/'project';self.directory=self.root/'review'
        (self.project/'scenes').mkdir(parents=True);(self.project/'assets').mkdir();self.directory.mkdir()
        for name in ['Course.ttf','rough.mp4','X-S03.png','X-S04.png']:(self.project/'assets'/name).write_bytes(b'fixture')
        sections=[];plans=[]
        for i,sid in enumerate(['X-S03','X-S04']):
            (self.project/f'scenes/{sid}.html').write_text(f'<img src="../assets/{sid}.png"><div>正文</div>',encoding='utf-8')
            sections.append(f'''<section id="scene-{sid}"><iframe id="{sid}" src="scenes/{sid}.html#t=0,10" at="{i*10}" overrides='[{{"at":"#figure > img","t":[0,0]}}]'></iframe></section>''')
            plans.append({'scene':{'id':sid,'title':sid,'start':i*10,'end':i*10+10},'reveal_timing':{'items':[]}})
        (self.project/'film.html').write_text(''.join(sections),encoding='utf-8')
        (self.directory/'执行方案.json').write_text(json.dumps({'plans':plans}),encoding='utf-8')
        self.review=ExecutionReview(self.project,self.directory,lambda sid:{'scene_id':sid,'status':'passed','issues':[]})

    def tearDown(self):
        self.temp.cleanup()

    def act(self,sid,action):
        row=next(s for s in self.review.state()['scenes'] if s['id']==sid)
        return self.review.action({'scene_id':sid,'action':action,'expected':row['signature']})

    def change_first(self):
        p=self.project/'film.html';p.write_text(p.read_text(encoding='utf-8').replace('"t":[0,0]','"t":[15,0]',1),encoding='utf-8')

    def test_change_invalidates_only_affected_scene(self):
        self.act('X-S03','approve');self.act('X-S04','approve');self.change_first()
        a,b=self.review.state()['scenes'];self.assertEqual(a['status'],'needs_review');self.assertEqual(b['status'],'approved')
        self.assertFalse(self.review.state()['formal_design_approved'])

    def test_undo_preserves_sibling_and_retains_history(self):
        self.review.state();self.change_first();self.act('X-S03','checkpoint')
        other=self.review._snapshot('X-S04')['signature'];before=len(self.review._load()['scenes']['X-S03']['history'])
        self.act('X-S03','undo')
        self.assertEqual(self.review._snapshot('X-S04')['signature'],other)
        self.assertGreater(len(self.review._load()['scenes']['X-S03']['history']),before)
        self.assertIn('"t":[0,0]',self.review._snapshot('X-S03')['clip_html'])

    def test_locked_scene_requires_unlock(self):
        self.act('X-S03','approve');self.act('X-S03','lock')
        with self.assertRaisesRegex(ValueError,'先解锁'):self.act('X-S03','checkpoint')
        self.act('X-S03','unlock');self.assertFalse(self.review.state()['scenes'][0]['locked'])

    def test_stale_page_cannot_overwrite_new_edit(self):
        row=self.review.state()['scenes'][0];self.change_first()
        with self.assertRaisesRegex(ValueError,'新修改'):
            self.review.action({'scene_id':'X-S03','action':'undo','expected':row['signature']})

    def test_geometry_failure_blocks_approval(self):
        self.review.validator=lambda sid:{'scene_id':sid,'status':'needs_correction','issues':['遮挡']}
        with self.assertRaisesRegex(ValueError,'遮挡或越界'):self.act('X-S03','approve')
        self.assertEqual(self.review.state()['scenes'][0]['status'],'needs_review')


if __name__=='__main__': unittest.main()
