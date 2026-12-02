"""Run a local browser check against an isolated project, never formal data."""
import sys,tempfile,threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE/'tests'))
import app
from production_service import ProductionService
from production_workflow import REQUIRED_MATERIALS

port=18748
with tempfile.TemporaryDirectory(dir=BASE/'核验记录',prefix='guided-ui-') as folder:
    dummy=Path(folder)/'only-for-file-validation.mp4';dummy.write_bytes(b'fixture')
    shared={role:{'path':str(dummy)} for role in REQUIRED_MATERIALS}
    service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),folder)
    d=service.store.create('流程验证 · 隔离项目')
    d=service.store.add_lesson(d['id'],'素材齐全')
    d=service.store.add_lesson(d['id'],'缺少正机位')
    d['shared'].update(shared)
    d['instructor']={'name':'测试讲师','verified':True}
    d['lessons'][0]['assets']['main_video']={'path':str(dummy)}
    service.store.save(d,'browser_fixture')
    with patch('app.DecisionService',return_value=SimpleNamespace()),patch('app.ExecutionReview',return_value=None),patch('app.SemanticService',return_value=SimpleNamespace()),patch('app.ProductionService',return_value=service):
        Original=app.make_handler(SimpleNamespace(),port)

    class Handler(Original):
        def do_GET(self):
            if self.path=='/test-stop':
                self.reply({'stopped':True});threading.Thread(target=server.shutdown,daemon=True).start();return
            return super().do_GET()

    with ThreadingHTTPServer(('127.0.0.1',port),Handler) as server:
        print(f'http://127.0.0.1:{port}/production.html?project={d["id"]}&lesson={d["lessons"][0]["id"]}&tab=design',flush=True)
        server.serve_forever()
