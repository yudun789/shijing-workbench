"""Native editable text via After Effects Motion Graphics templates for Premiere."""
import json,os,shutil,subprocess,time,zipfile,tempfile
from pathlib import Path
from html import escape
from core import ROOT
from production_media import run,probe
from production_store import uid,now,current_design_signature
from decision_service import write_json

AE_OPTIONS=[Path('D:/adobe/2023 AE/Adobe After Effects 2023/Support Files/AfterFX.exe'),Path('C:/Program Files/Adobe/Adobe After Effects 2026/Support Files/AfterFX.exe')]
SCRIPT=r'''
var data=__DATA__;
function finish(text){var f=new File(data.result);f.encoding='UTF-8';f.open('w');f.write(text);f.close();}
function footage(path){return app.project.importFile(new ImportOptions(new File(path)));}
function image(comp,path,box){var f=footage(path),l=comp.layers.add(f);var scale=Math.min(box.w/f.width,box.h/f.height)*100;l.transform.scale.setValue([scale,scale]);l.transform.position.setValue([box.x+box.w/2,box.y+box.h/2]);return l;}
var controlCount=0;
function addText(comp,text,box,size,weight,label,color,at,center){
 var layer=comp.layers.addText(text);layer.name=label;
 var source=layer.property('ADBE Text Properties').property('ADBE Text Document'),td=source.value;
 td.font=box.font||data.font;
 td.fontSize=size;td.fillColor=color||s.bodyColor;td.applyFill=true;td.applyStroke=false;td.autoLeading=false;td.leading=size*(box.leading||s.leading);
 td.justification=center?ParagraphJustification.CENTER_JUSTIFY:ParagraphJustification.LEFT_JUSTIFY;source.setValue(td);
 var r=layer.sourceRectAtTime(0,false),px=box.x-r.left,py=box.y-r.top;
 if(center)px=box.x+box.w/2;
 layer.transform.position.setValue([px,py]);layer.inPoint=Math.max(0,at||0);
 if(source.canAddToMotionGraphicsTemplate(comp)){source.addToMotionGraphicsTemplateAs(comp,label);controlCount++;}
 var fx=layer.property('ADBE Effect Parade').addProperty('ADBE Slider Control');fx.name='X';fx.property(1).setValue(px);fx.property(1).addToMotionGraphicsTemplateAs(comp,label+' X');
 var fy=layer.property('ADBE Effect Parade').addProperty('ADBE Slider Control');fy.name='Y';fy.property(1).setValue(py);fy.property(1).addToMotionGraphicsTemplateAs(comp,label+' Y');
 layer.transform.position.expression='[effect("X")(1),effect("Y")(1)]';return layer;
}
try{
 if(app.project && app.project.numItems>0)throw new Error('AE含已有工程，未开始或覆盖');
 if(!app.project)throw new Error('AE未提供空白工程');
 app.beginSuppressDialogs();
 try{app.project.gpuAccelType=GpuAccelType.SOFTWARE;}catch(softwareUnavailable){}
 var comps=[],master=app.project.items.addComp('Shijing_Course',1920,1080,1,data.duration,30);
 var raw=footage(data.rough),base=master.layers.add(raw);base.startTime=0;
 for(var i=0;i<data.scenes.length;i++){
  var s=data.scenes[i],c=app.project.items.addComp('scene_'+s.id,1920,1080,1,s.duration,30);c.motionGraphicsTemplateName='Shijing_'+s.id;
  if(s.mode==='full')image(c,data.full,{x:0,y:0,w:1920,h:1080});
  else if(s.mode==='side')image(c,data.side,s.sideBox);
  if(s.image)image(c,s.figure,s.image);
  if(s.mode!=='presenter'){
   var t=s.titleBox;
   var title=addText(c,s.title,t,t.size,t.weight,s.id+' 标题',t.fill,0,t.align==='center');
   if(t.back){
    var shape=c.layers.addShape();shape.name='标题底形';
    var group=shape.property('ADBE Root Vectors Group').addProperty('ADBE Vector Group'),contents=group.property('ADBE Vectors Group');
    var rect=contents.addProperty('ADBE Vector Shape - Rect');rect.property('ADBE Vector Rect Size').setValue([t.w,t.h]);rect.property('ADBE Vector Rect Roundness').setValue(t.radius||0);
    contents.addProperty('ADBE Vector Graphic - Fill').property('ADBE Vector Fill Color').setValue(t.back);
    shape.transform.position.setValue([t.x+t.w/2,t.y+t.h/2]);shape.moveAfter(title);
   }
  }
  for(var n=0;n<s.nodes.length;n++){
   var node=s.nodes[n],at=node.at||0;
   if(node.parts){for(var k=0;k<node.parts.length;k++){var p=node.parts[k];addText(c,p.lines.join('\r'),{x:node.x+p.x,y:node.y+p.y,w:p.w},p.font_size,p.weight||550,s.id+' 正文'+(n+1)+'-'+(k+1),null,at,false);}}
   else addText(c,node.lines.join('\r'),node,node.font_size||s.body_size,550,s.id+' 正文'+(n+1),null,at,node.text_align==='center');
   if(node.marker==='number')addText(c,String(n+1),{x:node.x-44,y:node.y,w:44},node.font_size||s.body_size,550,s.id+' 序号'+(n+1),s.bodyColor,at,false);
   if(node.marker==='dot'){
    var dot=c.layers.addShape(),g=dot.property('ADBE Root Vectors Group').addProperty('ADBE Vector Group'),cs=g.property('ADBE Vectors Group'),circle=cs.addProperty('ADBE Vector Shape - Ellipse');circle.property('ADBE Vector Ellipse Size').setValue([10,10]);
    var f=cs.addProperty('ADBE Vector Graphic - Fill');f.property('ADBE Vector Fill Color').setValue(s.bodyColor);dot.transform.position.setValue([node.x-24,node.y+29]);dot.inPoint=at;
   }
  }
  var overlay=master.layers.add(c);overlay.startTime=s.start;comps.push(c);
 }
 app.project.save(new File(data.aep));
 var ok=0;
 for(var j=0;j<comps.length;j++){
  var expected=new File(data.folder+'/'+comps[j].motionGraphicsTemplateName+'.mogrt');
  if(comps[j].exportAsMotionGraphicsTemplate(true,data.folder)){
   for(var wait=0;wait<300&&!expected.exists;wait++){$.sleep(100);}
   if(expected.exists)ok++;else throw new Error('AE返回成功但未写出模板 '+expected.fsName);
  }
 }
 app.project.save(new File(data.aep));
 finish('{"ok":true,"templates":'+ok+',"text_controls":'+controlCount+',"ae_version":"'+app.version+'"}');
 app.endSuppressDialogs(false);if(app.project.file && app.project.file.fsName===new File(data.aep).fsName)app.quit();
}catch(e){finish('{"ok":false,"error":"'+String(e).replace(/["\\\r\n]/g,' ')+'"}');try{app.endSuppressDialogs(false);}catch(ignore){}}
'''
def export_pr(service,d,l,work,progress):
    from production_render import prepare_pages
    ae=next((p for p in AE_OPTIONS if p.is_file()),None)
    if not ae:raise ValueError('本机未找到After Effects，原生PR文字模板需要AE生成；可先使用本地可编辑工程')
    # Never direct a generation script into an already-open user's AE project.
    check=subprocess.check_output(['powershell.exe','-NoProfile','-Command',"@(Get-Process AfterFX -ErrorAction SilentlyContinue).Count"],text=True).strip()
    if int(check or '0'):raise ValueError('AE当前正在运行。请先保存并关闭现有AE工程，再排队生成PR文字模板；未触碰现有工程')
    prepare_pages(service,d,l,work);assets=work/'assets';templates=work/'MOGRT';templates.mkdir(exist_ok=True)
    from course_fonts import body_font,assigned_fonts,postscript_font
    from production_visual_profile import title_geometry,side_box,profile
    font=body_font(d)
    title_font=(assigned_fonts(d).get('title') or {}).get('path') or font
    def rgb(color):
        return [int(color[i:i+2],16)/255 for i in (1,3,5)]
    scenes=[]
    for s in l['scenes']:
        p=s['plan'];scene=p['scene'];timing={i['point_id']:i['reveal_at'] for i in p.get('reveal_timing',{}).get('items',[])}
        nodes=[{**n,'at':timing.get(n['id'],0)} for n in p['layout']['nodes']]
        title=title_geometry(p)
        title.update(font=postscript_font(title_font),fill=rgb(title.get('color') or '#000000'),
                     back=rgb(title['background']) if title.get('background') else None)
        body=(profile(d).get('body_regions',{}).get(p['mode'],{}) or {}).get('color') or '#000000'
        scenes.append({'id':s['id'],'titleBox':title,'sideBox':dict(zip(('x','y','w','h'),side_box(p))),
                       'leading':p['layout']['line_height'],'bodyColor':rgb(body),'mode':p['mode'],'title':scene['title'],'title_size':p.get('title_font_size'),
                       'body_size':p['layout']['font_size'],'start':scene['start'],'duration':scene['end']-scene['start'],
                       'image':p['layout'].get('image'),'figure':str(assets/(s['id']+'-figure.png')) if p['layout'].get('image') else None,'nodes':nodes})
    staging=Path(tempfile.mkdtemp(prefix='shijing-mogrt-'))
    config={'font':postscript_font(font),'scenes':scenes,'duration':l['duration'],'rough':l['composition']['path'],'full':str(assets/'full.png'),'side':str(assets/'side.png'),
            'aep':str(work/'Shijing_Editable.aep'),'folder':staging.as_posix(),'result':str(work/'ae-result.json')}
    script=work/'build-native-text.jsx';script.write_text(SCRIPT.replace('__DATA__',json.dumps(config,ensure_ascii=True)),encoding='utf-8-sig')
    progress('premiere_templates','使用已安装的AE生成原生文字与位置控件')
    # Startup was observed idle above. The script only creates its own new project and files.
    executable=ae.with_suffix('.com') if ae.with_suffix('.com').is_file() else ae
    log=(work/'ae-console.log').open('wb')
    process=subprocess.Popen([str(executable),'-noui','-r',str(script)],stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    write_json(work/'ae-process.json',{'pid':process.pid,'executable':str(executable),'owned_test_project':config['aep']})
    for i in range(1200):
        if Path(config['result']).exists():break
        if process.poll() is not None:
            log.close();raise ValueError('AE已退出但未返回结果，请查看本任务ae-console.log')
        time.sleep(1)
        if i%10==0:progress('premiere_templates','AE正在生成可编辑模板，原始项目保留')
    else:raise ValueError('AE没有返回结果。请查看软件是否存在启动/授权提示；未替用户操作登录或权限')
    result=json.loads(Path(config['result']).read_text(encoding='utf-8-sig'))
    if not result.get('ok') and process.poll() is None:process.terminate()
    log.close()
    if not result.get('ok') or result['templates']!=len(scenes):raise ValueError('原生文字模板生成未完成：'+str(result))
    for file in staging.glob('*.mogrt'):shutil.copy2(file,templates/file.name)
    files=list(templates.glob('*.mogrt'))
    if len(files)!=len(scenes):raise ValueError('模板数量与分镜不符')
    manifest={'format':'shijing-premiere-native-text-v1','scenes':[{'id':s['id'],'start':s['start'],'duration':s['duration'],'template':'MOGRT/Shijing_'+s['id']+'.mogrt'} for s in scenes],
              'design_signature':current_design_signature(l),'ae_result':result,'premiere_actual_import_verified':False,'native_editable_text_controls':result['text_controls'],'fonts':'工具/PR文字工程字体'}
    write_json(work/'PR工程说明.json',manifest)
    (work/'PR使用说明.txt').write_text('本包含原生文字MOGRT与AE可编辑源工程。将MOGRT导入Premiere Pro的图形模板，按PR工程说明中的起止位置放到课程视频上方。正文和位置控件可在PR中独立编辑；不是压平文字视频。请先安装随附OFL授权字体。本机实际导入验证状态以交付检查为准。',encoding='utf-8')
    fonts=work/'fonts';fonts.mkdir(exist_ok=True)
    for file in (ROOT/'工具/PR文字工程字体').glob('*.ttf'):shutil.copy2(file,fonts/file.name)
    shutil.copy2(ROOT/'工具/PR文字工程字体/OFL.txt',fonts/'OFL.txt')
    archive=work/'premiere-native-text.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_STORED) as z:
        for path in [*templates.glob('*.mogrt'),Path(config['aep']),work/'PR工程说明.json',work/'PR使用说明.txt',*fonts.iterdir()]:z.write(path,path.relative_to(work).as_posix())
    return {'id':uid(),'kind':'premiere_editable','path':str(archive),'created':now(),'design_signature':current_design_signature(l),'native_text_template_generated':True,'native_PR_text_actual_import_verified':False,'aep':config['aep'],'templates':len(files)}
