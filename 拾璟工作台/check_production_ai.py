"""Isolated HTTP/UI integration check. Mock transport, no paid service calls."""
import copy,json,subprocess,sys,threading,hashlib,uuid,argparse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import ThreadingHTTPServer
BASE=Path(__file__).resolve().parent
sys.path[:0]=[str(BASE),str(BASE/'tests')]
from test_project_layout_rules import fixture
from production_service import ProductionService
from production_ai import configure_stages
from production_ai_providers import presets
from decision_service import write_json
from decision_engine import FONT
import app

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--provider',choices=['bailian','deepseek'],default='bailian');parser.add_argument('--settings',action='store_true');args=parser.parse_args()
    audit=BASE/('核验记录/API设置编辑修复' if args.settings else ('核验记录/DeepSeek接入' if args.provider=='deepseek' else '核验记录/在线AI制作接入'));audit.mkdir(exist_ok=True)
    technical=audit/('隔离项目_'+uuid.uuid4().hex[:8]);technical.mkdir()
    project_file=BASE.parent/'拾璟数据/制作项目_v1/cbf44d5b36d3453c/project.json';original=project_file.read_bytes();real=json.loads(original)
    write_json(audit/'正式项目核验前.json',{'revision':real['revision'],'hash':hashlib.sha256(original).hexdigest(),'call_count':len(real['calls'])})
    d=fixture();d['purpose']='technical-online-ai';d['shared']['font']={'path':str(FONT)};d['budget']=5;d['output']={'burn_subtitles':False,'subtitle_y':1030,'denoise':True,'loudness':-16,'music_gain':.12}
    d['lessons'][0].update(budget=5,assets={},recordings=[],words=[{'text':'校准需要比较已知标准','start':1,'end':4},{'text':'测量需要记录实际结果','start':5,'end':8}])
    preset=presets()[args.provider]
    d['providers']['text']={'secret':'test-transport-no-real-key','model':preset['model'],'endpoint':preset['endpoint'],'prices':{k:preset[k] for k in ('input_per_million','output_per_million','cached_input_per_million') if k in preset},'pricing_basis':preset['pricing_basis'],'api_style':preset['api_style'],'configured':1}
    configure_stages(d,{'content':True,'layout':True,'instruction':True})
    decisions=SimpleNamespace(asset=lambda *a:Path(real['shared']['full']['path']),scenes=[],rule_states=lambda:{})
    semantics=SimpleNamespace(results=lambda:{'rows':[]});service=ProductionService(SimpleNamespace(),decisions,semantics,technical);service.store.save(d,'isolated_ui_fixture')
    service.store.update_online_ai(0,lambda config:config.update(providers=d['providers'],production_ai=d['production_ai']))
    calls=[]
    def mock_transport(provider,body):
        calls.append(copy.deepcopy(body));system=body['messages'][0]['content']
        if args.provider=='deepseek':
            assert body.get('thinking')=={'type':'disabled'} and 'enable_thinking' not in body
            assert body.get('response_format')=={'type':'json_object'} and body.get('stream') is False
        if '验证课程工作台接口' in system:value={'ready':True}
        elif 'operations' in system:value={'summary':'第一段下移十像素，字间距增加一像素','operations':[{'type':'move','ids':[0],'dy':10},{'type':'style','ids':[0],'letter_spacing_delta':1}]}
        elif 'candidates' in system:value={'candidates':[{'layout':'stack','reason':'按原文逻辑分组'}]}
        else:value={'title':'校准与测量','task':'general','points':[{'text':'校准与标准比较','quote':'校准需要比较已知标准'},{'text':'测量记录结果','quote':'测量需要记录实际结果'}]}
        return {'choices':[{'message':{'content':json.dumps(value,ensure_ascii=False)},'finish_reason':'stop'}],'model':preset['model'],'usage':{'prompt_tokens':200,'completion_tokens':100,'prompt_cache_hit_tokens':120,'prompt_cache_miss_tokens':80}}
    with patch('app.DecisionService',return_value=decisions),patch('app.ExecutionReview',return_value=None),patch('app.SemanticService',return_value=semantics),patch('app.ProductionService',return_value=service),patch('production_ai.request_json',side_effect=mock_transport):
        server=ThreadingHTTPServer(('127.0.0.1',18747),app.make_handler(SimpleNamespace(),18747));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            node=Path('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe')
            check=subprocess.run([str(node),str(BASE/('check_api_settings.mjs' if args.settings else 'check_production_ai.mjs')),args.provider],cwd=BASE,timeout=90,capture_output=True,text=True,encoding='utf-8')
            (audit/'浏览器执行.log').write_text(check.stdout+'\n'+check.stderr,encoding='utf-8')
            if check.returncode:raise ValueError(check.stderr or check.stdout)
        finally:server.shutdown();server.server_close()
    assert project_file.read_bytes()==original,'正式课程发生变化'
    if args.settings:assert service.store.online_ai_config()['providers']['text']['secret']==d['providers']['text']['secret'],'修改价格改变了已有密钥'
    assert len(calls)==(0 if args.settings else (3 if args.provider=='deepseek' else 2)),'预览或预算拦截产生了意外请求'
    write_json(audit/'交付检查.json',{'real_project_unchanged':True,'revision':real['revision'],'real_paid_calls':0,'transport':'mocked_for_isolated_integration','fixture_requests':len(calls),'request_media_uploaded':False,'browser':json.loads((audit/'页面检查.json').read_text(encoding='utf-8'))})
    print(json.dumps({'ok':True,'real_paid_calls':0,'fixture_requests':len(calls),'audit':str(audit)},ensure_ascii=False))
