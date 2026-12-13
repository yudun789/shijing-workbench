import tempfile
import unittest
from pathlib import Path
from planning_fixtures import write_approved_fixture

from atomic_json import write
from production_knowledge import archive, status
from production_space_sync import load_snapshot, preview, review_candidate, save_candidate, save_snapshot
from production_store import ProjectStore


class ProductionKnowledgeTests(unittest.TestCase):
    def setUp(self):
        directory=Path(__file__).resolve().parents[1]/'核验记录'
        temporary=tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(temporary.cleanup)
        self.store=ProjectStore(temporary.name)
        project=self.store.create('不公开的客户项目')
        project=self.store.add_lesson(project['id'],'不公开的讲师姓名')
        project['project_design_feedback']=[{'id':'feedback','lesson_id':project['lessons'][0]['id'],
            'lesson_name':'不公开的讲师姓名','text':'出场顺序需要调整。附件在 C:\\Users\\private\\lesson.docx'}]
        project['project_layout_rules']=[
            {'id':'enabled-rule','enabled':True,'spec':{'kind':'title_gap','scope':'project',
             'modes':['full'],'values':{'full':40},'description':'含内部客户信息'}},
            {'id':'draft-rule','enabled':False,'draft':{'kind':'title_gap','scope':'project',
             'modes':['side'],'values':{'side':180}},'description':'未确认草稿'},
        ]
        self.project=self.store.save(project,'project_design_feedback',expected=project['revision'])
        rules=[{'instruction':'标题和正文留有间距','condition':'信息较密时','exception':'仍核对视觉分组',
                'evidence':[{'video':'内部样片.mov','second':5.5}]},
               {'instruction':'打开 C:\\Users\\private 共享目录','evidence':[]},
               {'instruction':'联系 codex@example.org','evidence':[]}]
        write_approved_fixture(self.store.directory,{'status':'ready','active_rules':rules})

    def test_t17_delivery_states_summary_and_current_lesson_stage(self):
        from production_knowledge import lesson_summary, resolve_delivery, template_deliveries
        from production_store import current_design_signature, scene_signature
        from production_workflow import lesson_stage
        from production_media import sha

        project=self.project
        lesson=project['lessons'][0]
        scene={'id':'s1','plan':{'mode':'layered','scene':{'start':0,'end':2},'layers':[]}}
        scene['approval']=scene_signature(scene)
        lesson.update(scenes=[scene],layered_design={'id':'design'})
        signature=current_design_signature(lesson)
        lesson['design_approval']={'signature':signature}
        folder=self.store.folder(project['id'])
        pr=folder/'课节-V1.prproj'
        movie=folder/'课节-V1.mp4'
        pr.write_bytes(b'pr')
        movie.write_bytes(b'video')
        legacy={'id':'legacy','kind':'premiere_video','path':str(movie),
                'pr_project':{'path':str(pr)},'design_signature':signature}
        native={'id':'new','kind':'premiere_project','path':str(pr),'design_signature':signature,
                'pr_project':{'path':str(pr),'sha256':sha(pr),'version':2},
                'movie':{'path':str(movie),'sha256':sha(movie)},'host_review':{'status':'passed'}}
        for row, expected, reason in [
                (legacy,'accepted',''), (native,'accepted',''),
                (dict(native,movie=None),'project_ready','成片未登记'),
                (dict(native,movie={'path':str(folder/'missing.mp4')}),'needs_reverify','成片文件缺失'),
                (dict(native,host_review={}),'movie_ready','待宿主验收'),
                (dict(native,host_review={'status':'pending'}),'awaiting_host_review','待宿主验收'),
                (dict(native,host_review={'status':'failed'}),'needs_reverify','宿主验收未通过'),
                (dict(native,delivery_stages={'movie_verified':{'status':'failed'}}),'needs_reverify','成片回读'),
                (dict(native,pr_project=dict(native['pr_project'],sha256='bad')),'needs_reverify','工程 SHA-256'),
                (dict(native,movie={'path':str(movie)}),'needs_reverify','成片缺少登记的 SHA-256')]:
            with self.subTest(expected=expected,reason=reason):
                lesson['artifacts']=[legacy] if row is legacy else [legacy,row]
                delivery=resolve_delivery(self.store,project,lesson)
                self.assertEqual(delivery['status'],expected)
                self.assertIn(reason,'；'.join(delivery['missing_reasons']))
                summary=lesson_summary(project,lesson,self.store)
                self.assertEqual(summary['delivery_status'],expected)
                self.assertEqual(summary['versions'],[1] if row is legacy else [1,2])
                self.assertEqual(summary['current_delivery'],expected=='accepted')
                self.assertEqual(lesson_stage(project,lesson,self.store)=='completed',expected=='accepted')
                self.assertEqual(bool(template_deliveries(self.store,project)),expected=='accepted')
                if expected=='accepted':
                    self.assertEqual(delivery['missing_reasons'],[])
                    self.assertEqual((delivery['pr_sha256'],delivery['movie_sha256']),(sha(pr),sha(movie)))

    def test_archive_summary_is_bound_to_recorded_project_revision(self):
        self.assertIsNone(status(self.store,self.project)['archive'])
        with self.assertRaisesRegex(ValueError,'归档'):
            archive(self.store,self.project)
        archived=self.store.manage_project(self.project['id'],'archive_project',self.project['revision'])
        record=archive(self.store,archived)
        self.assertIn('不公开的客户项目',record['markdown'])
        self.assertIn('归档项目',record['markdown'])
        self.assertIn('出场顺序需要调整',record['markdown'])
        self.assertEqual(archive(self.store,archived),record)
        state=status(self.store,archived)
        self.assertEqual(state['archive'],record)
        self.assertEqual(state['summary'],record)

    def test_selected_snapshot_contains_only_safe_sections_and_rejects_stale_preview(self):
        whole=preview(self.store,self.project,['summary','decisions','design_review','rules'])
        markdown=whole['markdown']
        for absent in ('不公开','内部样片.mov','草稿','含内部客户信息','C:\\Users','example.org','180'):
            self.assertNotIn(absent,markdown)
        self.assertIn('课节 1',markdown)
        self.assertIn('参考视频 1 5.5 秒',markdown)
        self.assertIn('项目版本',markdown)
        self.assertIn('按剪后口播顺序布置图文',markdown)
        snapshot=save_snapshot(self.store,self.project,whole['sections'],whole['digest'])
        self.assertEqual(load_snapshot(self.store,self.project,whole['digest']),snapshot)
        self.assertEqual(save_snapshot(self.store,self.project,whole['sections'],whole['digest']),snapshot)
        selective=preview(self.store,self.project,['decisions'])
        self.assertIn('## 历史决策',selective['markdown'])
        self.assertNotIn('## 设计复盘',selective['markdown'])
        self.store.save(self.project,'metadata_update',expected=self.project['revision'])
        with self.assertRaisesRegex(ValueError,'重新预览'):
            save_snapshot(self.store,self.project,whole['sections'],whole['digest'])

    def test_space_candidates_remain_separate_from_live_rules_and_flag_stale_revision(self):
        draft=preview(self.store,self.project,['rules'])
        saved=save_snapshot(self.store,self.project,draft['sections'],draft['digest'])
        payload={'snapshot_digest':saved['digest'],'page_id':'opaque-page-v1','sequence':9,
                 'markdown':'建议把正文安全区向右移动。'}
        candidate=save_candidate(self.store,self.project,payload)
        self.assertEqual(candidate,save_candidate(self.store,self.project,payload))
        self.assertFalse(candidate['stale'])
        updated=self.store.save(self.project,'metadata_update',expected=self.project['revision'])
        self.assertTrue(status(self.store,updated)['candidates'][0]['stale'])
        reviewed=review_candidate(self.store,updated,candidate['id'],'keep')
        self.assertEqual(reviewed['status'],'kept')
        self.assertEqual(reviewed['markdown'],payload['markdown'])
        self.assertEqual(self.store.load(updated['id'])['project_layout_rules'],self.project['project_layout_rules'])


if __name__=='__main__':
    unittest.main()
