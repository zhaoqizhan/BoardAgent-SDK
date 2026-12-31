"use strict";
const $=id=>document.getElementById(id);
const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e};
const btn=(label,fn,cls)=>{const b=node("button",label,cls);b.onclick=fn;return b};
const row=(name,value)=>{let r=node("div",null,"row");r.append(node("span",name),node("strong",value||"—"));return r};
const fmt=t=>new Date(t).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false});
let token=location.hash.slice(1)||sessionStorage.getItem("access")||"", statusData, runs=[], timer, lastError;
history.replaceState(null,"","/");
function notice(message){
  $("notice").textContent=message;$("notice").hidden=false;
  clearTimeout(lastError);lastError=setTimeout(()=>$("notice").hidden=true,5000)
}
async function api(path,data,progress){
  const timeout=path==="ask"?140000:path==="providers"?25000:14000;
  const res=await fetch("/api/"+path,{method:data?"POST":"GET",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(timeout)});
  if(res.headers.get("Content-Type")?.startsWith("application/x-ndjson")){
    const reader=res.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending="";
    while(true){
      const chunk=await reader.read();
      if(chunk.done)throw Error("连接中断，未收到完整回答");
      const lines=(pending+chunk.value).split("\n");
      pending=lines.pop();
      for(const line of lines){
        const event=JSON.parse(line);
        if(event.error)throw Error(event.error);
        if(event.result)return event.result;
        if(event.delta)progress(event.delta)
      }
    }
  }
  const value=await res.json();
  if(!res.ok){if(res.status===401)signOut();throw Error(value.error||"请求失败")}
  return value
}
function signOut(){
  sessionStorage.removeItem("pendingPlan");
  clearInterval(timer);sessionStorage.removeItem("access");token="";
  document.querySelector("main").hidden=document.querySelector("nav").hidden=$("logout").hidden=true;
  $("login").hidden=false;$("online").textContent="等待连接";$("code").value="";$("modal").close()
}
$("logout").onclick=()=>{signOut();location.reload()};
$("login").onsubmit=e=>{e.preventDefault();token=$("code").value.trim();connect()};
async function connect(){
  if(!token)return signOut();
  try{
    statusData=await api("status");await refresh();setConfig(await api("providers"));
    sessionStorage.setItem("access",token);$("login").hidden=true;$("code").value="";
    document.querySelector("main").hidden=document.querySelector("nav").hidden=$("logout").hidden=false;
    paint();clearInterval(timer);timer=setInterval(poll,2100)
  }catch(err){signOut();$("err").textContent=err.message}
}
let loading=false;
async function poll(){
  if(loading||document.hidden||!token)return;
  loading=true;
  try{statusData=await api("status");paint()}catch(e){$("online").textContent="连接中断";$("tick").textContent="数据已暂停更新"}
  finally{loading=false}
}
function view(name){
  for (const id of ["home","devices","history","dev"])$(id).hidden=name!==id;
  if(name==="dev")filesList();
  if(name==="devices")ports();
  document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("selected",b.dataset.view===name));
  if(name==="history")refresh().catch(err=>notice(err.message));else draw();
  window.scrollTo(0,0)
}
document.querySelectorAll("[data-view]").forEach(b=>b.onclick=()=>view(b.dataset.view));
function draw(){
  if(!statusData||$("home").hidden)return;
  const canvas=$("chart"), w=canvas.clientWidth,h=canvas.clientHeight,d=window.devicePixelRatio||1;
  if(w<50)return;
  canvas.width=Math.round(w*d);canvas.height=Math.round(h*d);
  const ctx=canvas.getContext("2d");ctx.scale(d,d);ctx.font="11px Segoe UI, sans-serif";ctx.fillStyle="#61767c";
  let secs=Number($("period").value),samples=statusData.samples,end=samples.at(-1).time;
  const x=t=>38+(w-78)*(1+(t-end)/secs),y=n=>12+(h-40)*(1-n/100);
  for(let n=0;n<=100;n+=25){
    ctx.fillText(n+"%",0,y(n)+4);ctx.fillText(n+"°",w-33,y(n)+4);
    ctx.strokeStyle="#e0e8ea";ctx.beginPath();ctx.moveTo(38,y(n));ctx.lineTo(w-40,y(n));ctx.stroke()
  }
  ctx.textAlign="center";
  for(let i=0;i<=4;i++){let n=Math.round(i*secs/4);ctx.fillText(i?"-"+n+"s":"现在",x(end-n),h-5)}
  ["cpu","mem","temp"].forEach((key,i)=>{
    ctx.strokeStyle=ctx.fillStyle=["#089477","#5877d2","#d78728"][i];ctx.lineWidth=2;let prev;
    for(const s of samples){
      if(s.time<end-secs||s[key]==null){prev=null;continue}
      const px=x(s.time),py=y(Math.min(100,Math.max(0,s[key])));
      if(prev&&s.time-prev.time<7){ctx.beginPath();ctx.moveTo(x(prev.time),y(prev[key]));ctx.lineTo(px,py);ctx.stroke()}
      if(s.time===end){ctx.beginPath();ctx.arc(px,py,3,0,Math.PI*2);ctx.fill()}
      prev=s
    }
  })
}
let cameraTimer=null,cameraUrl="",cameraBusy=false;
async function cameraFrame(){
  if(cameraBusy)return;
  cameraBusy=true;
  const device=$("camera-device").value;
  try{
    const res=await fetch("/api/camera/snapshot?device="+encodeURIComponent(device),{headers:{Authorization:"Bearer "+token},cache:"no-store"});
    if(!res.ok){const body=await res.json().catch(()=>({}));throw Error(body.error||"摄像头取帧失败")}
    const url=URL.createObjectURL(await res.blob()),image=$("camera-image"),old=cameraUrl;
    cameraUrl=url;image.src=url;image.hidden=false;if(old)URL.revokeObjectURL(old);
    $("camera-status").textContent=device+" · 已连接";
  }catch(err){$("camera-status").textContent=err.message}
  finally{cameraBusy=false}
}
function toggleCamera(){
  const button=$("camera-toggle");
  if(cameraTimer){clearInterval(cameraTimer);cameraTimer=null;button.textContent="开始预览";$("camera-status").textContent="预览已停止";return}
  cameraFrame();cameraTimer=setInterval(cameraFrame,500);button.textContent="停止预览";
}
$("camera-toggle").onclick=toggleCamera;
$("period").onchange=draw;window.addEventListener("resize",draw);
function paint(){
  const s=statusData,x=s.inventory,v=s.samples.at(-1),root=x.filesystems["/"];
  $("online").textContent=s.regression?.running?({development:"开发中",diagnosis:"诊断中",agent:"自主执行中"}[s.regression.kind]||"回归中"):s.running?"体检中":"设备在线";
  paintJob(s.regression);
  $("alias").textContent=s.board;$("version").textContent="BoardAgent  v"+s.version;
  $("name").textContent=x.model||s.board;$("system").textContent=[x.os,"Linux "+x.kernel,x.mem_total_kib?(x.mem_total_kib/1048576).toFixed(1)+" GiB 内存":null].filter(Boolean).join("　·　");
  $("values").replaceChildren();
  for(const [label,n,unit] of [["CPU 使用率",v.cpu,"%"],["内存使用率",v.mem,"%"],["SoC 温度",v.temp,"°C"],["根分区可用",root?root.free_mib/1024:null,"GiB"]]){
    const tile=node("div",null,"stat"),bar=node("div"),line=node("i");line.style.width=Math.min(100,Math.max(0,(unit==="GiB"&&root?100*root.free_mib/root.total_mib:n)||0))+"%";
    bar.append(line);tile.append(node("p",label),node("strong",n==null?"—":n.toFixed(1)),node("small",unit),bar);$("values").append(tile)
  }
  $("tick").textContent="采样于 "+fmt(v.time*1000);draw();
  const usb=x.usb.error?"采集不完整":Object.keys(x.usb.devices).length+" 个设备";
  const eth=x.network_state.eth0==="up"?(x.network_speed_mbps.eth0||"—")+" Mb/s":x.network_state.eth0;
  const uart=Object.keys(x.uart_nodes).sort().join("、");
  $("summary").replaceChildren(row("以太网 eth0",eth),row("USB",usb),row("串口",uart),row("控制台",x.console_clues.active.join(" ")),row("RKNN 运行库",x.rknn_runtime?"已发现":"未发现"));
  const hardware=$("hardware");hardware.replaceChildren();
  for(const [title,map] of [["USB · 端口与 VID:PID",x.usb.error?{状态:x.usb.error}:x.usb.devices],["网络接口",x.network_state],["UART · 设备树",x.uart_nodes],["GPU / NPU / DMC",x.drivers],["HDMI",x.hdmi],["音频卡",x.audio_cards],["分区可用空间",Object.fromEntries(Object.entries(x.filesystems).map(([k,t])=>[k,t.free_mib+" MiB"]))]]){
    hardware.append(node("h3",title));if(!Object.keys(map).length)hardware.append(node("p","未发现"));
    Object.entries(map).forEach(([k,val])=>hardware.append(row(k,val)))
  }
  hardware.append(node("h3","设备节点"),node("p",x.selected_device_names?.join(" · ")||"未采集"))
}

