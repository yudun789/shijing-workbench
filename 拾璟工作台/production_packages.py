"""Independent rule/style archives, chart redraw and editable project export."""
import csv,io,json,math,re,shutil,subprocess,zipfile
from pathlib import Path
from html import escape
from core import ROOT,within
from decision_service import write_json
from production_store import uid,now,current_design_signature
from production_media import sha,fingerprint
from course_fonts import ROLE_NAMES,assigned_fonts,local_font_css

def make_bundle(service,d,work,progress=lambda *args:None):
    from decision_engine import ENGINE_REVISION
    from production_rules import project_engine
    engine,_=project_engine(d)
    from project_layout_rules import portable_rules
    files={};manifest={'format':'shijing-style-bundle-v1','name':d['name'],'typography':d['typography'],'regions':d['regions'],
        'rules':((d.get('rule_bundle') or {}).get('manifest') or {}).get('rules',service.workbench.rule_list()),'independent_copy':True,'includes_credentials':False,'assets':{},
        'catalogs':{'semantic':engine.semantic,'layout':engine.layout},'compiled_catalog_hash':engine.policy_hash,'binding_engine_revision':ENGINE_REVISION,
        'compiled_bindings':json.loads(service.decisions.binding_path.read_text(encoding='utf-8')),'project_layout_rules':portable_rules(d)}
    for role in ('person_background','side','full','font'):
        a=d['shared'].get(role)
        if not a:raise ValueError('分享包缺少 '+role)
        path=within(a['path']);source=None;progress('bundle','打包 '+role)
        if role=='side' and path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp'}:
            from production_render import _poster
            source={'original':fingerprint(path),'at_seconds':5,'used_as_static_plate':True};path=_poster(path,5,work/(role+'-pack.png'))
        rel='assets/'+role+path.suffix;files[rel]=path;manifest['assets'][role]={'file':rel,'sha256':sha(path),'static_frame_source':source}
        if role=='font':
            licensefile=Path(a.get('license',''))
            if not licensefile.is_file():raise ValueError('字体缺少可随包分发的授权文件，请登记授权')
            files['assets/font-LICENSE.txt']=licensefile
            manifest['assets'][role]['license_file']='assets/font-LICENSE.txt'
    manifest['font_roles']={}
    font_entries={d['shared']['font']['path']:manifest['assets']['font']}
    for role,a in d.get('font_roles',{}).items():
        if a['path'] not in font_entries:
            path=within(a['path']);licensefile=Path(a.get('license',''))
            if not licensefile.is_file():raise ValueError(ROLE_NAMES[role]+'字体缺少可随包分发的授权文件，请登记授权')
            rel='assets/font-'+role+path.suffix;license_rel='assets/font-'+role+'-LICENSE.txt'
            files[rel]=path;files[license_rel]=licensefile
            font_entries[a['path']]={'file':rel,'sha256':sha(path),'license_file':license_rel}
        manifest['font_roles'][role]=font_entries[a['path']]
    examples=[]
    from production_background_variants import options,ROLES
    manifest['background_variants']={}
    for role in ROLES:
        if not d.get('background_variants',{}).get(role):continue
        manifest['background_variants'][role]=[]
        for candidate in options(d,role):
            path=within(candidate['path']);rel='variants/'+role+'/'+candidate['id']+path.suffix;files[rel]=path
            manifest['background_variants'][role].append({'id':candidate['id'],'display_name':candidate['display_name'],'file':rel,'sha256':sha(path)})
    for l in d['lessons']:
        for s in l['scenes'][:2]:
            path=s['plan'].get('figure_path')
            if path:
                file=within(path);rel='examples/'+l['id']+'-'+file.name;files[rel]=file;examples.append(rel)
    manifest['examples']=examples
    from production_render import NODE
    from production_media import run
    from decision_engine import render_plan_svg
    chosen={}
    for lesson in d['lessons']:
        for scene in lesson['scenes']:
            mode=scene['plan']['mode']
            if mode in {'side','full'} and mode not in chosen:chosen[mode]=scene
    capture=[]
    for mode,s in chosen.items():
        svg=render_plan_svg(s['plan']).replace('href="/','href="http://127.0.0.1:18744/');page=work/('example-'+mode+'.html');image=work/('example-'+mode+'.png')
        page.write_text('<!doctype html><meta charset="utf-8"><style>'+local_font_css(d)+'body{margin:0}</style>'+svg,encoding='utf-8');capture.append({'static':True,'page':str(page),'states':[{'time':0,'path':str(image)}]});rel='examples/design-'+mode+'.png';files[rel]=image;examples.append(rel)
    if capture:
        progress('bundle','整理底板与排版示例图');task=work/'bundle-capture.json';write_json(task,{'result':str(work/'bundle-capture-result.json'),'scenes':capture});run([NODE,ROOT/'拾璟工作台/production_capture.mjs',task])
    manifest['design_examples_are_illustrative_not_approval']=True
    out=work/'style.shijing.zip';temporary=work/'style.partial.zip'
    with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        for rel,path in files.items():z.write(path,rel)
    temporary.replace(out)
    return {'id':uid(),'kind':'rule_bundle','path':str(out),'created':now(),'sha256':sha(out)}
