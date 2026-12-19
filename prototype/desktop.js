document.title='科学忍具 · v1.0 Beta5'
$('.version').outerHTML='<button class="version" data-go="6" aria-label="关于科学忍具" title="关于科学忍具与更新记录"><span>关于科学忍具</span><em>β5</em></button>'
$('.status').outerHTML='<div id="live" style="min-width:0;text-align:right"><b id="connection"></b><small id="reason" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:42vw"></small></div><button class="primary" id="arm" disabled>正在连接</button>'
$('.brand svg').outerHTML='<img width="40" height="40" alt="" src="data:image/png;base64,'+data.logo+'">'
let live={}
const cmd=(a,d='')=>client.command(a,d,error=>{
 if(error){notify(error);if(a==='save')client.load(raw=>{prefs=JSON.parse(raw).prefs;render()})}
})
function desktopSettings(){
 return '<section><div class="split"><div class="panel">'+heading('识别与显示')+toggle('timer','显示倒计时')+toggle('scroll','显示秘卷')+'</div><div class="panel">'+heading('快捷键')+shortcuts()+'</div></div>'+
 '<div class="panel">'+heading('本地数据','<button data-native="folder">打开数据目录</button>')+'<p>自动 Ban 只保存文字报告。只有手动采集或保存画面时才会写入录像或截图。手动同步时访问官网。切出 MuMu 暂停操作，切回后继续。</p><div class="row" style="margin-top:16px;flex-wrap:wrap"><button class="secondary" data-native="manage">搜索入口与数据管理</button><button data-native="updates">检查更新</button><button data-native="sync">同步官网头像</button><button data-native="record">采集完整 Ban 过程</button><button data-native="frame">保存画面</button></div><small id="capture"></small></div></section>'
}
function updateLive(){
 const b=$('#arm'),s=live
 $('#connection').textContent=(s.connected?'已收到 MuMu 画面':'等待 MuMu 画面')+(s.count?'　已选 '+s.selected+' / '+s.count:'')
 const reason=$('#reason')
 reason.title=reason.textContent=(s.active&&s.deferred?'新预选下局生效 · ':'')+((!s.active||!s.count?s.error:'')||s.status||'正在连接')
 b.textContent='自动 Ban'
 b.setAttribute('role','switch')
 b.setAttribute('aria-checked',String(!!s.active))
 b.title=s.active?'全局 F8 停止':s.error||'仅操作前台 MuMu，按 F8 停止'
 b.disabled=!s.active&&!!s.error
 b.onclick=()=>cmd(s.active?'stop':'start')
 for(const el of document.querySelectorAll('[data-native]')){
  const act=el.dataset.native
  el.disabled=!['folder','notices'].includes(act)&&(s.active||s.sync)
  if(act==='record')el.textContent=s.recording?'结束采集':'采集完整 Ban 过程'
  if(act==='sync')el.textContent=s.sync?'同步中…':'同步官网头像'
 }
 if($('#capture'))$('#capture').textContent=s.capture||''
}
document.addEventListener('click',e=>{
 const el=e.target.closest('button')
 if(!el)return
 if(el.dataset.native){
  if(el.dataset.native==='name')modal.close()
  cmd(el.dataset.native,el.dataset.id||'')
 }
 if(live.active&&el.matches('[data-switch="official"]')){
  e.stopImmediatePropagation();notify('请先停止自动 Ban 再修改识别模式')
 }
},true)
client.status.connect(raw=>{live=JSON.parse(raw);updateLive()})
client.message.connect(notify)
client.roster.connect(raw=>{ninjas=JSON.parse(raw);render()})
client.reports.connect(raw=>{records=JSON.parse(raw);if(page===0||page===4)render()})
render()
cmd('ready')

function aboutPage(){
 const status=data.onlineUpdates?'启动时可检查 GitHub 正式版本':'开源测试版 · 暂未开放在线更新'
 return `<section class="about">
 <div class="panel identity">
   <img width="86" height="86" src="data:image/png;base64,${data.logo}" alt="">
   <div class="spacer"><h2>科学忍具</h2><p>v${esc(data.version)}　 /　Windows x64　 /　MuMu</p></div>
   <div class="update"><button class="secondary" data-native="updates">检查更新</button><p>${status}</p></div>
 </div>
 <div class="split">
 <div class="panel"><h2>更新记录</h2>
 <h3>Beta 5 <small>当前版本</small></h3><p>公开包不含游戏头像和截图。首次使用自动 Ban 请先同步官网头像。识别参数已经调整，请留意误判。</p><h3>Beta 4</h3><p>统一程序、任务栏和安装包图标。新增关于页面，升级时保留个人设置并清理已核实的旧程序文件。</p>
 <h3>Beta 3</h3><p>支持 Windows 搜索、安装和卸载。新增本地数据管理，修复首次运行时查克拉采样位置不准的问题。</p>
 <h3>Beta 2</h3><p>按优先级预选忍者，自动读取 Ban 名额。支持替身计时、秘卷提示和官网忍者同步。</p>
 </div>
 <div class="panel"><h2>使用须知</h2>
 <h3>自动操作与账号风险</h3><p>自动 Ban 会在前台移动鼠标、选择并锁定忍者。按 <kbd>F8</kbd> 可全局停止。识别可能出错，无法保证在 13 秒内完成。</p>
 <h3>隐私与本地数据</h3><p>识别时读取 MuMu 画面，默认不录像、不保存诊断截图。手动同步会访问腾讯官网。</p>
 <h3>免责声明</h3><p>本工具为非官方项目，与游戏及模拟器厂商无隶属关系。请先核对游戏规则，自动操作可能影响账号安全。</p>
 </div></div>
 <div class="row"><button class="secondary" data-native="notices">查看开源许可</button><button data-go="5">前往偏好设置</button></div></section>`
}
