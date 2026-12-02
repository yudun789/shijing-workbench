"""Conservative local jump candidates, with source times and explicit review status."""
import numpy as np
from core import MEDIA_BIN
from production_media import run,kept_spans,probe

def detect(l,progress):
    path=l['assets']['main_video']['path'];cfg=l.get('keying',{});filters=['fps=4']
    if cfg.get('crop'):
        x,y,w,h=cfg['crop'];filters.append(f'crop={int(w)}:{int(h)}:{int(x)}:{int(y)}')
    filters+=['scale=128:128','format=rgb24'];progress('defects','检查人物相邻画面跳变；结果保留源时间供审核')
    raw=run([MEDIA_BIN/'ffmpeg.exe','-v','error','-i',path,'-vf',','.join(filters),'-an','-f','rawvideo','pipe:1'])
    frames=np.frombuffer(raw,dtype=np.uint8).reshape(-1,128,128,3).astype(np.float32)/255
    if len(frames)<2:return []
    changes=np.mean(np.abs(np.diff(frames,axis=0)),axis=(1,2,3));median=float(np.median(changes));spread=float(np.median(np.abs(changes-median)));threshold=max(.10,median+8*spread);rows=[]
    for i,change in enumerate(changes):
        if change<threshold:continue
        at=(i+1)/4
        if rows and at-rows[-1]['source_end']<1:rows[-1]['source_end']=at+.25;rows[-1]['score']=max(rows[-1]['score'],float(change));continue
        rows.append({'id':'jump-'+str(len(rows)+1),'source_start':max(0,at-.25),'source_end':at+.25,'score':round(float(change),4),'threshold':round(threshold,4),'reason':'人物区域相邻画面差异显著；可能是跳变或大幅动作','enabled':True,'reviewed':False,'method':'4fps局部RGB差异候选 非逐帧语义真值'})
        if len(rows)>=40:break
    spans=kept_spans(probe(path)['duration'],l.get('cuts',[]))
    for left,right in zip(spans,spans[1:]):
        ia=min(len(frames)-1,max(0,int((left[1]-.1)*4)));ib=min(len(frames)-1,max(0,int((right[0]+.1)*4)));score=float(np.mean(np.abs(frames[ia]-frames[ib])))
        if score>=max(.08,threshold*.8):rows.append({'id':'join-'+str(len(rows)+1),'source_start':right[0],'source_end':right[0]+.25,'score':round(score,4),'reason':'删剪接口前后人物姿态差异明显，建议在相邻知识点用全屏覆盖','enabled':True,'reviewed':False,'method':'删剪记录＋相邻源画面差异'})
    # Only inspect edge contact when a green background is actually present. Bottom-edge bust framing is excluded.
    green=(frames[:,:,:,1]>frames[:,:,:,0]*1.12)&(frames[:,:,:,1]>frames[:,:,:,2]*1.08)&(frames[:,:,:,1]>.15)
    contact=(np.mean(~green[:,:3,:],axis=(1,2))>.25)|(np.mean(~green[:,:,:3],axis=(1,2))>.25)|(np.mean(~green[:,:,-3:],axis=(1,2))>.25)
    contact&=np.mean(green,axis=(1,2))>.2
    start=None
    for i,present in enumerate(list(contact)+[False]):
        if present and start is None:start=i
        if not present and start is not None:
            if i-start>=8:rows.append({'id':'edge-'+str(len(rows)+1),'source_start':start/4,'source_end':i/4,'reason':'人物可能触及上边或左右裁切边缘，需结合源画面核对','enabled':True,'reviewed':False,'method':'绿幕前景边缘接触候选；不检查正常半身下边缘'})
            start=None
    return rows

def for_scene(l,scene):
    spans=scene.get('source_kept_spans',[])
    return [r for r in l.get('defect_candidates',[]) if r.get('enabled') and any(min(r['source_end'],s['source_end'])>max(r['source_start'],s['source_start']) for s in spans)]
