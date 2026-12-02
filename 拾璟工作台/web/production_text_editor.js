'use strict';
let textSelectionScene=null;
function textNodes(){return (scene()?.plan.layout?.nodes||[]).filter(n=>(n.page||0)===0)}
function selectionKey(){return [pid,lid,sid].join(':')}
function selectedTextNodes(){
 if(textSelectionScene!==selectionKey()){textSelectionScene=selectionKey();selected=null}
 return selected?.type==='node'?textNodes().filter(n=>(selected.ids||[selected.id]).includes(n.id)):[];
}
function textEditorPanel(){return `<section class="panel paragraph-tools"><h3>多段文字与排版</h3><p class="muted">Shift／Ctrl＋点击可多选。框对齐相对正文安全框；框内文字对齐用下方图标。字号可放大，字色可改。Ctrl＋Z 撤销；修改记录可点回某一步。</p><div class="actions paragraph-frame-actions" role="group" aria-label="选择"><button id="select-all-text">全选本页正文</button><button id="clear-text-selection">取消选择</button></div><div class="actions align-icon-row" role="group" aria-label="框对齐（相对安全框）"><button type="button" class="align-icon-btn" data-paragraph-align="left" title="框左侧齐" aria-label="框左侧齐"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M2 2h2v14H2zm4 2h10v2H6zm0 5h7v2H6zm0 5h10v2H6z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-paragraph-align="center" title="框水平居中" aria-label="框水平居中"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M8.5 1h1v16h-1zM4 4h10v2H4zm2 5h6v2H6zm-2 5h10v2H4z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-paragraph-align="right" title="框右侧齐" aria-label="框右侧齐"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M14 2h2v14h-2zM2 4h10v2H2zm3 5h7v2H5zm-3 5h10v2H2z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-paragraph-align="top" title="框顶部齐" aria-label="框顶部齐"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M2 2h14v2H2zm2 4h4v10H4zm6 0h4v7h-4z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-paragraph-align="middle" title="框垂直居中" aria-label="框垂直居中"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M1 8.5h16v1H1zM4 3h4v5H4zm6 2h4v3h-4zM4 11h4v4H4zm6 0h4v2h-4z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-paragraph-align="bottom" title="框底部齐" aria-label="框底部齐"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M2 14h14v2H2zM4 2h4v10H4zm6 3h4v7h-4z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-paragraph-align="distribute" title="上下等距" aria-label="上下等距"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M2 2h14v2H2zm0 12h14v2H2zM6 6h6v2H6zm0 4h6v2H6z" fill="currentColor"/></svg></button></div><div class="paragraph-picks">${textNodes().map(n=>`<label class="checkline"><input type="checkbox" data-select-paragraph="${n.id}">第${n.id+1}段 ${esc(n.text.replaceAll('\n',' ').slice(0,40))}</label>`).join('')}</div><div class="fields"><label>字号（像素）<input id="paragraph-font-size" type="number" step="1" min="18" max="120" value="40"></label><label>字间距（像素）<input id="paragraph-tracking" type="number" step="0.5" min="-2" max="20" value="0"></label><label>行距（倍）<input id="paragraph-leading" type="number" step="0.05" min="1.05" max="2.2" value="1.3"></label><label class="paragraph-color-field">文字颜色<span class="paragraph-color-row"><input id="paragraph-color" type="color" value="#153e7a" title="选色"><input id="paragraph-color-hex" type="text" maxlength="7" value="#153e7a" spellcheck="false" aria-label="文字颜色色值"></span></label></div><div class="actions text-align-actions align-icon-row" role="group" aria-label="本段文字对齐"><button type="button" class="align-icon-btn" data-text-align="left" title="文字左对齐" aria-label="文字左对齐"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M3 3h12v2H3zm0 5h8v2H3zm0 5h12v2H3z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-text-align="center" title="文字居中" aria-label="文字居中"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M3 3h12v2H3zm2 5h8v2H5zm-2 5h12v2H3z" fill="currentColor"/></svg></button><button type="button" class="align-icon-btn" data-text-align="right" title="文字右对齐" aria-label="文字右对齐"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M3 3h12v2H3zm4 5h8v2H7zm-4 5h12v2H3z" fill="currentColor"/></svg></button></div><div class="actions"><button id="save-paragraph-style" class="primary">应用到选中文字</button><button type="button" id="grow-font-size">字号＋4</button><button type="button" id="shrink-font-size">字号－4</button></div></section>`}
function selectTextIds(ids){
 textSelectionScene=selectionKey();const valid=textNodes().filter(n=>ids.includes(n.id)).map(n=>n.id);
 selected=valid.length?{type:'node',id:valid[0],ids:valid}:null;updateTextSelection();
}
function textBounds(nodes){return {x:Math.min(...nodes.map(n=>n.x)),y:Math.min(...nodes.map(n=>n.y)),w:Math.max(...nodes.map(n=>n.x+n.w))-Math.min(...nodes.map(n=>n.x)),h:Math.max(...nodes.map(n=>n.y+n.h))-Math.min(...nodes.map(n=>n.y))}}
function updateTextSelection(){
 const nodes=selectedTextNodes();document.querySelectorAll('.body-item').forEach(g=>g.classList.toggle('selected',nodes.some(n=>n.id===+g.dataset.bodyId)));
 document.querySelectorAll('[data-select-paragraph]').forEach(input=>input.checked=nodes.some(n=>n.id===+input.dataset.selectParagraph));
 if(!nodes.length)return;
 const n=nodes[0],b=nodes.length>1?textBounds(nodes):n;
 $('object-label').textContent=nodes.length>1?`已选择 ${nodes.length} 段正文 · 可一起移动或对齐`:`当前：第${n.id+1}段正文 · 字号 ${n.font_size}`;
 for(const k of ['x','y','w','h'])$('object-'+k).value=Math.round(b[k]*100)/100;
 $('object-w').disabled=nodes.length>1;$('object-h').disabled=true;
 $('object-text').disabled=nodes.length>1;$('object-text').value=nodes.length===1?n.text:'';
 $('object-time').disabled=nodes.length>1;$('object-time').value=nodes.length===1?(scene().plan.reveal_timing?.items.find(i=>i.point_id===n.id)?.reveal_at??''):'';
 if($('paragraph-tracking')){$('paragraph-tracking').value=n.letter_spacing||0;$('paragraph-leading').value=n.line_height||scene().plan.layout.line_height;if($('paragraph-font-size'))$('paragraph-font-size').value=n.font_size||scene().plan.layout.font_size;const color=(n.color||'#153e7a');if($('paragraph-color')){$('paragraph-color').value=/^#[0-9a-fA-F]{6}$/.test(color)?color:'#153e7a';if($('paragraph-color-hex'))$('paragraph-color-hex').value=/^#[0-9a-fA-F]{6}$/.test(color)?color:'#153e7a'}document.querySelectorAll('[data-text-align]').forEach(b=>b.setAttribute('aria-pressed',(n.text_align||'left')===b.dataset.textAlign?'true':'false'))}
}
function selectEditorObject(type,id){
 if(type==='node'){selectTextIds([id]);return}
 selected={type,id};textSelectionScene=selectionKey();const n=scene().plan.layout.image;if(!n)return;
 $('object-label').textContent='当前：配图';for(const k of ['x','y','w','h']){$('object-'+k).value=n[k];$('object-'+k).disabled=false}
 $('object-text').value=scene().plan.formula?.text||'';$('object-text').disabled=!scene().plan.formula;$('object-time').value='';$('object-time').disabled=true;
 document.querySelectorAll('.body-item.selected').forEach(g=>g.classList.remove('selected'));
 document.querySelectorAll('[data-select-paragraph]').forEach(input=>input.checked=false);
}
function saveEditorObject(){
 const nodes=selectedTextNodes();
 if(nodes.length>1){const b=textBounds(nodes);return act('edit',{scene_id:sid,patch:{group:{ids:nodes.map(n=>n.id),operation:'move',dx:+$('object-x').value-b.x,dy:+$('object-y').value-b.y}},expected_revision:project().revision})}
 if(!selected)return toast('先在画面上选择对象');let patch;
 if(selected.type==='image'){patch={image:Object.fromEntries(['x','y','w','h'].map(k=>[k,+$('object-'+k).value]))};if(scene().plan.formula)patch.formula=$('object-text').value}
 else{patch={node:{id:selected.id,x:+$('object-x').value,y:+$('object-y').value,w:+$('object-w').value},text:{id:selected.id,value:$('object-text').value}};if($('object-time').value!=='')patch.point_time={id:selected.id,time:+$('object-time').value}}
 return act('edit',{scene_id:sid,patch,expected_revision:project().revision});
}
function wireParagraphEditor(){
 if(!$('design-canvas'))return;selectedTextNodes();updateTextSelection();
 $('select-all-text').onclick=()=>selectTextIds(textNodes().map(n=>n.id));
 $('clear-text-selection').onclick=()=>{selectTextIds([]);$('object-label').textContent='尚未选择正文'};
 document.querySelectorAll('[data-select-paragraph]').forEach(input=>input.onchange=()=>{const ids=selectedTextNodes().map(n=>n.id),id=+input.dataset.selectParagraph;selectTextIds(input.checked?[...ids,id]:ids.filter(i=>i!==id))});
 document.querySelectorAll('[data-paragraph-align]').forEach(button=>button.onclick=()=>{const ids=selectedTextNodes().map(n=>n.id);const op=button.dataset.paragraphAlign;if(!ids.length)return toast('请先选择文字');if(op==='distribute'&&ids.length<2)return toast('上下等距请至少选择两段文字');act('edit',{scene_id:sid,patch:{group:{ids,operation:op}},expected_revision:project().revision})});
 function normalizeHexColor(value){const v=String(value||'').trim();if(/^#[0-9a-fA-F]{6}$/.test(v))return v;if(/^[0-9a-fA-F]{6}$/.test(v))return '#'+v;return null}
function applyTextStyle(extra={}){const ids=selectedTextNodes().map(n=>n.id);if(!ids.length)return toast('请先选择要调整的文字');const colorOnly=extra.color!=null&&extra.font_size==null&&extra.font_size_delta==null&&extra.text_align==null;const style={ids,...extra};if(!colorOnly){style.letter_spacing=+$('paragraph-tracking').value;style.line_height=+$('paragraph-leading').value;if($('paragraph-font-size')&&extra.font_size==null&&extra.font_size_delta==null)style.font_size=+$('paragraph-font-size').value;if(extra.color==null&&extra.font_size_delta==null&&extra.text_align==null&&$('paragraph-color-hex')){const color=normalizeHexColor($('paragraph-color-hex').value)||normalizeHexColor($('paragraph-color')?.value);if(color)style.color=color;else if($('paragraph-color-hex').value.trim())return toast('文字颜色请用六位色值，如 #224319')}}return act('edit',{scene_id:sid,patch:{text_style:style},expected_revision:project().revision})}
 $('save-paragraph-style').onclick=()=>applyTextStyle();
 document.querySelectorAll('[data-text-align]').forEach(button=>button.onclick=()=>applyTextStyle({text_align:button.dataset.textAlign}));
 if($('grow-font-size'))$('grow-font-size').onclick=()=>applyTextStyle({font_size_delta:4});
 if($('shrink-font-size'))$('shrink-font-size').onclick=()=>applyTextStyle({font_size_delta:-4});
 if($('paragraph-color')&&$('paragraph-color-hex')){
  $('paragraph-color').oninput=()=>{$('paragraph-color-hex').value=$('paragraph-color').value};
  $('paragraph-color').onchange=()=>applyTextStyle({color:$('paragraph-color').value});
  $('paragraph-color-hex').onchange=()=>{const color=normalizeHexColor($('paragraph-color-hex').value);if(!color)return toast('文字颜色请用六位色值，如 #224319');$('paragraph-color').value=color;$('paragraph-color-hex').value=color;applyTextStyle({color})};
 }
}
function wireTextCanvas(){
 const canvas=$('design-canvas');if(!canvas)return;
 canvas.ondblclick=e=>{const g=e.target.closest('[data-body-id]'),title=e.target.closest('[data-element="title"]');if(g||title)inlineText(g?+g.dataset.bodyId:null,title);else if(e.target.closest('[data-element="figure"]')&&scene().plan.formula)inlineText(null,null,true)};
 canvas.onpointerdown=e=>{
  if(e.button!==0||e.target.closest('.inline-text'))return;if(scene().locked)return toast('画面已锁定，请先解锁');
  const g=e.target.closest('[data-body-id]'),im=e.target.closest('[data-element="figure"]');if(!g&&!im){selectTextIds([]);return}
  const id=g?+g.dataset.bodyId:null;
  if(g&&(e.shiftKey||e.ctrlKey||e.metaKey)){const ids=selectedTextNodes().map(n=>n.id);selectTextIds(ids.includes(id)?ids.filter(i=>i!==id):[...ids,id]);e.preventDefault();return}
  if(g){if(!selectedTextNodes().some(n=>n.id===id))selectTextIds([id])}else selectEditorObject('image',null);
  const nodes=g?selectedTextNodes():[scene().plan.layout.image],b=g?textBounds(nodes):nodes[0];
  drag={type:g?'nodes':'image',ids:nodes.map(n=>n.id),elements:g?nodes.map(n=>canvas.querySelector(`[data-body-id="${n.id}"]`)):[im],x:e.clientX,y:e.clientY,bounds:b,scale:1920/canvas.clientWidth};
  (g||im).setPointerCapture(e.pointerId);e.preventDefault();
 };
 canvas.onpointermove=e=>{if(!drag)return;const dx=(e.clientX-drag.x)*drag.scale,dy=(e.clientY-drag.y)*drag.scale;for(const el of drag.elements)el.setAttribute('transform',`translate(${dx},${dy})`);$('object-x').value=Math.round(drag.bounds.x+dx);$('object-y').value=Math.round(drag.bounds.y+dy)};
 canvas.onpointerup=e=>{if(!drag)return;const move=drag;drag=null;const dx=(e.clientX-move.x)*move.scale,dy=(e.clientY-move.y)*move.scale;if(Math.abs(dx)+Math.abs(dy)<2){for(const el of move.elements)el.removeAttribute('transform');return}
  act('edit',{scene_id:sid,patch:move.type==='image'?{image:{x:move.bounds.x+dx,y:move.bounds.y+dy}}:{group:{ids:move.ids,operation:'move',dx,dy}},expected_revision:project().revision});
 };
 canvas.onpointercancel=()=>{if(drag)for(const el of drag.elements)el.removeAttribute('transform');drag=null};
}
