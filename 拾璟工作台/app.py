from __future__ import annotations
import argparse
import json
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from core import Workbench, ROOT, within
from decision_service import DecisionService
from execution_review import ExecutionReview
from semantic_service import SemanticService
from production_service import ProductionService
from agent_routing import settings as agent_settings, save_settings as save_agent_settings

WEB = Path(__file__).parent / 'web'


def make_handler(workbench, port):
    decisions=DecisionService(workbench)
    execution_review=ExecutionReview()
    semantics=SemanticService(decisions,review=execution_review)
    production=ProductionService(workbench,decisions,semantics)
    from production_asset_imports import AssetImports,CHUNK
    asset_imports=AssetImports(production)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def valid_host(self):
            return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

        def reply(self, value, status=200):
            body=json.dumps(value,ensure_ascii=False).encode('utf-8')
            self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(body)

        def file(self,path,video=False,download_name=None):
            if not path.is_file():
                self.send_error(404);return
            size=path.stat().st_size;begin=0;end=size-1;status=200
            requested=self.headers.get('Range')
            if requested:
                match=re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
                if not match or not (match[1] or match[2]):
                    self.send_error(416);return
                if match[1]:
                    begin=int(match[1]);end=min(int(match[2]) if match[2] else end,end)
                else:
                    begin=max(0,size-int(match[2]))
                if begin>=size or begin>end:
                    self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.send_header('Content-Length','0');self.end_headers();return
                status=206
            attachment=download_name is not None or path.suffix.lower()=='.prproj'
            self.send_response(status);self.send_header('Content-Type','application/octet-stream' if path.suffix.lower()=='.prproj' else mimetypes.guess_type(path.name)[0] or 'application/octet-stream');self.send_header('Content-Length',str(end-begin+1));self.send_header('Accept-Ranges','bytes');self.send_header('Cache-Control','no-store' if video else 'max-age=60');self.send_header('X-Content-Type-Options','nosniff')
            if attachment:
                from production_delivery_index import sanitize_download_filename
                name=sanitize_download_filename(download_name or path.name)
                ascii_name=re.sub(r'[^A-Za-z0-9._ -]', '_', name).strip(' .') or 'download'+path.suffix.lower()
                self.send_header('Content-Disposition',f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(name,safe="")}')
            if status==206:self.send_header('Content-Range',f'bytes {begin}-{end}/{size}')
            self.end_headers()
            if self.command=='HEAD':return
            try:
                with path.open('rb') as f:
                    f.seek(begin);remaining=end-begin+1
                    while remaining:
                        block=f.read(min(1024*1024,remaining))
                        if not block:break
                        self.wfile.write(block);remaining-=len(block)
            except (ConnectionError,OSError):pass

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self.valid_host():self.send_error(403);return
            url=urlparse(self.path);path=unquote(url.path);params=parse_qs(url.query)
            try:
                if path=='/api/state':return self.reply(workbench.snapshot())
                if path=='/api/production-summary':
                    return self.reply(production.summary(params.get('project',[None])[0],params.get('lesson',[None])[0]))
                if path=='/api/production-state':return self.reply(production.state(params.get('project',[None])[0]))
                if path=='/api/production-rough-waveform':
                    args=[params.get(key,[''])[0] for key in ('project','lesson','signature')]
                    return self.reply(production.rough_waveform(*args))
                if path=='/api/production-cut-preview':
                    args=[params.get(key,[''])[0] for key in ('project','lesson','cut','input')]
                    return self.file(production.cut_preview(*args),True)
                if path=='/api/production-region-preview':
                    return self.file(production.region_preview(params.get('project',[''])[0],params.get('role',[''])[0]),True)
                if path.startswith('/api/production-media/'):
                    parts=path.split('/')
                    if len(parts)!=5:raise ValueError('项目素材地址无效')
                    return self.file(production.media(parts[3],parts[4]),True,params.get('download',[None])[0])
                if path=='/api/evidence':return self.reply(workbench.evidence(params.get('source',[''])[0] or None))
                if path=='/api/decision-scenes':return self.reply(decisions.public_scenes())
                if path=='/api/decision-examples':return self.reply(decisions.examples())
                if path=='/api/agent-settings':return self.reply(agent_settings(production.store.directory))
                if path=='/api/decision-settings':return self.reply(decisions.settings())
                if path=='/api/decision-latest':return self.reply(decisions.latest())
                if path=='/api/execution-review':return self.reply(execution_review.state())
                if path=='/api/semantic-status':return self.reply(semantics.status())
                if path=='/api/semantic-results':return self.reply(semantics.results())
                if path.startswith('/api/decision-assets/'):
                    segments=path.split('/')
                    if len(segments)!=5:raise ValueError('素材地址无效')
                    return self.file(decisions.asset(segments[3],segments[4]))
                if path.startswith('/api/history/'):
                    return self.reply(workbench.history(path.rsplit('/',1)[1]))
                if path=='/api/export':
                    return self.reply({'format':'shijing-rule-review-v1','includes_media':False,'rules':workbench.rule_list(),'evidence':workbench.evidence(),'sources':workbench.sources(),'note':'规则数据审阅导出；尚非含字体、底板和媒体的完整分享包'})
                if path.startswith('/sample/'):
                    sample=within(workbench.data/path[len('/sample/'):],workbench.data)
                    private=production.store.online_ai_file.resolve()
                    if sample.parent==private.parent and (sample.name==private.name or sample.name.startswith(private.name+'.')):
                        self.send_error(404);return
                    return self.file(sample)
                if path.startswith('/media/'):
                    sid=path.rsplit('/',1)[1]
                    source=next((s for s in workbench.sources() if s['id']==sid),None)
                    if not source:raise ValueError('参考不存在')
                    if source['file_changed']:raise ValueError('原片已变化，请重新导入')
                    return self.file(within(source['path'],workbench.workspace),True)
                if path=='/font.ttf':
                    from decision_engine import FONT
                    return self.file(FONT)
                return self.file(within(WEB/('index.html' if path=='/' else path.lstrip('/')),WEB))
            except (ValueError,KeyError) as exc:self.reply({'error':str(exc)},400)
            except Exception as exc:self.reply({'error':'读取失败：'+str(exc)},500)

        def do_POST(self):
            if not self.valid_host():self.send_error(403);return
            origin=self.headers.get('Origin')
            if origin and origin not in {f'http://127.0.0.1:{port}', f'http://localhost:{port}'}:
                self.send_error(403);return
            path=urlparse(self.path).path
            if path=='/api/production-upload/chunk':
                try:
                    if self.headers.get('Content-Type','').split(';')[0]!='application/octet-stream':raise ValueError('文件分块格式无效')
                    size=int(self.headers.get('Content-Length','0'))
                    if not 1<=size<=CHUNK:raise ValueError('文件分块大小无效')
                    params=parse_qs(urlparse(self.path).query);data=self.rfile.read(size)
                    if len(data)!=size:return self.reply({'error':'文件分块传输未完成'},408)
                    return self.reply(asset_imports.chunk(params.get('upload_id',[''])[0],int(params.get('index',['-1'])[0]),int(params.get('offset',['-1'])[0]),data))
                except ConnectionError:return
                except (ValueError,KeyError,TypeError) as exc:return self.reply({'error':str(exc)},400)
                except Exception:return self.reply({'error':'导入分块失败，原素材保持，可重新选择文件'},500)
            if path=='/api/production-layer-image':
                try:
                    if self.headers.get('Content-Type','').split(';')[0]!='application/octet-stream':
                        raise ValueError('配图上传格式无效')
                    size=int(self.headers.get('Content-Length','0'))
                    if not 1<=size<=20*1024*1024:raise ValueError('配图大小须为 1 至 20 MB')
                    params=parse_qs(urlparse(self.path).query)
                    value=lambda key:params.get(key,[''])[0]
                    data=self.rfile.read(size)
                    if len(data)!=size:return self.reply({'error':'配图传输未完成'},408)
                    revision=value('expected_revision')
                    return self.reply(production.upload_layer_image(
                        value('project_id'),value('lesson_id'),value('scene_id'),int(value('layer_id')),
                        value('name'),data,int(revision) if revision else None,value('expected_signature')))
                except ConnectionError:return
                except (ValueError,KeyError,TypeError) as exc:return self.reply({'error':str(exc)},400)
                except Exception as exc:return self.reply({'error':'配图上传失败：'+str(exc)},500)
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':
                self.send_error(415);return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if size<1 or size>1024*1024:raise ValueError('请求内容过大或为空')
                payload=json.loads(self.rfile.read(size));path=urlparse(self.path).path
                if path=='/api/production-upload/start':return self.reply(asset_imports.start(payload))
                if path=='/api/production-upload/status':return self.reply(asset_imports.status(payload.get('upload_id')))
                if path=='/api/production-upload/finish':return self.reply(asset_imports.finish(payload.get('upload_id')))
                if path=='/api/production-upload/cancel':return self.reply(asset_imports.cancel(payload.get('upload_id')))
                if path=='/api/import':return self.reply(workbench.import_folder(payload['folder']))
                if path=='/api/production':return self.reply(production.action(payload))
                if path=='/api/analyze':return self.reply({'jobs':workbench.queue_analysis(payload['ids'])})
                if path=='/api/candidates':return self.reply({'created':workbench.draft_candidates(payload['ids'])})
                if path=='/api/rules':return self.reply(workbench.save_rule(payload))
                if path.startswith('/api/rules/'):
                    return self.reply(workbench.save_rule(payload,path.rsplit('/',1)[1]))
                if path=='/api/apply':return self.reply(workbench.apply(payload))
                if path=='/api/decide':return self.reply(decisions.run_one(payload))
                if path=='/api/decide-batch':return self.reply(decisions.batch(payload))
                if path=='/api/agent-settings':return self.reply(save_agent_settings(production.store.directory, payload))
                if path=='/api/decision-settings':return self.reply(decisions.save_settings(payload))
                if path=='/api/execution-review':return self.reply(execution_review.action(payload))
                if path=='/api/semantic-run':return self.reply(semantics.start(payload))
                self.send_error(404)
            except (ValueError,KeyError,TypeError) as exc:self.reply({'error':str(exc)},400)
            except Exception as exc:self.reply({'error':'操作失败：'+str(exc)},500)
    return Handler


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=18744);parser.add_argument('--analyze-all',action='store_true');args=parser.parse_args()
    # Bind before touching recovery state: a second launch must not reset active jobs.
    server=ThreadingHTTPServer(('127.0.0.1',args.port),BaseHTTPRequestHandler)
    workbench=Workbench()
    server.RequestHandlerClass=make_handler(workbench,args.port)
    if args.analyze_all:
        workbench.queue_analysis([s['id'] for s in workbench.sources() if s['status']!='sampled'])
    print(f'Shijing workbench: http://127.0.0.1:{args.port}',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
