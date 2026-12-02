import base64,copy,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from planning_fixtures import planning_engine
from production_service import ProductionService
from production_pipeline import typography_plan,parse_instruction
from body_markup import node_html,node_svg
from production_voice import prepare

class TextEditingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='text-edit-test-')
        self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),Path(self.temp.name))
        if self.service.worker:self.service.worker.join(3)
        d=self.service.store.create('独立文字编辑测试');self.pid=d['id'];d=self.service.store.add_lesson(self.pid,'测试课');l=d['lessons'][0];self.lid=l['id']
        d['typography']={'confirmed':True,'roles':{m+'.'+r:v for m in ('full','side') for r,v in [('title',42),('body',40),('label',44),('caption',40)]}}
        scene={'id':'T01','title':'文字编辑核验','points':['第一段完整内容','第二段完整内容','第三段完整内容'],'start':1,'end':20}
        plan=planning_engine().evaluate(scene,facts={'needs_detail':True,'first_presenter_appearance':False})
        for i,n in enumerate(plan['layout']['nodes']):n.update(x=300+i*30,y=350+i*110,w=600)
        plan=typography_plan(plan,d['typography']);plan['blockers']=[]
        l['scenes']=[{'id':'T01','plan':plan,'history':[],'locked':False,'approval':'old'}];l['composition']={'path':'isolated-placeholder'}
        self.service.store.save(d,'fixture')
    def tearDown(self):
        if self.service.worker:self.service.worker.join(3)
        self.temp.cleanup()
    def current(self):return self.service.store.load(self.pid)
    def scene(self):return self.current()['lessons'][0]['scenes'][0]
    def act(self,action='edit',**kw):return self.service.action({'action':action,'project_id':self.pid,'lesson_id':self.lid,'scene_id':'T01',**kw})
    def test_group_move_is_one_undoable_atomic_action(self):
        before=self.scene();self.act(patch={'group':{'ids':[0,1],'operation':'move','dx':20,'dy':-10}});after=self.scene()
        for i in (0,1):
            self.assertEqual(after['plan']['layout']['nodes'][i]['x'],before['plan']['layout']['nodes'][i]['x']+20)
            self.assertEqual(after['plan']['layout']['nodes'][i]['y'],before['plan']['layout']['nodes'][i]['y']-10)
        self.assertEqual(after['plan']['layout']['nodes'][2],before['plan']['layout']['nodes'][2])
        self.assertEqual(len(after['history']),1);self.assertIsNone(after['approval']);self.act('undo')
        self.assertEqual(self.scene()['plan'],before['plan'])
    def test_align_and_distribute_respect_node_width_and_height(self):
        self.act(patch={'group':{'ids':[0,1,2],'operation':'right'}})
        nodes=self.scene()['plan']['layout']['nodes'];self.assertEqual(len({n['x']+n['w'] for n in nodes}),1)
        self.act(patch={'group':{'ids':[0,1,2],'operation':'gap','value':25}})
        nodes=self.scene()['plan']['layout']['nodes']
        self.assertEqual(nodes[1]['y']-nodes[0]['y']-nodes[0]['h'],25)
        self.assertEqual(nodes[2]['y']-nodes[1]['y']-nodes[1]['h'],25)
    def test_manual_line_break_survives_repeated_typography_and_tracking_changes(self):
        text='手动第一行\n手动第二行'
        self.act(patch={'text':{'id':0,'value':text}})
        self.act(patch={'text_style':{'ids':[0],'letter_spacing':2}})
        d=self.current();s=self.scene();p=typography_plan(s['plan'],d['typography'])
        self.assertEqual(p['layout']['nodes'][0]['lines'],text.split('\n'))
        self.assertEqual(p['scene']['points'][0],text);self.assertEqual(p['layout']['nodes'][0]['font_size'],40)
        self.assertIn('<br>',node_html(p['layout']['nodes'][0],p['layout']))
    def test_natural_tracking_honors_selection_and_chinese_spoken_numbers(self):
        self.act('natural',instruction='正文字间距大一点',selected_ids=[1])
        nodes=self.scene()['plan']['layout']['nodes'];self.assertEqual(nodes[1]['letter_spacing'],1);self.assertNotIn('letter_spacing',nodes[0])
        x=nodes[1]['x'];self.act('natural',instruction='第二段向右移动二十像素')
        self.assertEqual(self.scene()['plan']['layout']['nodes'][1]['x'],x+20)
    def test_word_tracking_rewraps_without_dropping_content_or_resizing_font(self):
        self.act(patch={'text':{'id':0,'value':'这是很长的正文内容需要检查间距变更后自动换行'},'node':{'id':0,'w':250}})
        self.act(patch={'text_style':{'ids':[0],'letter_spacing':5,'line_height':1.6,'text_align':'right'}})
        p=self.scene()['plan'];n=p['layout']['nodes'][0]
        self.assertEqual(''.join(n['lines']),n['text']);self.assertEqual(n['font_size'],40)
        self.assertEqual(n['h'],len(n['lines'])*40*1.6)
        self.assertIn('letter-spacing="5.0"',node_svg(n,p['layout']))
        self.assertIn('text-anchor="end"',node_svg(n,p['layout']))
        self.assertIn('letter-spacing:5.0px',node_html(n,p['layout']))
    def test_ambiguous_instructions_make_no_changes(self):
        for instruction in ('正文间距大一点','正文字间距随意','删除素材','不要左对齐','不要全屏'):
            before=self.current()
            with self.assertRaises(ValueError):self.act('natural',instruction=instruction)
            self.assertEqual(before,self.current())
    def test_natural_font_size_instruction_applies(self):
        before=self.scene()['plan']['layout']['nodes'][0]['font_size']
        self.act('natural',instruction='字号增加两像素')
        after=self.scene()['plan']['layout']['nodes'][0]
        self.assertEqual(after['font_size'],before+2)
        self.assertTrue(after.get('manual_font_size'))
    def test_invalid_group_or_style_is_not_partially_saved(self):
        for change in ({'group':{'ids':[0,99],'operation':'move','dx':2}},{'group':{'ids':[0,0],'operation':'left'}},{'text_style':{'ids':[0,1],'letter_spacing':float('nan')}},{'text_style':{'ids':[0],'line_height':5}}):
            before=self.current()
            with self.assertRaises(ValueError):self.act(patch=change)
            self.assertEqual(before,self.current())
    def test_locked_scene_blocks_group_and_natural_edit(self):
        self.service.store.mutate(self.pid,'fixture_lock',lambda d:d['lessons'][0]['scenes'][0].update(locked=True))
        before=self.current()
        with self.assertRaisesRegex(ValueError,'锁定'):self.act(patch={'group':{'ids':[0,1],'operation':'left'}})
        with self.assertRaisesRegex(ValueError,'锁定'):self.act('natural',instruction='正文字间距大一点')
        self.assertEqual(before,self.current())
    def test_stale_batch_edit_does_not_overwrite_newer_changes(self):
        rev=self.current()['revision'];self.act(patch={'group':{'ids':[0,1],'operation':'move','dx':5}})
        before=self.current()
        with self.assertRaisesRegex(ValueError,'新修改'):self.act(patch={'group':{'ids':[0,1],'operation':'left'}},expected_revision=rev)
        self.assertEqual(before,self.current())

    def test_center_uses_body_safe_box(self):
        d=self.current();s=d['lessons'][0]['scenes'][0];box=s['plan']['layout']['box']
        for n in s['plan']['layout']['nodes']:
            n['x']=box['x']+20;n['w']=400
        self.service.store.save(d,'center-fixture')
        before=[n['x'] for n in self.scene()['plan']['layout']['nodes']]
        self.act(patch={'group':{'ids':[0,1,2],'operation':'center'}})
        after=self.scene()['plan']['layout']['nodes']
        expected=box['x']+(box['w']-400)/2
        for n in after:self.assertAlmostEqual(n['x'],expected,places=3)
        self.assertNotEqual(before,[n['x'] for n in after])
        self.act(patch={'group':{'ids':[0],'operation':'middle'}})
        n0=self.scene()['plan']['layout']['nodes'][0]
        self.assertAlmostEqual(n0['y'],box['y']+(box['h']-n0['h'])/2,places=3)

    def test_voice_input_has_bounded_format_and_stays_out_of_project_edits(self):
        before=self.current();lesson=before['lessons'][0];options={'scene_id':'T01','selected_ids':[0,1],'mime':'audio/wav','audio_base64':base64.b64encode(b'RIFF'+b'0'*200).decode()}
        folder=Path(self.temp.name)/'voice'
        value=prepare(folder,options,lesson);self.assertTrue(Path(value['audio_file']).is_file());self.assertTrue(value['audio_stays_local']);self.assertNotIn('audio_base64',value)
        with self.assertRaises(ValueError):prepare(folder,{**options,'mime':'application/javascript'},lesson)
        with self.assertRaises(ValueError):prepare(folder,{**options,'audio_base64':'bad!'},lesson)
        self.assertEqual(before,self.current())


    def test_font_size_and_text_align_are_undoable(self):
        before=self.scene();node=before['plan']['layout']['nodes'][0];old=node['font_size']
        self.act(patch={'text_style':{'ids':[0],'font_size':old+6,'text_align':'center'}})
        after=self.scene();n=after['plan']['layout']['nodes'][0]
        self.assertEqual(n['font_size'],old+6);self.assertEqual(n['text_align'],'center');self.assertTrue(n.get('manual_font_size'))
        self.assertEqual(len(after['history']),1);self.assertTrue(after.get('edit_log'))
        self.act('undo');restored=self.scene()['plan']['layout']['nodes'][0]
        self.assertEqual(restored['font_size'],old)
    def test_restore_history_jumps_to_step(self):
        self.act(patch={'text_style':{'ids':[0],'text_align':'right'}})
        self.act(patch={'text_style':{'ids':[0],'font_size_delta':4}})
        s=self.scene();self.assertEqual(len(s['history']),2)
        self.act('restore_history',index=0)
        s=self.scene();self.assertEqual(len(s['history']),0);self.assertEqual(s['plan']['layout']['nodes'][0].get('text_align','left'),'left')

    def test_text_color_edit_is_undoable(self):
        before = self.scene()
        node = before["plan"]["layout"]["nodes"][0]
        old = node.get("color")
        self.act(patch={"text_style": {"ids": [0], "color": "#c0392b"}})
        n = self.scene()["plan"]["layout"]["nodes"][0]
        self.assertEqual(n["color"], "#c0392b")
        self.assertTrue(n.get("manual_color"))
        log = self.scene().get("edit_log") or []
        self.assertTrue(log and log[-1]["label"] == "改字色", log)
        self.act(action="undo")
        restored = self.scene()["plan"]["layout"]["nodes"][0]
        self.assertEqual(restored.get("color"), old)

    def test_text_color_rejects_bad_hex(self):
        with self.assertRaisesRegex(ValueError, "六位色值"):
            self.act(patch={"text_style": {"ids": [0], "color": "red"}})

if __name__=='__main__':unittest.main()
