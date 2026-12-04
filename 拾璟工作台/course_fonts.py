"""Project font metrics scoped to a single request or production job."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
import base64
import hashlib
from pathlib import Path
import re
import struct
from PIL import ImageFont
from core import TOOLS_ROOT,resolve_font_path

FAMILIES={'body':'Course','title':'CourseTitle','emphasis':'CourseEmphasis'}
ROLE_NAMES={'body':'正文','title':'标题','emphasis':'重点内容'}
_project=ContextVar('course_fonts',default={})

RUNTIME_FONT = resolve_font_path()

def body_font(project):
    asset = (project.get('shared') or {}).get('font') or {}
    if not asset.get('path'):
        raise ValueError('请为当前项目登记正文字体')
    path = Path(asset['path'])
    if not path.is_file():
        raise ValueError(f'字体文件缺失：{path}')
    return path

def assigned_fonts(project):
    return {'body':project.get('shared',{}).get('font'),**{
        role:project.get('font_roles',{}).get(role) for role in ('title','emphasis')
    }}

def active_font(default,role='body'):
    fonts=assigned_fonts(_project.get());asset=fonts.get(role) or fonts['body']
    return asset['path'] if asset else default

def font_signature():
    project=_project.get()
    if 'font_roles' not in project:return None
    from decision_engine import digest
    return digest({r:(a['path'],a.get('fingerprint')) if a else None for r,a in assigned_fonts(project).items()})

def font_css(sources):
    return ''.join(f'@font-face{{font-family:{FAMILIES[role]};src:url({json.dumps(url,ensure_ascii=False)})}}' for role,url in sources.items())

def local_font_css(project):
    from core import within
    sources={}
    for role,asset in assigned_fonts(project).items():
        if not asset:continue
        path=within(asset['path'])
        if not path.is_file():raise ValueError('课程字体文件不存在，请重新选择'+ROLE_NAMES[role]+'字体')
        sources[role]=path.as_uri()
    options=resolved_design_fonts(project,include_archived=True)
    return font_css(sources)+''.join(
        f'@font-face{{font-family:{design_family(key)};src:{"url("+json.dumps(Path(asset["path"]).as_uri(),ensure_ascii=False)+")" if asset.get("path") else "local("+json.dumps(asset["postscript_name"],ensure_ascii=False)+")"}'
        +(';font-weight:100 900' if asset.get('variable_weight') else '')+'}'
        for key,asset in options.items()
    )


def design_family(key):
    if isinstance(key,str) and re.fullmatch(r'[a-zA-Z0-9_-]+',key):
        return 'DesignFont'+key
    raise ValueError('设计稿字体编号无效')


def design_fonts(project,include_archived=False):
    from production_asset_management import archive_rows,font_options,identity
    rows=font_options(project)
    if include_archived:
        rows+=archive_rows(project,'font')
    return {identity('font',asset):asset for asset in rows
            if Path(asset['path']).suffix.lower() in ('.otf','.ttf') and Path(asset['path']).is_file()}


def inspect_sample_fonts(prproj_path):
    """Read PostScript names from serialized Premiere text components."""
    from production_premiere_layers import index,read_project,ref
    from sample_pr_graphics import text_style
    try:
        root=read_project(prproj_path)
        objects=index(root)
    except (OSError,ValueError) as exc:
        raise ValueError('无法读取样片 Premiere 工程字体') from exc
    found={}
    binaries={node.get('BinaryHash'):node.text for node in root.iter('StartKeyframeValue')
              if node.get('BinaryHash') and (node.text or '').strip()}
    for component in objects.values():
        if component.findtext('MatchName')!='AE.ADBE Text':continue
        param=component.find('Component/Params/Param')
        source=objects.get(ref(param)) if param is not None else None
        if source is None:continue
        payload=source.find('StartKeyframeValue')
        encoded=(payload.text or '').strip() or binaries.get(payload.get('BinaryHash')) if payload is not None else None
        if not encoded:continue
        try:style=text_style(base64.b64decode(encoded))
        except (ValueError,IndexError,KeyError):continue
        for name in style['font_table']:
            if not isinstance(name,str) or not re.fullmatch(r'[\x21-\x7e]+',name):continue
            row=found.setdefault(name,{'id':'sample-font-'+hashlib.sha256(name.encode('ascii')).hexdigest()[:12],
                                       'postscript_name':name,'usage_count':0,'sizes':set(),'sample_texts':[]})
            row['usage_count']+=1
            for run in style['runs']:
                if run.get('size'):row['sizes'].add(float(run['size']))
                sample=run.get('text','').strip('\x00\r\n ')
                if sample and sample not in row['sample_texts'] and len(row['sample_texts'])<3:row['sample_texts'].append(sample[:80])
    fonts=[]
    for row in found.values():
        row['sizes']=sorted(row['sizes']);row['role_hint']='title' if any(size>=40 for size in row['sizes']) else 'body'
        fonts.append(row)
    return {'schema':1,'source':'sample_project','fonts':sorted(fonts,key=lambda row:row['postscript_name']),
            'missing_fonts':[],'replacements':{},'checked_at':None,'check_status':'assumed_available'}


def _library_roots():
    roots=[TOOLS_ROOT/'PR文字工程字体']
    if os.environ.get('SHIJING_FONT_LIBRARY_DIR'):roots.append(Path(os.path.expandvars(os.environ['SHIJING_FONT_LIBRARY_DIR'])))
    windir=os.path.expandvars(os.environ.get('WINDIR','C:\\Windows')).replace('/','\\').rstrip('\\')
    forbidden=Path(windir,'Fonts').resolve()
    for root in roots:
        resolved=root.resolve()
        if (resolved==forbidden or resolved.is_relative_to(forbidden)
                or forbidden.is_relative_to(resolved)):
            raise ValueError('禁止扫描系统盘字体目录，请上传字体或指定工作区字体库')
        yield resolved


def local_font_library_candidates():
    rows=[];seen=set()
    for root in _library_roots():
        if not root.is_dir():continue
        for path in root.rglob('*'):
            if not path.is_file() or path.suffix.lower() not in {'.ttf','.otf'}:continue
            path=path.resolve()
            if path in seen:continue
            seen.add(path)
            try:rows.append({'path':str(path),'postscript_name':postscript_font(path),**font_details(path)})
            except (ValueError,OSError):continue
    return rows


def sample_font_status(project):
    reference=((project.get('shared') or {}).get('sample_project') or {}).get('font_reference') or {}
    missing=reference.get('missing_fonts') or []
    replacements=reference.get('replacements') or {}
    unresolved=[]
    for name in missing:
        row=replacements.get(name) or {}
        path=Path(row.get('path') or '')
        if not path.is_file() or path.suffix.lower() not in {'.ttf','.otf'}:
            unresolved.append(name);continue
        from production_media import fingerprint
        try:
            if row.get('fingerprint')!=fingerprint(path) or row.get('postscript_name')!=postscript_font(path):
                unresolved.append(name)
        except (ValueError,OSError):
            unresolved.append(name)
    return {'check_status':'missing_unresolved' if unresolved else 'resolved' if missing else reference.get('check_status','assumed_available'),
            'fonts':reference.get('fonts',[]),'missing_fonts':missing,'unresolved_fonts':unresolved,'replacements':replacements}


def require_sample_fonts_resolved(project):
    status=sample_font_status(project)
    if status['unresolved_fonts']:raise ValueError('样片工程缺失字体尚未补齐：'+'、'.join(status['unresolved_fonts']))
    return status


def resolved_design_fonts(project,include_archived=False):
    from production_asset_management import identity
    reference=((project.get('shared') or {}).get('sample_project') or {}).get('font_reference') or {}
    missing=set(reference.get('missing_fonts') or [])
    replacements=reference.get('replacements') or {}
    result={}
    for font in reference.get('fonts') or []:
        name=font['postscript_name'];row=replacements.get(name) if name in missing else None
        if row and row.get('path') and Path(row['path']).is_file():
            result[font['id']]={**font,**row,'source':'user_replacement','replaces':name,'font_family':row.get('font_family',row['postscript_name'])}
        elif name not in missing:
            result[font['id']]={**font,'source':'sample_project','font_family':name,'path':None}
    for key,asset in design_fonts(project,include_archived=include_archived).items():
        result[key]={**asset,'id':key,'source':'uploaded_font','postscript_name':postscript_font(asset['path'])}
    return result


def postscript_font(path):
    """Read the original face identifier used by Premiere's editable text."""
    with Path(path).open('rb') as stream:
        header=stream.read(12)
        count=struct.unpack_from('>H',header,4)[0]
        directory=stream.read(16*count)
        offset=next((struct.unpack_from('>II',directory,i+8) for i in range(0,len(directory)-15,16)
                     if directory[i:i+4]==b'name'),None)
        if offset:
            stream.seek(offset[0])
            data=stream.read(offset[1])
            _,count,start=struct.unpack_from('>HHH',data)
            for i in range(count):
                platform,_,_,kind,length,relative=struct.unpack_from('>HHHHHH',data,6+12*i)
                if kind!=6:
                    continue
                value=data[start+relative:start+relative+length].decode('utf-16-be' if platform in (0,3) else 'ascii',errors='ignore')
                if re.fullmatch(r'[\x21-\x7e]+',value):
                    return value
    raise ValueError('无法读取 Premiere 所需的字体内部名称')

def part_font_role(part):
    return 'emphasis' if part.get('weight',550)>=700 else 'body'

def emphasis_count(text,prefix,offset):
    remaining=prefix[offset:]
    count=min(len(text),len(remaining))
    return count if text[:count]==remaining[:count] else 0

@contextmanager
def using_project_font(project):
    token=_project.set(project)
    try:yield
    finally:_project.reset(token)

def font_details(path):
    try:
        face=ImageFont.truetype(str(path),40);family,style=face.getname();variable=False
        try:variable=any(a['name'].lower()==b'weight' for a in face.get_variation_axes())
        except (AttributeError,ValueError,OSError):pass
        return {'font_family':family,'font_style':style,'variable_weight':variable}
    except (ValueError,OSError) as exc:raise ValueError('字体文件无法读取，请选择有效的 TTF 或 OTF 字体') from exc
