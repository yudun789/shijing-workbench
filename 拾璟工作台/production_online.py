"""Optional explicit text/image calls. No source audio/video can enter this adapter."""
import base64,ctypes,io,ipaddress,json,socket,urllib.request,urllib.parse,urllib.error
from ctypes import wintypes
from pathlib import Path
from PIL import Image
from production_store import uid,now,reserve_call,validate_budget
from decision_engine import digest

class Blob(ctypes.Structure):_fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_char))]
def protect(value,decrypt=False):
    raw=base64.b64decode(value) if decrypt else value.encode();buffer=ctypes.create_string_buffer(raw);source=Blob(len(raw),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_char)));output=Blob()
    api=ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not api(ctypes.byref(source),None,None,None,None,0,ctypes.byref(output)):raise ValueError('本机凭据保护失败')
    try:data=ctypes.string_at(output.pbData,output.cbData)
    finally:ctypes.windll.kernel32.LocalFree(output.pbData)
    return data.decode() if decrypt else base64.b64encode(data).decode()
def configure(d,p):
    kind=p['kind'];url=str(p['endpoint']).strip();parsed=urllib.parse.urlparse(url)
    if kind not in {'text','image'} or parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password:raise ValueError('请填写HTTPS接口完整地址，勿在地址中携带密钥')
    price={k:validate_budget(p.get(k,0)) or 0 for k in ('input_per_million','output_per_million','per_image')}
    cached=validate_budget(p.get('cached_input_per_million'))
    if cached is not None:
        if cached>price['input_per_million']:raise ValueError('缓存输入单价不能高于普通输入单价')
        price['cached_input_per_million']=cached
    old=d['providers'].get(kind,{})
    if (not p.get('api_key') and not old.get('secret')) or not p.get('model'):raise ValueError('请填写模型名和API密钥')
    if not p.get('api_key') and old.get('endpoint')!=url:raise ValueError('更换请求地址时需要重新填写对应密钥')
    style=p.get('api_style',old.get('api_style','compatible'))
    from production_ai_providers import validate
    style=validate({'endpoint':url,'model':str(p['model']),'api_style':style},kind)
    basis='deepseek_peak_upper_bound' if style=='deepseek' and price['input_per_million']==2 and price['output_per_million']==8 and price.get('cached_input_per_million',.04)==.04 else 'configured_rates'
    d['providers'][kind]={'endpoint':url,'model':str(p['model']),'secret':protect(str(p['api_key'])) if p.get('api_key') else old['secret'],'prices':price,'configured':now(),'format':'compatible_json_v1','api_style':style,'pricing_basis':basis}
def public_url(url):
    parsed=urllib.parse.urlparse(url)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password:raise ValueError('只允许公开HTTPS图片地址')
    for address in socket.getaddrinfo(parsed.hostname,parsed.port or 443,type=socket.SOCK_STREAM):
        ip=ipaddress.ip_address(address[4][0])
        if not ip.is_global:raise ValueError('不从私网或本机地址下载网络图片')
    return url
class CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return super().redirect_request(req,fp,code,msg,headers,public_url(newurl))
def download_image(url,path):
    req=urllib.request.Request(public_url(url),headers={'User-Agent':'ShijingLocalCourse/1.0 (local educational media selection)'})
    with urllib.request.build_opener(CheckedRedirect()).open(req,timeout=40) as r:data=r.read(25*1024**2+1)
    if len(data)>25*1024**2:raise ValueError('图片超过25MB')
    im=Image.open(io.BytesIO(data));im.verify();picture=Image.open(io.BytesIO(data));picture.convert('RGBA' if 'A' in picture.getbands() or 'transparency' in picture.info else 'RGB').save(path,'PNG');return path
def image_search(query):
    query=str(query).strip()
    if not query or len(query)>150:raise ValueError('请填写一百五十字以内的图片主题')
    params={'action':'query','format':'json','generator':'search','gsrsearch':query+' filetype:bitmap','gsrnamespace':6,'gsrlimit':10,'prop':'imageinfo','iiprop':'url|extmetadata','iiurlwidth':640}
    req=urllib.request.Request('https://commons.wikimedia.org/w/api.php?'+urllib.parse.urlencode(params),headers={'User-Agent':'ShijingLocalCourse/1.0 (local educational media selection)'})
    with urllib.request.urlopen(req,timeout=30) as r:data=json.load(r)
    results=[]
    for page in data.get('query',{}).get('pages',{}).values():
        if not page.get('imageinfo'):continue
        info=page['imageinfo'][0];meta=info.get('extmetadata',{})
        results.append({'id':str(page['pageid']),'title':page['title'],'url':info['url'],'preview':info.get('thumburl',info['url']),'source':info.get('descriptionurl'),'license':meta.get('LicenseShortName',{}).get('value','待核对'),'attribution_html':meta.get('Artist',{}).get('value',''),'license_url':meta.get('LicenseUrl',{}).get('value','')})
    return results
