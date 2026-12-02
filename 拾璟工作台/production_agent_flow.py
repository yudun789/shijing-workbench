"""Codex design starts from an approved rough cut, with Premiere handling the presenter."""
from decision_engine import digest


def style_signature(project):
    shared = {role: asset for role, asset in project['shared'].items() if role != 'shared_library'}
    values = [project['typography'], project['regions'], shared, project['style_version'], project.get('keying')]
    if project.get('background_variants'):
        values.append(project['background_variants'])
    return digest(values)


def require_inputs(project, lesson):
    from project_sample_rules import source_key
    from production_workflow import documents_ready, require_main_audio, rough_audio_current

    require_main_audio(lesson)
    if not (lesson.get('assets') or {}).get('main_video'):
        raise ValueError('请先关联本课正机位')
    if not rough_audio_current(lesson):
        raise ValueError('请先确认删剪并生成当前粗剪试听')
    if not documents_ready(lesson):
        raise ValueError('请先完成口播、文稿与删剪处理')
    if not source_key(project):
        raise ValueError('请先关联本项目样片')


def design_matches_rough(lesson):
    from production_workflow import rough_audio_signature

    if not lesson.get('kept_spans'):
        return False
    confirmed = lesson.get('design_rough_signature')
    if confirmed:
        return confirmed == rough_audio_signature(lesson)
    # Older drafts followed the same source cut mapping but stored it with the composition.
    return (lesson.get('composition') or {}).get('input_cut_signature') == digest(lesson['cuts'])


def reusable_report(project):
    from project_sample_rules import current

    report = current(project)
    return report if report and report.get('agent_backend') == 'codex' and report.get('agent_rules') else None


def require_sample_typography(project):
    from project_sample_rules import source_key

    typography = project['typography']
    if not typography.get('confirmed') or (typography.get('status') == 'agent_measured'
                                           and typography.get('source') != source_key(project)):
        raise ValueError('Codex 未能从当前样片测齐标题和正文字号，请关联包含清晰侧板与全屏文字的本项目样片')


def adopt_report(project, report):
    from project_sample_rules import auto_confirm_report, check_report_source
    from production_agent_design import adopt_typography
    from production_visual_profile import adopt_sample_geometry

    check_report_source(project, report)
    project['sample_design_rules'] = report
    auto_confirm_report(project, report)
    adopt_sample_geometry(project, report)
    adopt_typography(project, report)


def rough_timing(lesson, duration):
    from production_render import rounded_kept_spans

    spans = rounded_kept_spans(duration, lesson['cuts'])
    if not spans:
        raise ValueError('删剪后没有可生成设计稿的内容')
    source_words = lesson.get('source_words')
    if source_words is None:
        if lesson.get('kept_spans') and any(w.get('source_start') is None for w in lesson['words']):
            raise ValueError('缺少原片口播时间，请重新处理口播与文稿')
        source_words = [{**w, 'start': w.get('source_start', w['start']), 'end': w.get('source_end', w['end'])}
                        for w in lesson['words']]
    words, mapping = [], []
    cursor = 0
    for index, (start, end) in enumerate(spans):
        for word in source_words:
            if start <= word['start'] < end:
                words.append({**word, 'source_start': word['start'], 'source_end': word['end'],
                              'start': cursor + word['start'] - start, 'end': cursor + min(word['end'], end) - start,
                              'kept_span': index})
        next_start = cursor + end - start
        mapping.append({'source_start': start, 'source_end': end, 'output_start': cursor, 'output_end': next_start})
        cursor = next_start
    if not words:
        raise ValueError('粗剪保留段没有可用于设计的口播，请核对文稿与删剪')
    return {'duration': cursor, 'source_duration': duration, 'kept_spans': mapping, 'words': words}
