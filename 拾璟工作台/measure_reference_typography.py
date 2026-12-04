"""Measure visible glyph heights in explicit regions from the current sample."""
import argparse
import json
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from core import MEDIA_BIN
from production_media import sha


def _file_fingerprint(path):
    p = Path(path).resolve(strict=True)
    s = p.stat()
    return {'path':str(p),'bytes':s.st_size,'mtime_ns':s.st_mtime_ns}


def probe(path):
    command=[MEDIA_BIN/'ffprobe.exe','-v','error','-show_format','-of','json',path]
    result=subprocess.run([str(arg) for arg in command],capture_output=True,timeout=30,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:
        raise ValueError('样片媒体检查失败：'+result.stderr.decode('utf-8','replace')[-500:])
    return {'duration':float(json.loads(result.stdout)['format']['duration'])}


def _poster(video,second,out):
    command=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',second,'-i',video,'-frames:v','1',out]
    result=subprocess.run([str(arg) for arg in command],capture_output=True,timeout=60,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode or not out.is_file():
        raise ValueError('样片取帧失败：'+result.stderr.decode('utf-8','replace')[-500:])
    with Image.open(out) as image:
        image.verify()
    return out


def measure(frame, observation, font_path=None, *, font_status='unverified'):
    x,y,w,h=observation['box']
    color=observation['ink_rgb']
    tolerance=observation['tolerance']
    if len(color)!=3 or not all(type(v) is int and 0<=v<=255 for v in (*color,tolerance)):
        raise ValueError('请提供从本帧选取的字色和容差')
    with Image.open(frame) as im:
        if not all(type(v) is int for v in (x,y,w,h)) or min(x,y)<0 or min(w,h)<=0 or x+w>im.width or y+h>im.height:
            raise ValueError('字号测量框超出当前原帧')
        crop=np.array(im.crop((x,y,x+w,y+h)).convert('RGB'),dtype=int)
    mask=np.abs(crop-color).max(axis=2)<=tolerance
    rows=np.flatnonzero(mask.any(axis=1))
    if not len(rows):
        return {'source':'unobserved','reason':'裁框内没有匹配的字形像素','confirmed':False}
    first,last=int(rows[0]),int(rows[-1])
    height=last-first+1
    result={'source':'video_ink_height','observed_ink_height':height,'ink_rows':[first,last],
            'matching_pixels':int(mask.sum()),'font_status':font_status,'confirmed':False}
    if first==0 or last==h-1:
        return {**result,'source':'unobserved','reason':'匹配像素触碰裁框上下边，需重新取框'}
    if not font_path:
        return result
    candidates=[]
    for size in range(1,im.height+1):
        face=ImageFont.truetype(str(font_path),size)
        bounds=face.getbbox(observation['text'])
        measured=bounds[3]-bounds[1]
        candidates.append((abs(measured-height),size))
        if measured>height+2:
            break
    error,size=min(candidates)
    return {**result,'source':'video_estimate' if font_status=='matched' else 'comparison_font_estimate',
            'candidate_size':size,'matching_font':str(font_path),'height_error':error}


def collect(sample, observations, output, *, project=None, font=None, matched_font_basis=None):
    sample=Path(sample).resolve(strict=True)
    output=Path(output)
    duration=probe(sample)['duration']
    if not isinstance(observations,list) or not observations:
        raise ValueError('请提供至少一项角色测量')
    for item in observations:
        second=item.get('second')
        content=item.get('text')
        role=item.get('role')
        if (type(second) not in (int,float) or not math.isfinite(second) or not 0<=second<duration
                or not isinstance(content,str) or not content.strip() or len(content.splitlines())!=1
                or not isinstance(role,str) or not role.strip()):
            raise ValueError('需要文字角色、实际可辨的单行文字和有效时点')
    if matched_font_basis and not font:
        raise ValueError('字体匹配依据须关联实际字体文件')
    font=Path(font).resolve() if font else None
    if font and not font.is_file():
        font_status='missing'
    elif font and matched_font_basis:
        font_status='matched'
    else:
        font_status='unverified' if font else 'not_supplied'
    available_font=font if font_status in {'matched','unverified'} else None
    digest_before=sha(sample)
    font_digest=sha(available_font) if available_font else None
    output.mkdir(parents=True,exist_ok=False)
    rows=[]
    for i,item in enumerate(observations):
        frame=_poster(sample,item['second'],output/f'frame-{i}.png')
        result=measure(frame,item,available_font,font_status=font_status)
        x,y,w,h=item['box']
        crop_path=output/f'crop-{i}.png'
        with Image.open(frame) as image:
            crop=image.crop((x,y,x+w,y+h)).convert('RGB')
            draw=ImageDraw.Draw(crop)
            for line in result.get('ink_rows',[]):
                draw.line((0,line,w-1,line),fill='#ff36b0')
            crop.save(crop_path)
            dimensions=list(image.size)
        rows.append({**item,**result,'frame':frame.name,'frame_sha256':sha(frame),'frame_size':dimensions,
                     'image':crop_path.name,'image_sha256':sha(crop_path)})
    if sha(sample)!=digest_before or (available_font and sha(available_font)!=font_digest):
        raise ValueError('测量期间样片或字体发生变化')
    role_measurements={}
    for number,row in enumerate(rows):
        role_measurements.setdefault(row['role'],[]).append(number)
    source=_file_fingerprint(sample)
    record={'schema_version':2,'project':project,'sample':source,'sha256':digest_before,
            'sample_name':sample.name,'font':_file_fingerprint(available_font) if available_font else None,
            'requested_font':str(font) if font else None,'font_status':font_status,
            'font_sha256':font_digest,'matched_font_basis':matched_font_basis,
            'original_project_values_known':False,'confirmed':False,'rows':rows,'role_measurements':role_measurements}
    (output/'字号候选与测量依据.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    return record


def main():
    parser=argparse.ArgumentParser(description='从指定样片、时间点、单行文字框和匹配字体测量候选字号')
    parser.add_argument('sample',type=Path)
    parser.add_argument('observations',type=Path,help='JSON 数组，每项含 role、second、box(x,y,w,h)、text、ink_rgb、tolerance')
    parser.add_argument('font',help='字体文件路径。用 - 只测图像中的字形高度。')
    parser.add_argument('output',type=Path)
    parser.add_argument('--project',help='用于报告溯源的项目名或项目标识')
    parser.add_argument('--matched-font-basis',help='匹配实际工程字体的证据，例如工程文字对象与字体文件识别信息')
    args=parser.parse_args()
    collect(args.sample,json.loads(args.observations.read_text(encoding='utf-8-sig')),args.output,
            project=args.project,font=args.font if args.font!='-' else None,matched_font_basis=args.matched_font_basis)


if __name__=='__main__':
    main()
