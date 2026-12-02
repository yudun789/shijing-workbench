"""Build a separate speech-timed trial while retaining the user's first project."""
import copy
from html import escape
from html.parser import HTMLParser
import json
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from openfilm_adapter import ROOT, DATA, PROJECT as ORIGINAL, SCENE_IDS, MEDIA, sha, copy_once, cues, clipped_srt, page_document
from rule_execution import execute_plan, boundary_check, SIDE_REGIONS, execution_rule_bindings
from decision_engine import PlanningEngine

DIRECTORY = ROOT / '拾璟数据/规则执行_v1'
PROJECT = DATA / 'projects/汽车实验学_规则执行_v2'


class FilmClips(HTMLParser):
    def __init__(self, text):
        super().__init__(); self.clips = {}; self.media = []; self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'iframe' and attrs.get('id') in SCENE_IDS:
            self.clips[attrs['id']] = attrs
        if tag in ('iframe', 'video', 'img', 'audio'):
            self.media.append(attrs)


def adapted_overrides(source, old, new):
    overrides = copy.deepcopy(json.loads(source.get('overrides', '[]')))
    if not any(o.get('at') == '#title' and o.get('lock') is True for o in overrides):
        overrides.append({'at': '#title', 'lock': True})
    for item in overrides:
        selector = item.get('at', '')
        if not any(key in item for key in ('t', 's', 'r')):
            continue
        if selector.startswith('#point-'):
            try:
                node = next(n for n in old['layout']['nodes'] if selector == f'#point-{n["id"]}')
            except StopIteration:
                continue
            # Keep the old absolute base for a manually positioned element. Safety is checked afterwards.
            item['style'] = {'left': f'{node["x"]}px', 'top': f'{node["y"]}px', 'width': f'{node["w"]}px', 'height': f'{node["h"]}px', **item.get('style', {})}
        if selector.startswith('#figure') and old['layout'].get('image'):
            image = old['layout']['image']
            item['style'] = {'width': f'{image["w"]}px', 'height': f'{image["h"]}px', **item.get('style', {})}
    return overrides


