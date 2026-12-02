"""Vendor-specific text contracts. Public presets contain no credentials."""
import copy,math,urllib.parse

PRESETS={
    'deepseek':{'label':'DeepSeek Flash','api_style':'deepseek','model':'deepseek-flash','endpoint':'https://api.deepseek.com/chat/completions','input_per_million':2,'cached_input_per_million':0.04,'output_per_million':8,'pricing_basis':'deepseek_peak_upper_bound','price_checked':'2026-11-04','price_source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/','key_url':'https://platform.deepseek.com/api_keys'},
    'bailian':{'label':'千问 Plus','api_style':'bailian','model':'qwen3.7-plus','endpoint':'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions','input_per_million':2,'output_per_million':8,'pricing_basis':'configured_rates','price_checked':'2026-11-04','price_source':'https://help.aliyun.com/zh/model-studio/qwen3-7-plus','key_url':'https://help.aliyun.com/zh/model-studio/get-api-key'}
}

def presets():return copy.deepcopy(PRESETS)

def style(provider):
    value=provider.get('api_style','compatible');url=urllib.parse.urlparse(provider.get('endpoint',''))
    if value=='compatible' and url.hostname=='api.deepseek.com' and provider.get('model')=='deepseek-flash':return 'deepseek'
    return value

def validate(provider,kind='text'):
    value=style(provider);url=urllib.parse.urlparse(provider.get('endpoint',''))
    if value not in {'compatible','bailian','deepseek'}:raise ValueError('接口格式无效')
    if value=='deepseek':
        if kind!='text' or url.scheme!='https' or url.hostname!='api.deepseek.com' or url.port not in (None,443) or url.path not in {'/chat/completions','/v1/chat/completions'} or url.query or url.fragment or url.username or url.password:raise ValueError('DeepSeek预设需要官方HTTPS Chat完整地址，不支持生图或其他地址')
        if provider.get('model')!='deepseek-flash':raise ValueError('当前DeepSeek专用适配请选择 deepseek-flash')
    if value=='bailian' and (not (url.hostname=='dashscope.aliyuncs.com' or (url.hostname or '').endswith('.cn-beijing.maas.aliyuncs.com')) or url.path!='/compatible-mode/v1/chat/completions'):raise ValueError('百炼预设仅支持北京地域官方Chat接口，请检查请求地址')
    return value

VISION_IMAGE_TOKENS=1024  # official DeepSeek upper bound after resize; never estimate from base64 bytes

def text_excerpt(content):
    if isinstance(content,str):return content
    if isinstance(content,list):
        return ''.join(part.get('text','') for part in content if isinstance(part,dict) and part.get('type')=='text')
    return ''

def vision_user_content(text,images):
    parts=[{'type':'text','text':text}]
    for image in images:
        parts.append({'type':'image_url','image_url':{'url':image['url'],'detail':image.get('detail','original')}})
    return parts

def vision_input_tokens(messages,image_count):
    text=''.join(text_excerpt(m.get('content')) for m in messages)
    return len(text.encode('utf-8'))+1024+image_count*VISION_IMAGE_TOKENS

def text_body(provider,messages,max_tokens=2048,structured=False):
    value=validate(provider);messages=copy.deepcopy(messages)
    if structured and not any('json' in text_excerpt(m.get('content')).lower() for m in messages):
        first=messages[0];note='\n只返回JSON对象，例如 {"ready":true}。'
        if isinstance(first.get('content'),list):
            if first['content'] and first['content'][0].get('type')=='text':first['content'][0]['text']+=note
            else:first['content']=[{'type':'text','text':note.lstrip()}]+list(first.get('content') or [])
        else:first['content']=str(first.get('content') or '')+note
    body={'model':provider['model'],'messages':messages,'max_tokens':max_tokens,'stream':False}
    if value=='bailian':body['enable_thinking']=False
    if value=='deepseek':body['thinking']={'type':'disabled'}
    if structured and value in {'bailian','deepseek'}:body['response_format']={'type':'json_object'}
    return body

def usage_cost(provider,usage):
    """Configured CNY rates; never infer holiday discounts or a USD conversion."""
    if not isinstance(usage,dict) or any(type(usage.get(k)) is not int or usage[k]<0 for k in ('prompt_tokens','completion_tokens')):return None,{'basis':'missing_usage','currency':'CNY'}
    prices=provider['prices'];total=usage['prompt_tokens'];hit=usage.get('prompt_cache_hit_tokens');miss=usage.get('prompt_cache_miss_tokens')
    if hit is None and isinstance(usage.get('prompt_tokens_details'),dict):hit=usage['prompt_tokens_details'].get('cached_tokens')
    valid=type(hit) is int and 0<=hit<=total
    if valid and miss is not None:valid=type(miss) is int and miss>=0 and hit+miss==total
    cached=prices.get('cached_input_per_million')
    discounted=valid and type(cached) in (int,float) and math.isfinite(cached) and 0<=cached<=prices['input_per_million']
    hit=hit if discounted else 0;miss=total-hit;cached=cached if discounted else prices['input_per_million']
    actual=(hit*cached+miss*prices['input_per_million']+usage['completion_tokens']*prices['output_per_million'])/1e6
    return actual,{'basis':provider.get('pricing_basis','configured_rates'),'currency':'CNY','cached_tokens_used':hit,'uncached_tokens_used':miss,'rates':copy.deepcopy(prices),'cache_discount_applied':discounted,'invoice_verified':False}

def http_error_message(status):
    return {400:'接口拒绝了请求格式，请检查模型与接口设置',401:'API密钥验证失败，请在本机检查或重新保存密钥',402:'服务账户余额不足，请在服务商控制台核对余额',403:'服务账户没有访问权限，请核对开通状态',404:'请求地址或模型不存在，请核对服务配置',422:'请求参数不被模型支持，请核对模型配置',429:'服务商限流，请稍后手动继续；没有自动重复请求',500:'服务商内部错误，已有结果保留',503:'服务商暂时繁忙，已有结果保留'}.get(status,'接口返回错误，请核对服务状态')
