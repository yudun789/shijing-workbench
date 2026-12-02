"""Isolated browser fixture server, no production projects or paid services."""
import json,sys,threading,time,uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from PIL import Image
BASE=Path(__file__).resolve().parent;sys.path[:0]=[str(BASE),str(BASE/'tests')]
from test_project_layout_rules import fixture
from production_service import ProductionService
from decision_service import write_json
from decision_engine import FONT
import app

audit=BASE/'核验记录/文件选择与拖放';audit.mkdir(exist_ok=True)
directory=audit/('隔离项目_'+uuid.uuid4().hex[:8]);directory.mkdir();fixtures=audit/'测试素材';fixtures.mkdir(exist_ok=True)
(fixtures/'课程文稿.txt').write_text('这是一份本地文件选择测试文稿，不包含个人资料。',encoding='utf-8')
for name,color in [('示例底板.png','#d0e4f0'),('图一.png','#c4deed'),('图二.png','#eff4f6')]:Image.new('RGB',(320,180),color).save(fixtures/name)
with (fixtures/'取消测试.mp4').open('wb') as file:file.truncate(64*1024**2)
service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),directory);d=fixture();d['purpose']='technical-asset-import';d['lessons'][0].update(assets={},recordings=[],selected_audio=None,av_offset=0,sync_confirmed=False);d['shared']['font']={'path':str(FONT)};d['output']={'burn_subtitles':False,'subtitle_y':1030,'denoise':True,'loudness':-16,'music_gain':.12};service.store.save(d,'fixture')
decisions=SimpleNamespace(asset=lambda *a:fixtures/'示例底板.png');semantics=SimpleNamespace()
with patch('app.DecisionService',return_value=decisions),patch('app.ExecutionReview',return_value=None),patch('app.SemanticService',return_value=semantics),patch('app.ProductionService',return_value=service):
    Original=app.make_handler(SimpleNamespace(),18747)
class Handler(Original):
    def do_GET(self):
        if self.path=='/test-stop':
            self.reply({'stopped':True});threading.Thread(target=server.shutdown,daemon=True).start();return
        if self.path=='/asset-test':
            html=(BASE/'web/production.html').read_text(encoding='utf-8')
            extra='''<section id="test-fixture-tools" style="padding:20px;background:white"><h2>隔离测试工具</h2><input type="file" id="drag-source"><button id="test-drop-full">将测试源拖入全屏底板</button><button id="test-drop-script">将测试源拖入文稿</button></section><script>
for(const [id,role] of [['test-drop-full','full'],['test-drop-script','script']])document.getElementById(id).onclick=()=>{const transfer=new DataTransfer();for(const f of document.getElementById('drag-source').files)transfer.items.add(f);document.querySelector('[data-asset-drop="'+role+'"]').dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer}))};
</script>'''
            html=html.replace('</body>',extra+'</body>');raw=html.encode('utf-8');self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',len(raw));self.end_headers();self.wfile.write(raw);return
        return super().do_GET()
    def do_POST(self):
        if self.path.startswith('/api/production-upload/chunk'):time.sleep(.5)
        return super().do_POST()
server=ThreadingHTTPServer(('127.0.0.1',18747),Handler)
write_json(audit/'浏览器测试目录.json',{'directory':str(directory),'fixtures':str(fixtures),'project_id':'abc','lesson_id':'lesson'})
print('Isolated asset test ready on 18747',flush=True)
try:server.serve_forever()
finally:server.server_close()
