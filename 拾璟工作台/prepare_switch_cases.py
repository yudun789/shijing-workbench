"""Prepare traceable consecutive excerpts for assisted rule review."""
from pathlib import Path
import json
import sqlite3
import subprocess
from PIL import Image,ImageDraw,ImageFont
ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'拾璟数据';OUT=DATA/'semantic';BIN=ROOT/'工具/ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin'
CASES=[
 ('C01','批量课1.mp4',24,46,32,'单图也可能全屏：从讲师情境引入到视觉化举例'),
 ('C02','批量课1.mp4',94,120,108,'零散关键词侧板与对应关系表全屏'),
 ('C03','批量课3.mp4',94,124,108,'短定义侧板，再转多个合法性要求全屏'),
 ('C04','批量课3.mp4',36,92,74,'对照表与概念关系在同一全屏中逐层建立'),
 ('C05','批量课4.mp4',128,170,138,'短定义侧板，胃部结构与作用切入内容主画面'),
 ('C06','批量课4.mp4',170,244,208,'过程解释保持全屏，文字和流程随讲解推进'),
 ('C07','批量课4.mp4',248,286,266,'总结先侧板引入，再用全屏比较三种运动'),
 ('C08','批量课8.mp4',182,212,200,'完成内职能比较后转人物侧板讲外职能'),
 ('C09','批量课8.mp4',242,282,272,'侧板转全屏：重新建立本质与职能的层次关系'),
 ('C10','批量课8.mp4',320,350,338,'引文结束后回人物侧板作解释与归纳'),
 ('C11','批量课5.mp4',608,660,626,'人物直接建议与问题处理关系图的切换'),
 ('C12','批量课6.mp4',204,264,230,'任务说明后进入连续听力阶段，画面保持'),
 ('C13','批量课7.mp4',36,62,48,'真实刀工演示让操作画面成为主角'),
 ('C14','批量课7.mp4',126,164,148,'章节引入侧板转历史材料与地图说明'),
 ('C15','守护矫正后的微笑--加字幕.mp4',132,180,154,'反例：单幅结构图可在侧板持续辅助口播'),
 ('C16','守护矫正后的微笑--加字幕.mp4',286,338,310,'器械图文细节解释结束后回到人物'),
 ('C17','批量课2.mp4',802,878,846,'反例：多项较长文字也可能由侧板分段承载'),
 ('C18','批量课2.mp4',202,242,220,'内容主画面保留小窗人物，主次与人物有无分开判断'),
 ('C19','批量课1.mp4',16,24,20,'开场首次讲师出镜与姓名条'),
 ('C20','批量课3.mp4',12,24,16,'片头后讲师出镜与姓名单位条'),
 ('C21','批量课4.mp4',32,50,38,'课程标题后讲师出镜与姓名条'),
 ('C22','批量课8.mp4',28,44,34,'开场讲师与姓名职称信息'),
 ('C23','守护矫正后的微笑--加字幕.mp4',14,28,18,'开场讲师与身份信息条'),
]

def main():
    db=sqlite3.connect(DATA/'workbench.sqlite3');db.row_factory=sqlite3.Row
    sources={r['name']:dict(r) for r in db.execute('SELECT * FROM sources')}
    font=ImageFont.truetype(str(ROOT/'素材核验/2026-10-29/画面设计_v1/字体/NotoSansSC-VF.ttf'),18)
    cases=[]
    for cid,name,start,end,anchor,purpose in CASES:
        source=sources[name];folder=OUT/'cases'/cid;folder.mkdir(parents=True,exist_ok=True)
        clip=folder/'excerpt.mp4'
        if not clip.exists():
            subprocess.run([str(BIN/'ffmpeg.exe'),'-hide_banner','-loglevel','error','-threads','2','-ss',str(start),'-i',source['path'],'-t',str(end-start),'-map','0:v:0','-map','0:a:0?','-vf','scale=768:432:force_original_aspect_ratio=decrease,pad=768:432:(ow-iw)/2:(oh-ih)/2','-r','15','-c:v','libx264','-preset','veryfast','-crf','25','-c:a','aac','-b:a','64k','-movflags','+faststart',str(clip)],check=True,capture_output=True)
        # A one-second consecutive sequence around the key comparison point.
        seq_start=max(start,anchor-7);seq_end=min(end,seq_start+16)
        if not (folder/'000001.jpg').exists():
            subprocess.run([str(BIN/'ffmpeg.exe'),'-hide_banner','-loglevel','error','-ss',str(seq_start-start),'-i',str(clip),'-t',str(seq_end-seq_start),'-vf','fps=1,scale=384:216','-q:v','3',str(folder/'%06d.jpg')],check=True,capture_output=True)
        frames=sorted(folder.glob('0*.jpg'));canvas=Image.new('RGB',(1536,70+244*((len(frames)+3)//4)),'#edf3f6');draw=ImageDraw.Draw(canvas)
        draw.text((16,15),cid+'  '+name+'  '+purpose,font=font,fill='#153e57')
        for i,p in enumerate(frames):
            x=i%4*384;y=70+i//4*244
            with Image.open(p) as im:canvas.paste(im,(x,y))
            t=seq_start+i;draw.text((x+6,y+216),f'{t//60:02d}:{t%60:02d}  ({t}s)',font=font,fill='#153e57')
        strip=folder/'sequence.jpg';canvas.save(strip,quality=92)
        comparison=Image.new('RGB',(1536,714),'#edf3f6');cd=ImageDraw.Draw(comparison)
        cd.text((16,15),cid+' '+purpose,font=font,fill='#153e57')
        source_analysis=json.loads(source['analysis'])
        for n,t in enumerate(sorted(max(start,min(end-.01,t)) for t in [start+2,anchor-4,anchor,anchor+4,end-4,end-2])):
            index=max(0,min(source_analysis['sample_count']-1,int(t//2)))
            source_samples=DATA/source_analysis['sample_directory']
            x=n%3*512;y=70+n//3*322
            with Image.open(source_samples/f'{index+1:06d}.jpg') as im:comparison.paste(im,(x,y))
            sec=index*2;cd.text((x+8,y+289),f'{sec//60:02d}:{sec%60:02d} ({sec}s)',font=font,fill='#153e57')
        comparison.save(folder/'comparison.jpg',quality=93)
        relative=min(len(frames)-1,max(0,anchor-seq_start));thumb=frames[relative]
        eid='semantic-'+cid
        details={'review_method':'一秒连续画面序列＋本地口播识别/对齐；结论由助手对照归纳，非视觉语言模型自动输出','purpose':purpose,'sequence_start':seq_start,'sequence_end':seq_end,'clip':str(clip.relative_to(DATA)),'source_fingerprint':source['fingerprint']}
        db.execute('INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?,?)',(eid,source['id'],start,end,anchor,str(thumb.relative_to(DATA)),-1,json.dumps(details,ensure_ascii=False)))
        case={'id':cid,'evidence_id':eid,'source_id':source['id'],'source_name':name,'start':start,'end':end,'anchor':anchor,'purpose':purpose,'clip':str(clip.relative_to(DATA)),'sequence':str(strip.relative_to(DATA)),'image':str(thumb.relative_to(DATA)),'reviewed':False}
        cases.append(case);db.commit();print(cid+' '+name,flush=True)
    db.close();(OUT/'案例证据索引.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()
