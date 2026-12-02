"""Rebase content to source intervals. Pure timestamp moves preserve visual reviews."""
import copy
from decision_engine import PlanningEngine,PROFILE,digest
from rule_execution import anchor_points
from production_store import scene_signature,uid

def source_to_output(t,spans):
    for span in spans:
        if span['source_start']<=t<span['source_end']-.000001:return span['output_start']+t-span['source_start']
    return None
def source_intersections(a,b,spans):
    return [{'source_start':max(a,s['source_start']),'source_end':min(b,s['source_end']),
             'output_start':s['output_start']+max(a,s['source_start'])-s['source_start'],'output_end':s['output_start']+min(b,s['source_end'])-s['source_start']}
            for s in spans if min(b,s['source_end'])>max(a,s['source_start'])+.000001]
def output_source_spans(a,b,spans):
    return [{'source_start':s['source_start']+max(a,s['output_start'])-s['output_start'],'source_end':s['source_start']+min(b,s['output_end'])-s['output_start']}
            for s in spans if min(b,s['output_end'])>max(a,s['output_start'])+.000001]


def rough_joins(spans, fps):
    """Return actual source discontinuities on the already-confirmed rough timeline."""
    joins=[]
    for left,right in zip(spans,spans[1:]):
        if right['source_start']-left['source_end']<=1e-6:
            continue
        frame=round(right['output_start']*fps)
        joins.append({'id':f'join-{frame}','frame':frame,'at':frame/fps,
                      'left_source_end':left['source_end'],'right_source_start':right['source_start']})
    return joins
def manual_source_time(scene,local):
    cursor=0
    for span in scene.get('source_kept_spans',[]):
        length=span['source_end']-span['source_start']
        if local<cursor+length-.000001:return span['source_start']+local-cursor
        cursor+=length
    return None
def rebase_scenes(scenes,spans,words,duration):
    out=[];preserved=[];affected=[];removed=[];engine=PlanningEngine()
    for old in scenes:
        oldscene=old['plan']['scene'];raw=oldscene.get('source_kept_spans',[])
        if not raw:removed.append(old['id']);continue
        extent=old.get('source_extent',[min(r['source_start'] for r in raw),max(r['source_end'] for r in raw)])
        mapped=source_intersections(*extent,spans)
        if not mapped:removed.append(old['id']);continue
        s=copy.deepcopy(old);s['source_extent']=extent;p=s['plan'];sc=p['scene'];sc.update(start=mapped[0]['output_start'],end=mapped[-1]['output_end'],source_kept_spans=[{'source_start':r['source_start'],'source_end':r['source_end']} for r in mapped])
        timing=anchor_points(sc,words) if p['mode']!='presenter' else {'items':[],'unmatched_count':0,'matched_count':0,'fps':30};olditems={i['point_id']:i for i in old['plan'].get('reveal_timing',{}).get('items',[])}
        for item in timing['items']:
            previous=olditems.get(item['point_id'],{})
            if previous.get('status')=='user_set':
                source=previous.get('user_source_time')
                if source is None:source=manual_source_time(oldscene,previous['reveal_at'])
                target=source_to_output(source,spans) if source is not None else None
                item.update(user_source_time=source,status='user_set' if target is not None else 'unmatched_needs_review',reveal_at=round((target-sc['start'])*30)/30 if target is not None else None,method='用户位置随源时间映射')
        timing['unmatched_count']=sum(i['reveal_at'] is None for i in timing['items']);p['reveal_timing']=timing
        if not timing['unmatched_count']:p['blockers']=[b for b in p['blockers'] if not any(t in b for t in ['未找到口播锚点','删剪后部分出现位置'])]
        if timing['unmatched_count'] and '删剪后部分出现位置需要重新核对' not in p['blockers']:p['blockers'].append('删剪后部分出现位置需要重新核对')
        if old.get('approval')==scene_signature(old) and scene_signature(s)==scene_signature(old):s['approval']=scene_signature(s);preserved.append(s['id'])
        else:s['approval']=None;affected.append(s['id'])
        out.append(s)
    out.sort(key=lambda s:s['plan']['scene']['start']);covered=0;gaps=[]
    for s in out:
        scene=s['plan']['scene']
        if scene['start']-covered>.04:gaps.append((covered,scene['start']))
        covered=max(covered,scene['end'])
    if duration-covered>.04:gaps.append((covered,duration))
    for a,b in gaps:
        sid='restored-'+uid()[:8];sc={'id':sid,'title':'恢复片段 待归属','points':[],'start':a,'end':b,'source_kept_spans':output_source_spans(a,b,spans)}
        plan=engine.evaluate(sc,PROFILE,{'first_presenter_appearance':False},trial=True);plan['blockers'].append('恢复片段需核对内容归属');out.append({'id':sid,'plan':plan,'approval':None,'locked':False,'history':[]});affected.append(sid)
    out.sort(key=lambda s:s['plan']['scene']['start'])
    return out,{'preserved_review_scene_ids':preserved,'affected_scene_ids':affected,'removed_scene_ids':removed,'gaps_explicitly_created':len(gaps),'original_layouts_preserved':True}