def build():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    if (PROJECT / 'film.html').exists():
        raise ValueError('规则执行版本已存在，请使用局部审核重算，不覆盖人工工程')
    batch = json.loads((ROOT / '拾璟数据/decisions/latest_batch.json').read_text(encoding='utf-8'))
    with urllib.request.urlopen('http://127.0.0.1:18744/api/state', timeout=15) as response:
        library = json.load(response)['rules']
    compiled = json.loads((ROOT / '拾璟数据/decisions/compiled_bindings.json').read_text(encoding='utf-8'))
    bindings = execution_rule_bindings(library, compiled, PlanningEngine().policy_hash)
    words_file = MEDIA / 'C9549_字幕源时间映射.json'
    aligned = json.loads(words_file.read_text(encoding='utf-8-sig'))
    source_text = (ORIGINAL / 'film.html').read_text(encoding='utf-8')
    parsed = FilmClips(source_text); clips = parsed.clips
    expected_ids = {'X-S03', 'X-S04', 'X-S04-sideplate', 'X-S04-teacher', 'X-S03-plate', 'original-voice'}
    if any(m.get('id') not in expected_ids for m in parsed.media):
        raise ValueError('原工程新增了片段，需先合并人工时间线，未覆盖原工程')
    old_plans = [next(p for p in batch['results'] if p['scene']['id'] == sid) for sid in SCENE_IDS]
    for rel, sig in old_plans[0]['input_signatures'].items():
        p = ROOT / rel
        if not p.is_file() or {'bytes': p.stat().st_size, 'mtime_ns': p.stat().st_mtime_ns} != sig:
            raise ValueError('课程来源已变化，请重新核对')
    plans = []
    for old in old_plans:
        p = copy.deepcopy(old)
        sid = p['scene']['id']; clip = clips[sid]
        duration = p['scene']['end'] - p['scene']['start']
        fragment = urlsplit(clip['src']).fragment
        wanted = [0, duration]
        actual = [float(t) for t in fragment.removeprefix('t=').split(',')]
        if len(actual) != 2 or any(abs(a-b) > .001 for a,b in zip(actual,wanted)) or abs(float(clip.get('at',0))-(p['scene']['start']-old_plans[0]['scene']['start'])) > .001:
            raise ValueError('原工程已人工改动时间范围，需先合并，未套用旧分段覆盖')
        for override in json.loads(clips[p['scene']['id']].get('overrides', '[]')):
            selector = override.get('at', '')
            if selector.startswith('#point-') and 'text' in override:
                index = int(selector.removeprefix('#point-'))
                p['scene']['points'][index] = override['text']
        plans.append(execute_plan(p, aligned['items']))
    if any(p['blockers'] for p in plans):
        raise ValueError('执行方案有阻断：' + str([p['blockers'] for p in plans]))
    boundary = boundary_check(plans[0]['scene'], plans[1]['scene'], aligned['captions'])
    if boundary.get('visual_task_cut_short'):
        raise ValueError('切换早于前一口播任务完成，需核对边界')
    for p in plans:
        p['execution_trace'].append({'id': 'G09', 'status': boundary['status'], 'evidence': boundary})
    assets = PROJECT / 'assets'; pages = PROJECT / 'scenes'
    assets.mkdir(parents=True, exist_ok=True); pages.mkdir(exist_ok=True)
    for name in ['rough.mp4', 'Course.ttf', 'full.png', 'side.png', 'rough.vtt'] + [f'{sid}-figure.png' for sid in SCENE_IDS]:
        copy_once(ORIGINAL / 'assets' / name, assets / name)
    (PROJECT / '.film').mkdir(exist_ok=True)
    (PROJECT / '.film/settings.json').write_text('{"fps":30}\n', encoding='utf-8')
    start = plans[0]['scene']['start']; end = plans[-1]['scene']['end']
    tracks, side, teacher, background = [], [], [], []
    for old, p in zip(old_plans, plans):
        scene = p['scene']; sid = scene['id']; duration = scene['end'] - scene['start']; at = scene['start'] - start
        (pages / f'{sid}.html').write_text(page_document(p), encoding='utf-8')
        changes = adapted_overrides(clips[sid], old, p)
        attr = escape(json.dumps(changes, ensure_ascii=False), quote=True)
        tracks.append(f'<section id="scene-{sid}"><iframe id="{sid}" src="scenes/{sid}.html#t=0,{duration:.9f}" at="{at:.9f}" overrides="{attr}"></iframe></section>')
        if p['mode'] == 'side':
            side.append(f'<img id="{sid}-sideplate" src="assets/side.png#t=0,{duration:.9f}" at="{at:.9f}" style="left:-50px;top:140px;width:1280px;height:720px">')
            teacher.append(f'<video id="{sid}-teacher" src="assets/rough.mp4#t={scene["start"]:.9f},{scene["end"]:.9f}" at="{at:.9f}" muted></video>')
        else:
            background.append(f'<img id="{sid}-plate" src="assets/full.png#t=0,{duration:.9f}" at="{at:.9f}">')
    for label, contents in [('sideplates', side), ('teacher', teacher), ('background', background),
                            ('voice', [f'<audio id="original-voice" src="assets/rough.mp4#t={start:.9f},{end:.9f}"></audio>'])]:
        tracks.append(f'<section id="{label}" locked>' + ''.join(contents) + '</section>')
    film = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=1920,height=1080"><body>' + '\n'.join(tracks) + '</body></html>'
    (PROJECT / 'film.html').write_text(film, encoding='utf-8')
    subtitle = (MEDIA / '绪论_粗剪审看_v1.srt').read_text(encoding='utf-8-sig')
    (PROJECT / '技术试接.srt').write_text(clipped_srt(cues(subtitle), start * 1000, end * 1000), encoding='utf-8')
    record = {'kind': 'speech_timed_rule_execution_trial', 'project': str(PROJECT), 'original_project': str(ORIGINAL),
              'batch_id': batch['id'], 'plans': plans, 'boundary': boundary, 'duration': end - start, 'fps': 30,
              'source_alignment_sha256': sha(words_file), 'template_regions': SIDE_REGIONS,
              'execution_rule_versions': bindings,
              'original_film_sha256': sha(ORIGINAL / 'film.html'), 'manual_overrides_inherited': True,
              'manual_timeline_scope': '继承文字与图文变换；检测到改时长/位置或新增片段时先阻止覆盖并要求合并',
              'full_semantic_model_implemented': False, 'automatic_defect_detection': False,
              'formal_design_approved': False, 'formal_sample_approved': False, 'paid_api_calls': 0, 'raw_media_uploaded': False}
    (DIRECTORY / '执行方案.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
    if (ORIGINAL / 'film.html').read_text(encoding='utf-8') != source_text:
        raise ValueError('原工程在准备期间有修改，请重新核对继承结果；未改写原工程')
    return record


if __name__ == '__main__':
    result = build()
    print(json.dumps({'project': result['project'], 'points': sum(p['reveal_timing']['matched_count'] for p in result['plans']), 'boundary': result['boundary']}, ensure_ascii=False))