def provider_signature(d,kind):
    if kind not in ('text','image'):raise ValueError('服务类型无效')
    provider=d['providers'].get(kind)
    return digest({k:v for k,v in provider.items() if k!='secret'}) if provider else None

def paid_call(service,j,d,l,work,progress):
    kind=j['options'].get('provider_kind');provider=d['providers'].get(kind)
    if not provider:raise ValueError('先在服务设置中配置'+('生图' if kind=='image' else '文字')+'接口与价格')
    prompt=str(j['options'].get('prompt','')).strip()
    if not prompt or len(prompt)>30000:raise ValueError('请填写三万字以内的文字请求；此入口不接受原视频或原音频')
    prices=provider['prices'];estimate=prices['per_image'] if kind=='image' else ((len(prompt.encode('utf-8'))+512)*prices['input_per_million']+2048*prices['output_per_million'])/1e6
    cap=validate_budget(j['options'].get('max_cost'))
    if cap is None or cap+1e-9<estimate:raise ValueError('本次额度低于按所填单价估算的上限 '+str(round(estimate,4))+' 元，请调整额度或价格配置')
    if j.get('call_id'):
        prior=next(c for c in d['calls'] if c['id']==j['call_id'])
        if prior['status'] in {'sent','unknown'}:raise ValueError('上次请求费用/结果未知，请先核对台账，未自动重复付费调用')
        if prior.get('result'):return prior['result']
    callbox={}
    expected=j['online_provider_signature'] if 'online_provider_signature' in j else provider_signature(service.store.load(d['id']),kind)
    def reserve(project):
        if expected!=provider_signature(service.store.with_online_ai(project),kind):
            raise ValueError('工作台共用 API 已更新，请重新排队')
        callbox['call']=reserve_call(project,l['id'],j['options'].get('max_cost'),kind)
    service.store.mutate(d['id'],'reserve_paid_call',reserve);call=callbox['call'];j['call_id']=call['id'];progress('online','已保留预计最高费用，发送文字请求')
    body={'model':provider['model']}
    if kind=='image':body.update(prompt=prompt,n=1,size='1536x1024')
    elif kind=='text':
        from production_ai_providers import text_body
        body=text_body(provider,[{'role':'user','content':prompt}])
    else:raise ValueError('服务类型无效')
    def settle(status,actual=None,result=None,**details):
        def change(project):
            record=next(c for c in project['calls'] if c['id']==call['id']);record.update(status=status,actual=actual,result=result,invoice_verified=False,**details)
        service.store.mutate(d['id'],'record_paid_call_'+status,change)
    settle('sent')
    try:
        request=urllib.request.Request(provider['endpoint'],data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+protect(provider['secret'],True)})
        with urllib.request.urlopen(request,timeout=180) as r:response=json.load(r)
        if kind=='text':
            text=response['choices'][0]['message']['content'];path=work/'online-text.txt';path.write_text(text,encoding='utf-8');usage=response.get('usage',{})
            from production_ai_providers import usage_cost
            actual,billing=usage_cost(provider,usage)
        else:
            item=response['data'][0];path=work/'generated-image.png'
            if item.get('b64_json'):
                raw=base64.b64decode(item['b64_json'],validate=True)
                if len(raw)>25*1024**2:raise ValueError('生图结果过大')
                im=Image.open(io.BytesIO(raw));im.verify();picture=Image.open(io.BytesIO(raw));picture.convert('RGBA' if 'A' in picture.getbands() or 'transparency' in picture.info else 'RGB').save(path,'PNG')
            else:download_image(item['url'],path)
            actual=provider['prices']['per_image'];usage=response.get('usage')
        result={'id':uid(),'kind':'ai_'+kind,'path':str(path),'created':now(),'source_model':provider['model'],'usage':usage,'call_id':call['id'],'source_raw_media_uploaded':False}
        settle('usage_recorded' if actual is not None else 'unknown',actual,result,source_model=provider['model'],usage=usage,billing=billing if kind=='text' else None);return result
    except Exception:
        settle('unknown');raise ValueError('请求未取得可核对结果，费用待核对；未自动重试，已保留额度')
