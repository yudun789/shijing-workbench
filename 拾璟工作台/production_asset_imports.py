"""Browser file selections copied locally in bounded chunks; associate only on finish."""
import copy,json,re,secrets,shutil,threading
from pathlib import Path,PurePosixPath
from core import within
from atomic_json import read,write
from production_store import now,require_active_project
from decision_engine import digest
from production_libraries import LIBRARY_ROLES,batches

VIDEO={'.mp4','.mov','.mkv','.avi','.webm','.m4v'}
CAMERA_VIDEO=VIDEO|{'.mxf'}
IMAGE={'.png','.jpg','.jpeg','.webp','.bmp'}
AUDIO={'.wav','.mp3','.m4a','.aac','.flac','.ogg','.wma'}
EXTENSIONS={**{r:CAMERA_VIDEO for r in ('main_video','side_video')},**{r:VIDEO for r in ('intro','outro','sample')},'audio':AUDIO,'music':AUDIO,'person_background':IMAGE|VIDEO,'side':IMAGE|VIDEO,'full':IMAGE|VIDEO,'namebar':IMAGE|VIDEO,'teacher_namebar':IMAGE|VIDEO,'font':{'.ttf','.otf'},'script':{'.docx','.txt','.md','.srt'},'ppt':{'.pptx'},**dict.fromkeys(LIBRARY_ROLES)}
LESSON_ROLES={'main_video','side_video','teacher_namebar','audio','script','ppt','library'}
MULTI_ROLES={'side','full','person_background','font'}
EXTENSIONS.update(sample_project={'.prproj'},transition=IMAGE|VIDEO)
MULTI_ROLES.add('transition')
CHUNK=8*1024*1024

def filename(value):
    if not isinstance(value,str) or not value or len(value)>230 or '\\' in value:raise ValueError('文件名或相对目录无效')
    path=PurePosixPath(value)
    if path.is_absolute() or any(p in {'','.','..'} for p in value.split('/')):raise ValueError('文件名不能包含越级路径')
    for part in path.parts:
        if re.search(r'[<>:"|?*\x00-\x1f]',part) or part.rstrip(' .')!=part or re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)',part,re.I):raise ValueError('文件名不适用于本机，请重命名文件后重试')
    return path

