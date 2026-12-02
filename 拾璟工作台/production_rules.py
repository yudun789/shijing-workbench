"""A shared rule archive becomes an independent data copy, never executable code."""
from decision_engine import PlanningEngine,digest,COMPATIBLE_BINDING_REVISIONS

def project_profile(project):
    typography=project.get('typography',{})
    roles=typography.get('roles',{})
    sizes={mode:roles[mode+'.body'] for mode in ('side','full') if mode+'.body' in roles} if typography.get('confirmed') else {}
    return {'project':project['name'],'confirmed_body_sizes':sizes,
            'confirmed_regions':{k:v for k,v in project.get('regions',{}).items() if v.get('confirmed')},
            'title_sizes':{k:roles[k+'.title'] for k in ('full','side') if k+'.title' in roles}}

def project_engine(project):
    manifest=(project.get('rule_bundle') or {}).get('manifest')
    if not manifest:return PlanningEngine(),None
    catalogs=manifest.get('catalogs')
    if not catalogs:raise ValueError('该旧规则包缺少结构化执行目录，请从新工作台重新导出')
    if manifest.get('binding_engine_revision') not in COMPATIBLE_BINDING_REVISIONS:raise ValueError('规则包与当前执行程序版本不同，需要适配后再生成；已保留独立副本')
    engine=PlanningEngine(catalogs['semantic'],catalogs['layout'])
    if engine.policy_hash!=manifest.get('compiled_catalog_hash'):raise ValueError('规则内容已变化，需要核对执行映射，未静默沿用旧条件')
    states={};bindings=manifest.get('compiled_bindings',{}).get('bindings',{})
    for r in manifest.get('rules',[]):
        rid=r.get('origin','').rsplit(':',1)[-1]
        if rid in engine.catalog:
            states[rid]={**r,'binding_changed':bindings.get(rid,{}).get('text_action_hash')!=digest({'condition':r['condition'],'action':r['action']})}
    return engine,states
