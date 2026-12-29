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
async function api(path,data){
  const res=await fetch("/api/"+path,{method:data?"POST":"GET",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(14000)});
  const value=await res.json();
  if(!res.ok){if(res.status===401)signOut();throw Error(value.error||"请求失败")}
  return value
}
function signOut(){
  clearInterval(timer);sessionStorage.removeItem("access");token="";
  document.querySelector("main").hidden=document.querySelector("nav").hidden=$("logout").hidden=true;
  $("login").hidden=false;$("online").textContent="等待连接";$("code").value="";$("modal").close()
}
$("logout").onclick=()=>{signOut();location.reload()};
$("login").onsubmit=e=>{e.preventDefault();token=$("code").value.trim();connect()};
async function connect(){
  if(!token)return signOut();
  try{
    statusData=await api("status");await refresh();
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
  for (const id of ["home","devices","history"])$(id).hidden=name!==id;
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
$("period").onchange=draw;window.addEventListener("resize",draw);
function paint(){
  const s=statusData,x=s.inventory,v=s.samples.at(-1),root=x.filesystems["/"];
  $("online").textContent=s.running?"体检中":"设备在线";
  $("alias").textContent=s.board;$("version").textContent="BoardAgent  v"+s.version;
  $("name").textContent=x.model||s.board;$("system").textContent=[x.os,"Linux "+x.kernel,x.mem_total_kib?(x.mem_total_kib/1048576).toFixed(1)+" GiB 内存":null].filter(Boolean).join("　·　");
  $("values").replaceChildren();
  for(const [label,n,unit] of [["CPU 使用率",v.cpu,"%"],["内存使用率",v.mem,"%"],["SoC 温度",v.temp,"°C"],["根分区可用",root?root.free_mib/1024:null,"GiB"]]){
    const tile=node("div",null,"stat"),bar=node("div"),line=node("i");line.style.width=Math.min(100,Math.max(0,(unit==="GiB"?100*root.free_mib/root.total_mib:n)||0))+"%";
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
  if(r.checks){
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
async function ask(q){
  if(!q)return;
  say(q,"question");
  if(/对比|比较|上次|复测/.test(q))return compare();
  if(/体检|自检/.test(q))return confirmCheck(null);
  if(/报告|记录|历史/.test(q))return view("history");
  if(/外设|设备列表/.test(q))return view("devices");
  try{statusData=await api("status");paint()}catch(e){say("无法读取最新状态，请检查连接。");return}
  const x=statusData.inventory,v=statusData.samples.at(-1);
  if(/温度|发热/.test(q))say(v.temp==null?"暂无 SoC 温度读数。":"当前 SoC 温度 "+v.temp+" °C。");
  else if(/usb/i.test(q))say(x.usb.error?"USB 采集不完整":Object.entries(x.usb.devices).map(([p,d])=>p+"　"+d).join("\n")||"当前未枚举到 USB 外设");
  else if(/内存|DDR/i.test(q))say(v.mem==null?"暂无可用内存信息":"内存使用率 "+v.mem+"%，可用 "+(x.mem_available_kib/1048576).toFixed(2)+" GiB。");
  else if(/cpu|处理器/i.test(q))say("CPU 使用率 "+(v.cpu??"—")+"%，在线核心编号 "+(x.cpu_online||"未知"));
  else if(/空间|磁盘|存储/.test(q))say(Object.entries(x.filesystems).map(([k,t])=>k+" 可用 "+(t.free_mib/1024).toFixed(2)+" GiB").join("\n")||"未取得分区信息");
  else if(/串口|uart/i.test(q))say("串口节点 "+(Object.keys(x.uart_nodes).join("、")||"未知")+"。控制台 "+(x.console_clues.active.join("、")||"未知")+"。未发送数据。");
  else if(/网络|网口|以太/.test(q))say(Object.entries(x.network_state).map(([k,s])=>k+" "+s+" "+(Number(x.network_speed_mbps[k])>0?x.network_speed_mbps[k]+" Mb/s":"")).join("\n"));
  else say("我能查询 CPU、内存、温度、空间、USB、串口和网络，也能发起体检或对比。暂不支持其他操作。")
}
$("ask").onsubmit=e=>{e.preventDefault();ask($("message").value.trim());$("message").value=""};
$("suggest").onclick=e=>{if(e.target.tagName==="BUTTON")ask(e.target.textContent)};
connect();