class AssetImports:
    def __init__(self,service):self.service=service;self.directory=service.store.directory/'asset-imports';self.directory.mkdir(exist_ok=True);self.lock=threading.RLock()

    def session(self,token):
        if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):raise ValueError('导入编号无效')
        directory=within(self.directory/token,self.directory)
        if not (directory/'session.json').is_file():raise ValueError('未找到本次导入，请重新选择文件')
        state=read(directory/'session.json');expected=self.service.store.folder(state['project_id'])/'imported-assets'/token
        if Path(state['destination']).resolve()!=expected.resolve() or state.get('id')!=token:raise ValueError('导入目录校验失败')
        return directory,state

    def target(self,d,lid,role,check_locks=True):
        if role not in EXTENSIONS:raise ValueError('素材类型无效')
        lesson=self.service.store.lesson(d,lid) if lid and role in LESSON_ROLES else None
        if role in LESSON_ROLES and lesson is None:raise ValueError('请先选择课节')
        affected=[lesson] if role in LESSON_ROLES else d['lessons']
        if check_locks and role not in MULTI_ROLES|LIBRARY_ROLES|{'sample_project'} and any(s.get('locked') for l in affected for s in l.get('scenes',[])):raise ValueError('更换素材会影响已锁定画面，请先解锁')
        return lesson['assets'] if role in LESSON_ROLES else d['shared']

    def start(self,p):
        d=self.service.store.load(p['project_id']);require_active_project(d)
        role=p['role'];lid=p.get('lesson_id') if role in LESSON_ROLES else None
        target=self.target(d,lid,role,False);files=p.get('files')
        multi=role in MULTI_ROLES
        library=role in LIBRARY_ROLES
        if not isinstance(files,list) or not 1<=len(files)<=2000 or (not library and not multi and len(files)!=1):raise ValueError('此素材栏请选择一个文件，底板和字体可多选，素材库每次最多可选两千个文件')
        if multi and len(files)>50:raise ValueError('每类候选素材一次最多导入五十款')
        rows=[];seen=set()
        for f in files:
            name=str(filename(f.get('name')));suffix=PurePosixPath(name).suffix.lower()
            if not library and suffix not in EXTENSIONS[role]:raise ValueError('文件类型不适合当前素材栏：'+PurePosixPath(name).name)
            if not library and '/' in name:raise ValueError('此素材栏请选择单个文件')
            size=f.get('size')
            if type(size) is not int or not 1<=size<=512*1024**3:raise ValueError('文件为空或超过单文件五百一十二GB上限')
            if role=='font' and size>100*1024**2:raise ValueError('单个字体文件不能超过一百MB')
            if name.casefold() in seen:raise ValueError('所选文件存在重名，请分开导入或先重命名')
            seen.add(name.casefold());rows.append({'name':name,'size':size})
        total=sum(f['size'] for f in rows)
        token=p.get('upload_id',secrets.token_hex(16))
        if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):raise ValueError('导入编号无效')
        directory=within(self.directory/token,self.directory)
        with self.lock:
            if (directory/'session.json').is_file():
                _,state=self.session(token)
                if (state['project_id'],state['lesson_id'],state['role'],state['files'])!=(d['id'],lid,role,rows):
                    raise ValueError('所选文件与上次导入不一致')
                return {**self.status(token),'chunk_size':CHUNK,'total':total}
            self.target(d,lid,role)
            if multi:
                from production_background_variants import options
                from production_asset_management import font_options
                if len(font_options(d) if role=='font' else options(d,role))+len(rows)>50:raise ValueError('这一类素材加上本次文件将超过五十款，请先移出不用的候选')
            if shutil.disk_usage(self.directory).free<total+64*1024**2:raise ValueError('项目所在磁盘空间不足，请先释放空间再导入')
            directory.mkdir(exist_ok=True)
            destination=self.service.store.folder(d['id'])/'imported-assets'/token
            destination.mkdir(parents=True,exist_ok=True)
            state={'id':token,'project_id':d['id'],'lesson_id':lid,'role':role,'files':rows,'destination':str(destination),'target_before':digest(target.get(role)),'status':'receiving','created':now(),'total':total}
            write(directory/'session.json',state)
            return {'upload_id':token,'chunk_size':CHUNK,'total':total,'offsets':[0]*len(rows),'status':'receiving'}

    def status(self,token):
        with self.lock:
            directory,state=self.session(token)
            return {'upload_id':token,'status':state['status'],'offsets':[(directory/(str(i)+'.part')).stat().st_size if (directory/(str(i)+'.part')).exists() else f['size'] if (Path(state['destination'])/f['name']).is_file() else 0 for i,f in enumerate(state['files'])]}

    def chunk(self,token,index,offset,data):
        with self.lock:
            directory,state=self.session(token)
            if state['status']!='receiving':raise ValueError('本次导入已结束或取消')
            if type(index) is not int or not 0<=index<len(state['files']) or type(offset) is not int or offset<0:raise ValueError('文件分块位置无效')
            if not data or len(data)>CHUNK:raise ValueError('文件分块过大或为空')
            part=directory/(str(index)+'.part');current=part.stat().st_size if part.exists() else 0;expected=state['files'][index]['size']
            if offset+len(data)>expected:raise ValueError('文件分块超出声明大小')
            if offset<current:
                with part.open('rb') as file:file.seek(offset);same=file.read(len(data))==data
                if same and offset+len(data)<=current:return {'offset':current,'reused':True}
                raise ValueError('重复分块内容不一致，请重新选择文件')
            if offset!=current:raise ValueError('文件分块顺序变化，请重新选择文件')
            try:
                with part.open('ab') as file:
                    if file.write(data)!=len(data):raise OSError('文件分块未完整写入')
            except OSError:
                # A short write must not advance the resume point.
                if part.exists():
                    with part.open('r+b') as file:file.truncate(current)
                raise
            return {'offset':current+len(data)}

    def associated(self,d,state,current):
        from production_background_variants import CANDIDATE_ROLES,registered
        from production_asset_management import archive_rows,font_registered
        role,token=state['role'],state['id']
        if role in LIBRARY_ROLES:
            rows=batches(current)+archive_rows(d,role,state['lesson_id'] if role in LESSON_ROLES else None)
            return any(row.get('import_id')==token for row in rows)
        return (current.get('import_id')==token or (role in CANDIDATE_ROLES and registered(d,role,token))
                or (role=='font' and font_registered(d,token)))

    def finish(self,token):
        with self.lock:
            directory,state=self.session(token)
            if state['status']=='cancelled':raise ValueError('导入已取消，原素材保持')
            d=self.service.store.load(state['project_id']);role=state['role'];target=self.target(d,state['lesson_id'],role,False)
            current=target.get(role) or {}
            if self.associated(d,state,current):return {'associated':True,'role':role,'files':len(state['files'])}
            if state['status']=='done':return {'associated':False,'superseded':True,'role':role}
            require_active_project(d)
            self.target(d,state['lesson_id'],role)
            library=role in LIBRARY_ROLES
            if role not in MULTI_ROLES|LIBRARY_ROLES and digest(target.get(role))!=state['target_before']:raise ValueError('该素材栏已在其他位置修改，未覆盖新素材；请重新选择文件')
            destination=within(state['destination'],self.service.store.folder(d['id']))
            for i,f in enumerate(state['files']):
                part=directory/(str(i)+'.part');final=within(destination/f['name'],destination)
                if final.is_file() and final.stat().st_size==f['size']:continue
                if not part.is_file() or part.stat().st_size!=f['size']:raise ValueError('文件尚未完整导入，未关联素材')
            for i,f in enumerate(state['files']):
                final=within(destination/f['name'],destination);final.parent.mkdir(parents=True,exist_ok=True);part=directory/(str(i)+'.part')
                if part.exists():part.replace(final)
            path=destination if library else destination/state['files'][0]['name']
            names=[f['name'] for f in state['files']];root=names[0].split('/')[0]
            display=Path(names[0]).name
            if library and len(names)>1:
                group=root if all(n.startswith(root+'/') for n in names) else '批量导入'
                display=f'{group}（{len(names)} 个文件）'
            if role in MULTI_ROLES:self.service.action({'action':'font_variants' if role=='font' else 'asset_variants','project_id':d['id'],'role':role,'paths':[str(destination/n) for n in names],'import_id':token,'expected_revision':d['revision']})
            else:self.service.action({'action':'asset','project_id':d['id'],'lesson_id':state['lesson_id'],'role':role,'path':str(path),'import_id':token,'display_name':display,'file_count':len(names),'expected_revision':d['revision']})
            state.update(status='done',finished=now());write(directory/'session.json',state)
            return {'associated':True,'role':role,'files':len(state['files'])}

    def cancel(self,token):
        with self.lock:
            directory,state=self.session(token)
            d=self.service.store.load(state['project_id']);target=self.target(d,state['lesson_id'],state['role'],False)
            if state['status']=='done' or self.associated(d,state,target.get(state['role']) or {}):return {'cancelled':False,'already_finished':True}
            state['status']='cancelled';write(directory/'session.json',state)
            # Only individually named files owned by this session are removed.
            for i,f in enumerate(state['files']):
                part=within(directory/(str(i)+'.part'),directory)
                if part.is_file():part.unlink()
                final=within(Path(state['destination'])/f['name'],Path(state['destination']))
                if final.is_file():final.unlink()
            return {'cancelled':True}
