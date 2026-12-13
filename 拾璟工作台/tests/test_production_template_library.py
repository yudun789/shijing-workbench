import json
import tempfile
import unittest
import threading
from pathlib import Path

from core import ROOT
from production_store import ProjectStore, current_design_signature
from production_service import ProductionService
from production_template_learning import map_box, register, verified_file
from production_template_library import (approve_skin, imported_sample_pair, install, overview, prepare_closure, project_file,
                                         public_file, review, use)


class TemplateLibraryTest(unittest.TestCase):
    def test_imported_sample_pair_requires_both_owned_files(self):
        video = self.store.folder(self.a) / '已导入.mp4'
        project_file_path = video.with_suffix('.prproj')
        video.write_bytes(b'video')
        project_file_path.write_bytes(b'project')
        project = self.store.load(self.a)
        project['shared']['sample'] = {'path': str(video)}
        self.assertFalse(imported_sample_pair(self.store, self.a, project)['ready'])
        project['shared']['sample_project'] = {'path': str(project_file_path)}
        pair = imported_sample_pair(self.store, self.a, project)
        self.assertTrue(pair['ready'])
        self.assertEqual(pair['label'], '已导入')
        self.assertEqual((pair['video_name'], pair['project_name']), ('已导入.mp4', '已导入.prproj'))
        project['shared']['sample']['display_name'] = '汽车实验学8-3.mp4'
        self.assertEqual(imported_sample_pair(self.store, self.a, project)['label'], '汽车实验学8-3')
        project['shared']['sample']['display_name'] = ' '
        self.assertEqual(imported_sample_pair(self.store, self.a, project)['label'], project['name'])
        self.store.save(project, 'fixture-pair', expected=project['revision'])
        self.assertTrue(overview(self.store, self.a)['imported_sample_pair']['ready'])

    def test_template_study_queue_and_register_reject_other_project_path(self):
        video = self.store.folder(self.a) / '课节.mp4'
        project_file_path = video.with_suffix('.prproj')
        video.write_bytes(b'video')
        project_file_path.write_bytes(b'project')
        entry = {'label': '越界', 'video': str(video), 'project_file': str(project_file_path)}
        service = ProductionService.__new__(ProductionService)
        service.store, service.lock = self.store, threading.RLock()
        with self.assertRaisesRegex(ValueError, '不能引用其他项目'):
            service.queue(self.b, None, 'template_study', {'samples': [entry]})
        with self.assertRaisesRegex(ValueError, '不能引用其他项目'):
            register(self.store, self.b, [entry])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.store = ProjectStore(Path(temp.name))
        self.a = self.store.create('项目甲')['id']
        self.b = self.store.create('项目乙')['id']

    def sample(self, pid, number, font, offset=0, kind='definition', paths=None):
        skey = f'{pid}-{number}'
        video_hash, project_hash = (tuple(verified_file(p) for p in paths) if paths
                                    else (skey+'-video',skey+'-pr'))
        common = {'sample_id':skey,'project_id':pid,'video_sha256':video_hash,
                  'project_sha256':project_hash,'sequence_uid':skey+'-seq'}
        frame = {**common, 'mode':'full', 'content_type':kind, 'align':'left',
                 'second':5.0, 'frame_index':125, 'frame_sha256':skey+'-frame',
                 'layout':{'title':[.1+offset,.12,.40,.10], 'body':[.1+offset,.24,.50,.32]},
                 'metrics':{'title_body_scale':1.6}, 'objects':[{'object_id':'3','track':'V3'}]}
        return {**common,'label':skey,'sequence_name':skey,'frame_count':1,'media':[],
                'observations':[frame,dict(frame)],
                'style_evidence':[{'second':5,'frame_sha256':frame['frame_sha256'],
                                   'title_estimate':{'color':'#CC4499'},'other_estimates':{},
                                   'native_title':[{'font':font}]}]}

    def candidate(self, pid, scope='public'):
        return overview(self.store,pid)[scope+'_candidates'][0]

    def decide(self, pid, candidate, decision, scope='public', **fields):
        return review(self.store,pid,{'scope':scope,'candidate_id':candidate['id'],
                       'token':candidate['token'],'decision':decision,**fields})

    def test_cross_project_review_dedup_and_isolation(self):
        a = [self.sample(self.a,1,'Font-A'),self.sample(self.a,2,'Font-A',.05)]
        b = [self.sample(self.b,1,'Font-B'),self.sample(self.b,2,'Font-B',.02)]
        install(self.store,self.a,a)
        self.assertFalse(overview(self.store,self.a)['public_candidates'])
        install(self.store,self.b,b)
        install(self.store,self.a,a)
        shared = self.candidate(self.a)
        self.assertEqual((shared['sample_count'],shared['frame_count']), (4,4))
        self.assertFalse(public_file(self.store).exists())
        self.decide(self.a,shared,'approve')
        saved = public_file(self.store).read_text('utf-8')
        for private in ('#CC4499','Font-A','Font-B'):
            self.assertNotIn(private,saved)
        self.assertIn('Font-A',str(overview(self.store,self.a)['skin_candidate']))
        self.assertNotIn('Font-B',str(overview(self.store,self.a)['skin_candidate']))
        with self.assertRaisesRegex(ValueError,'已经登记在其他项目'):
            install(self.store,self.b,[{**a[0], 'project_id':self.b}])

    def test_approved_match_adds_only_independent_samples(self):
        install(self.store,self.a,[self.sample(self.a,1,'Font-A')])
        install(self.store,self.b,[self.sample(self.b,1,'Font-B')])
        row = self.candidate(self.a)
        target = self.decide(self.a,row,'approve')['published_id']
        install(self.store,self.b,[self.sample(self.b,2,'Font-B',.03)])
        more = self.candidate(self.a)
        self.assertEqual(more['relation'],'duplicate')
        self.assertEqual(self.decide(self.a,more,'approve')['published_id'],target)
        current = overview(self.store,self.a)['approved']
        self.assertEqual(len(current),1)
        self.assertEqual(current[0]['sample_count'],3)
        self.assertEqual(current[0]['layout'],row['layout'])

    def test_correction_invalidates_old_token_and_rejection_stays_private(self):
        install(self.store,self.a,[self.sample(self.a,1,'Font-A')])
        started = self.candidate(self.a,'project')
        self.decide(self.a,started,'correct',scope='project',applies='用于正式定义',exceptions='例题另选')
        with self.assertRaisesRegex(ValueError,'候选已变更'):
            self.decide(self.a,started,'approve',scope='project')
        current = self.candidate(self.a,'project')
        self.decide(self.a,current,'reject',scope='project',note='角标层证据不足')
        self.assertEqual(self.candidate(self.a,'project')['status'],'reject')
        self.assertFalse(public_file(self.store).exists())
        skin = overview(self.store,self.a)['skin_candidate']
        approved = approve_skin(self.store,self.a,skin['token'],'写实为主')
        self.assertEqual(approved['roles']['title']['font'],'Font-A')
        self.assertEqual(approved['version'],1)

    def test_t17_closure_checks_both_files_and_host_before_extracting(self):
        from production_knowledge import template_deliveries
        folder = self.store.folder(self.a)
        video, pr = folder/'version.mp4', folder/'version.prproj'
        video.write_bytes(b'approved video')
        pr.write_bytes(b'approved project')
        sample = self.sample(self.a,1,'Font-A',paths=(video,pr))
        install(self.store,self.a,[sample])
        project = self.store.add_lesson(self.a,'待核验课节')
        lesson = project['lessons'][0]
        lesson['scenes'] = [{'id':'s1','plan':{'mode':'layered','scene':{'start':0,'end':6},'layers':[]}}]
        signature = current_design_signature(lesson)
        lesson['design_approval'] = {'signature':signature}
        native = {'id':'current','kind':'premiere_project','design_signature':signature,'path':str(pr),
                  'pr_project':{'path':str(pr),'sha256':verified_file(pr),'version':1},
                  'movie':{'path':str(video),'sha256':verified_file(video)},
                  'delivery_stages':{k:{'status':'passed','at':1} for k in
                                     ('pr_written','pr_verified','movie_rendered','movie_verified')},
                  'host_review':{'status':'passed'}}
        legacy = {'id':'legacy','kind':'premiere_video','design_signature':signature,
                  'path':str(video),'pr_project':{'path':str(pr)}}
        for row, reason in [(legacy,None),(dict(native,movie=None),'成片未登记'),
                            (dict(native,movie={'path':str(folder/'gone.mp4')}),'成片文件缺失'),
                            (dict(native,host_review={'status':'pending'}),'待宿主验收'),
                            (dict(native,host_review={'status':'failed'}),'宿主验收未通过'),
                            (native,None)]:
            with self.subTest(reason=reason,kind=row['kind']):
                lesson['artifacts'] = [row]
                self.store.save(project,'fixture')
                deliveries = template_deliveries(self.store,project)
                if reason:
                    self.assertFalse(deliveries)
                    with self.assertRaisesRegex(ValueError,reason):
                        prepare_closure(self.store,self.a)
                else:
                    self.assertEqual(deliveries[(verified_file(video),verified_file(pr))]['artifact_id'],row['id'])
                    self.assertEqual(prepare_closure(self.store,self.a)['candidates'],1)
        candidate = self.candidate(self.a)
        video.write_bytes(b'tampered video')
        with self.assertRaisesRegex(ValueError,'成片 SHA-256'):
            prepare_closure(self.store,self.a)
        with self.assertRaisesRegex(ValueError,'交付发生变化'):
            self.decide(self.a,candidate,'approve')

    def test_closure_requires_the_approved_delivery_and_reuses_without_its_project(self):
        movie = self.store.folder(self.a)/'已交付.mp4'
        project_file_path = movie.with_suffix('.prproj')
        movie.write_bytes(b'published video fixture')
        project_file_path.write_bytes(b'published Premiere fixture')
        sample = self.sample(self.a,1,'Font-A',paths=(movie,project_file_path))
        install(self.store,self.a,[sample])
        self.store.add_lesson(self.a,'已制作课节')
        with self.assertRaisesRegex(ValueError,'没有已审核'):
            prepare_closure(self.store,self.a)

        def deliver(project):
            lesson = project['lessons'][0]
            lesson['scenes'] = [{'id':'s1','plan':{'mode':'layered','scene':{'start':0,'end':6},'layers':[]}}]
            signature = current_design_signature(lesson)
            lesson['design_approval'] = {'signature':signature}
            lesson['artifacts'] = [{'id':'approved-publish','kind':'premiere_video','path':str(movie),
                                   'pr_project':{'path':str(project_file_path)}, 'design_signature':signature}]
        self.store.mutate(self.a,'fixture-deliver',deliver)
        self.assertEqual(prepare_closure(self.store,self.a)['candidates'],1)
        row = self.candidate(self.a)
        movie.write_bytes(b'changed output')
        with self.assertRaisesRegex(ValueError,'交付发生变化'):
            self.decide(self.a,row,'approve')
        movie.write_bytes(b'published video fixture')
        target = self.decide(self.a,row,'approve')['published_id']
        self.store.folder(self.a).rename(self.store.directory/'isolated-project-removed')
        result = use(self.store,self.b,target,1)
        self.assertEqual(result['skeleton']['sample_count'],1)
        published = public_file(self.store)
        self.assertLess(published.stat().st_size,1024**2)
        self.assertEqual({f.suffix for f in published.parent.iterdir()},{'.json'})
        self.assertEqual(json.loads(project_file(self.store,self.b).read_text('utf-8'))['patterns_used'],{target:1})

    def test_geometry_maps_picture_extent_and_rejects_a_cropped_box(self):
        self.assertEqual(map_box([128,72,640,360],[0,0,1280,720],[0,0,1920,1080]),[192,108,960,540])
        self.assertEqual(map_box([192,108,960,540],[0,0,1920,1080],[0,0,1280,720]),[128,72,640,360])
        self.assertEqual(map_box([0,85,128,72],[0,80,1280,560],[0,0,1920,840]),[0,7.5,192,108])
        with self.assertRaisesRegex(ValueError,'超出'):
            map_box([0,65,128,72],[0,80,1280,560],[0,0,1920,840])

    def test_register_recomputes_hash_and_deduplicates(self):
        video = self.store.folder(self.a)/'课节.mp4'
        project = video.with_suffix('.prproj')
        video.write_bytes(b'sample')
        project.write_bytes(b'project')
        entry = {'label':'同课','video':str(video),'project_file':str(project)}
        rows = register(self.store,self.a,[entry,entry])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['video_sha256'],verified_file(video))
        with self.assertRaisesRegex(ValueError,'与登记不一致'):
            register(self.store,self.a,[{**entry,'video_sha256':'0'*64}])
        with self.assertRaisesRegex(ValueError,'不能引用其他项目'):
            register(self.store,self.b,[entry])
