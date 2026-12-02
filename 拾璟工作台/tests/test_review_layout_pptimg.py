import copy
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from production_ai_proposals import checked_edit,edit_trial
from production_design_review import body_repair_operations,review_edit_payload,review_scenes
from production_pipeline import validate_scene
from production_ppt_images import extract_content_images
from production_render import build_design
from production_visual_profile import geometry_issues,usable_body_box
from test_project_layout_rules import fixture


def side_fixture():
    project=fixture()
    project['shared']['sample']={'fingerprint':{'test':1}}
    project['visual_profile']={'sample_source':{'test':1},'title_theme':'project_sample',
                               'titles':{'full':{'x':217,'y':180,'w':1085,'h':67,'color':'#234596',
                                                'align':'left','weight':700,'background':'','radius':0}}}
    project['regions']={'side':{'x':185,'y':355,'w':815,'h':320,'confirmed':True},
                        'full':{'x':190,'y':162,'w':1557,'h':731,'confirmed':True}}
    project['typography']['roles']['side.title']=68
    scene=project['lessons'][0]['scenes'][0]
    plan=scene['plan'];plan.update(mode='side',title_theme='project_sample',title_font_size=68)
    plan.pop('sample_title',None)
    plan['scene']['title']='分辨率'
    layout=plan['layout']
    layout.update(box={'x':185,'y':438.32,'w':600,'h':130},copy_box={'x':185,'y':438.32,'w':600,'h':130})
    layout['nodes']=layout['nodes'][:1]
    layout['nodes'][0].update(x=240,y=550,w=700,h=52,text='正文',lines=['正文'],marker='dot')
    plan['blockers']=['未通过版面检查：正文超出安全框（旧校验）','分点标识超出安全框']
    return project,project['lessons'][0],scene


class ConfirmedBodyRegionTests(unittest.TestCase):
    def test_confirmed_frame_overrides_stale_box_and_blockers(self):
        project,_,scene=side_fixture()
        issues=validate_scene(project,scene)
        self.assertFalse(any('超出安全框' in issue for issue in issues),issues)
        self.assertEqual(usable_body_box(project,scene['plan']),{'x':185,'y':438.32,'w':815,'h':236.68})
        self.assertNotIn('side',project['visual_profile']['titles'])

    def test_title_band_reports_issue_and_generates_checked_ops(self):
        project,lesson,scene=side_fixture()
        scene['plan']['layout']['nodes'][0]['y']=390.32
        before=copy.deepcopy(project)
        self.assertTrue(any('正文超出安全框' in issue for issue in geometry_issues(scene['plan'],project=project)))
        payload=review_edit_payload(project,scene,'收回正文')
        repair=checked_edit(body_repair_operations(project,lesson,scene),payload)
        self.assertTrue(repair['operations'])
        trial=edit_trial(project,lesson,scene,repair)
        self.assertFalse(any('超出安全框' in issue or '标题区域重叠' in issue
                             for issue in geometry_issues(trial['plan'],project=project)))
        self.assertGreaterEqual(trial['plan']['layout']['nodes'][0]['y'],438.32)
        self.assertEqual(trial['plan']['layout']['nodes'][0]['font_size'],40)
        self.assertEqual(project['regions'],before['regions'])
        self.assertEqual(project['visual_profile'],before['visual_profile'])
        self.assertNotIn('sample_title',trial['plan'])

    def test_unsafe_agent_move_is_repaired_with_executable_ops(self):
        project,lesson,scene=side_fixture()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            service=SimpleNamespace(store=SimpleNamespace(folder=lambda pid:Path(folder)))
            job={'options':{}}
            with patch('local_agent.invoke',side_effect=[
                {'approved':False,'needs_rework':True,'edits':{scene['id']:{
                    'summary':'上移正文','operations':[{'type':'node','id':0,'y':390.32}]}}},
                {'approved':True,'needs_rework':False},
            ]):
                result=review_scenes(service,job,project,lesson,[scene],Path(folder),lambda *a:None,lambda *a:None)
        self.assertGreaterEqual(result[0]['plan']['layout']['nodes'][0]['y'],438.32)
        self.assertTrue(job['review_applied_operations'][0]['operations'])
        self.assertNotIn('side',project['visual_profile']['titles'])