def import_bundle(path,destination):
    path=within(path);destination=within(destination);destination.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(path) as z:
        infos=z.infolist()
        if len(infos)>5000 or sum(i.file_size for i in infos)>2*1024**3:raise ValueError('规则包体积或文件数超限')
        for i in infos:
            target=(destination/i.filename).resolve()
            if not target.is_relative_to(destination.resolve()) or i.filename.startswith(('/','\\')):raise ValueError('规则包含非法路径')
            if i.is_dir():target.mkdir(parents=True,exist_ok=True);continue
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(z.read(i))
    manifest=json.loads((destination/'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('format')!='shijing-style-bundle-v1':raise ValueError('不是拾璟规则包')
    catalogs=manifest.get('catalogs',{})
    if not isinstance(catalogs,dict):
        raise ValueError('规则包缺少结构化规则目录')
    # A version 1 archive may contain any approved subset of the supported bindings.
    for key,prefix,count in (('semantic','G',11),('layout','P',12)):
        catalog=catalogs.get(key)
        if not isinstance(catalog,dict) or not isinstance(catalog.get('rules'),list):
            raise ValueError('规则包缺少结构化规则目录')
        supported={f'{prefix}{n:02d}' for n in range(1,count+1)}
        seen=set()
        for rule in catalog['rules']:
            rid=rule.get('id') if isinstance(rule,dict) else None
            if not isinstance(rid,str) or rid not in supported or rid in seen:
                raise ValueError('规则包目录与当前版本不兼容')
            seen.add(rid)
    fonts=manifest.get('font_roles',{})
    if not isinstance(fonts,dict) or set(fonts)-{'title','emphasis'}:raise ValueError('规则包字体用途无效')
    for a in [*manifest['assets'].values(),*fonts.values()]:
        target=within(destination/a['file'],destination)
        if sha(target)!=a['sha256']:raise ValueError('规则包文件校验失败')
        if a.get('license_file') and not within(destination/a['license_file'],destination).is_file():raise ValueError('规则包字体授权文件缺失')
    from production_background_variants import ROLES
    for role,rows in manifest.get('background_variants',{}).items():
        if role not in ROLES or not isinstance(rows,list) or len(rows)>50:raise ValueError('底板候选清单无效')
        identifiers=set()
        for a in rows:
            if not re.fullmatch(r'plate-[0-9a-f]{16}',str(a.get('id',''))) or a['id'] in identifiers:raise ValueError('底板候选编号无效或重复')
            identifiers.add(a['id'])
            target=within(destination/a['file'],destination)
            if sha(target)!=a['sha256']:raise ValueError('底板候选文件校验失败')
    from project_layout_rules import import_portable
    import_portable(manifest.get('project_layout_rules',[]))
    manifest.update(import_copy_id=uid(),imported_at=now(),source_archive=sha(path));write_json(destination/'manifest.json',manifest);return manifest
def make_chart(options,work,project):
    from production_render import NODE
    from production_media import run
    from semantic_layout_feedback import font_at
    from decision_engine import wrap_text
    values=options.get('values');labels=options.get('labels');kind=options.get('type','bar')
    if kind not in {'bar','line'} or not isinstance(values,list) or not values or len(values)>10 or not isinstance(labels,list) or len(labels)!=len(values):raise ValueError('首版图表支持一至十组真实数据，更多内容请拆图')
    values=[float(v) for v in values]
    if any(not math.isfinite(v) or v<0 for v in values):raise ValueError('首版图表支持有限非负数值')
    if not options.get('source'):raise ValueError('请填写真实数据来源')
    if not project['typography'].get('confirmed'):raise ValueError('先确认项目字号基准')
    roles=project['typography']['roles'];fs=roles['full.body'];titlefs=roles['full.title'];sourcefs=roles['full.caption'];width=1400;height=500
    font=Path(project['shared']['font']['path']);shutil.copy2(font,work/'chart-font.ttf')
    from production_visual_profile import profile
    from production_usage_report import write_records
    color=(profile(project).get('body_regions',{}).get('full') or {}).get('color')
    if not color or not re.fullmatch(r'#[0-9a-fA-F]{6}',color):
        color='#000000'
        color_source='fallback'
    else:
        color_source='project'
    style_evidence=[{'source':color_source,'field':'chart.ink','value':color,'usage':'chart_render',
                     'reason':'采用项目正文颜色' if color_source=='project' else '无项目颜色，使用中性墨色'},
                    {'source':'fallback','field':'chart.canvas','value':[width,height],'usage':'chart_render',
                     'reason':'图表写出器采用固定像素画布，按项目实际字号排版'}]
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="500"><style>@font-face{font-family:Chart;src:url(chart-font.ttf)}text{font-family:Chart}</style><rect width="1400" height="500" fill="white"/>']
    parts.append(f'<text x="40" y="55" font-size="{titlefs}">'+escape(str(options.get('title','图表')))+'</text><path d="M40 90V320H1360" fill="none" stroke="'+color+'" stroke-width="2"/>')
    maximum=max(values) or 1;points=[];spacing=1280/len(values)
    for i,(label,value) in enumerate(zip(labels,values)):
        x=70+i*spacing;h=value/maximum*170;y=320-h;labelwidth=min(250,spacing-10);lines=wrap_text(str(label),labelwidth,font_at(fs))
        if len(lines)>2:raise ValueError('标签在固定样片字号下超过两行，请缩短标签或减少组数')
        if kind=='bar':parts.append(f'<rect x="{x}" y="{y}" width="{min(75,spacing*.5)}" height="{h}" fill="{color}"/>')
        points.append(f'{x},{y}');parts.append(f'<text x="{x}" y="{y-12}" font-size="{fs}">{value:g}</text>')
        for j,line in enumerate(lines):parts.append(f'<text x="{x}" y="{370+j*fs*1.2}" font-size="{fs}">{escape(line)}</text>')
    if kind=='line':parts.append('<polyline points="'+' '.join(points)+'" fill="none" stroke="'+color+'" stroke-width="5"/>')
    source='数据来源：'+str(options['source'])
    if font_at(sourcefs).getlength(source)>1320:raise ValueError('来源过长，请使用简短来源名称，完整出处保留在数据记录')
    parts.append(f'<text x="40" y="480" font-size="{sourcefs}">{escape(source)}</text></svg>');svg=''.join(parts)
    (work/'chart.svg').write_text(svg,encoding='utf-8');page=work/'chart.html';page.write_text('<!doctype html><meta charset="utf-8"><style>body{margin:0}</style>'+svg,encoding='utf-8')
    image=work/'chart.png';task=work/'chart-capture.json';write_json(task,{'viewport':{'width':width,'height':height},'result':str(work/'chart-capture-result.json'),'scenes':[{'static':True,'page':str(page),'states':[{'time':0,'path':str(image)}]}]});run([NODE,ROOT/'拾璟工作台/production_capture.mjs',task])
    write_records(work,'图表排版依据',style_evidence)
    write_json(work/'chart-data.json',{**options,'render_style':style_evidence})
    return {'id':uid(),'kind':'chart','path':str(image),'svg':str(work/'chart.svg'),'source_data':str(work/'chart-data.json'),'created':now(),'figure_typography':{'width':width,'height':height,'roles':roles,'requires_native_size':True}}

def export_editable(service,d,l,work,progress):
    from production_render import prepare_pages,NODE
    prepare_pages(service,d,l,work,motion_asset=True,namebar_format='webm')
    project=ROOT/'拾璟数据/openfilm试接/projects'/('完整项目_'+d['id']+'_'+l['id']+'_'+uid())
    project.mkdir(parents=True);shutil.copytree(work/'assets',project/'assets');shutil.copytree(work/'scenes',project/'scenes')
    for role,a in assigned_fonts(d).items():
        license_path=(a or {}).get('license')
        name='FONT-LICENSE.txt' if role=='body' else 'FONT-'+role.upper()+'-LICENSE.txt'
        if license_path and Path(license_path).is_file():shutil.copy2(license_path,project/'assets'/name)
    # Link the original/composited media locally; never upload or embed it into rule archives.
    rough=Path(l['composition']['path']);shutil.copy2(rough,project/'assets/rough.mp4')
    from production_audio import master_timeline
    soundtrack,durations=master_timeline(d,l,work,progress);offset=durations[0];shutil.copy2(soundtrack,project/'assets/program-audio.wav')
    for role in ('intro','outro'):shutil.copy2(d['shared'][role]['path'],project/('assets/'+role+Path(d['shared'][role]['path']).suffix))
    tracks={'packaging':[],'namebars':[],'content':[],'sideplates':[],'teacher':[],'background':[],'voice':[]}
    for role,at,duration in [('intro',0,durations[0]),('outro',offset+l['duration'],durations[2])]:
        source='assets/'+role+Path(d['shared'][role]['path']).suffix;tracks['packaging'].append(f'<video src="{source}#t=0,{duration}" at="{at}" muted></video>')
    for s in l['scenes']:
        p=s['plan'];scene=p['scene'];sid=s['id'];at=offset+scene['start'];duration=scene['end']-scene['start']
        locks=escape(json.dumps([{'at':'#title','lock':True}] if p['mode']!='presenter' else []),quote=True)
        if p['mode']!='presenter' or p.get('namebar',{}).get('status')=='ready':tracks['content'].append(f'<iframe id="{sid}" src="scenes/{sid}.html#t=0,{duration}" at="{at}" overrides="{locks}"></iframe>')
        media=p.get('background_media',{})
        if media.get('namebar'):
            bar=media['namebar']
            tracks['namebars'].append(f'<video src="assets/{bar["file"]}#t=0,{bar["duration"]}" at="{at}" muted></video>')
        if p['mode'] in {'side','presenter'}:
            person=media.get('person');source='assets/'+person['video'] if person else 'assets/rough.mp4';start=person['start'] if person else scene['start']
            tracks['teacher'].append(f'<video src="{source}#t={start},{start+duration}" at="{at}" muted></video>')
        if p['mode']=='side':tracks['sideplates'].append(f'<img src="assets/{media.get("side",{}).get("poster","side.png")}#t=0,{duration}" at="{at}" style="left:-50px;top:140px;width:1280px;height:720px">')
        if p['mode']=='full':
            full=media.get('full',{});source=full.get('video') or full.get('poster','full.png')
            tracks['background'].append(f'<video src="assets/{source}#t=0,{duration}" at="{at}" muted></video>' if full.get('moving') else f'<img src="assets/{source}#t=0,{duration}" at="{at}">')
    tracks['voice']=[f'<audio src="assets/program-audio.wav#t=0,{sum(durations)}"></audio>']
    film='<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=1920,height=1080"><body>'+''.join('<section id="'+name+'"'+(' locked' if name not in {'content','namebars'} else '')+'>'+''.join(items)+'</section>' for name,items in tracks.items() if items or name!='namebars')+'</body></html>'
    (project/'film.html').write_text(film,encoding='utf-8');(project/'.film').mkdir();write_json(project/'.film/settings.json',{'fps':30})
    from production_render import subtitle_for
    from production_subtitles import shift_srt
    (project/'技术试接.srt').write_text(shift_srt(subtitle_for(l,0,l['duration']),round(offset*1000)),encoding='utf-8')
    import os
    env=os.environ.copy();env['OPENFILM_TRIAL_PROJECT']=str(project)
    result=subprocess.run([str(NODE),str(ROOT/'拾璟工作台/openfilm_runtime.mjs'),'register'],env=env,capture_output=True)
    if result.returncode:raise ValueError('可编辑工程注册失败：'+result.stderr.decode('utf-8','replace')[-1200:])
    entry=json.loads((project/'编辑器入口.json').read_text(encoding='utf-8'))
    write_json(work/'editable-project.json',{'project':str(project),'entry':entry,'design_signature':current_design_signature(l)})
    archive=work/'editable-project.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_STORED) as z:
        for p in project.rglob('*'):
            if p.is_file() and '.film/cache' not in p.relative_to(project).as_posix():z.write(p,p.relative_to(project).as_posix())
    return {'id':uid(),'kind':'editable_project','path':str(archive),'editor_url':entry['url'],'project_dir':str(project),'created':now(),'design_signature':current_design_signature(l),'native_PR_text_editable':False}
