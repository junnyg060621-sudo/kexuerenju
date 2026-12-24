const $=s=>document.querySelector(s),stage=$('#stage'),modal=$('#modal');
const icons={
home:'M3 10l9-7 9 7v11h-6v-7H9v7H3Z',
ban:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M6 6l12 12',
clock:'M20 14a8 8 0 1 1-16 0 8 8 0 1 1 16 0M10 2h4m-2 4V2m6 6 2-2m-8 8 3-4',
grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
history:'M3 5v5h5M3 10a9 9 0 1 1 1 7m8-10v6l4 2',
keys:'M2 5h20v14H2zM6 9h.5m3.5 0h.5m3.5 0h.5m3.5 0h.5M6 12h.5m3.5 0h.5m3.5 0h.5m3.5 0h.5M8 15h8',
settings:'M10 2h4l1 3 3 1 2 0 2 4-2 2v2l1 2-2 4-3-1-2 3h-4l-1-3-3-1-2 0-2-4 2-2v-2L3 8l2-4 3 1zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
play:'M6 4l13 8-13 8z',right:'M9 5l7 7-7 7',plus:'M5 12h14M12 5v14',up:'M6 15l6-6 6 6',down:'M6 9l6 6 6-6',close:'M6 6l12 12M6 18L18 6',
scroll:'M6 4h14q2 0 2 4h-5M6 4q-3 0-3 4v10q0 3 3 3h11q-3 0-3-4H3M17 21q2 0 2-4V8q0-4 2-4M7 9h8m-8 4h6',
edit:'M4 16L17 3l4 4L8 20l-5 1zM14 6l4 4',stop:'M5 5h14v14H5Z',check:'M4 12l5 5L20 6',eye:'M2 12Q12-4 22 12Q12 28 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0'
};
function icon(n){return '<i><svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icons[n]+'"/></svg></i>'}
document.querySelectorAll('[data-i]').forEach(el=>el.outerHTML=icon(el.dataset.i));
const names=['首页','自动 Ban','计时浮窗','忍者图鉴','对局记录','偏好设置','关于科学忍具'];
$('#nav').innerHTML=['home','ban','clock','grid','history'].map((n,i)=>'<button data-go="'+i+'" title="'+names[i]+'">'+icon(n)+'<span>'+names[i]+'</span></button>').join('');
const esc=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const defaults=()=>({plans:[{name:'日常段位',ids:[...initial]}],index:0,timer:true,beep:true,beepSeconds:3,scroll:true,official:true,size:43,opacity:96,color:'#79eaac',xy:[[8,16],[79,16]]});
let prefs=defaults(),page=0,filter='',rank='',countEnd=0,toastId,dragIndex;
const desktop=typeof client!=='undefined';
const storeKey='kexue-ninju-ui-preview-v1';
if(desktop)prefs=data.prefs;else try{const obj=JSON.parse(localStorage.getItem(storeKey));if(obj?.plans?.[obj.index]&&obj.plans.every(p=>p.ids.every(id=>Object.hasOwn(ninjas,id))))prefs=obj}catch{}
function save(){if(desktop)return cmd('save',JSON.stringify(prefs));try{localStorage.setItem(storeKey,JSON.stringify(prefs))}catch{}}
function notify(msg){const el=$('#toast');el.textContent=msg;el.style.display='block';clearTimeout(toastId);toastId=setTimeout(()=>el.style.display='none',2400)}
const current=()=>prefs.plans[prefs.index], ids=()=>current().ids;
const art=()=>$('#art').innerHTML;
function shortName(id){return ({'S-QQ90557':'卡卡西·带土','S-006':'鸣人·自来也','S-007':'鸣人·佐助'})[id]||ninjas[id].name}
function label(id){return ninjas[id].name+' · '+ninjas[id].form}
function avatar(id,num){if(!id)return '<span class="avatar empty">'+icon('plus')+'</span>';const n=ninjas[id];return '<span class="avatar '+n.rank+'">' + (n.icon?'<img draggable="false" alt="" src="data:image/png;base64,'+n.icon+'">':'<b>'+esc(n.name.slice(0,2))+'</b>') + (num?'<span class="num">'+num+'</span>':'')+'<u>'+n.rank+'</u></span>'}
function heading(title,extra=''){return '<div class="heading"><h2>'+title+'</h2>'+extra+'</div>'}
function link(p,title){return '<button data-go="'+p+'">'+title+icon('right')+'</button>'}
function toggle(key,title,sub='',img=''){return '<div class="switchrow">'+(img?icon(img):'')+'<div class="spacer"><b>'+title+'</b>'+(sub?'<small>'+sub+'</small>':'')+'</div><button class="switch" role="switch" aria-label="'+title+'" aria-checked="'+prefs[key]+'" data-switch="'+key+'"></button></div>'}
function slots(){return '<div class="slots">'+Array.from({length:5},(_,i)=>{let id=ids()[i],n=ninjas[id];return '<button class="slot" data-go="1" title="'+(id?esc(label(id)):'添加忍者')+'">'+avatar(id,i+1)+'<strong>'+esc(n?shortName(id):'添加')+'</strong><small>'+esc(n?.form||'第 '+(i+1)+' 位')+'</small></button>'}).join('')+'</div>'}
function planSelect(){return '<select class="planselect" id="plans" aria-label="预选方案">'+prefs.plans.map((p,i)=>'<option value="'+i+'" '+(i===prefs.index?'selected':'')+'>'+esc(p.name)+'</option>').join('')+'</select>'}
function recordList(limit){return records.slice(0,limit).map((r,i)=>'<button class="record" data-record="'+i+'"><span class="time">'+esc(r.time)+'</span><span class="pile">'+r.targets.map(id=>avatar(id)).join('')+'</span><span class="info">'+['','','上忍','暗部','影级','超影'][r.count]+' · '+r.count+' 个 Ban 位</span><span class="'+(r.confirmed?'badge':'tag')+'">'+(r.confirmed?'已锁定':'未锁定')+'　'+r.selected.length+'/'+r.targets.length+'</span><span class="muted">'+r.duration+' 秒</span>'+icon('right')+'</button>').join('')||'<p class="emptytext">暂无历史记录</p>'}
function quickGuide(){
 return (desktop&&Object.values(ninjas).some(n=>!n.icon)?'<div class="quick-guide"><div><b>首次使用</b>自动 Ban 需同步官网头像，约 190 张，仅保存在本机。计时可离线使用。</div></div>':'')+'<div class="quick-guide" role="note" aria-label="使用教程">'+
 '<div><b>模拟器设置</b>请将 MuMu 模拟器的分辨率设为 <strong>1600 × 900</strong>。</div>'+
 '<div><b>移动浮窗</b>对局中按住 <kbd>Ctrl</kbd>，用鼠标左键拖动浮窗，松开鼠标即可保存位置。</div></div>'
}
function home(){
 const count=ids().length
 const message=count<1?'至少预选 1 名忍者':count===5?'已覆盖所有段位':'按本局名额自动选取'
 return '<section><div class="hero">'+art()+'<h2>赛前预选</h2><p>已预选 '+count+' 名忍者　·　'+message+'</p><div class="row"><button class="primary" data-go="1">'+icon('edit')+'编辑预选</button></div></div>'+quickGuide()+
'<div class="split"><div class="panel">'+heading('Ban 优先级<span class="tag">'+ids().length+' / 5</span>','<small>从左到右，优先级递减</small>')+slots()+'</div>'+
'<div class="panel">'+heading('浮窗与识别',link(2,'调整浮窗'))+toggle('timer','替身倒计时','','clock')+toggle('scroll','秘卷显示','','scroll')+(desktop?'<button data-native="sync" class="secondary">同步官网头像</button>':'')+'</div></div>'+
'<div class="panel">'+heading('最近对局',link(4,'全部记录'))+recordList(2)+'</div></section>'}
function gallery(){return '<div class="col"><div class="tools"><input id="search" type="search" autocomplete="off" placeholder="搜索忍者、形态、别名　 Ctrl + F" aria-label="搜索忍者" value="'+esc(filter)+'"><div class="seg">'+['','S','A'].map(r=>'<button class="'+(rank===r?'on':'')+'" data-rank="'+r+'">'+(r||'全部')+'</button>').join('')+'</div><small id="total"></small></div><div class="grid" id="grid"></div></div>'}
function drawGrid(){let box=$('#grid');if(!box)return;let items=Object.entries(ninjas).filter(([id,n])=>(!rank||rank===n.rank)&&filter.trim().toLowerCase().split(/\s+/).every(q=>[n.name,n.form,shortName(id),...n.aliases,id].join(' ').toLowerCase().includes(q)));$('#total').textContent=items.length+' 名';
box.innerHTML=items.map(([id,n])=>{let p=ids().indexOf(id)+1;return '<button class="tile '+(p?'active':'')+'" data-person="'+id+'" title="'+esc(label(id))+'">'+avatar(id,p)+'<strong>'+esc(shortName(id))+'</strong><small>'+esc(n.form)+'</small></button>'}).join('')||'<div class="emptytext">未找到忍者，试试角色名或形态。</div>'}
function editor(){return '<section class="editor">'+gallery()+'<div class="panel col">'+heading('优先级<span class="tag">'+ids().length+' / 5</span>','<button data-act="new">'+icon('plus')+'新方案</button>')+'<div class="row" style="margin-top:12px">'+planSelect()+'<button title="编辑方案" data-act="rename">'+icon('edit')+'</button></div>'+
'<div class="list">'+ids().map((id,i)=>'<div class="row pick" draggable="true" data-order="'+i+'"><em>'+(i+1)+'</em>'+avatar(id)+'<div class="info"><b>'+esc(ninjas[id].name)+'</b><small>'+esc(ninjas[id].form)+'</small></div><div class="stack">'+['up','down'].map((a,j)=>'<button title="'+(j?'下移':'上移')+'" data-move="'+i+','+(i+(j?1:-1))+'" '+((j?i===ids().length-1:!i)?'disabled':'')+'>'+icon(a)+'</button>').join('')+'</div><button title="移除" data-remove="'+id+'">'+icon('close')+'</button></div>').join('')+(!ids().length?'<p class="emptytext">点击头像加入名单。</p>':'')+'</div><div class="asidefoot"><p>拖动调整顺序。按优先级禁用，名额有余时保留游戏原选。</p><button class="primary" data-go="0">'+icon('check')+'完成编辑</button></div></div></section>'}
function soundSettings(){
 if(!desktop)return ''
 const options=Array.from({length:15},(_,i)=>'<option value="'+(i+1)+'"'+(prefs.beepSeconds===i+1?' selected':'')+'>剩余 '+(i+1)+' 秒</option>').join('')
 return '<div class="panel row sound-settings">'+toggle('beep','倒计时提示音','双方独立提醒，带问号的倒计时保持静音。')+
  '<label class="row">提醒时间<select id="beepSeconds"'+(prefs.beep?'':' disabled')+'>'+options+'</select></label>'+
  '<button class="secondary" data-act="previewBeep"'+(prefs.beep?'':' disabled')+'>试听</button></div>'
}
function overlay(){return '<section><div class="preview">'+art()+prefs.xy.map(([x,y],i)=>'<div class="counter" data-side="'+i+'" style="left:'+x+'%;top:'+y+'%;font-size:'+prefs.size+'px;color:'+prefs.color+';opacity:'+prefs.opacity/100+'">'+(prefs.timer?'<span>'+(i?8:15)+'</span>':'')+(prefs.scroll?icon('scroll'):'')+'</div>').join('')+'<span class="previewhint">在预览区直接拖动数字即可调整位置</span></div>'+soundSettings()+quickGuide()+'<div class="split"><div class="panel">'+heading('浮窗外观','<button data-act="resetpos">恢复位置</button>')+[['size','字号',24,64],['opacity','不透明度',25,100]].map(([k,name,min,max])=>'<div class="switchrow slider"><span>'+name+'</span><input aria-label="'+name+'" type="range" min="'+min+'" max="'+max+'" value="'+prefs[k]+'" data-style="'+k+'"><em id="'+k+'">'+prefs[k]+'</em></div>').join('')+'<div class="switchrow">数字颜色<input type="color" aria-label="数字颜色" data-style="color" value="'+prefs.color+'"></div></div><div class="panel">'+heading('显示内容')+toggle('timer','替身倒计时')+toggle('scroll','秘卷图标')+'<button style="margin-top:18px" class="secondary" data-act="countdown">'+(countEnd?'停止预览':'预览 15 秒倒计时')+'</button></div></div></section>'}
function shortcuts(){return [...(desktop?[['停止自动 Ban（全局）','F8']]:[]),['显示或隐藏倒计时','F9'],['搜索忍者','Ctrl + F'],['关闭弹窗','Esc']].map(([a,k])=>'<div class="switchrow">'+a+'<kbd>'+k+'</kbd></div>').join('')}
function settings(){if(desktop)return desktopSettings();return '<section><div class="split"><div class="panel">'+heading('预览偏好')+toggle('official','仅用官网头像','展示选项，不会改变实际游戏识别。')+toggle('timer','显示倒计时')+toggle('scroll','显示秘卷')+'</div><div class="panel">'+heading('快捷键')+shortcuts()+'</div></div><div class="panel">'+heading('本地数据','<button data-act="reset">重置预览</button>')+'<p>此原型仅在当前浏览器保存方案与偏好，不连接 MuMu，不注册全局热键。历史对局为只读快照。</p></div></section>'}
function render(){const scroll=$('#grid')?.scrollTop||0;$('#title').textContent=names[page];document.querySelectorAll('aside [data-go]').forEach(b=>b.classList.toggle('on',+b.dataset.go===page));
stage.innerHTML=[home,editor,overlay,()=>'<section style="height:100%;grid-template-rows:minmax(0,1fr)">'+gallery()+'</section>',()=>'<section><div class="panel">'+heading('最近 '+records.length+' 局','<small>本地报告 · 最多 100 局</small>')+recordList(records.length)+'</div></section>',settings,()=>aboutPage()][page]();drawGrid();if($('#grid'))$('#grid').scrollTop=scroll;tick();if(desktop)updateLive()}
function go(n){page=n;rank=filter='';stage.scrollTop=0;render();if($('#grid'))$('#grid').scrollTop=0}
function popup(title,body){modal.innerHTML=heading(esc(title),'<button aria-label="关闭" data-act="close">'+icon('close')+'</button>')+body;modal.showModal()}
function change(id){;let n=ids().indexOf(id);if(n!==-1)ids().splice(n,1);else if(ids().length<5)ids().push(id);else return popup('选择要替换的忍者',ids().map((v,i)=>'<button style="width:100%;justify-content:start" data-replace="'+i+','+id+'">'+(i+1)+'　'+esc(label(v))+'</button>').join(''));save();render()}
function move(i,j){if(j<0||j>=ids().length)return;ids().splice(j,0,...ids().splice(i,1));save();render()}
function tick(){
 if(!countEnd)return
 const val=Math.max(0,Math.ceil((countEnd-Date.now())/1000))
 document.querySelectorAll('.counter span').forEach((s,i)=>s.textContent=Math.max(0,val-i*7))
 if(!val){countEnd=0;const button=$('[data-act="countdown"]');if(button)button.textContent='预览 15 秒倒计时'}
}
setInterval(tick,150)
function action(a){
 if(a==='previewBeep')return cmd('previewBeep')
 if(a==='close')return modal.close()
 if(a==='keys')return popup('快捷键',shortcuts()+'<p>除全局键外，需在客户端窗口使用。</p>'+quickGuide())
 if(a==='reset')return popup('重置预览？','<p>将移除自建方案并恢复原始预选，不影响正式客户端。</p><button class="primary" data-act="restore">重置</button>')
 if(a==='restore'){prefs=defaults();countEnd=0;modal.close()}
 if(a==='resetpos'){prefs.xy=defaults().xy;if(desktop)cmd('resetpos')}
 if(a==='countdown'){prefs.timer=true;countEnd=countEnd?0:Date.now()+15000}
 if(a==='new'||a==='rename'){
 
 popup(a==='new'?'新建方案':'编辑方案','<form><input required id="planname" maxlength="16" placeholder="输入方案名称" value="'+(a==='new'?'':esc(current().name))+'"><div class="row">'+(a==='rename'&&prefs.plans.length>1?'<button type="button" data-act="removeplan">删除方案</button>':'')+'<button class="primary">保存</button></div></form>')
 $('#planname').focus();$('form').onsubmit=e=>{e.preventDefault();let name=$('#planname').value.trim();if(!name)return;if(a==='new'){prefs.index=prefs.plans.push({name,ids:[]})-1}else current().name=name;modal.close();save();render()};return}
 if(a==='removeplan')return popup('删除方案？','<p>'+esc(current().name)+'</p><button class="primary" data-act="deleted">确认删除</button>')
 if(a==='deleted'){prefs.plans.splice(prefs.index,1);prefs.index=0;modal.close()}
 save();render()
}
document.onclick=e=>{let el=e.target.closest('button');if(!el)return;let d=el.dataset
 if(d.go!=null)return go(+d.go)
 if(d.act)return action(d.act)
 if(d.switch){prefs[d.switch]=!prefs[d.switch];save();render();return}
 if(d.rank!=null){rank=d.rank;render();$('#grid').scrollTop=0;return}
 if(d.record!=null){let r=records[d.record];return popup('对局详情', '<p>'+esc(r.time)+'　·　'+r.duration+' 秒　·　'+(r.confirmed?'已锁定':'未锁定')+'</p>'+r.targets.map(id=>'<div class="row">'+avatar(id)+'<div class="spacer">'+esc(label(id))+'</div>'+(r.selected.includes(id)?'<span class="badge">已选中</span>':'<span class="tag">未选中</span>')+'</div>').join(''))}
 if(d.person){if(page===1)return change(d.person);let n=ninjas[d.person];return popup(n.name,'<div class="row">'+avatar(d.person)+'<div>'+esc(n.form)+'<small>'+esc(n.rank+' 忍 · '+d.person)+'</small></div></div><p>别名　'+esc(n.aliases.join('、')||'暂无')+'</p>'+(desktop?'<button data-native="name" data-id="'+d.person+'">'+(n.verified?'编辑资料':'核对名称与形态')+'</button>':'')+'<button class="primary" data-remove="'+d.person+'">'+(ids().includes(d.person)?'移出名单':'加入预选')+'</button>')}
 if(d.remove){modal.close();return change(d.remove)}
 if(d.move)return move(...d.move.split(',').map(Number))
 if(d.replace){let [i,id]=d.replace.split(',');ids()[i]=id;modal.close();save();render()}
}
stage.oninput=e=>{let el=e.target;if(el.id==='search'){filter=el.value;drawGrid();$('#grid').scrollTop=0}
 let k=el.dataset.style;if(!k)return;prefs[k]=k==='color'?el.value:+el.value;if(k!=='color')$('#'+k).textContent=el.value;
 document.querySelectorAll('.counter').forEach(c=>{c.style.fontSize=prefs.size+'px';c.style.opacity=prefs.opacity/100;c.style.color=prefs.color});save()}
stage.onchange=e=>{if(e.target.id==='beepSeconds'){prefs.beepSeconds=Number(e.target.value);save();return}if(e.target.id==='plans'){prefs.index=+e.target.value;save();render()}}
stage.ondragstart=e=>{let el=e.target.closest('.pick');if(!el)return e.preventDefault();dragIndex=+el.dataset.order;e.dataTransfer.setData('text/plain',String(dragIndex))}
stage.ondragover=e=>{if(dragIndex==null)return;e.preventDefault();let el=e.target.closest('.pick');document.querySelectorAll('.pick').forEach(p=>p.classList.toggle('dragover',p===el))}
stage.ondrop=e=>{e.preventDefault();let el=e.target.closest('.pick');if(el&&dragIndex!=null)move(dragIndex,+el.dataset.order);dragIndex=null}
stage.ondragend=()=>{dragIndex=null;document.querySelectorAll('.dragover').forEach(p=>p.classList.remove('dragover'))}
stage.onpointerdown=e=>{const el=e.target.closest('.counter');if(!el)return;el.setPointerCapture(e.pointerId);const r=el.parentElement.getBoundingClientRect(),o=el.getBoundingClientRect()
 el.onpointermove=m=>{let x=100*Math.min(r.width-o.width,Math.max(0,m.clientX-e.clientX+o.left-r.left))/r.width,y=100*Math.min(r.height-o.height,Math.max(0,m.clientY-e.clientY+o.top-r.top))/r.height;el.style.left=x+'%';el.style.top=y+'%';prefs.xy[el.dataset.side]=[x,y]}
 el.onlostpointercapture=()=>{el.onpointermove=null;save()}}
document.onkeydown=e=>{if(e.repeat)return;if(modal.open)return
 if(e.ctrlKey&&e.key.toLowerCase()==='f'){e.preventDefault();if(!$('#search'))go(1);$('#search').select()}
 if(e.key==='F9'){e.preventDefault();prefs.timer=!prefs.timer;save();render();notify(prefs.timer?'已显示倒计时':'已隐藏倒计时')}}
if(!desktop)render()
