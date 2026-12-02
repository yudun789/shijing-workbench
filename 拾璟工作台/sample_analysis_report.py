"""Evidence files for a sample-learning run. Keep heavy object graphs out of project.json."""
from collections import Counter
from pathlib import Path
from zlib import error as CompressionError
from xml.etree.ElementTree import ParseError

from atomic_json import write
from sample_pr_evidence import inspect_project
from sample_pr_instances import flatten
from sample_video_evidence import summarize


def project_source(project):
    asset = (project.get('shared') or {}).get('sample_project') or {}
    return asset.get('fingerprint') or ({'path': asset['path']} if asset.get('path') else None)


def format_span(span):
    return '–'.join((f'{value:.2f}' if value is not None else '待核') for value in span) + ' 秒'


def align_visible_text(frames, project, duration):
    """Use an on-screen text match inside its active interval, in an unambiguous sequence."""
    sequences = [s for s in project['sequences'] if s['fps'] and s.get('duration') is not None and abs(s['duration']-duration) <= 1/s['fps']]
    if len(sequences) != 1:
        return []
    seq = sequences[0]
    matches = []
    for frame in frames:
        at = frame['second']
        words = ''.join((frame.get('visible_title','')+' '+frame.get('observation','')).split())
        for layer in seq['layers']:
            if None in layer['span'] or not layer['span'][0] <= at < layer['span'][1]:
                continue
            for key in flatten(layer['components'],project['components']):
                graphic = project['components'][key].get('text') or {}
                for run in graphic.get('runs', []):
                    label = ''.join(run['text'].split())
                    if len(label) < 2 or label not in words:
                        continue
                    matches.append({'second':at,'source_ref':layer['source_ref'],'sequence':seq['name'],
                                    'span':layer['span'],'component':key,'style':run})
    return matches


