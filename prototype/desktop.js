document.title='科学忍具 · v1.0.6'
$('.version').outerHTML='<button class="version" data-go="6" aria-label="关于科学忍具" title="关于科学忍具与更新记录"><span>关于科学忍具</span><em>1.0</em></button>'
$('.status').outerHTML='<div id="live" style="min-width:0;text-align:right"><b id="connection"></b><small id="reason" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:42vw"></small></div><button class="primary" id="arm" disabled>正在连接</button>'
$('.brand svg').outerHTML='<img width="40" height="40" alt="" src="data:image/png;base64,'+data.logo+'">'
let transfer=[], live={},newTag=data.availableUpdate||''
function markUpdate(tag){
 newTag=tag
 const button=$('.version')
 button.classList.toggle('has-update',!!tag)
 button.querySelector('span').textContent=tag?'有新版本':'关于科学忍具'
 button.title=tag?'检测到新版本 '+tag+'，点击查看':'关于科学忍具与更新记录'
 button.setAttribute('aria-label',button.title)
 if(page===6)render()
}
function paintTransfer(){
 const el=$('.update')
 if(!el)return
 const [n,total]=transfer
 el.querySelector('.choice').hidden=!!transfer.length
 el.querySelector('.transfer').hidden=!transfer.length
 if(!transfer.length)return
 const cancel=el.querySelector('[data-native="cancelUpdate"]')
 cancel.disabled=n<0
 cancel.textContent=n<0?'正在取消…':'取消下载'
 if(n<0)return
 el.querySelector('progress').value=n/total
 el.querySelector('small').textContent=Math.floor(100*n/total)+'% · '+(n/1e6).toFixed(1)+' / '+(total/1e6).toFixed(1)+' MB'
}
client.transfer.connect(raw=>{transfer=JSON.parse(raw);paintTransfer()})
client.updateStatus.connect(markUpdate)
markUpdate(newTag)
const cmd=(a,d='')=>client.command(a,d,error=>{
 if(error){notify(error);if(a==='save')client.load(raw=>{prefs=JSON.parse(raw).prefs;render()})}
})
function desktopSettings(){
 return '<section><div class="split"><div class="panel">'+heading('识别与显示')+toggle('timer','显示倒计时')+toggle('scroll','显示秘卷')+'</div><div class="panel">'+heading('快捷键')+shortcuts()+'</div></div>'+
 '<div class="panel">'+heading('本地数据','<button data-native="folder">打开数据目录</button>')+'<p>自动 Ban 只保存文字报告。只有手动采集或保存画面时才会写入录像或截图。手动同步时访问官网。切出 MuMu 暂停操作，切回后继续。</p><div class="row" style="margin-top:16px;flex-wrap:wrap"><button class="secondary" data-native="manage">搜索入口与数据管理</button><button data-native="updates">检查更新</button><button data-native="sync">同步官网头像</button><button data-native="record">采集完整 Ban 过程</button><button data-native="frame">保存画面</button></div><small id="capture"></small></div></section>'
}
function updateLive(){
 const b=$('#arm'),s=live
 $('#connection').textContent=(s.connected?'已收到 MuMu 画面':'等待 MuMu 画面')+(s.goal?'　预选命中 '+s.selected+' / '+s.goal+' · 本局 '+s.count+' 位':'')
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
  if(act==="cancelUpdate")continue
  el.disabled=!['folder','notices'].includes(act)&&(s.active||s.sync)
  if(act==='record')el.textContent=s.recording?'结束采集':'采集完整 Ban 过程'
  if(act==='sync')el.textContent=s.sync?'同步中…':'同步官网头像'
 }
 paintTransfer()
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
 const status=newTag?'检测到新版本 '+esc(newTag):'仅提示正式版更新'
 return `<section class="about">
 <div class="panel identity">
   <img width="86" height="86" src="data:image/png;base64,${data.logo}" alt="">
   <div class="spacer"><h2>科学忍具</h2><p>v${esc(data.version)}　 /　Windows x64　 /　MuMu</p></div>
   <div class="update"><div class="choice">${newTag?'<button class="secondary" data-native="downloadUpdate">下载更新</button>':'<button class="secondary" data-native="updates">检查更新</button>'}<p>${status}</p></div><div class="transfer" hidden><progress max="1" value="0" aria-label="下载进度"></progress><small></small><button data-native="cancelUpdate">取消下载</button></div></div>
 </div>
 <div class="split">
 <div class="panel"><h2>更新记录</h2>
 <h3>v1.0.6 <small>当前版本</small></h3><p>计时浮窗新增提示音开关和试听，支持选择剩余 1–15 秒时提醒。默认 3 秒，带问号的倒计时保持静音。</p><h3>v1.0.5</h3><p>改用完整离线安装包，首次启动无需下载运行依赖。改进自动 Ban 取消旧选择时的定位与点击节奏，优化漂泊浪客带土的头像识别和远距离翻页。</p><h3>v1.0.4</h3><p>永恒万花筒佐助新增问号计时，通过本机系统播放音效辅助确认，不保存或上传音频。照美冥满能量显示绿色 0，支持零豆主动替身和受击特殊替身。过滤四豆奥义，按携带方修正仙人模式秘卷冷却。</p><h3>v1.0.3</h3><p>首次打开时提醒记替身功能的适用范围。</p><h3>v1.0.2</h3><p>超影 5 位改用内置识别，无需另装 OCR。仅通过模拟测试，实战请留意名额并及时接管。</p><h3>v1.0.1</h3><p>预选 1 人即可开启自动 Ban。名额有余时保留游戏原选，不再跳过整局。</p><h3>v1.0.0</h3><p>统一使用安装版。启动时检查更新，有新版时左下角显示绿点，点击后可自行下载。</p><h3>Beta 5</h3><p>公开包不含游戏头像和截图。首次使用自动 Ban 请先同步官网头像。识别参数已经调整，请留意误判。</p><h3>Beta 4</h3><p>统一程序、任务栏和安装包图标。新增关于页面，升级时保留个人设置并清理已核实的旧程序文件。</p>
 <h3>Beta 3</h3><p>支持 Windows 搜索、安装和卸载。新增本地数据管理，修复首次运行时查克拉采样位置不准的问题。</p>
 <h3>Beta 2</h3><p>按优先级预选忍者，自动读取 Ban 名额。支持替身计时、秘卷提示和官网忍者同步。</p>
 </div>
 <div class="panel"><h2>使用须知</h2>
 <h3>自动操作与账号风险</h3><p>自动 Ban 会在前台移动鼠标、选择并锁定忍者。按 <kbd>F8</kbd> 可全局停止。识别可能出错，无法保证在 13 秒内完成。</p>
 <h3>隐私与本地数据</h3><p>识别时读取 MuMu 画面，默认不录像、不保存诊断截图。手动同步会访问腾讯官网，检查更新会访问 GitHub。</p>
 <h3>免责声明</h3><p><strong>记替身功能仅供好友切磋使用。</strong></p><p><strong>自动 Ban 仍可能漏 Ban，请在倒计时结束前核对，必要时手动补选。</strong>本工具为非官方项目，与游戏及模拟器厂商无隶属关系。请先核对游戏规则，自动操作可能影响账号安全。</p>
 </div></div>
 <div class="row"><button class="secondary" data-native="notices">查看开源许可</button><button data-go="5">前往偏好设置</button></div></section>`
}
