"""Isolated UI verification for candidate imports and per-scene selection."""
import sys,threading,uuid,shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from PIL import Image
BASE=Path(__file__).resolve().parent;sys.path[:0]=[str(BASE),str(BASE/'tests')]
from test_project_layout_rules import fixture
from production_service import ProductionService
from production_media import fingerprint
from production_background_variants import add,choose
from production_render import _assets
from decision_service import write_json
from decision_engine import FONT
import app

audit=BASE/'核验记录/字体与素材管理';audit.mkdir(exist_ok=True)
directory=audit/('隔离项目_'+uuid.uuid4().hex[:8]);directory.mkdir();fixtures=audit/'测试素材';fixtures.mkdir(exist_ok=True)
service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),directory);d=fixture();d['name']='字体与素材独立核验';d['purpose']='technical-background-variants'
d['lessons'][0].update(assets={},recordings=[],selected_audio=None,av_offset=0,sync_confirmed=False,composition=None)
d['shared']['font']={'path':str(FONT)}
d['output']={'burn_subtitles':False,'subtitle_y':1030,'denoise':True,'loudness':-16,'music_gain':.12}
for role in ('side','full','person_background'):
    p=fixtures/(role+'默认.png');Image.new('RGB',(1920,1080),'#edf2f5').save(p);d['shared'][role]={'path':str(p),'fingerprint':fingerprint(p)}
for name,color in [('流程图文.png','#c5dfec'),('对比列表.png','#f0e5ca')]:Image.new('RGB',(1920,1080),color).save(fixtures/name)
add(d,'full',[str(fixtures/'流程图文.png'),str(fixtures/'对比列表.png')],'fixture')
for scene in d['lessons'][0]['scenes']:
    choose(d,scene['plan']);_assets(service,d,d['lessons'][0],scene['plan'],fixtures)
from production_store import scene_signature
d['lessons'][0]['scenes'][0]['approval']=scene_signature(d['lessons'][0]['scenes'][0]);d['lessons'][0]['scenes'][1]['plan']['blockers']=['测试用问题提示'];d['lessons'][0]['scenes'][2]['locked']=True
from production_asset_management import add_fonts
for name in ('arial.ttf','consola.ttf'):shutil.copy2(Path('C:/Windows/Fonts')/name,fixtures/name)
add_fonts(d,[str(fixtures/name) for name in ('arial.ttf','consola.ttf')],'fixture-fonts')
script=fixtures/'核验文稿.txt';script.write_text('这是管理核验文稿',encoding='utf-8');d['lessons'][0]['assets']['script']={'path':str(script),'fingerprint':fingerprint(script)}
d['lessons'][0]['scenes'][2]['locked']=False
service.store.save(d,'fixture')
with patch('app.DecisionService',return_value=SimpleNamespace()),patch('app.ExecutionReview',return_value=None),patch('app.SemanticService',return_value=SimpleNamespace()),patch('app.ProductionService',return_value=service):Original=app.make_handler(SimpleNamespace(),18747)
class Handler(Original):
    def do_GET(self):
        if self.path=='/test-stop':
            self.reply({'stopped':True});threading.Thread(target=server.shutdown,daemon=True).start();return
        return super().do_GET()
server=ThreadingHTTPServer(('127.0.0.1',18747),Handler)
write_json(audit/'浏览器测试目录.json',{'directory':str(directory),'fixtures':str(fixtures),'project_id':'abc','lesson_id':'lesson'})
print('Background variants test ready on 18747',flush=True)
try:server.serve_forever()
finally:server.server_close()
