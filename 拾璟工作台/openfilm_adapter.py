"""Small, local-only bridge from an existing trial plan to an OpenFilm project.

This is an integration trial, not an automatic semantic planner or production approval.
The original edit and subtitles are read only. Studio owns film.html after creation.
"""
from course_fonts import RUNTIME_FONT
from pathlib import Path
from html import escape
from course_fonts import font_css
import hashlib
import json
import re
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / '拾璟数据/openfilm试接'
PROJECT = DATA / 'projects/汽车实验学_46秒技术试接'
SCENE_IDS = ('X-S03', 'X-S04')
MEDIA = ROOT / '素材核验/2026-10-29/粗剪审看_v1'
ROUGH = MEDIA / '绪论_粗剪审看_v1.mp4'
SRT = MEDIA / '绪论_粗剪审看_v1.srt'


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def stamp(ms, comma=True):
    ms = max(0, round(ms))
    h, rest = divmod(ms, 3600000)
    m, rest = divmod(rest, 60000)
    s, ms = divmod(rest, 1000)
    return f'{h:02}:{m:02}:{s:02}{"," if comma else "."}{ms:03}'


def cues(text):
    out = []
    for block in re.split(r'\n\s*\n', text.replace('\r\n', '\n').strip()):
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        match = re.fullmatch(r'(\d\d):(\d\d):(\d\d),(\d{3}) --> (\d\d):(\d\d):(\d\d),(\d{3})', lines[1])
        if not match:
            raise ValueError('字幕时间格式不支持')
        v = list(map(int, match.groups()))
        out.append((sum(a * b for a, b in zip(v[:4], (3600000, 60000, 1000, 1))),
                    sum(a * b for a, b in zip(v[4:], (3600000, 60000, 1000, 1))), '\n'.join(lines[2:])))
    return out


def clipped_srt(items, start, end):
    selected = [(max(a, start) - start, min(b, end) - start, text)
                for a, b, text in items if b > start and a < end]
    return '\n\n'.join(f'{i}\n{stamp(a)} --> {stamp(b)}\n{text}'
                       for i, (a, b, text) in enumerate(selected, 1)) + '\n'


def element(tag, id, text, x, y, w, h, extra=''):
    return f'<{tag} id="{id}" style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;{extra}">{text}</{tag}>'