def make_ppt(path, content_pages=None):
    ns='xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    picture='<p:pic><p:blipFill><a:blip r:embed="content"/></p:blipFill><p:spPr><a:xfrm><a:ext cx="800000" cy="500000"/></a:xfrm></p:spPr></p:pic>'
    icon=picture.replace('800000','20000').replace('500000','20000')
    rels='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="content" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/content.png"/></Relationships>'
    buffer=io.BytesIO();Image.new('RGB',(400,250),'green').save(buffer,format='PNG')
    with zipfile.ZipFile(path,'w') as archive:
        archive.writestr('ppt/presentation.xml',f'<p:presentation {ns}><p:sldSz cx="1920000" cy="1080000"/></p:presentation>')
        archive.writestr('ppt/media/content.png',buffer.getvalue())
        pages = ((1,picture),(2,''),(3,icon)) if content_pages is None else (
            (page, picture if page in content_pages else '') for page in range(1, 24))
        for page,body in pages:
            archive.writestr(f'ppt/slides/slide{page}.xml',f'<p:sld {ns}><p:cSld><p:spTree>{body}</p:spTree></p:cSld></p:sld>')
            archive.writestr(f'ppt/slides/_rels/slide{page}.xml.rels',rels)


class PptContentImageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.source=self.folder/'lesson.pptx';make_ppt(self.source)

    def build(self,according_to_ppt,page=1):
        project=fixture();lesson=project['lessons'][0]
        lesson['scenes']=lesson['scenes'][:1]
        scene=lesson['scenes'][0];scene['plan']['scene']['ppt_pages']=[page]
        project['shared']['sample']={'fingerprint':{'test':1}}
        project['visual_profile']={'sample_source':{'test':1},'title_theme':'project_sample',
                                  'ppt_body':{'source_box':[0,0,1920,1080]},'titles':{}}
        project['regions']={'full':{'x':100,'y':350,'w':1700,'h':650,'confirmed':True}}
        lesson['assets']={'ppt':{'path':str(self.source)}}
        lesson['documents']={'ppt':{'pages':[{'page':page,'text':'测试标题','images':[]}]}}
        lesson['media_library']=[{'path':'other-page.png','origin':'provided_ppt','label':'测试标题'}]
        service=SimpleNamespace(
            store=SimpleNamespace(folder=lambda pid:self.folder,mutate=lambda pid,event,fn:fn(project)),
            decisions=SimpleNamespace(scenes=[],rule_states=lambda:{}),design_skill_runtime=False)
        with patch('production_render._assets'),patch('production_render.automatic_opening',side_effect=lambda e,d,p,s:p), \
                patch('production_ppt_layout.native_pages',return_value={1:self.folder/'native.png'}) as native, \
                patch('production_ppt_layout.try_editable_ppt_nodes',return_value=([],[],{'status':'unavailable'})):
            result=build_design(service,project,lesson,self.folder,lambda *a:None,
                                {'rebuild_layout':True,'rebuild_mode':'sample','according_to_ppt':according_to_ppt})
        return result[0]['plan'],native

    def test_false_uses_content_picture_without_native_layout(self):
        plan,native=self.build(False)
        native.assert_not_called()
        self.assertEqual(plan['layout']['kind'],'sample_text_stack')
        self.assertTrue(plan['layout']['image'])
        self.assertTrue(Path(plan['scene']['figure']).is_file())
        image=plan['layout']['image']
        self.assertTrue(all(node['x']+node['w']<image['x'] for node in plan['layout']['nodes']))
        self.assertGreaterEqual(image['y'],350)

    def test_true_preserves_native_ppt_layout(self):
        plan,native=self.build(True)
        native.assert_called_once()
        self.assertEqual(plan['layout']['kind'],'native_ppt_layout')
        self.assertTrue(plan['layout']['image'])
        self.assertEqual(plan['ppt_layout']['source'],'provided_ppt')

    def test_empty_page_does_not_borrow_other_slide_picture(self):
        plan,_=self.build(False,page=2)
        self.assertIsNone(plan['layout']['image'])
        self.assertIsNone(plan['scene']['figure'])
        self.assertEqual(plan['layout']['kind'],'sample_text_stack')

    def test_extraction_filters_unused_relations_and_small_icons(self):
        images=extract_content_images(self.source,self.folder/'extracted')
        self.assertEqual(len(images[1]),1)
        self.assertEqual(images[2],[])
        self.assertEqual(images[3],[])

    def test_provided_course_ppt_has_expected_picture_and_empty_pages(self):
        source=self.folder/'content-by-page.pptx'
        make_ppt(source, {3,5,6,10,12,13,21,22,23})
        images=extract_content_images(source,self.folder/'course-extracted')
        self.assertEqual(images[7],[])
        self.assertEqual(images[11],[])
        for page in (3,5,6,10,12,13,21,22,23):
            self.assertTrue(images[page],f'第 {page} 页内容图未提取')


if __name__=='__main__':unittest.main()
