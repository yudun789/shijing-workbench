"""Source roles shared by design, review and the offline exporters."""


def _asset(category, reason, *, library=False, generated=False):
    return {'category': category, 'allow_bitmap_in_pr': True, 'reason': reason,
            'library': library, 'generated': generated}


ASSET_REGISTRY = {
    'illustration': _asset('teaching', '已确认插图', generated=True),
    'imagegen': _asset('teaching', '生成配图', generated=True),
    'ai_image': _asset('teaching', '生成配图', generated=True),
    'ppt': _asset('teaching', '已确认课件原图'),
    'library': _asset('teaching', '本课素材库已确认配图', library=True),
    'shared_library': _asset('teaching', '项目公共素材库已确认配图', library=True),
    **{role: _asset('packaging', '复杂包装美术') for role in
       ('background', 'full', 'side', 'intro', 'outro', 'namebar', 'teacher_namebar', 'transition')},
}

LIBRARY_ROLES = frozenset(role for role, entry in ASSET_REGISTRY.items() if entry['library'])


def source_role(source):
    if not isinstance(source, str):
        return None
    return source.removeprefix('base:').partition(':')[0]


def classify_source(source):
    return ASSET_REGISTRY.get(source_role(source))


def is_teaching_source(source):
    return (classify_source(source) or {}).get('category') == 'teaching'


def is_packaging_source(source):
    return (classify_source(source) or {}).get('category') == 'packaging'


def pr_bitmap_reason(source):
    entry = classify_source(source)
    return entry['reason'] if entry and entry['allow_bitmap_in_pr'] else None