def page_document(plan,fonts=None):
    from production_visual_profile import title_geometry
    scene, layout, mode = plan['scene'], plan['layout'], plan['mode']
    sid = scene['id']
    if mode not in ('side', 'full','presenter') or (layout and len(layout['pages']) != 1):
        raise ValueError('本次桥接只处理单页侧板/全屏试验')
    title=''
    if mode!='presenter':
        box=title_geometry(plan);width=f'width:{box["w"]}px;' if plan.get('title_theme') else ''
        if marker:=box.get('marker'):
            title=element('div','title-marker','',marker['x'],marker['y'],marker['w'],marker['h'],f'background:{marker["color"]};')
        title+=f'<h1 id="title" style="position:absolute;left:{box["x"]}px;top:{box["y"]}px;{width}font-family:CourseTitle,Course,sans-serif;{box["css"]};font-size:{box["size"]}px">{escape(scene["title"])}</h1>'
    if not layout:layout={'image':None,'nodes':[],'decorations':[]}
    body = []
    bar=plan.get('namebar',{})
    if bar.get('status')=='ready' and bar.get('action')=='reuse_provided_asset' and not bar.get('video'):
        from namebar_markup import asset_box
        bx,by,bw,bh=asset_box(bar.get('full_canvas'),bar.get('asset_box'))
        body.append(f'<img id="namebar" src="../assets/namebar.png" style="position:absolute;left:{bx}px;top:{by}px;width:{bw}px;height:{bh}px;object-fit:contain">')
    elif bar.get('status')=='ready' and bar.get('action')=='render_text':
        if plan.get('typography',{}).get('strict') and not bar.get('name_font_size'):raise ValueError('缺少人名条样片字号基准')
        from namebar_markup import html as namebar_html
        body.append(namebar_html(bar))
    if layout['image']:
        b = layout['image']
        from formula_markup import html as formula_html
        content=formula_html(plan['formula']) if plan.get('formula') else f'<img src="../assets/{sid}-figure.png" style="width:100%;height:100%;object-fit:contain">'
        body.append(element('div', 'figure', content,
                            b['x'], b['y'], b['w'], b['h']))
    for i,b in enumerate(layout.get('decorations',[])):
        body.append(element('div',f'body-divider-{i}','',b['x'],b['y'],b['w'],b['h'],f'background:{b["fill"]};pointer-events:none;'))
    from body_markup import node_html
    for n in layout['nodes']:
        text = node_html(n,layout)
        backdrop = 'background:#f4f8f2;border-radius:4px;' if n.get('contrast_backdrop') and layout.get('kind') != 'ppt_editable_objects' else ''
        body.append(element('div', f'point-{n["id"]}', text, n['x'], n['y'], n['w'], n['h'],
                            f'{backdrop}font-size:{n.get("font_size",layout["font_size"])}px;line-height:{n.get("line_height",layout["line_height"])};font-weight:550;--body-color:{n.get("color","#153e7a")};color:var(--body-color);text-align:{n.get("text_align","left")};'))
    duration = scene['end'] - scene['start']
    timing = plan.get('reveal_timing')
    frame_body = '/* Static layout trial: no invented word-level reveal times. */'
    if timing:
        if timing['unmatched_count']:
            raise ValueError('未匹配口播的要点不能自动生成出现时机')
        entries = json.dumps([{'id': f'point-{i["point_id"]}', 'at': i['reveal_at']} for i in timing['items']], ensure_ascii=False)
        frame_body = f'''const cues={entries};const latest=cues.filter(c=>t>=c.at).sort((a,b)=>b.at-a.at)[0];
for(const c of cues){{const el=document.getElementById(c.id);el.style.opacity=t>=c.at?'1':'0';el.style.pointerEvents=t>=c.at?'auto':'none';el.style.color=latest===c&&t-c.at<2?'#0b5881':'var(--body-color)';}}'''
    faces=font_css(fonts or {'body':'../assets/Course.ttf'})
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=1920, height=1080">
<style>{faces}*{{box-sizing:border-box}}html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:transparent;font-family:Course,'Noto Sans SC',sans-serif}}h1{{box-sizing:content-box}}</style>
<body>{title}{''.join(body)}<script type="module">
window.film={{duration:{duration:.9f},ready:Promise.all([document.fonts.ready,...[...document.images].map(i=>i.decode())]),frame(t){{ {frame_body} }} }};
</script></body></html>'''


def copy_once(source, target):
    if not target.exists():
        shutil.copy2(source, target)
    elif source.stat().st_size != target.stat().st_size:
        raise ValueError(f'试验素材已变化，保留人工文件未覆盖：{target.name}')


def build_project():
    batch = json.loads((ROOT / '拾璟数据/decisions/latest_batch.json').read_text(encoding='utf-8'))
    plans = [next(p for p in batch['results'] if p['scene']['id'] == sid) for sid in SCENE_IDS]
    for rel, expected in plans[0].get('input_signatures', {}).items():
        source = ROOT / rel
        if not source.is_file() or {'bytes': source.stat().st_size, 'mtime_ns': source.stat().st_mtime_ns} != expected:
            raise ValueError('课程输入已变化，需先重新计算条件方案；未覆盖试接项目')
    for a, b in zip(plans, plans[1:]):
        if abs(a['scene']['end'] - b['scene']['start']) > .001:
            raise ValueError('技术试接段不连续')
    if any(p['blockers'] for p in plans):
        raise ValueError('选定分段存在待处理阻断，未生成技术项目')
    start, end = plans[0]['scene']['start'], plans[-1]['scene']['end']
    assets, pages = PROJECT / 'assets', PROJECT / 'scenes'
    assets.mkdir(parents=True, exist_ok=True)
    pages.mkdir(exist_ok=True)
    project_settings = PROJECT / '.film/settings.json'
    if not project_settings.exists():
        project_settings.parent.mkdir(parents=True, exist_ok=True)
        project_settings.write_text('{"fps":30}\n', encoding='utf-8')
    manifest_path = PROJECT / '拾璟桥接记录.json'
    previous = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    identity = {'scene_ids': list(SCENE_IDS), 'rough_start': start, 'rough_end': end}
    if previous and previous['identity'] != identity:
        raise ValueError('片段范围改变，请生成独立版本，不覆盖现有人工时间线')
    documents = {f'scenes/{p["scene"]["id"]}.html': page_document(p) for p in plans}
    for rel in documents:
        file = PROJECT / rel
        if file.exists() and sha(file) != previous.get('generated_page_hashes', {}).get(rel):
            raise ValueError(f'页面被直接修改，需合并后再生成，已保留：{rel}')
    copy_once(ROUGH, assets / 'rough.mp4')
    copy_once(RUNTIME_FONT, assets / 'Course.ttf')
    for route, name in [('full/plate', 'full.png'), ('side/plate', 'side.png')] + [
            (f'figure/{p["scene"]["id"]}', f'{p["scene"]["id"]}-figure.png') for p in plans if p['layout']['image']]:
        file = assets / name
        if not file.exists():
            with urllib.request.urlopen('http://127.0.0.1:18744/api/decision-assets/' + route, timeout=30) as response:
                file.write_bytes(response.read())
    text = SRT.read_text(encoding='utf-8-sig')
    items = cues(text)
    (PROJECT / '技术试接.srt').write_text(clipped_srt(items, start * 1000, end * 1000), encoding='utf-8')
    # A source-timed sidecar lets Studio map the same approved words through the clip ranges.
    (assets / 'rough.vtt').write_text('WEBVTT\n\n' + '\n\n'.join(
        f'{stamp(a, False)} --> {stamp(b, False)}\n{t}' for a, b, t in items) + '\n', encoding='utf-8')
    for rel, doc in documents.items():
        (PROJECT / rel).write_text(doc, encoding='utf-8')
    tracks = [[], [], [], [], []]
    for p in plans:
        scene = p['scene']; sid = scene['id']; at = scene['start'] - start; duration = scene['end'] - scene['start']
        locks = escape(json.dumps([{'at': '#title', 'lock': True}], ensure_ascii=False), quote=True)
        tracks[0].append(f'<iframe id="{sid}" src="scenes/{sid}.html#t=0,{duration:.9f}" at="{at:.9f}" overrides="{locks}"></iframe>')
        if p['mode'] == 'side':
            tracks[1].append(f'<img id="{sid}-sideplate" src="assets/side.png#t=0,{duration:.9f}" at="{at:.9f}" style="left:-50px;top:140px;width:1280px;height:720px">')
            tracks[2].append(f'<video id="{sid}-teacher" src="assets/rough.mp4#t={scene["start"]:.9f},{scene["end"]:.9f}" at="{at:.9f}" muted></video>')
        else:
            tracks[3].append(f'<img id="{sid}-plate" src="assets/full.png#t=0,{duration:.9f}" at="{at:.9f}">')
    tracks[4].append(f'<audio id="original-voice" src="assets/rough.mp4#t={start:.9f},{end:.9f}"></audio>')
    film = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=1920, height=1080"><body>\n' + '\n'.join(
        '<section id="' + name + '"' + (' locked' if name != 'content' else '') + '>\n' + '\n'.join(track) + '\n</section>'
        for name, track in zip(('content', 'sideplates', 'teacher', 'background', 'voice'), tracks)) + '\n</body></html>'
    # Never regenerate Studio's timeline/overrides after first creation.
    timeline = PROJECT / 'film.html'
    created = not timeline.exists()
    if created:
        timeline.write_text(film, encoding='utf-8')
    record = {'kind': 'openfilm_local_integration_trial', 'identity': identity,
              'batch_id': batch['id'], 'duration': end - start, 'fps': 30,
              'generated_page_hashes': {rel: sha(PROJECT / rel) for rel in documents},
              'timeline_created_this_run': created, 'studio_timeline_preserved': not created,
              'source_subtitle_sha256': sha(SRT), 'no_paid_calls': True, 'no_raw_media_upload': True,
              'formal_design_approved': False, 'formal_sample_approved': False,
              'title_style_locked': True, 'new_semantic_model_used': False,
              'timing_scope': '沿用已有知识段起止；正文静态呈现，未生成逐项精确入点'}
    manifest_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {'project': str(PROJECT), 'record': record}


if __name__ == '__main__':
    print(json.dumps(build_project(), ensure_ascii=False, indent=2))
