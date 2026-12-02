"""Subtitle body rules: semantic word boundaries, no spaces, max fifteen characters."""
import json,re,subprocess,unicodedata,struct
from pathlib import Path
from openfilm_adapter import stamp,cues

def chinese_number(n):
    n=int(n);digits='零一二三四五六七八九'
    if n<10:return digits[n]
    if n<100:return ('' if n//10==1 else digits[n//10])+'十'+(digits[n%10] if n%10 else '')
    if n<10000:
        unit=1000 if n>=1000 else 100;q,r=divmod(n,unit)
        return digits[q]+('千' if unit==1000 else '百')+('零' if r and r<unit//10 else '')+(chinese_number(r) if r else '')
    if n<100000000:
        q,r=divmod(n,10000);return chinese_number(q)+'万'+('零' if r and r<1000 else '')+(chinese_number(r) if r else '')
    if n<1000000000000:
        q,r=divmod(n,100000000);return chinese_number(q)+'亿'+('零' if r and r<10000000 else '')+(chinese_number(r) if r else '')
    return ''.join(digits[int(c)] for c in str(n))
def normalize(text):
    keep={}
    def protect(m):
        key='PROTECTED'+chr(65+len(keep));keep[key]=m[0];return key
    text=re.sub(r'(?:19|20)\d{2}年(?:\d{1,2}月(?:\d{1,2}日)?)?|\d+号(?:\d+(?:房间|室))?|\d+(?:房间|室)',protect,text)
    text=re.sub(r'(\d+(?:\.\d+)?)\s*%',lambda m:'百分之'+m[1],text)
    text=re.sub(r'(\d+)\s*/\s*(\d+)',lambda m:m[2]+'分之'+m[1],text)
    text=re.sub(r'(\d+)\.(\d+)',lambda m:chinese_number(m[1])+'点'+''.join('零一二三四五六七八九'[int(c)] for c in m[2]),text)
    text=re.sub(r'\d+',lambda m:chinese_number(m[0]),text)
    for key,value in keep.items():text=text.replace(key,value)
    text=re.sub(r'\s+','\n',text)
    return ''.join(c for c in text if c=='\n' or not unicodedata.category(c).startswith('P') or c in '《》').strip()
def line_breaks(texts):
    node='C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
    script="const fs=require('fs'),s=new Intl.Segmenter('zh',{granularity:'word'});process.stdout.write(JSON.stringify(JSON.parse(fs.readFileSync(0,'utf8')).map(t=>[...s.segment(t)].map(x=>x.segment))));"
    tokens=json.loads(subprocess.check_output([node,'-e',script],input=json.dumps(texts,ensure_ascii=False).encode()))
    out=[]
    for parts in tokens:
        lines=[];line=''
        for part in parts:
            if '\n' in part:
                for j,sub in enumerate(part.split('\n')):
                    if j:
                        if line:lines.append(line)
                        line=''
                    line+=sub
                continue
            if len(part)>15:raise ValueError('字幕中存在超过十五字的完整词，需要人工处理')
            if len(line+part)>15:lines.append(line);line=''
            line+=part
        if line:lines.append(line)
        out.append(lines)
    return out
def from_words(words,offset=0):
    groups=[];group=[]
    for w in words:
        if group and (w['start']-group[-1]['end']>.65 or len(normalize(''.join(x['text'] for x in group)+w['text']))>27):groups.append(group);group=[]
        group.append(w)
        if re.search('[。！？；]',w.get('display',w['text'])):groups.append(group);group=[]
    if group:groups.append(group)
    texts=[normalize(''.join(w.get('display',w['text']) for w in g)) for g in groups];lines=line_breaks(texts)
    blocks=[]
    for g,ls in zip(groups,lines):
        if not ls:continue
        a=max(0,(g[0]['start']-offset)*1000);b=max(a+1,(g[-1]['end']-offset)*1000)
        blocks.append(f'{len(blocks)+1}\n{stamp(a)} --> {stamp(b)}\n'+ '\n'.join(ls))
    return '\n\n'.join(blocks)+'\n'
def shift_srt(srt,milliseconds):
    return '\n\n'.join(f'{i}\n{stamp(a+milliseconds)} --> {stamp(b+milliseconds)}\n{text}' for i,(a,b,text) in enumerate(cues(srt),1))+'\n'
def validate_srt(srt):
    issues=[];previous=0
    for i,(a,b,text) in enumerate(cues(srt),1):
        if b<=a or a<previous:issues.append(f'第{i}条时间重叠或倒置')
        previous=b
        for line in text.splitlines():
            if len(line)>15:issues.append(f'第{i}条超过十五字')
            if any(c.isspace() for c in line):issues.append(f'第{i}条含空格')
            if any(unicodedata.category(c).startswith('P') and c not in '《》' for c in line):issues.append(f'第{i}条含禁用标点')
    return issues
def ass_font_scale(font_path):
    # libass normalizes to the Windows ascent/descent box; CSS sizes use the EM.
    # Read only the small sfnt tables, with no dependency on an external font editor.
    with Path(font_path).open('rb') as f:
        header=f.read(12);count=struct.unpack('>H',header[4:6])[0];tables={}
        for _ in range(count):
            tag,checksum,offset,length=struct.unpack('>4sIII',f.read(16));tables[tag]=(offset,length)
        f.seek(tables[b'head'][0]+18);em=struct.unpack('>H',f.read(2))[0]
        if b'OS/2' in tables and tables[b'OS/2'][1]>=78:
            f.seek(tables[b'OS/2'][0]+74);ascent,descent=struct.unpack('>HH',f.read(4));height=ascent+descent
        else:
            f.seek(tables[b'hhea'][0]+4);ascent,descent=struct.unpack('>hh',f.read(4));height=ascent-descent
    if not em or not height:raise ValueError('字体度量无效，无法保证字幕字号')
    return height/em

def as_ass(srt,font_size,bottom=1030,font_name='Noto Sans SC',font_file=None):
    from openfilm_adapter import ROOT
    from PIL import ImageFont
    from course_fonts import RUNTIME_FONT
    font_source='project' if font_file else 'fallback'
    font_file=font_file or RUNTIME_FONT
    font_name=ImageFont.truetype(str(font_file),40).getname()[0];render_size=round(font_size*ass_font_scale(font_file),4)
    header='[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n'
    header=header.replace('[Script Info]\n', f'[Script Info]\n; font source: {font_source} ({Path(font_file).name})\n')
    header+=f'Style: Default,{font_name},{render_size},&H00FFFFFF,&H00FFFFFF,&H00151515,&H80000000,0,0,0,0,100,100,0,0,1,2,0,2,40,40,{1080-int(bottom)},1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    def t(ms):
        cs=int(round(ms/10));return f'{cs//360000}:{cs//6000%60:02d}:{cs//100%60:02d}.{cs%100:02d}'
    return header+'\n'.join(f'Dialogue: 0,{t(a)},{t(b)},Default,,0,0,0,,'+text.replace('\n','\\N') for a,b,text in cues(srt))+'\n'
