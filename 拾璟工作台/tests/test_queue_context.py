import copy,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from queue_context import counted_message,project_context,scene_progress,task_progress,worker_message
from production_service import ProductionService
from production_store import ProjectStore
from decision_service import write_json
from test_project_layout_rules import fixture

class QueueContextTests(unittest.TestCase):
    def test_owner_and_scene_title(self):
        d=fixture();c=project_context(d,'lesson');self.assertEqual(c['project_name'],'测试项目');self.assertEqual(c['lesson_name'],'测试课');self.assertEqual(scene_progress('生成设计稿 T01',c['scene_titles']),{'scene_id':'T01','scene_title':'测试标题'})
    def test_global_stage_and_unknown_scene_clear_current(self):
        titles={'T01':'标题'}
        for message in ('画面渲染完成，正在合并视频与处理音频','生成画面 T010','本地模型加载中'):
            self.assertIsNone(scene_progress(message,titles)['scene_id'])
    def test_first_generated_scene_can_supply_title_before_project_save(self):
        self.assertEqual(scene_progress('生成设计稿 NEW-01｜新知识点',{}),{'scene_id':'NEW-01','scene_title':'新知识点'})
    def test_measured_progress_keeps_the_active_scene_and_real_totals(self):
        message=counted_message('生成设计稿',2,8,'画面')+' · 画面 NEW-03｜下一段'
        self.assertEqual(scene_progress(message,{}),{'scene_id':'NEW-03','scene_title':'下一段'})
        self.assertEqual(task_progress(message),{'completed':2,'total':8,'unit':'画面'})
        self.assertIsNone(task_progress('加载本地模型'))
        self.assertIsNone(task_progress(counted_message('生成设计稿',9,8,'画面')))
    def test_worker_exposes_running_scene_but_not_loading_or_done(self):
        for status in ('loading','done','waiting_resource'):
            self.assertNotIn('画面',worker_message({'status':status,'current_scene':'T01'},'本地处理'))
        text=worker_message({'status':'running','current_scene':'T01','completed':2,'total':8},'截图复核');self.assertIn('画面 T01',text);self.assertIn('2/8',text)
    def test_progress_persists_ownership_scene_and_last_scene(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder:
            service=object.__new__(ProductionService);service.store=ProjectStore(folder);d=service.store.save(fixture(),'fixture');service.jobdir=Path(folder)/'jobs';service.jobdir.mkdir();j={'id':'job','project_id':d['id'],'lesson_id':'lesson','status':'running','created':1}
            write_json(service.jobdir/'job.json',j);service.progress(j,'design_skill_plan','本地规划 · 画面 T01');saved=json.loads((service.jobdir/'job.json').read_text(encoding='utf-8'));self.assertEqual(saved['project_name'],d['name']);self.assertEqual(saved['scene_title'],'测试标题')
            service.progress(j,'finalize','合并视频与处理音频');self.assertIsNone(j['scene_id']);self.assertEqual(j['last_scene_id'],'T01')
    def test_old_job_enrichment_is_read_only_and_cross_lesson_correct(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder:
            service=object.__new__(ProductionService);service.store=ProjectStore(folder);d=fixture();other=copy.deepcopy(d['lessons'][0]);other.update(id='other',name='另一课');d['lessons'].append(other);d=service.store.save(d,'fixture');service.jobdir=Path(folder)/'jobs';service.jobdir.mkdir();j={'id':'old','project_id':d['id'],'lesson_id':'other','status':'done','created':1};file=service.jobdir/'old.json';write_json(file,j);before=file.read_bytes();rows=service.jobs();self.assertEqual(rows[0]['lesson_name'],'另一课');self.assertEqual(file.read_bytes(),before)

if __name__=='__main__':unittest.main()
