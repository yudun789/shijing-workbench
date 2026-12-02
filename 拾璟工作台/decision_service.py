"""Persistence and media adapters for conditional planning. All outputs are trials."""
from pathlib import Path
import copy
import json
import re
import subprocess
import threading
import uuid
from PIL import Image
from datetime import datetime,timezone
from core import ROOT, MEDIA_BIN, within
from decision_engine import PlanningEngine,PROFILE,ENGINE_REVISION,clean_scene,digest,render_plan_svg,plan_defect_coverages

MANIFEST=Path('scenes.json')
ASSETS=Path('assets.json')
def stamp():return datetime.now(timezone.utc).isoformat()


def write_json(path,value):
    from atomic_json import write
    write(path,value)


class DecisionService:
    def __init__(self,store):
        self.store=store;self.directory=store.data/'decisions';self.directory.mkdir(exist_ok=True)
        self.engine=PlanningEngine(directory=store.data/'制作项目_v1');self.asset_lock=threading.Lock()
        self.implementation_hash=digest([ENGINE_REVISION,Path(__file__).read_text(encoding='utf-8')])
        manifest_file=self.directory/MANIFEST
        assets_file=self.directory/ASSETS
        manifest=json.loads(manifest_file.read_text(encoding='utf-8-sig')) if manifest_file.is_file() else {'scenes':[]}
        self.scenes=[clean_scene(s) for s in manifest['scenes']]
        self.by_id={s['id']:s for s in self.scenes}
        self.assets=json.loads(assets_file.read_text(encoding='utf-8-sig')) if assets_file.is_file() else []
        self.input_signatures={str(p.relative_to(store.workspace)):{'bytes':s.st_size,'mtime_ns':s.st_mtime_ns}
                               for p in (manifest_file,assets_file) if p.is_file() for s in (p.stat(),)}
        self.binding_path=self.directory/'compiled_bindings.json'
        if not self.binding_path.exists():
            self.create_bindings()
        with store.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS decision_runs(id TEXT PRIMARY KEY,kind TEXT,document TEXT,created TEXT)')

    def create_bindings(self):
        bindings={}
        for rule in self.store.rule_list():
            if rule['origin'].startswith(('semantic-review:','layout-review:')):
                rid=rule['origin'].rsplit(':',1)[1]
                bindings[rid]={'library_id':rule['id'],'version':rule['version'],'text_action_hash':digest({'condition':rule['condition'],'action':rule['action']})}
        write_json(self.binding_path,{'engine_version':'0.2','catalog_hash':self.engine.policy_hash,'bindings':bindings,'compiled_at':stamp(),'note':'手工实现的结构化条件映射；后续规则自由文字变更需要重新核对映射，不自动假定程序已理解'})

    def rule_states(self):
        compiled=json.loads(self.binding_path.read_text(encoding='utf-8'));states={}
        for rule in self.store.rule_list():
            if not rule['origin'].startswith(('semantic-review:','layout-review:')):continue
            rid=rule['origin'].rsplit(':',1)[1];binding=compiled['bindings'].get(rid,{})
            states[rid]={**rule,'binding_changed':compiled['catalog_hash']!=self.engine.policy_hash or binding.get('text_action_hash')!=digest({'condition':rule['condition'],'action':rule['action']})}
        return states

    def settings(self):
        path=self.directory/'settings.json'
        if path.exists():return json.loads(path.read_text(encoding='utf-8'))
        return {**copy.deepcopy(PROFILE),'identity_check':{
            'status':'needs_information','message':'请登记并确认当前讲师资料或人名条。'}}

    def save_settings(self,payload):
        current=self.settings();teacher=payload.get('instructor',current['instructor']);bar=payload.get('namebar',current['namebar'])
        if not isinstance(teacher,dict) or not isinstance(bar,dict):raise ValueError('讲师或人名条设置无效')
        verified=teacher.get('verified') is True
        name=str(teacher.get('name','')).strip()
        if verified and not name:raise ValueError('确认讲师资料时需要真实姓名')
        if len(name)>30 or len(str(teacher.get('unit','')))>60 or len(str(teacher.get('title','')))>30:raise ValueError('讲师资料过长，请检查')
        teacher={'name':name,'unit':str(teacher.get('unit','')).strip(),'title':str(teacher.get('title','')).strip(),'verified':verified}
        if bar.get('role')=='project_namebar':
            file=within(bar.get('path',''),ROOT)
            if not file.is_file() or file.suffix.lower() not in {'.png','.jpg','.jpeg','.mov','.mp4'}:raise ValueError('请提供项目内实际的人名条图片或视频')
            if bar.get('contains_name_verified') is not True:raise ValueError('先核对该人名条是否已包含正确姓名')
            bar={'role':'project_namebar','path':str(file),'contains_name_verified':True,'fingerprint':self.store.fingerprint(file),'verification_source':'user_asset_declaration'}
            if file.suffix.lower() in {'.png','.jpg','.jpeg'}:
                with Image.open(file) as im:w,h=im.size
            else:
                result=subprocess.run([str(MEDIA_BIN/'ffprobe.exe'),'-v','error','-show_streams','-of','json',str(file)],capture_output=True,check=True,timeout=30)
                video=next(s for s in json.loads(result.stdout)['streams'] if s['codec_type']=='video');w,h=video['width'],video['height']
            bar['full_canvas']=w>=960 and abs(w/h-16/9)<.03
        else:bar={'role':'none','contains_name_verified':False}
        settings={**current,'instructor':teacher,'namebar':bar,'body_font_size':int(payload.get('body_font_size',current['body_font_size'])),'line_height':float(payload.get('line_height',current['line_height']))}
        if bar.get('role')=='project_namebar':settings['identity_check']={**current.get('identity_check',{}),'status':'ready','message':'已登记含当前讲师姓名的人名条，将优先复用，不要求重复输入姓名。'}
        elif verified:settings['identity_check']={**current.get('identity_check',{}),'status':'ready','message':'已使用用户提供并确认的讲师资料；开场可生成文字人名条试验。'}
        # Validate geometry before persisting, without requiring production identity.
        self.engine.evaluate({'title':'参数检查','points':['正文区域检查'],'start':1},settings,trial=True)
        settings['updated']=stamp();write_json(self.directory/'settings.json',settings);return settings

    def public_scenes(self):
        origin='已登记的分镜和课件资料' if self.scenes else '暂无已登记分镜'
        return {'scenes':self.scenes,'count':len(self.scenes),'input_origin':origin,'historical_layouts_used_as_decision_input':False,'boundary_generation':'已有分段；非新模型自动知识点切分','terminology_status':'九处继续暂缓，不校改原声或字幕','settings':self.settings(),'cut_boundary_candidates':self.cut_boundaries()}

    def cut_boundaries(self):
        candidates=[]
        for course in ('X','J'):
            spans=[]
            for scene in self.scenes:
                if scene.get('course')!=course:continue
                cursor=scene['start']
                for span in scene.get('source_kept_spans',[]):
                    duration=span['source_end']-span['source_start']
                    spans.append({'source_start':span['source_start'],'source_end':span['source_end'],'output_start':cursor,'output_end':cursor+duration});cursor+=duration
            for prev,next_span in zip(spans,spans[1:]):
                if next_span['source_start']-prev['source_end']>.01:
                    candidates.append({'id':f'{course}-CUT-{len(candidates)+1:02d}','kind':'cut_boundary','course':course,'output_time':round(next_span['output_start'],6),'source_gap':[prev['source_end'],next_span['source_start']],'verified':False,'description':'来自已批准删剪记录；只是衔接核对点，不等于已发现跳帧'})
        return candidates

    def examples(self):
        path=self.directory/'examples.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []

    def run_one(self,payload,persist=True):
        for rel,expected in self.input_signatures.items():
            path=self.store.workspace/rel
            if not path.is_file() or path.stat().st_size!=expected['bytes'] or path.stat().st_mtime_ns!=expected['mtime_ns']:raise ValueError('课程输入已变化，请重新加载并核对来源后再计算')
        sid=payload.get('scene_id')
        if sid and sid not in self.by_id:raise ValueError('课节片段不存在')
        scene=copy.deepcopy(self.by_id[sid]) if sid else clean_scene(payload.get('scene',{}))
        profile=self.settings()
        profile.update({k:payload[k] for k in ('body_font_size','line_height') if k in payload})
        bar=profile.get('namebar',{})
        if bar.get('role')=='project_namebar':
            path=Path(bar['path'])
            if not path.is_file() or self.store.fingerprint(path)!=bar['fingerprint']:
                profile['namebar']={'role':'none','contains_name_verified':False}
                profile['identity_check']['message']='人名条素材已变化，需重新核对姓名'
        result=self.engine.evaluate(scene,profile,payload.get('facts'),payload.get('overrides'),payload.get('trial',True),self.rule_states())
        result.update(id=uuid.uuid4().hex[:16],created=stamp(),input_provenance='现有课程内容' if sid else '自定义试验输入',identity_check=profile.get('identity_check'),body_profile={'font_size':profile['body_font_size'],'line_height':profile['line_height']},input_signatures=self.input_signatures,implementation_hash=self.implementation_hash,facts_are_input_declarations_not_defect_detection=True)
        result['svg']=render_plan_svg(result,int(payload.get('page',0)))
        result['ready_for_trial_review']=bool(result['mode'])
        result['ready_for_production']=False
        if persist:self.persist(result,'single')
        return result

    def persist(self,result,kind):
        with self.store.db() as db:db.execute('INSERT INTO decision_runs VALUES (?,?,?,?)',(result['id'],kind,json.dumps(result,ensure_ascii=False),stamp()))
        write_json(self.directory/'runs'/f'{result["id"]}.json',result)

    def batch(self,payload):
        course=payload.get('course','all')
        if course not in {'all','X','J'}:raise ValueError('课节选择无效')
        scenes=[s for s in self.scenes if course=='all' or s['course']==course]
        findings=payload.get('reviewed_source_findings',[])
        if not isinstance(findings,list) or len(findings)>100:raise ValueError('源画面问题记录无效')
        coverages=plan_defect_coverages(scenes,findings)
        results=[]
        for scene in scenes:
            facts={}
            if any(scene['id'] in p.get('scene_ids',[]) for p in coverages):facts['presenter_defect_verified']=True
            result=self.run_one({'scene_id':scene['id'],'facts':facts,'trial':True},persist=False)
            # Batch output keeps the data plan. SVG can be regenerated for a selected row.
            result.pop('svg',None);results.append(result)
        batch={'id':uuid.uuid4().hex[:16],'created':stamp(),'kind':'batch_conditional_trial','trial':True,'results':results,'source_coverages':coverages,'cut_boundary_candidates':self.cut_boundaries(),'counts':{mode:sum(r['mode']==mode for r in results) for mode in ('side','full','presenter')},'blocked_scenes':sum(bool(r['blockers']) for r in results),'review_needed_scenes':sum(bool(r['review_notes']) for r in results),'scene_count':len(results),'old_layouts_used_as_input':False,'automatic_defect_detection':False,'formal_design_approved':False,'formal_sample_generated':False}
        self.persist(batch,'batch');write_json(self.directory/'latest_batch.json',batch);return batch

    def latest(self):
        path=self.directory/'latest_batch.json';return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def asset(self,kind,sid):
        if kind in {'full','side','rough'}:
            key=kind if sid=='plate' else f'{kind}/{sid}'
            asset=(self.settings().get('media') or {}).get(key)
            if not asset or not Path(asset['path']).is_file():
                raise ValueError('当前项目未登记该素材')
            return within(Path(asset['path']),ROOT)
        if kind=='namebar' and sid=='current':
            bar=self.settings().get('namebar',{});file=Path(bar.get('path',''))
            if bar.get('role')!='project_namebar' or not file.is_file() or self.store.fingerprint(file)!=bar['fingerprint']:raise ValueError('没有已核对的可复用人名条')
            if file.suffix.lower() in {'.png','.jpg','.jpeg'}:return within(file,ROOT)
            target=self.directory/'assets'/('namebar-'+bar['fingerprint'][:16]+'.png');target.parent.mkdir(exist_ok=True)
            with self.asset_lock:
                if not target.exists():
                    probe=json.loads(subprocess.run([str(MEDIA_BIN/'ffprobe.exe'),'-v','error','-show_format','-of','json',str(file)],capture_output=True,check=True,timeout=30).stdout)
                    middle=max(0,float(probe['format']['duration'])/2)
                    subprocess.run([str(MEDIA_BIN/'ffmpeg.exe'),'-hide_banner','-loglevel','error','-ss',str(middle),'-i',str(file),'-frames:v','1',str(target)],capture_output=True,check=True,timeout=60)
            return target
        if sid not in self.by_id:raise ValueError('没有该片段素材')
        scene=self.by_id[sid]
        if kind=='figure':
            ref=str(scene.get('figure',''))
            if not re.fullmatch(r'[^/\\]+/\d+/\d+',ref):raise ValueError('该片段没有图片型配图')
            course,page,pic=ref.split('/')
            entry=next((r for r in self.assets if r['course']==course and r['page']==int(page)),{})
            image=next((r['file'] for r in entry.get('images',[]) if r['picture_index']==int(pic)),None)
            if not image:raise ValueError('历史配图文件已移除')
            path=Path(image)
            if path.suffix.lower()=='.wmf':path=path.with_suffix('.png')
            return within(path,ROOT)
        if kind=='portrait':
            path=self.directory/'assets'/f'{sid}.jpg'
            with self.asset_lock:
                if not path.exists():
                    path.parent.mkdir(exist_ok=True)
                    rough=self.asset('rough',scene['course'])
                    moment=min(scene['end']-.1,scene['start']+min(3,(scene['end']-scene['start'])/2))
                    temp=path.with_name(sid+'.'+uuid.uuid4().hex[:6]+'.jpg')
                    result=subprocess.run([str(MEDIA_BIN/'ffmpeg.exe'),'-hide_banner','-loglevel','error','-ss',str(max(0,moment)),'-i',str(rough),'-frames:v','1','-q:v','2',str(temp)],capture_output=True,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess,'CREATE_NO_WINDOW') else 0)
                    if result.returncode:raise ValueError('讲师预览帧提取失败')
                    temp.replace(path)
            return path
        raise ValueError('素材类型不支持')
