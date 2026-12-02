"""Extract slide-owned content pictures independently of native PPT layout."""
import io
import math
import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageOps

NS={'p':'http://schemas.openxmlformats.org/presentationml/2006/main',
    'a':'http://schemas.openxmlformats.org/drawingml/2006/main',
    'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}


def extract_content_images(source,folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    result={}
    with zipfile.ZipFile(source) as archive:
        if sum(item.file_size for item in archive.infolist())>1024**3:
            raise ValueError('文档解包体积过大')
        size=ET.fromstring(archive.read('ppt/presentation.xml')).find('p:sldSz',NS)
        width,height=(int(size.get(key)) for key in ('cx','cy'))
        names=sorted((name for name in archive.namelist() if re.fullmatch(r'ppt/slides/slide\d+.xml',name)),
                     key=lambda name:int(re.search(r'(\d+)\.xml',name)[1]))
        for name in names:
            page=int(re.search(r'(\d+)\.xml',name)[1])
            result[page]=[]
            rel_name='ppt/slides/_rels/'+Path(name).name+'.rels'
            if rel_name not in archive.namelist():continue
            relationships={rel.get('Id'):rel for rel in ET.fromstring(archive.read(rel_name))}
            for index,picture in enumerate(ET.fromstring(archive.read(name)).findall('.//p:pic',NS)):
                blip=picture.find('p:blipFill/a:blip',NS)
                extent=picture.find('p:spPr/a:xfrm/a:ext',NS)
                if blip is None or extent is None:continue
                w=int(extent.get('cx','0'))/width*1920
                h=int(extent.get('cy','0'))/height*1080
                if w<100 or h<80 or w*h<12000:continue
                rel=relationships.get(blip.get('{'+NS['r']+'}embed'))
                if rel is None or rel.get('TargetMode')=='External' or not rel.get('Type','').endswith('/image'):continue
                media=posixpath.normpath(posixpath.join('ppt/slides',rel.get('Target','')))
                if not media.startswith('ppt/media/') or media not in archive.namelist():continue
                if Path(media).suffix.lower() not in {'.png','.jpg','.jpeg','.bmp','.webp'}:continue
                with Image.open(io.BytesIO(archive.read(media))) as original:
                    if min(original.size)<64:continue
                    image=original.convert('RGBA')
                crop=picture.find('p:blipFill/a:srcRect',NS)
                if crop is not None:
                    left,top,right,bottom=[int(crop.get(key,'0'))/100000 for key in ('l','t','r','b')]
                    image=image.crop((round(image.width*left),round(image.height*top),
                                      round(image.width*(1-right)),round(image.height*(1-bottom))))
                target=folder/f'page-{page}-picture-{index}.png'
                image.save(target)
                result[page].append(str(target))
    return result


def lesson_content_images(lesson,work):
    source=(lesson.get('assets',{}).get('ppt') or {}).get('path')
    if source and Path(source).is_file() and Path(source).suffix.lower()=='.pptx':
        return extract_content_images(source,Path(work)/'ppt-content')
    return {page['page']:list(page.get('images') or [])
            for page in lesson.get('documents',{}).get('ppt',{}).get('pages',[])}


def select_content_image(scene,lesson,images,work):
    """Only use associated slides. Multiple photos/plots become a content montage."""
    pages=scene.get('ppt_pages') or []
    paths=list(dict.fromkeys(path for page in pages for path in images.get(page,[])))
    library=lesson.get('media_library') or []
    figure=scene.get('figure')
    if any(row.get('origin')=='provided_library' and row.get('path')==figure for row in library):
        return figure
    if not paths:
        if any(row.get('origin')=='provided_ppt' and row.get('path')==figure for row in library):
            return None
        return figure if not pages else None
    if len(paths)==1:return paths[0]
    columns=min(2,len(paths));rows=math.ceil(len(paths)/columns)
    canvas=Image.new('RGBA',(640*columns,480*rows),(255,255,255,0))
    for index,path in enumerate(paths):
        with Image.open(path) as source:
            picture=ImageOps.contain(source.convert('RGBA'),(616,456))
        canvas.alpha_composite(picture,((index%columns)*640+(640-picture.width)//2,
                                        (index//columns)*480+(480-picture.height)//2))
    target=Path(work)/('ppt-content-pages-'+'-'.join(map(str,pages))+'.png')
    canvas.save(target)
    return str(target)
