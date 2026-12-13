"""Project and lesson libraries keep each import batch and its original files."""
from pathlib import Path

from core import within
from decision_engine import digest
from production_asset_registry import LIBRARY_ROLES

STILLS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}
RASTER_PREVIEWS = {'.gif', '.tif', '.tiff', '.psd', '.avif'}
VIDEOS = {'.mp4', '.mov', '.mkv', '.avi', '.webm', '.m4v', '.mxf', '.mpg', '.mpeg', '.mts', '.m2ts', '.wmv'}


def batches(library):
    if not library:
        return []
    return library['batches'] if 'batches' in library else [library]


def set_batches(target, role, rows):
    if rows:
        count = sum(row['file_count'] if 'file_count' in row else sum(1 for _ in files(row)) for row in rows)
        target[role] = {**rows[-1], 'file_count': count, 'batches': rows}
    else:
        target.pop(role, None)


def files(library):
    seen = set()
    for batch in batches(library):
        root = within(batch['path'])
        directory = root.is_dir()
        children = sorted(root.rglob('*')) if directory else [root]
        boundary = root if directory else root.parent
        for child in children:
            if child.is_file():
                path = child.resolve()
                if path.is_relative_to(boundary) and path not in seen:
                    seen.add(path)
                    yield path


def lesson_images(lesson):
    return [{'path': str(path), 'label': path.stem, 'origin': 'provided_library'}
            for path in files(lesson.get('assets', {}).get('library')) if path.suffix.lower() in STILLS]


def libraries(project, lesson):
    return {'shared_library': project['shared'].get('shared_library'), 'library': lesson.get('assets', {}).get('library')}


def library_digest(project, lesson):
    return digest({role: [[row['path'], row.get('fingerprint')] for row in batches(library)]
                   for role, library in libraries(project, lesson).items() if library})


def design_files(project, lesson):
    for role, library in libraries(project, lesson).items():
        for path in files(library):
            suffix = path.suffix.lower()
            kind = 'image' if suffix in STILLS | RASTER_PREVIEWS else 'video' if suffix in VIDEOS else 'reference'
            item = {'library': role, 'name': path.name, 'path': str(path), 'kind': kind}
            if kind != 'reference':
                item['source'] = role + ':' + digest(str(path))[:16]
            yield item


def visual_source(path, folder, prepare=False):
    """Generate a preview only for artwork actually selected by a draft."""
    from PIL import Image
    from production_media import fingerprint

    suffix = path.suffix.lower()
    if suffix not in RASTER_PREVIEWS | VIDEOS:
        return path, None
    stamp = fingerprint(path)
    output = folder/'layers'/('library-'+digest(stamp)[:16]+'.png')
    motion = {'path': str(path), 'fingerprint': stamp, 'once': True} if suffix in VIDEOS else None
    if prepare and not output.is_file():
        try:
            if motion:
                from production_render import _poster
                _poster(path, .5, output)
            else:
                with Image.open(path) as image:
                    image.convert('RGBA').save(output)
        except (ValueError, OSError, Image.DecompressionBombError) as error:
            raise ValueError(f'无法预览素材「{path.name}」，请换用可读取的图片或视频') from error
    return output, motion