const types={"health":"板级体检","scan":"硬件采集","usb-check":"USB 复测","usb-cycle":"USB 拔插","usb-stability":"USB 稳定性","uart-loop":"串口回环","ssh-echo":"网络测试"};
async function refresh(){runs=await api("runs");list()}
function list(){
  for(const [id,items] of [["recent",runs.slice(0,3)],["list",runs.filter(r=>r.kind.startsWith($("filter").value))]]){
    const el=$(id);el.replaceChildren();
    if(!items.length)el.append(node("p","暂无记录"));
    items.forEach(r=>{
      const b=btn("",async()=>{try{show(await api("runs/"+r.run_id))}catch(e){notice(e.message)}},"record");
      b.append(node("span",r.verdict||"记录","tag "+(r.verdict||"")),node("span",types[r.kind]||r.kind),node("small",fmt(r.utc)),node("span","›"));el.append(b)
    })
  }
}
$("filter").onchange=list;
function modal(title){
  $("title").textContent=title;$("detail").replaceChildren();if(!$("modal").open)$("modal").showModal();
  $("modal").scrollTop=0;return $("detail")
}
$("close").onclick=()=>$("modal").close();
function show(r){
  const el=modal(types[r.kind]||r.kind);
  el.append(node("p",fmt(r.utc)+" · "+r.run_id.slice(0,8)),node("h3",(r.verdict||"")+" "+(r.reason||"")));
  if(r.baseline){
    el.append(node("h3","对比基线 "+r.baseline.slice(0,8)));
    if(!r.changes.length)el.append(node("p","可比项无变化"));
    r.changes.forEach(([lvl,msg])=>el.append(row(lvl,msg)))
  }
  const actions=node("div",null,"buttons");
  if(r.kind==="health")actions.append(btn("以此为基线复测",()=>confirmCheck(r),"primary"));
  actions.append(btn("下载 JSON",()=>{
    const a=node("a");a.download=r.run_id+".json";a.href=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:"application/json"}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
  }));el.append(actions);
  if(r.kind==="development"){
    renderAttempts(r,el)
  }else if(r.kind==="diagnosis"||r.kind==="agent"){
    const m=r.metrics;
    el.append(row("规划方式",m.source));
    if(m.runtime)el.append(row("运行时",m.runtime));
    if(m.hardware_verdict)el.append(row("已执行项判定",m.hardware_verdict));
    if(m.skill){
      actions.prepend(btn("复用技能",async()=>{
        if(r.kind==="agent")return previewSkill(m.skill);
        try{
          const job=await api("regression",{skill:r.run_id});
          $("modal").close();paintJob(job);say("已在本地复用技能 · "+job.id.slice(0,8))
        }catch(e){el.append(node("p",e.message,"warning"))}
      },"primary"),btn("导出技能",()=>{
        const a=node("a");a.download="skill-"+r.run_id.slice(0,8)+".json";
        a.href=URL.createObjectURL(new Blob([JSON.stringify(m.skill,null,2)],{type:"application/json"}));
        a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
      }))
    }
    if(m.analysis)el.append(node("h3",r.verdict==="ANSWERED"?"模型回答":r.kind==="agent"&&!m.interpreted?"工具摘要":"模型解读"),node("p",m.analysis,"analysis"));
    if(m.development)renderAttempts({metrics:m.development,run_id:r.run_id},el);
    if(Object.keys(r.checks).length)el.append(node("h3","板端判定"));
    else if(r.kind==="agent")el.append(node("p","本次没有板端测试结果。"));
    for(const [name,[level,detail]] of Object.entries(r.checks))el.append(row((m.catalog?.[name]||name)+" · "+level,detail));
    el.append(node("h3","执行过程"));
    for(const t of m.trace)el.append(row(t.seconds+" s · "+t.title,t.detail||""));
    for(const batch of m.rounds){
      const d=node("details");
      d.append(node("summary",batch.plan.targets.map(k=>targets[k]).join("、")+" · "+batch.samples.length+" 轮原始数据"),
        node("pre",JSON.stringify(batch.samples,null,2)));el.append(d)
    }
  }else if(r.kind==="regression"){
    const m=r.metrics;
    actions.prepend(btn("再跑一次",()=>planRegression(m.plan),"primary"));
    if(r.verdict==="PASS")actions.prepend(btn("作为基线复测",()=>planRegression(m.plan,r)));
    el.append(row("比较基线",m.reference?.slice(0,8)||"本次首轮"),row("采样间隔",m.plan.interval+" 秒"));
    for(const [name,[level,detail]] of Object.entries(r.checks))el.append(row(name+" · "+level,detail));
    el.append(node("h3","逐轮证据"));
    m.samples.forEach((s,i)=>{
      const details=node("details");
      details.append(node("summary",(s.retry?"追加复测":"第 "+(i+1)+" 轮")+" · "+new Date(s.utc).toLocaleTimeString()+" · "+
        [...new Set(Object.values(s.findings).map(f=>f[0]))].join(" / ")));
      for(const [name,[level,detail]] of Object.entries(s.findings))details.append(row(name+" · "+level,detail));
      details.append(node("pre",JSON.stringify(s.values,null,2)));el.append(details)
    });
    el.append(node("small","只检查采样点，无法排除间隔内的瞬时异常。","footnote"))
  }else if(r.checks){
    el.append(node("h3",r.active?"主动抽测与系统观测":"系统观测"));
    Object.entries(r.checks).forEach(([name,[lvl,msg]])=>el.append(row(name+" · "+lvl,msg)))
  }else el.append(node("pre",JSON.stringify(r.metrics||r.inventory||r,null,2)))
}
function say(text,cls="answer"){
  const log=$("chat");log.append(node("div",text,cls));log.scrollTop=log.scrollHeight
}
function confirmCheck(baseline){
  const el=modal(baseline?"与选定体检对比":"运行体检");
  if(baseline)el.append(row("基线",fmt(baseline.utc)+" · "+baseline.run_id.slice(0,8)));
  el.append(node("p","只读体检会采集系统和外设信息。主动抽测还会执行 CPU 计算、16 MiB 内存校验及 16 MiB 临时文件读写，完成后清理文件。"));
  const bar=node("div",null,"buttons");el.append(bar);
  for(const active of [false,true])bar.append(btn(active?"执行主动抽测":"只读体检",async()=>{
    for(const b of bar.children)b.disabled=true;
    try{
      const r=await api("health",{baseline:baseline?.run_id||null,active});
      await refresh();say(r.verdict+" · "+r.reason+"。可在测试记录中查看详情。");show(r)
    }catch(e){el.append(node("p",e.message));for(const b of bar.children)b.disabled=false}
  },active?"":"primary"))
}
async function compare(){
  try{await refresh();const last=runs.find(r=>r.kind==="health");if(last)confirmCheck(last);else notice("请先运行一次体检")}catch(e){notice(e.message)}
}
$("test").onclick=()=>confirmCheck(null);$("compare").onclick=compare;
let previous=[],turns=[],discussionTurns=[],asking=false,config;
const implementationIntent=q=>!/(?:只讨论|仅讨论|暂不|不要执行|不操作|不调用工具)/i.test(q)&&(
  /^(?:好|好的|可以|行|确定)?[，,、 ]*(?:(?:现在|接下来|然后|下一步)[，,、 ]*)?(?:开始|继续|帮我|给我)?[，,、 ]*(?:实现|开发|编写|生成|落地|构建|运行)(?:一下|吧|程序|代码|工程|项目)?[。！!？? ]*$/i.test(q.trim())||
  /(?:开始任务|开始(?:开发|实现|执行|测试|构建)|生成(?:项目|工程|程序|代码)|(?:帮我|请帮我|给我)(?:实现|开发|生成|创建)|(?:进行|执行|开始)(?:自测|自动测试)|部署并测试)/i.test(q.trim())
);
$("discussion").onchange=()=>{
  const enabled=$("discussion").checked;
  $("message").placeholder=enabled?"输入方案问题或追问":"输入指令，如「检查内存」";
  $("suggest").hidden=enabled;
};
let pending=JSON.parse(sessionStorage.getItem("pendingPlan")||"null");
function rememberPlan(plan){
  pending=plan;
  if(plan)sessionStorage.setItem("pendingPlan",JSON.stringify(plan));
  else sessionStorage.removeItem("pendingPlan");
  $("plan-actions").hidden=!plan;
  $("plan-summary").textContent=plan?plan.targets.map(k=>targets[k]).join("、")+" · "+plan.count+" 轮，每 "+plan.interval+" 秒":""
}
async function ask(q){
  if(!q||asking)return;
  say(q,"question");
  let discussion=$("discussion").checked,leavingDiscussion=false;
  if(discussion&&implementationIntent(q)){
    leavingDiscussion=true;
    discussion=false;
    $("discussion").checked=false;
    $("discussion").onchange();
    turns=[...turns,...discussionTurns].slice(-3);
  }
  if(!discussion&&/^(查看)?(外设|设备列表)$/.test(q))return view("devices");
  asking=true;
  const input=$("message"),caption=$("engine");
  input.disabled=$("discussion").disabled=$("switcher").disabled=$("current").disabled=true;
  caption.textContent=discussion?"正在讨论…":"正在查询…";
  try{
    let preview=null;
    const r=await api("ask",discussion?
      {question:q,revision:config.revision,discussion,discussion_turns:discussionTurns,stream:true}:
      {question:q,previous,turns:[...turns,...discussionTurns].slice(-3),revision:config.revision,
       pending,interactive:true,stream:true,autonomous:leavingDiscussion,
       project:leavingDiscussion&&/(?:完整|工程|项目|多文件|开始任务|开始开发)/i.test(q),
       discussion_context:discussionTurns.at(-1)?.assistant||""},part=>{
        const chat=$("chat"),follow=chat.scrollHeight-chat.clientHeight-chat.scrollTop<50;
        if(!preview){
          preview=node("div","","answer");chat.append(preview);
          $("discussion").checked=true;$("discussion").onchange()
        }
        caption.textContent="生成中…";preview.textContent+=part;
        if(follow)chat.scrollTop=chat.scrollHeight
      });
    previous=r.tools.filter(t=>t!=="trend").slice(0,3);
    const turn={user:q,assistant:Array.from(r.answer).slice(0,1200).join("")};
    if(r.discussion){
      $("discussion").checked=true;$("discussion").onchange();
      discussionTurns=[...discussionTurns,turn].slice(-3)
    }else if(r.cloud)turns=[...turns,turn].slice(-3);
    caption.textContent=r.cloud?"云端回答":r.fallback?"已回退":"本地回答";
    if(r.fallback)say(r.fallback+"，本次已回退到本地。","warning");
    if(preview)preview.textContent=r.answer;else say(r.answer);
    if(r.cloud&&r.tools.length){
      const data=node("details");
      data.append(node("summary","查看本轮板端观测"),node("pre",Object.values(r.evidence).join("\n")));
      $("chat").append(data)
    }
    const trace=node("small",[r.mode,efforts[r.effort],r.tools.join(" + "),(r.elapsed_ms/1000).toFixed(2)+" s"].filter(Boolean).join(" · "),"trace");
    $("chat").append(trace);$("chat").scrollTop=$("chat").scrollHeight;
    if(r.action==="check")confirmCheck(null);
    if("pending" in r)rememberPlan(r.pending);
    if(r.job)paintJob(r.job);
    if(r.peripheral){
      $("chat").append(btn("打开外设调试",()=>view("devices"),"link"));
      $("chat").scrollTop=$("chat").scrollHeight
    }
    if(r.workspace){
      view("dev");
      $("goal").value=r.workspace+(discussionTurns.length?"\n\n已有方案上下文\n"+discussionTurns.at(-1).assistant:"");
      $("lang").value=/C\+\+/i.test(q)?"cpp":/C语言|\bC\b/i.test(q)?"c":"py";
      $("goal").focus()
    }
    if(r.report)show(await api("runs/"+r.report));
    if(r.action==="regression"){
      rememberPlan(null);
      if(r.plan.count>=2&&r.plan.count<=60&&r.plan.interval>=1&&r.plan.interval<=30)rememberPlan(r.plan);
      planRegression(r.plan,null,true)
    }
    if(r.action==="compare")await compare();
    if(r.action==="history")view("history");
  }catch(e){caption.textContent="请求未完成";say(e.message);input.value=q}
  finally{input.disabled=$("discussion").disabled=$("switcher").disabled=$("current").disabled=false;asking=false}
}
$("ask").onsubmit=e=>{e.preventDefault();ask($("message").value.trim());$("message").value=""};
$("suggest").onclick=e=>{if(e.target.tagName==="BUTTON")ask(e.target.textContent)};
const modes={local:"仅本地",hybrid:"混合",cloud:"云端优先"};
const presets={
  "DeepSeek":"https://api.deepseek.com",
  "通义千问":"https://dashscope.aliyuncs.com/compatible-mode/v1",
  "OpenAI":"https://api.openai.com/v1",
  "Claude":"https://api.anthropic.com/v1",
  "Gemini":"https://generativelanguage.googleapis.com/v1beta/openai",
  "自定义":""
};
function setConfig(data){
  if(config?.revision!==data.revision){turns=[];discussionTurns=[];previous=[];$("engine").textContent="就绪"}
  config={...config,...data};
  const active=config.profiles.find(p=>p.id===config.active);
  $("model-name").textContent=active?modelName(active.model):config.local;
  $("model-name").title=active?.model||config.local;
  $("route-mode").textContent=modes[config.mode]+(active?.protocol==="responses"?" · "+(efforts[active.effort]||"默认"):"");
  $("current").textContent=active?"选择模型 ▾":"启用云端 ▾";
}
$("switcher").onclick=async()=>{
  try{setConfig(await api("providers"));profiles()}
  catch(e){notice(e.message)}
};
$("modal").addEventListener("close",()=>$("detail").replaceChildren());
function feedback(el,text,bad=false){
  el.textContent=text;el.className=bad?"warning":"feedback";
}
async function updateProfile(data,info){
  const panel=info.parentElement;
  panel.inert=true;
  try{
    const result=await api("providers",{...data,revision:config.revision});
    if(!info.isConnected)return;
    setConfig(result);
    profiles()
  }catch(e){feedback(info,e.message,true)}
  finally{panel.inert=false}
}
function profiles(){
  const el=modal("API 与运行模式"),info=node("p");
  const local=node("div",null,"provider");
  local.append(node("strong",config.local),node("small","板端模型 · 无需联网"));
  if(config.mode==="local"){
    local.classList.add("active");local.append(node("span","当前 · 仅本地","tag PASS"))
  }else local.append(btn("切回本地",()=>updateProfile({op:"switch",mode:"local"},info)));
  const head=node("div",null,"heading cloud-head");
  head.append(node("h2","云端 API"),btn("＋ 添加配置",()=>editor(),"primary"));
  el.append(local,head,node("p","混合模式优先在板端处理简单查询，复杂问题交给云端。云端优先会将普通问答交给选中的模型。体检和对比仍需手动确认。"),info);
  if(!config.profiles.length)el.append(node("div","添加一个服务商和模型，即可启用混合模式。","empty"));
  for(const p of config.profiles){
    const card=node("div",null,"provider"),bar=node("div",null,"buttons");
    card.append(node("strong",p.name),node("small",p.model),node("small",p.base));
    if(p.base.startsWith("http://"))card.append(node("small","局域网 HTTP · 明文传输","warning"));
    if(config.active===p.id){
      card.classList.add("active");card.append(node("span","当前 · "+modes[config.mode],"tag PASS"))
      bar.append(btn("选择模型",()=>chooseModel(p),"primary"))
    }
    for(const mode of ["hybrid","cloud"]){
      if(config.active===p.id&&config.mode===mode)continue;
      bar.append(btn(mode==="hybrid"?"启用混合":modes[mode],()=>{
        if(confirm("在这台板上启用"+modes[mode]+"？\n"+p.name+" · "+p.model+"\n"+p.base+
          "\n云端会接收问题、最近 3 轮云端对话及所需的板端观测。每次提问最多请求 3 次，可能产生费用。")){
          updateProfile({op:"switch",mode,id:p.id},info)
        }
      },mode==="hybrid"?"primary":""))
    }
    bar.append(btn("编辑",()=>editor(p),"link"),btn("删除",()=>{
      if(confirm("删除配置「"+p.name+"」和保存的密钥？"))updateProfile({op:"delete",id:p.id},info)
    },"link danger"));
    card.append(bar);el.append(card)
  }
  el.append(node("small","配置由本板所有已配对设备共用。更换地址、协议、密钥或删除当前配置会切回本地。","footnote"))
}
function editor(p={}){
  const el=modal(p.id?"编辑云端 API":"添加云端 API"),info=node("p");
  const form=node("div",null,"editor");el.append(form);
  function field(title,id,items){
    const label=node("label",title);
    const input=node(items?"select":"input");input.id="provider-"+id;
    if(items)for(const [key,name] of Object.entries(items))input.add(new Option(name,key));
    else{input.autocomplete="off";input.spellcheck=false}
    if(p[id])input.value=p[id];
    label.append(input);form.append(label);return input
  }
  const preset=field("服务商预设","preset",Object.fromEntries(Object.keys(presets).map(k=>[k,k])));
  const protocol=field("接口协议","protocol",{openai:"OpenAI Chat Completions",responses:"OpenAI Responses",anthropic:"Anthropic Messages"});
  const name=field("配置名称","name"),base=field("Base URL","base");
  base.placeholder="https://api.example.com/v1";
  preset.onchange=()=>{
    name.value=preset.value==="自定义"?"":preset.value;
    base.value=presets[preset.value];protocol.value=preset.value==="Claude"?"anthropic":"openai";
    key.value=model.value="";resetEffort();
  };
  const key=field("API Key","key");key.type="password";key.autocomplete="new-password";
  base.oninput=protocol.onchange=()=>{key.value="";resetEffort()};
  key.placeholder=p.id?"留空沿用原密钥，换地址或协议需重填":"仅保存在这台开发板上";
  const model=field("模型 ID","model");
  model.placeholder="手动填写或选择模型";
  let effort=p.effort||"";
  const hint=node("small");
  function resetEffort(next=""){
    effort=next;hint.hidden=protocol.value!=="responses";
    hint.textContent="推理强度 · "+(efforts[effort]||"默认")+"　可在选择模型时调整"
  }
  model.oninput=()=>resetEffort();
  resetEffort(effort);
  const load=btn("选择模型 ▾",()=>{
    const draft=collect("models").profile;
    if(!draft.name||!draft.base||(!p.id&&!draft.key)){
      feedback(info,"请先填写配置名称、地址和密钥",true);return
    }
    const title=$("title").textContent,children=[...el.children];
    const direct=p.id===config.active&&!draft.key&&["base","name","protocol","model","effort"].every(k=>draft[k]===p[k]);
    chooseModel({...draft,id:p.id},{
      direct,
      restore:(id,level)=>{
        modal(title).append(...children);
        if(id){model.value=id;resetEffort(level);feedback(info,"已选择 "+modelName(id)+"，点击保存配置生效。")}
        load.focus()
      }
    })
  },"primary");
  const modelRow=node("div",null,"model-row");
  model.parentElement.after(modelRow);
  modelRow.append(model.parentElement,load,hint);
  if(p.id)preset.value=Object.keys(presets).find(k=>presets[k]===p.base)||"自定义";
  else preset.onchange();
  const collect=op=>({op,id:p.id,revision:config.revision,profile:{protocol:protocol.value,
    name:name.value.trim(),base:base.value.trim(),key:key.value.trim(),model:model.value.trim(),effort}});
  async function probe(op){
    el.inert=true;feedback(info,"正在连接…");
    try{
      const r=await api("providers",collect(op));
      feedback(info,"连接成功 · "+r.ms+" ms");
    }catch(e){feedback(info,e.message,true)}
    finally{el.inert=false}
  }
  const bar=node("div",null,"buttons");
  bar.append(btn("返回",profiles,"link"),btn("测试连接",()=>probe("test")),btn("保存配置",()=>updateProfile(collect("save"),info),"primary"));
  el.append(node("small","仅向可信地址提交密钥。测试连接可能计费。"+(p.id===config.active?"只改模型时保持当前运行模式。":"保存后需在列表启用。"),"footnote"),info,bar)
}
const efforts={low:"低",medium:"中",high:"高",xhigh:"超高",max:"最高"};
function modelName(id){
  return id.replace(/^gpt-(\d+(?:\.\d+)?)-(astra|sol|terra|luna)$/i,
    (_,n,family)=>n+" "+family[0].toUpperCase()+family.slice(1))
}
$("current").onclick=async()=>{
  try{
    setConfig(await api("providers"));
    const active=config.profiles.find(p=>p.id===config.active);
    if(active)chooseModel(active);else profiles()
  }catch(e){notice(e.message)}
};
async function chooseModel(profile,editorState){
  const draft=editorState&&!editorState.direct;
  const revision=config.revision;
  const el=modal("选择模型"),panel=node("div",null,"picker");
  el.append(panel);
  const info=node("small",profile.name+" · "+(draft?"编辑配置":modes[config.mode])),search=node("input");
  search.type="search";search.placeholder="搜索名称或模型 ID";search.setAttribute("aria-label","搜索模型");
  const list=node("div",null,"choices"),message=node("p");
  message.setAttribute("role","status");
  const refresh=btn("刷新列表",loadModels,"link");
  const head=node("div",null,"heading");
  head.append(info,refresh);panel.append(head,search,list);
  let selected=profile.model,effort=profile.effort||"",ids=selected?[selected]:[];
  const current=node("strong"),range=node("input"),value=node("strong");
  const levels=Object.keys(efforts);
  function showLevel(){
    current.textContent=selected?modelName(selected):"请选择模型";
    apply.disabled=!selected;
    range.value=effort?levels.indexOf(effort):2;
    range.setAttribute("aria-valuetext",efforts[effort]||"默认");
    value.textContent=efforts[effort]||"默认";
    range.classList.toggle("auto",!effort);
    for(const b of ticks.children)b.classList.toggle("chosen",b.dataset.level===effort)
  }
  const ticks=node("div",null,"ticks");
  function drawChoices(){
    list.replaceChildren();
    const q=search.value.trim().toLowerCase();
    const filtered=ids.filter(id=>(id+" "+modelName(id)).toLowerCase().includes(q));
    for(const id of filtered){
      const button=btn(modelName(id),()=>{
        if(selected!==id){
          selected=id;effort=id===profile.model?profile.effort||"":"";
          showLevel();highlight()
        }
      });
      button.dataset.id=id;button.title=id;list.append(button)
    }
    if(!filtered.length)list.append(node("small","没有匹配的模型"));
    highlight()
  }
  function highlight(){
    for(const b of list.querySelectorAll("button"))b.setAttribute("aria-pressed",b.dataset.id===selected)
  }
  async function loadModels(){
    refresh.disabled=true;refresh.textContent="读取中…";message.textContent="";
    try{
      const result=await api("providers",{op:"models",id:profile.id,revision,profile});
      ids=[...new Set([profile.model,...result.models.filter(id=>!/(^|[-/])(image|audio|realtime|embedding|tts|whisper|auto-review)(-|$)/i.test(id))].filter(Boolean))];
      ids.sort((a,b)=>b.localeCompare(a,"en",{numeric:true}));
      drawChoices();
      list.querySelector('[aria-pressed="true"]')?.scrollIntoView({block:"nearest"})
    }catch(e){feedback(message,e.message+(draft?"，可返回手动填写模型 ID。":"，仍可调整当前模型。"),true)}
    finally{refresh.disabled=false;refresh.textContent="刷新列表"}
  }
  search.oninput=drawChoices;
  const setting=node("div",null,"intensity"),top=node("div",null,"heading");
  top.append(current,value);setting.append(top);panel.append(setting);
  if(profile.protocol==="responses"){
    range.type="range";range.min=0;range.max=levels.length-1;range.step=1;range.id="effort";
    range.setAttribute("aria-label","推理强度");
    range.oninput=()=>{effort=levels[range.value];showLevel()};
    for(const k of levels){
      const b=btn(efforts[k],()=>{effort=k;showLevel()});
      b.dataset.level=k;ticks.append(b)
    }
    top.prepend(node("span","推理强度"));
    top.append(btn("恢复默认",()=>{effort="";showLevel()},"link"));
    setting.append(range,ticks);
    panel.append(node("small","默认由网关决定。高档位可能增加耗时和费用，部分模型仅支持特定档位。"))
  }else value.hidden=true;
  const actions=node("div",null,"buttons");
  const apply=btn(draft?"填入配置":"应用",async()=>{
    if(draft)return editorState.restore(selected,effort);
    panel.inert=true;
    try{
      const data=await api("providers",{op:"tune",revision,id:profile.id,model:selected,effort});
      setConfig(data);if(panel.isConnected)$("modal").close()
    }catch(e){feedback(message,e.message,true)}
    finally{panel.inert=false}
  },"primary");
  actions.append(node("small",draft?"保存配置后生效":"对本板所有设备生效"),
    btn("取消",()=>editorState?editorState.restore():$("modal").close(),"link"),apply);
  panel.append(message,actions);drawChoices();showLevel();await loadModels()
}
const targets={usb:"USB 枚举",network:"eth0 链路",cpu:"在线 CPU",disk:"分区空间",temperature:"SoC 温度"};
rememberPlan(pending);
$("review-plan").onclick=()=>planRegression(pending,null,true);
$("cancel-plan").onclick=()=>rememberPlan(null);
types.regression="自动回归";
types.diagnosis="自主诊断";
$("filter").add(new Option("自主诊断","diagnosis"));
$("filter").add(new Option("自动回归","regression"));
$("regress").onclick=()=>planRegression();
function planRegression(plan={targets:Object.keys(targets),count:5,interval:2},baseline=null,fromChat=false){
  const el=modal("自动回归计划"),form=node("form",null,"plan"),fields=node("div",null,"targets");
  el.append(form);
  form.append(node("p",baseline?"对照 "+fmt(baseline.utc)+" 的首轮采样，测试项目固定。":"首轮作为基线。仅采集状态，不做压力测试或修改系统。"),fields);
  for(const [key,title] of Object.entries(targets)){
    const label=node("label"),box=node("input");box.type="checkbox";box.value=key;
    box.checked=plan.targets.includes(key);box.disabled=!!baseline;
    label.append(box,node("span",title));fields.append(label)
  }
  const params=node("div",null,"params");form.append(params);
  function number(label,value,min,max){
    const wrap=node("label",label),input=node("input");
    Object.assign(input,{type:"number",min,max,value,required:true});
    wrap.append(input);params.append(wrap);return input
  }
  const count=number("采样轮数 · 2–60",plan.count,2,60),interval=number("间隔秒数 · 1–30",plan.interval,1,30);
  const estimate=node("p"),error=node("p",null,"warning"),bar=node("div",null,"buttons");
  const start=node("button","确认并开始","primary");
  const selection=()=>({targets:Array.from(fields.querySelectorAll(":checked"),x=>x.value),count:+count.value,interval:+interval.value});
  form.oninput=()=>{
    start.disabled=!fields.querySelector(":checked")||!form.checkValidity();
    if(fromChat)rememberPlan(start.disabled?null:selection());
    estimate.textContent=start.disabled?"请勾选项目并检查采样范围。":"预计约 "+((count.value-1)*interval.value)+" 秒。出现异常会自动追加一轮复测。"
  };
  form.append(estimate,node("small","关闭网页后板端继续执行。分区可用低于 1 GiB、温度较基线上升 10 °C 时提示复核。"),error,bar);
  bar.append(start);form.oninput();
  form.onsubmit=async e=>{
    e.preventDefault();start.disabled=true;
    const request=selection();
    try{
      const job=await api("regression",{plan:request,baseline:baseline?.run_id||null,enqueue:true});
      rememberPlan(null);
      say("已启动回归 "+job.id.slice(0,8)+" · "+request.targets.map(k=>targets[k]).join("、")+" · "+request.count+" 轮，间隔 "+request.interval+" 秒。");
      if(form.isConnected)$("modal").close();paintJob(job)
    }catch(err){error.textContent=err.message;start.disabled=false}
  }
}
let seenJob="",following="";
function paintJob(job){
  if(!job)return;
  const dev=job.kind==="development",agentJob=job.kind==="agent",diagnostic=job.kind==="diagnosis"||dev||agentJob;
  const el=$("job"),signature=[job.id,job.done,job.running,job.queued,job.stopping,job.phase,job.trace?.length].join("-");
  if(signature===seenJob)return;
  seenJob=signature;el.hidden=false;el.replaceChildren();
  $("regress").disabled=job.running;
  $("autopilot").disabled=job.running;
  $("execute").disabled=$("generate").disabled=job.running;
  $("cmake").disabled=$("demo-build").disabled=job.running;
  const text=node("div"),bar=node("div",null,"buttons");el.append(text,bar);
  if(job.queued){
    text.append(node("strong","已排队 · "+(job.kind==="development"?"开发任务":job.kind==="agent"?"Agent 任务":"测试任务")),
      node("p","当前排队位置 "+(job.position||"未知")+" · "+job.id.slice(0,8)));
    bar.append(btn("取消排队",async()=>{
      try{const cancelled=await api("queue",{cancel:job.id});say("已取消排队任务 "+cancelled.id.slice(0,8));el.hidden=true}
      catch(e){notice(e.message)}
    }));
  }else if(job.running){
    following=job.id;
    if(diagnostic){
      text.append(node("strong",(agentJob?"Agent · ":dev?"开发任务 · ":"自主诊断 · ")+(job.stopping?"正在停止":job.phase)),
        node("p",job.trace.at(-1)?.detail||"任务 "+job.id.slice(0,8)))
    }else text.append(node("strong",(job.stopping?"正在停止":"自动回归")+" · "+job.done+" / "+job.total+" 轮"+(job.retry?" · 已安排复测":"")));
    if(job.plan)text.append(node("p",job.plan.targets.map(k=>targets[k]).join("、")+" · 间隔 "+job.plan.interval+" 秒 · "+job.id.slice(0,8)));
    const meter=node("progress");if(!diagnostic){meter.max=job.total;meter.value=job.done}text.append(meter);
    bar.append(btn("停止",async()=>{
      try{await api("regression",{stop:job.id})}catch(e){notice(e.message)}
    }))
  }else{
    if(dev&&job.result&&(following===job.id||!$("dev").hidden))showDevelopment(job.result);
    if(following===job.id){
      following="";
      say(job.error||"任务 "+job.id.slice(0,8)+" · "+job.verdict+" · "+job.reason+"。请点击“查看报告”核对结果。")
      if(diagnostic&&!dev&&job.result)api("runs/"+job.result).then(r=>{
        if(r.metrics.analysis)say(r.metrics.analysis)
      }).catch(e=>notice(e.message))
    }
    text.append(node("strong",job.error||(agentJob?"Agent ":dev?"开发 ":diagnostic?"诊断 ":"回归 ")+job.verdict+" · "+job.reason));
    if(job.result)bar.append(btn("查看报告",async()=>{
      try{show(await api("runs/"+job.result))}catch(e){notice(e.message)}
    },"primary"));
    bar.append(btn("收起",()=>el.hidden=true,"link"));
    refresh().catch(e=>notice(e.message))
  }
}
types.development="开发运行";
$("filter").add(new Option("开发运行","development"));
const workspace=data=>api("workspace",data);
let opened=null,dirty=false;
function logOutput(text){
  const output=$("output");
  output.textContent=(output.textContent+"\n"+text).slice(-40000);
  output.scrollTop=output.scrollHeight
}
function putSource(file){
  if(dirty&&!confirm("放弃编辑器里尚未保存的改动？"))return;
  opened=file;
  $("filename").value=file.name;$("codebox").value=file.code;dirty=false;
  const ext=file.name.split(".").pop();
  if(["py","c","cpp"].includes(ext))$("lang").value=ext
}
async function filesList(){
  try{
    const data=await workspace({op:"list"});
    $("sources").replaceChildren(new Option("打开文件",""),...data.files.map(f=>new Option(f,f)))
  }catch(e){logOutput(e.message)}
}
$("filename").oninput=$("codebox").oninput=()=>dirty=true;
$("sources").onchange=async e=>{
  const name=e.target.value;if(!name)return;
  e.target.value="";
  try{putSource(await workspace({op:"read",name}))}catch(err){notice(err.message)}
};
$("newfile").onclick=()=>putSource({name:"main."+$("lang").value,code:""});
$("savefile").onclick=async()=>{
  const name=$("filename").value.trim(),code=$("codebox").value;
  try{
    const file=await workspace({op:"save",name,code,version:opened?.name===name?opened.version||"":""});
    if(name===$("filename").value.trim()&&code===$("codebox").value){opened=file;dirty=false}
    logOutput("已保存 "+name);await filesList()
  }catch(e){notice(e.message)}
};
async function launchDev(data){
  $("execute").disabled=$("generate").disabled=true;
  try{
    const job=await workspace({...data,revision:config.revision});
    if(!job.id){logOutput((job.output||job.error||"")+" [退出 "+job.exit+"]");return}
    logOutput("任务 "+job.id.slice(0,8)+" · "+job.phase);
    paintJob(job)
  }catch(e){logOutput(e.message);notice(e.message)}
  finally{
    if(!following)$("execute").disabled=$("generate").disabled=false
  }
}
$("execute").onclick=()=>launchDev({op:"run",name:$("filename").value.trim(),code:$("codebox").value,repair:$("repair").checked});
$("generate").onclick=()=>launchDev({op:"generate",name:"test."+$("lang").value,goal:$("goal").value.trim(),repair:$("repair").checked});
$("terminal").onsubmit=e=>{
  e.preventDefault();const line=$("command").value.trim();$("command").value="";
  logOutput("$ "+line);launchDev({op:"terminal",line})
};
$("clearlog").onclick=()=>$("output").textContent="";
function renderAttempts(r,el){
  const m=r.metrics;
  el.append(node("h3",m.saved?"已另存 "+m.saved:m.name));
  if(m.project){
    const names=Object.keys(m.project).filter(n=>!["CMakeLists.txt","board_hw.h"].includes(n));
    el.append(node("p",names.join(" · ")),btn("启动应用",async()=>{
      try{
        const app=await api("application",{run_id:r.run_id});
        el.append(node("p","应用已启动 · "+app.id.slice(0,8)+"。请在运行状态中查看输出。"));
      }catch(e){el.append(node("p",e.message))}
    },"primary"),btn("下载工程 ZIP",async()=>{
      try{
        const res=await fetch("/api/runs/"+r.run_id+"/project.zip",{headers:{Authorization:"Bearer "+token}});
        if(!res.ok)throw Error("工程下载失败");
        const a=node("a");a.href=URL.createObjectURL(await res.blob());a.download="board-"+r.run_id.slice(0,8)+".zip";a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),5000)
      }catch(e){el.append(node("p",e.message))}
    }),btn("重新选择工程文件",()=>projectDialog(names),"link"))
  }
  m.attempts.forEach((attempt,i)=>{
    const details=node("details");
    details.open=i===m.attempts.length-1;
    details.append(node("summary","第 "+(i+1)+" 次 · 退出 "+attempt.exit+" · "+attempt.seconds+" 秒"),
      node("pre",attempt.error||attempt.output||"无输出"),node("pre",attempt.code),
      m.project?node("small","CMakeLists.txt 由当前文件清单自动生成"):btn("载入编辑器",()=>{
        if($("modal").open)$("modal").close();
        view("dev");putSource({name:"draft_"+r.run_id.slice(0,8)+"_"+(i+1)+"."+m.name.split(".").pop(),code:attempt.code});
        $("codebox").focus()
      }));
    el.append(details)
  })
}
async function showDevelopment(id){
  try{
    const r=await api("runs/"+id);
    if($("dev").hidden){
      const last=r.metrics.attempts.at(-1);
      say((r.metrics.saved?"保存为 "+r.metrics.saved+"。\n":"")+
          (last?.output||last?.error||r.reason).slice(0,800))
    }
    for(const a of r.metrics.attempts)logOutput(a.output+"\n"+(a.error||"")+" [退出 "+a.exit+"]");
    logOutput(r.verdict+" · "+r.reason);
    $("attempts").replaceChildren();renderAttempts(r,$("attempts"));await filesList()
  }catch(e){logOutput(e.message)}
}
types.peripheral="外设调试";
$("filter").add(new Option("外设调试","peripheral"));
$("hw-refresh").onclick=ports;
async function ports(){
  const el=$("ports");el.replaceChildren(node("p","正在读取外设…"));
  try{
    const hw=await api("hardware");el.replaceChildren();
    function card(title,key,items,label,format,all=items){
      const box=node("div",null,"port"),line=node("div",null,"devline"),select=node("select"),info=node("p");
      box.id="port-"+key;select.setAttribute("aria-label",title);
      const offset=node("input");offset.type="number";offset.min=0;offset.value=0;offset.setAttribute("aria-label","GPIO 线偏移");
      for(const [k,v] of Object.entries(items))select.add(new Option(key==="gpio"?v.label+" · "+(v.node||k):k,k));
      const run=btn(label,async()=>{
        const data={op:key,device:select.value};
        if(key==="gpio")data.offset=Number(offset.value);
        if(key==="uart"){
          data.confirmed=confirm("在 "+select.value+" 以 115200 8N1 发送 4 帧数据。请确认独占该业务口、电平匹配且已连接 TX/RX 回环夹具。");
          if(!data.confirmed)return
        }
        run.disabled=true;
        try{const r=await api("hardware",data);show(r);await refresh()}
        catch(e){notice(e.message)}
        finally{select.onchange()}
      },"primary");
      select.onchange=()=>{
        const v=items[select.value];
        run.disabled=!v||(key==="uart"&&(!!v.blocked||!v.accessible));
        info.textContent=v?format(v):"未找到可操作的设备";
        if(key==="gpio"&&v){offset.max=v.lines-1;offset.value=0}
      };
      select.onchange();line.append(select);
      if(key==="gpio")line.append(offset);
      line.append(run);
      const details=node("details");
      details.append(node("summary",title),node("pre",JSON.stringify(all,null,2)));
      box.append(details,line,info);el.append(box)
    }
    card("GPIO · "+Object.keys(hw.gpio).length+" 个控制器","gpio",hw.gpio,"读取线信息",
      v=>v.lines+" 条线 · "+(v.readable?"按偏移查询占用和方向":"无实时读取权限，可查询已有快照"));
    card("UART · 串口回环","uart",hw.uart,"回环测试",
      v=>v.blocked||(!v.accessible?"无读写权限":(v.driver||"业务串口")+" · 需连接回环夹具"));
    card("I²C · "+Object.keys(hw.i2c.adapters).length+" 条总线 / "+Object.keys(hw.i2c.clients).length+" 个登记设备",
      "rtc",hw.i2c.rtc,"读取时钟",v=>v.name+" · "+v.date+" "+v.time,hw.i2c);
    card("SPI · 内核驱动","spi",hw.spi,"读取统计",v=>v.driver+" · 累计消息 "+(v.stats.messages||"未知")+" · 错误 "+(v.stats.errors||"未知"));
    card("CAN · 只接收","can",hw.can,"监听 2 秒",v=>(v.up?"已启用":"未启用")+" · RX "+v.stats.rx_packets+" / TX "+v.stats.tx_packets);
  }catch(e){el.replaceChildren(node("p",e.message))}
}
$("demo-build").onclick=()=>launchDev({op:"cmake",demo:true});
$("cmake").onclick=()=>projectDialog();
async function projectDialog(selected=[]){
  const el=modal("CMake 工程");
  el.append(node("p","选择已保存的源文件和头文件。构建时自动生成 CMakeLists.txt、board_hw.h 及本次 board.json 快照。"));
  try{
    const names=(await workspace({op:"list"})).files.filter(n=>/\.(c|cpp|h|hpp)$/.test(n)&&n!=="board_hw.h");
    for(const name of names){
      const item=node("label",null,"file-choice"),input=node("input");
      input.type="checkbox";input.value=name;input.checked=selected.includes(name);item.append(input,node("span",name));el.append(item)
    }
    const bar=node("div",null,"buttons"),info=node("p",null,"warning");
    bar.append(btn("构建并运行",()=>{
      const files=Array.from(el.querySelectorAll(":checked"),c=>c.value);
      if(!files.some(n=>/\.(c|cpp)$/.test(n))||files.length>16){info.textContent="需选择至少一个源文件，合计不超过 16 个文件。";return}
      $("modal").close();view("dev");launchDev({op:"cmake",files})
    },"primary"),btn("运行硬件示例",()=>{$("modal").close();view("dev");launchDev({op:"cmake",demo:true})}));
    el.append(info,bar)
  }catch(e){el.append(node("p",e.message))}
}
types.agent="Agent 自主任务";
$("filter").add(new Option("Agent 自主任务","agent"));
function option(text){
  const label=node("label"),check=node("input");check.type="checkbox";label.append(check,node("span",text));return label
}
async function startAgent(payload,info){
  const box=info.parentElement;
  box.inert=true;
  try{
    const job=await api("agent",payload);
    if(box.isConnected)$("modal").close();
    if(payload.goal)say(payload.goal,"question");
    rememberPlan(null);say("Agent 已启动 · "+job.id.slice(0,8));paintJob(job)
  }catch(e){feedback(info,e.message,true)}
  finally{box.inert=false}
}
$("autopilot").onclick=async()=>{
  const el=modal("Agent 自主任务"),panel=node("div"),info=node("p");
  el.append(panel);panel.append(node("p","描述目标，模型将从可用工具中选择并执行，最多使用 6 个工具。"));
  const goal=node("textarea",null,"agentgoal");goal.placeholder="例如，看看联网是否稳定，再核对近期内核有没有掉线记录";
  goal.maxLength=600;
  const prior=discussionTurns.at(-1)?.assistant||"";
  goal.value=$("message").value+(prior?"\n\n前面的方案\n"+prior:"");
  goal.setAttribute("aria-label","任务目标");
  const options=node("div",null,"agentopts"),code=option("允许隔离编程和自动修正"),attach=option("使用开发工作区当前编辑器的源码"),root=option("允许 root 环境准备");
  root.firstChild.checked=true;
  options.append(code,attach,root);attach.hidden=true;
  code.firstChild.onchange=()=>attach.hidden=!code.firstChild.checked;
  const bar=node("div",null,"buttons");
  panel.append(goal,options,info,bar);goal.focus();
  try{
    const [tools,active]=await Promise.all([api("tools"),api("providers")]);
    if(!panel.isConnected)return;
    setConfig(active);code.hidden=!tools.program;
    const model=active.profiles.find(p=>p.id===active.active)?.model||active.local;
    panel.insertBefore(node("small",model+" · "+(active.mode==="local"?"本地选工具，异常时补查。":"会将目标和观察结果发至云端，编程修正可能发送源码和报错，最多 8 次请求。")),info);
    bar.append(btn("只讨论",()=>{
      if(!goal.value.trim())return goal.focus();
      if(asking)return feedback(info,"上一条消息仍在处理，请稍后重试",true);
      $("modal").close();$("message").value="";
      $("discussion").checked=true;$("discussion").onchange();ask(goal.value.trim())
    }),btn("开始任务",()=>{
      if(!goal.value.trim())return goal.focus();
      const request=goal.value.trim();
      const payload={goal:request,revision:active.revision,allow_code:code.firstChild.checked,
        root:root.firstChild.checked,
        project:/(?:生成|创建|开发|实现|编写).{0,40}(?:项目|工程|系统|程序|代码)|(?:自测试|自动测试|自动修正|编译运行|开始任务)/i.test(request),
        environment:/(?:准备|配置|安装|检查|修复).{0,30}(?:环境|依赖|摄像头|模型|YOLO|RKNN)|(?:环境|依赖|摄像头|模型|YOLO|RKNN).{0,30}(?:准备|配置|安装|检查|修复)/i.test(request)};
      payload.apply=payload.environment&&payload.root;
      if(payload.allow_code){
        payload.language=$("lang").value;
        if(attach.firstChild.checked){
          payload.source=$("codebox").value;
          payload.language=$("filename").value.split(".").pop()
        }
      }
      startAgent(payload,info)
    },"primary"),btn("查看 "+Object.keys(tools).length+" 个工具",()=>$("library").click(),"link"))
  }catch(e){feedback(info,e.message,true)}
};
async function previewSkill(skill){
  const el=modal("技能预检"),info=node("p"),panel=node("div");el.append(panel);
  try{
    if(skill?.schema!==2||!Array.isArray(skill.steps)||!skill.steps.every(k=>typeof k==="string"))throw Error("请导入 v1.0 生成的技能 JSON");
    const tools=await api("tools");
    const missing=skill.steps.filter(k=>!Object.hasOwn(tools,k));
    panel.append(node("p",skill.steps.map(k=>tools[k]?.label||k).join(" → ")));
    if(missing.length)throw Error("本板缺少工具 "+missing.join("、"));
    const consent=option("我已检查源码，允许本次在隔离环境运行");
    if(skill.program)panel.append(node("pre",skill.program.source),consent);
    const bar=node("div",null,"buttons");
    bar.append(btn("本地复用",()=>{
      if(skill.program&&!consent.firstChild.checked)return feedback(info,"请先核对源码",true);
      startAgent({skill,allow_code:consent.firstChild.checked},info)
    },"primary"));
    panel.append(node("small","使用本板实时数据，不调用云端。"),bar)
  }catch(e){feedback(info,e.message,true)}
  panel.append(info)
}
$("library").onclick=async()=>{
  const el=modal("工具与技能"),panel=node("div"),info=node("p");el.append(panel);
  try{
    const tools=await api("tools");
    panel.append(node("h3","本板工具 · "+Object.keys(tools).length));
    const grid=node("div",null,"toolset");
    for(const [id,t] of Object.entries(tools)){
      const badge=node("span",t.label);badge.title=id+" · "+t.group;grid.append(badge)
    }
    const upload=node("input");upload.type="file";upload.accept=".json";upload.hidden=true;
    upload.onchange=async()=>{
      try{
        const file=upload.files[0];if(!file)return;
        if(file.size>220000)throw Error("文件过大");
        previewSkill(JSON.parse(await file.text()))
      }catch(e){feedback(info,e.message,true)}
    };
    panel.append(grid,node("h3","成功任务 · 点击复用"),upload,btn("导入技能 JSON",()=>upload.click(),"link"),info);
    const rows=(await api("runs")).filter(r=>r.kind==="agent"&&r.verdict==="PASS").slice(0,12);
    if(!rows.length)panel.append(node("p","完成自主任务后，通过的步骤会保存在这里。"));
    for(const r of rows){
      if(!panel.isConnected)return;
      const skill=(await api("runs/"+r.run_id)).metrics.skill;
      if(skill)panel.append(btn(fmt(r.utc)+"　"+skill.steps.map(k=>tools[k]?.label||k).join(" → "),()=>previewSkill(skill),"skillitem"))
    }
  }catch(e){feedback(info,e.message,true)}
}
connect();