def markdown(data):
    video, pr = data['video'], data.get('premiere') or {}
    lines = ['# ' + data['project'] + ' · 样片与 Premiere 工程解析', '',
             f"样片 `{video['file']}`，时长 {video['duration']:.3f} 秒，取 {len(video['frames'])} 张代表帧。"
             '下列坐标为 1920 × 1080 参考画布的视觉估计。工程值保留各组件自身的单位。',
             '', '## 样片画面', '',
             '| 类型 | 帧数 | 标题框中位数 [x,y,w,h] | 人物占画幅中位数 | 同屏教学图片数范围 |',
             '| --- | ---: | --- | ---: | --- |']
    agent = data.get('agent_provenance') or {}
    if agent.get('backend'):
        details = ', '.join(f"{key}={agent[key]}" for key in (
            'task_type', 'backend', 'requested_model', 'selected_model', 'actual_model',
            'reasoning_effort', 'selected_reasoning_effort', 'model_evidence') if agent.get(key))
        lines[5:5] = ['Agent 调用记录 · ' + details, '']
    names = {'opening':'片头','ending':'片尾','presenter':'讲师','side':'侧板','full':'全屏','other':'其他'}
    for mode, group in video['groups'].items():
        metrics = group['metrics']
        title = metrics.get('title_box', {}).get('median', '未量得')
        ratio = metrics.get('presenter_fraction', {}).get('median')
        images = metrics.get('image_count')
        count = f"{images['min']}–{images['max']}" if images else '未量得'
        area = f'{ratio:.1%}' if ratio is not None else '未量得'
        lines.append(f"| {names.get(mode,mode)} | {group['frames']} | {title} | {area} | {count} |")
    lines.extend(['', '数值只统计有观测的帧。每项的有效样本数、最小值、最大值及时间码见 [解析明细](解析明细.json)。'
                  '人物占比为可见外接矩形面积除以整帧面积。并排比较不同包装时，请按时间码回看各自的代表帧。',
                  '', '| 类型 | 代表时点（秒） | 单图宽中位数（像素） | 单图宽高比范围 | 图文面积比中位数 |',
                  '| --- | --- | ---: | --- | ---: |'])
    for mode, group in video['groups'].items():
        m = group['metrics']
        aspect = m.get('image_aspect')
        ratio = m.get('image_to_text_area', {}).get('median', '缺测')
        aspect_range = f"{aspect['min']:.2f}–{aspect['max']:.2f}" if aspect else '缺测'
        seconds = '、'.join(f'{t:.3f}' for t in group['representative_seconds'])
        width = m.get('image_width', {}).get('median', '缺测')
        lines.append(f"| {names.get(mode,mode)} | {seconds} | {width} | {aspect_range} | {ratio} |")
    lines.extend(['', '### 标题样式视觉统计', '',
                  '| 画面分类 | 字重中位数 / 有效数 | 底色分布 | 圆角中位数 / 有效数 | 标记状态 |',
                  '| --- | --- | --- | --- | --- |'])
    for mode, group in video['groups'].items():
        m = group['metrics']
        weight, radius = m.get('title_weight',{}), m.get('title_radius',{})
        color = m.get('title_background',{}).get('counts',{})
        marker = m.get('title_marker_state',{}).get('counts',{})
        lines.append(f"| {names.get(mode,mode)} | {weight.get('median','未测')} / {weight.get('n',0)} | "
                     f"{color or '未测'} | {radius.get('median','未测')} / {radius.get('n',0)} | {marker or '未测'} |")
    lines.append('字重、圆角与底色基于截图视觉估计。工程字体名称、设计圆角和填色应另查工程读取记录。')
    lines.extend(['', '图文面积比按教学图片外框总面积除以可见文字块外框总面积计算。纯图片或文字框缺测时留空。'
                  '包装与插入视频不计作教学静态配图。单一时间码只作为单帧证据。',
                  '', '### 代表帧索引', ''])
    for frame in video['frames']:
        name = names.get(frame['mode'], frame['mode'])
        lines.append(f"- {frame['second']:.3f} 秒 · {name} · {frame.get('observation','')}") 
    lines.extend(['', '## Premiere 工程', ''])
    if pr:
        lines.extend([f"工程 `{pr['file']}`。按实际序列、轨道和片段引用读取，嵌套序列时间从各自的零点起算。",
                      '', '| 序列 | 视频轨 | 视频末点（秒） | 片段 | 轨道转场 |',
                      '| --- | ---: | ---: | ---: | ---: |'])
        for seq in pr['sequences']:
            lines.append(f"| {seq['name']} | {seq['video_tracks']} | {format_span([seq['duration']])} | {len(seq['layers'])} | {len(seq['transitions'])} |")
        if data['text_matches']:
            lines.extend(['', '### 视频与工程的同字核对', '',
                          '| 视频时点 | 画面可辨文字 | PR 序列 / 轨道 / 组件 | PR 字体 / 字号 / 填色 |',
                          '| --- | --- | --- | --- |'])
            for row in data['text_matches']:
                style = row['style']
                where = f"{row['sequence']} / {row['source_ref']['track']} / {row['component']}"
                lines.append(f"| {row['second']:.3f} 秒 | {style['text'].strip()} | {where} | {style.get('font','待核')} / {style.get('size','待核')} / {style.get('color') or '未显式记录'} |")
            lines.append('')
            lines.append('以上各行同时满足时长候选唯一、视频观察中出现相同文字、该工程文字层在该时点有效。字号为工程文字组件设置，屏幕字高还受缩放和字体字形影响。')
        lines.extend(['', '### 图层与转场使用的效果', '',
                      '| 实际标识 | 归属 | 挂载位置 | 安装核验 |', '| --- | --- | --- | --- |'])
        for dep in pr['dependencies']:
            kind = {'external':'第三方标识','adobe':'Adobe','unverified':'待核'}[dep['origin']]
            loc = '、'.join({'layer':'视频图层','transition':'视频轨转场',
                            'audio_layer':'音频片段','audio_transition':'音频轨转场'}.get(k,k) for k in dep['used_as'])
            lines.append(f"| `{dep['match_name']}` | {kind} | {loc} | {dep['installation']} |")
        lines.extend(['', '按本次 Premiere 视频效果及轨道转场目录核对。unknown 表示目录未覆盖或主机不可用。', '',
                      '### 工程中的可核对实例', ''])
        comps = pr['components']
        decoded = sum(bool(c.get('transform')) for c in comps.values())
        animation = pr.get('instances',{})
        lines.extend([f"解码到 {decoded} 个带位置或缩放证据的组件。"
                      f"附着转场实例 {len(animation.get('transitions',[]))} 个，"
                      f"动态关键帧组件实例 {len(animation.get('keyframed_components',[]))} 个，"
                      f"同片段效果和关键帧共现候选 {len(animation.get('effect_with_keys_candidates',[]))} 个。",
                      '组件层级和单位保留为工程字段，片首、片尾及跨片段阶段由直接引用定位。', ''])
        for seq in pr['sequences']:
            shown = Counter()
            for layer in seq['layers']:
                for key in layer['components']:
                    comp = comps[key]
                    location = f"{seq['name']} / {layer['track']} / {format_span(layer['span'])} / 片段 {layer['id']} / 组件 {key}"
                    if comp.get('text') and shown['text'] < 2:
                        runs = comp['text']['runs']
                        if runs:
                            run = runs[0]
                            name = run['text'].replace(chr(13),' ').replace(chr(10),' ')[:45]
                            lines.append(f"- {location} · 「{name}」 · 字体 {run.get('font') or comp['text']['font_table']}，字号 {run.get('size','未显式记录')}，填色 {run.get('color') or '未显式记录'}。")
                            shown['text'] += 1
                    if comp.get('appearance') and shown['shape'] < 1:
                        a = comp['appearance']
                        lines.append(f"- {location} · 形状 {a.get('width','?')} × {a.get('height','?')}，圆角 {a.get('corner_radii','未显式记录')}，填色参数 {a.get('fill_color') or '未显式记录'}。")
                        shown['shape'] += 1
                    for param in comp['parameters']:
                        keys = param.get('keyframes')
                        if keys and shown['curve'] < 3:
                            entries = '、'.join(f"{f['media_seconds']:.3f} 秒 {f['value']}（插值码 {f['interpolation_code']}）" for f in keys[:6] if 'media_seconds' in f)
                            lines.append(f"- {location} · {comp['display_name']} / {param['name']} · 媒体时间 {entries}。")
                            shown['curve'] += 1
    lines.extend(['', '## 证据边界与兜底', ''])
    lines.extend('- ' + warning for warning in data['notes'] + pr.get('warnings', []))
    lines.extend(['', '缺测字段在明细的每类画面下逐项列出。工程明细按片段 ID、组件 ID 和参数 ID 关联。'
                  '静态起始值与动态关键帧分开，动态值保留工程插值代码和曲线参数。'])
    return '\n'.join(lines) + '\n'


