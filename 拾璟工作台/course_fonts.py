"""Project font metrics scoped to a single request or production job."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
import re
import struct
from PIL import ImageFont

FAMILIES={'body':'Course','title':'CourseTitle','emphasis':'CourseEmphasis'}
ROLE_NAMES={'body':'正文','title':'标题','emphasis':'重点内容'}
_project=ContextVar('course_fonts',default={})

RUNTIME_FONT = Path(__file__).resolve().parent.parent/'工具/PR文字工程字体/ShijingCourseSC-Body.ttf'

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
    options=design_fonts(project,include_archived=True)
    return font_css(sources)+''.join(
        f'@font-face{{font-family:{design_family(key)};src:url({json.dumps(Path(asset["path"]).as_uri(),ensure_ascii=False)})'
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