def save_evidence(project, report, duration, folder):
    from production_media import fingerprint
    folder = Path(folder)
    sample = project['shared']['sample']
    frames = [{**f, 'source_ref': {'file': Path(sample['path']).name, 'second': f['second']}} for f in report['frames']]
    groups = summarize(frames)
    pr_file = (project['shared'].get('sample_project') or {}).get('path')
    notes = []
    pr = None
    if pr_file:
        try:
            pr = inspect_project(pr_file)
        except (OSError, EOFError, ParseError, ValueError, CompressionError) as error:
            notes.append(f'样品工程未能读取 · {type(error).__name__} · {error}')
        expected = project['shared']['sample_project'].get('fingerprint')
        if pr and expected and expected != pr['fingerprint']:
            raise ValueError('样品工程已变化，请重新关联后分析')
    else:
        notes.append('本次仅登记了视频，工程参数与效果依赖待补工程。')
    if pr:
        matches = [s['name'] for s in pr['sequences'] if s['fps'] and s.get('duration') is not None and abs(s['duration'] - duration) <= 1/s['fps']]
        notes.append('与视频时长相符的序列候选：' + '、'.join(matches) + '。时间相符仅供定位，可用标题和画面对照核实。' if matches else
                     '工程中没有与视频时长相符的序列，两个来源分别展示，跨源时间码对应关系待核。')
    fallbacks = []
    for f in frames:
        if f.get('sampling') == 'fallback_temporal_sampling':
            fallbacks.append({'source':'fallback', 'usage':'scene_detection_unavailable', 'second':f['second']})
    if fallbacks:
        notes.append('场景检测不可用，所列时间码使用等时间间隔抽样。')
    for mode,group in groups.items():
        if 'body_color' in group.get('unobserved',[]):
            notes.append(f'{mode} 正文色未观测，样品字段保留缺测。')
    notes.append('测量依据为本次样品。缺测项留空，未使用通用版式数值填充。')
    evidence = {'version': 2, 'project':project.get('name') or '项目',
                'video':{'file':Path(sample['path']).name,'source_ref':report['source'], 'duration':duration,
                         'method':report['method'], 'frames':frames,'groups':groups},
                'premiere':pr,'text_matches':align_visible_text(frames,pr,duration) if pr else [],
                'fallbacks':fallbacks,'notes':notes,'agent_provenance':report.get('agent_provenance')}
    if sample.get('fingerprint') and fingerprint(sample['path']) != sample['fingerprint']:
        raise ValueError('样片已变化，请重新关联后分析')
    write(folder/'解析明细.json', evidence)
    (folder/'解析报告.md').write_text(markdown(evidence), 'utf-8')
    return {'version':2, 'project_source':project_source(project), 'groups':groups,
            'details':str(folder/'解析明细.json'), 'report':str(folder/'解析报告.md')}
