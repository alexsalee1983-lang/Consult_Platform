/* ===== 54-全平台规划设计演示-v3：51-平台整体演示-v1.0 底稿 + 12-07 六条 + 负责人 12-07 晚“全部按照建议”11 条与追加 7 问（见文末 v3 段） =====
   第 1 条 首页左栏五块 + 底部账户区（49-左栏与框架-v3 ①④）；项目内左栏仍用底稿（47 v1.2）
   第 2 条 知识全景（50-知识全景-规划设计v3）
   第 3 条 指标看板、质量事件（51-指标看板与质量事件-v1）
   第 4 条 缺口与补齐（49-左栏与框架-v3 ③）
   第 5 条 配色（紫=严格档，绿=完成/已签，红=逾期/阻断/红线）
   第 6 条 项目内统一称“驾驶舱” */
var ERR54=[];window.addEventListener("error",function(e){ERR54.push(String(e.message||e)+" @"+(e.lineno||""));if(/st54/.test((performance.getEntriesByType("navigation")[0]||{}).name||""))document.title="ERR "+ERR54.join(" | ");});

/* ---------- 角色：安全审计员（底稿无此角色；只放底稿已有的审计页） ---------- */
USR.au={who:"唐宁",n:"安全审计员",org:"内控与审计部",i:"唐",home:"kops",proj:0,ops:1,kc:[]};
/* 负责人 12-07 按建议定：健康总览全体只读；缺口与补齐只给业务负责人、知识管理员、专家（v3 段设 V54.gap） */
["pm","gw","ex"].forEach(function(r){if(!USR[r].kc.some(function(x){return x[0]=="health";}))USR[r].kc.unshift(["health","健康总览"]);if(K_VIS.health.indexOf(r)<0)K_VIS.health.push(r);});
K_ROLES.au={n:"安全审计员",who:"唐宁",i:"唐",home:"kops"};
SETR.au={};RN.au="唐宁";
var _setUR54=setUR;setUR=function(k){K_OPSTAB=k=="au"?"aud":"run";if(k=="sa")K_SETTAB="acct";_setUR54(k);};

/* ---------- 新页面（12-07 第 2、3、4 条）：设计稿原样放进内嵌框，不重画 ---------- */
var V54={kpano:["pm","gw","ex","km","ld"],kpano09:["pm","gw","ex","km","ld"],gap:["pm","gw","ex","km","ld"],metrics:["ld"],qevents:["ld"]};
var T54={kpano:"知识全景",kpano09:"知识全景 · 09 安全监测与运营",gap:"缺口与补齐",metrics:"指标看板",qevents:"质量事件"};
var NEWSRC={
 kpano:"12-07 改动：第 2 条（知识全景） · 来源：50-知识全景-规划设计v3 ① 知识全景 · 现状模式",
 kpano09:"12-07 改动：第 2 条（知识全景） · 来源：50-知识全景-规划设计v3 ② 点进一个控制域",
 gap:"12-07 改动：第 4 条（缺口与补齐） · 来源：49-左栏与框架-v3 ③ 知识中心 · 缺口与补齐",
 metrics:"12-07 改动：第 3 条（指标看板） · 来源：51-指标看板与质量事件-v1 ① 指标看板",
 qevents:"12-07 改动：第 3 条（质量事件） · 来源：51-指标看板与质量事件-v1 ② 质量事件（投毒处置页签进入底稿投毒处置页）"};
Object.keys(V54).forEach(function(id){GLOBAL.push(id);
 P[id]=function(){if(V54[id].indexOf(UR)<0)return deny(T54[id]);
  return '<iframe class="f54" id="f54" data-d="'+id+'" title="'+T54[id]+'"></iframe>';};});
window.addEventListener("message",function(e){var d=e.data||{},f=Q("#f54");if(typeof d!="object")return;
 if(d.err54)ERR54.push("内嵌页 "+d.err54);
 if(d.h54&&f)f.style.height=d.h54+"px";
 if(d.ok54&&f){f.setAttribute("data-ok","1");f.setAttribute("data-links",(d.links||[]).join("|"));}
 if(d.g54){if(d.g54.indexOf("toast:")==0)toast(d.g54.slice(6));else if(d.g54.indexOf("kentry:")==0)om("ke54",d.g54.slice(7));else if(d.g54=="gap"&&V54.gap.indexOf(UR)<0)go("health");else go(d.g54);}});

/* ---------- 首页左栏（12-07 第 1 条；49-左栏与框架-v3 ④ 各角色左栏） ---------- */
function I54(id,t,ic,on,b,pre){return {id:id,t:t,ic:ic,on:on||[id],b:b||0,pre:pre||""};}
var R_TASK=I54("tasks","我的任务","▣"),R_PRJ=I54("projects","我的项目","◧",["projects","portfolio","deletions"]),
 R_KP=I54("kpano","知识全景","◈",["kpano","kpano09"]),R_HL=I54("health","健康总览","◎",["health","onto","pool","review"]),
 R_GP=I54("gap","缺口与补齐","◔",["gap","order"],5),R_IN=I54("intake","投料箱","⇣"),
 R_MT=I54("metrics","指标看板","▤"),R_QE=I54("qevents","质量事件","△",["qevents","poison"]);
var C_KC={cap:"知识中心"},C_SYS={cap:"系统"};
var RAIL54={
 pm:[R_TASK,R_PRJ,C_KC,R_KP,R_HL,R_GP,R_IN],
 gw:[R_TASK,R_PRJ,C_KC,R_KP,R_HL,R_GP,R_IN],
 ex:[R_TASK,C_KC,R_KP,R_HL,R_GP,R_IN],
 km:[R_TASK,C_KC,R_KP,R_HL,R_GP,R_IN,C_SYS,I54("kops","知识运营","⚙",["kops"],0,"K_OPSTAB='run'")],
 ld:[R_TASK,R_PRJ,C_KC,R_KP,R_HL,R_GP,R_IN,C_SYS,R_MT,R_QE],
 sa:[R_TASK,C_SYS,I54("psettings","平台管理","⚙",["psettings"],0,"K_SETTAB='acct'"),I54("kops","运行与审计","▤",["kops"],0,"K_OPSTAB='run'")],
 au:[C_SYS,I54("kops","审计日志","▤",["kops"],0,"K_OPSTAB='aud'")]};
function acc54(){var u=USR[UR],M=[["个人设置","口令 · 通知 · 默认首页","go('me')"]];
 if(UR=="pm")M.push(["规则与阈值","只读","K_SETTAB='kb';go('psettings')"]);
 if(UR=="km")M.push(["规则与阈值","提议","K_SETTAB='kb';go('psettings')"]);
 if(UR=="ld"){M.push(["规则与阈值","审批","K_SETTAB='kb';go('psettings')"]);M.push(["保留期","交付规则","K_SETTAB='dlv';go('psettings')"]);}
 return '<div class="acc54" id="acc54"><div class="pop54"><div class="ph54"><div class="av54">'+u.i+'</div><div><b>'+u.who+'</b><div class="xs t3">'+u.n+' · '+u.org+'</div></div></div>'+
  M.map(function(m){return '<div class="pi54" onclick="'+m[2]+'">'+m[0]+'<span>'+m[1]+'</span></div>';}).join("")+
  '<div class="sep54"></div><div class="pi54" onclick="toast(\'演示：帮助与快捷键不在本次演示范围\')">帮助与快捷键</div><div class="pi54 dim" onclick="toast(\'演示：退出登录不在本次演示范围\')">退出登录</div></div>'+
  '<div class="st54"><i class="dot54"></i>系统正常</div><div class="me54" onclick="this.parentNode.classList.toggle(\'open\')"><div class="av54">'+u.i+'</div><div class="who54"><b>'+u.who+'</b><span>'+u.n+'</span></div><span class="gear54">⚙</span></div></div>';}
var _rail54=rail;rail=function(){var u=USR[UR];
 if(inProj(cur)&&u.proj){_rail54();Q("#rail").insertAdjacentHTML("beforeend",acc54());return;}
 var h='',sub=0;(RAIL54[UR]||[]).forEach(function(x){
  if(x.cap){h+='<div class="cap54">'+x.cap+'</div>';sub=1;return;}
  var on=x.on.indexOf(cur)>=0,b=x.id=="tasks"?topen():x.b,
   at=x.pre?' onclick="'+x.pre+';go(\''+x.id+'\')"':' data-go="'+x.id+'"';
  h+='<div class="ri'+(sub?" sub54":" m1")+(on?" on":"")+'"'+at+'><i class="ic54">'+x.ic+'</i>'+x.t+'<span class="sp"></span>'+(b?'<span class="rn">'+b+'</span>':'')+'</div>';});
 if(!h)h='<div class="rcap">该角色页面待设计</div>';
 Q("#rail").innerHTML=h+acc54();
 var a=Q("#avps");if(a)a.style.display=setTabs().length?"":"none";};

/* ---------- 每页末尾来源、我的项目页签、页面目录补充 ---------- */
function src54(id){if(NEWSRC[id])return NEWSRC[id];
 if(inProj(id))return "来源：51-平台整体演示-v1.0（项目交付 = 47-项目交付演示-v1.2） · 12-07 改动：第 5 条配色、第 6 条项目内统一称“驾驶舱”";
 if(id=="projects"||id=="portfolio")return "来源：51-平台整体演示-v1.0 · 12-07 改动：第 1 条（我的项目页内两个页签：项目列表 · 项目总览，子项不进左栏）";
 if(id=="order")return "来源：51-平台整体演示-v1.0（48-知识中心演示-v1.0 缺口与补齐） · 左栏“缺口与补齐”按 12-07 第 4 条已指向 49-左栏与框架-v3 ③，本页仍可从任务卡和健康总览下钻进入";
 if(["health","intake","onto","pool","review"].indexOf(id)>=0)return "来源：51-平台整体演示-v1.0（知识中心 = 48-知识中心演示-v1.0） · 12-07 改动：第 5 条配色";
 if(id=="kops"&&UR=="km")return "来源：51-平台整体演示-v1.0 运行与审计 · 左栏“知识运营”（49-左栏与框架-v3 ④）尚无设计稿，暂指向本页";
 if(id=="kops"&&UR=="au")return "来源：51-平台整体演示-v1.0 运行与审计 · 审计页签 · 安全审计员其余页面待设计";
 if(id=="psettings"&&UR=="sa")return "来源：51-平台整体演示-v1.0 平台设置 · 左栏“平台管理”（49-左栏与框架-v3 ④）暂指向本页";
 return "来源：51-平台整体演示-v1.0 · 12-07 改动：第 5 条配色";}
function post54(){var sec=Q("#main section.pg")||Q("#main");if(!sec)return;
 var f=Q("#f54");if(f&&!f.getAttribute("srcdoc"))f.srcdoc=D54[f.getAttribute("data-d")];
 if((cur=="projects"||cur=="portfolio")&&USR[UR].pf&&!Q("#main .tabs54")){
  var t='<div class="tabs tabs54"><div class="tab'+(cur=="projects"?" on":"")+'" data-go="projects">项目列表</div><div class="tab'+(cur=="portfolio"?" on":"")+'" data-go="portfolio">项目总览</div></div>',
   a=Q("#main .hd")||Q("#main .v-ph");if(a)a.insertAdjacentHTML("afterend",t);else sec.insertAdjacentHTML("afterbegin",t);}
 if(cur=="idx"&&!Q("#main .idx54"))sec.insertAdjacentHTML("beforeend",'<div class="pnl idx54" style="margin-top:14px"><b>12-07 新接入的页面</b><div class="sm" style="line-height:2;margin-top:6px">'+
  Object.keys(T54).map(function(k){return '<a data-go="'+k+'">'+T54[k]+'</a> <span class="xs t3">'+NEWSRC[k].split(" · 来源：")[1]+'（'+V54[k].map(function(r){return USR[r].n;}).join("、")+'）</span>';}).join("<br>")+'</div></div>');
 if(!Q("#main .src54"))sec.insertAdjacentHTML("beforeend",'<div class="src54">'+src54(cur)+'</div>');}
var _go54=go;go=function(id,tab,f){var r=_go54.apply(this,arguments);post54();return r;};

/* ---------- 顶栏：版本来源 ---------- */
var VS54=[["整体外框、顶栏、演示控件、路由","51-平台整体演示-v1.0（底稿，f217a557）"],
 ["首页左栏五块、底部账户区、顾问对话在右上","49-左栏与框架-v3 ① ④（12-07 第 1 条；不用其 ② 项目栏）"],
 ["我的任务（审核审批唯一入口）","51-平台整体演示-v1.0"],
 ["我的项目 · 项目列表 / 项目总览","51-平台整体演示-v1.0 页面；页内两个页签按 49-左栏与框架-v3 ①"],
 ["项目内：项目栏、驾驶舱、工序树、各节点页","47-项目交付演示-v1.2（经 51-v1.0 集成）；12-07 第 6 条只改名“驾驶舱”"],
 ["知识全景","50-知识全景-规划设计v3 ① ②（12-07 第 2 条）"],
 ["健康总览、投料箱（及其下钻页）","48-知识中心演示-v1.0（经 51-v1.0 集成）"],
 ["缺口与补齐（左栏入口）","49-左栏与框架-v3 ③（12-07 第 4 条）；48 的缺口与补齐仍从任务卡、健康总览下钻"],
 ["指标看板、质量事件","51-指标看板与质量事件-v1 ① ②（12-07 第 3 条）"],
 ["投毒处置、资料删除、运行与审计、平台设置、个人设置、页面目录","51-平台整体演示-v1.0"],
 ["知识运营（知识管理员）、平台管理（系统管理员）、审计日志（安全审计员）","尚无设计稿，分别指向 51-v1.0 运行与审计、平台设置、运行与审计 · 审计页签"],
 ["配色","12-07 第 5 条：紫 = 严格档、绿 = 完成 / 已签、红 = 逾期 / 阻断 / 红线；令牌 frontend/src/theme.css 暗色版"]];
(function(){var b=Q(".top .ai-btn");if(b)b.insertAdjacentHTML("beforebegin",'<button class="vs54" onclick="Q(\'#vs54m\').classList.add(\'on\')">版本来源</button>');
 document.body.insertAdjacentHTML("beforeend",'<div id="vs54m" onclick="if(event.target===this)this.classList.remove(\'on\')"><div class="bx"><div class="row"><b>版本来源 · 54-全平台规划设计演示-v3</b><span class="sp"></span><button class="btn" onclick="Q(\'#vs54m\').classList.remove(\'on\')">关闭</button></div>'+
  '<div class="xs t3" style="margin:4px 0 10px">只集成已定稿设计，不重新设计；底稿页面内容原样保留，只叠加负责人 12-07 定下的 6 条改动。每页末尾一行小字标出该页来源。</div>'+
  '<table><tr><th>区域</th><th>设计文件 · 版本</th></tr>'+VS54.map(function(r){return '<tr><td>'+r[0]+'</td><td>'+r[1]+'</td></tr>';}).join("")+'</table></div></div>');})();

/* ---------- 54 自检：每个角色 × 左栏每一项 × 账户区菜单 × 项目驾驶舱 ---------- */
function st54(){document.title='ST54 start';var bad=[],n=0,J=[],VALID=function(t){return !!(P[t]||PG[t]||(window.ALIAS&&ALIAS[t]));};
 function chk(tag,newpg){n++;var m=Q("#main"),tx=m.textContent+" "+Q("#rail").textContent;
  if(/undefined|NaN|\[object /.test(tx))bad.push(tag+" 文本含 undefined/NaN");if(/近期可写率|商机|⛔|够写|有短板|把握不大|够不够/.test(tx))bad.push(tag+" 禁用词");
  if(QA("#main .src54").length!=1)bad.push(tag+" 页脚来源行数 "+QA("#main .src54").length);
  if(!Q("#rail .acc54"))bad.push(tag+" 左栏缺账户区");
  QA("#rail [data-go],#main [data-go]").forEach(function(a){var t=a.getAttribute("data-go");if(!VALID(t)&&!(a.closest(".v5")&&V5MAP[t]))bad.push(tag+" 无效跳转 "+t);});
  if(/style="[^"]*#[0-9a-fA-F]{3,6}\b/.test(m.innerHTML))bad.push(tag+" 硬编码颜色");
  if(newpg&&Q("#f54"))J.push([tag,Q("#f54")]);}
 Object.keys(RAIL54).forEach(function(r){
  setUR(r);chk(r+"/首页 "+cur);
  RAIL54[r].forEach(function(x){if(x.cap)return;UR=r;K_ROLE=r;
   var el=null;QA("#rail .ri").forEach(function(e){if(e.textContent.indexOf(x.t)>=0)el=e;});
   if(!el){bad.push(r+" 左栏缺 "+x.t);return;}
   try{el.click();}catch(e){bad.push(r+"/"+x.t+" 点击异常 "+e.message);}
   if(cur!=x.id)bad.push(r+"/"+x.t+" 点后到了 "+cur);
   if(!Q("#rail .ri.on"))bad.push(r+"/"+x.t+" 左栏无高亮");
   chk(r+"/"+x.t,!!V54[x.id]);});
  QA("#acc54 .pi54").forEach(function(p,i){var t=p.textContent;if(/帮助|退出/.test(t))return;
   var e=QA("#acc54 .pi54")[i];try{e.click();}catch(x){bad.push(r+"/账户区 "+t+" 异常 "+x.message);}chk(r+"/账户区 "+t);});
  if(USR[r].proj){["A","G"].forEach(function(pj){PROJ=pj;TIER="std";UR=r;K_ROLE=r;go("home");chk(r+"/"+pj+"/驾驶舱");
    if(Q("#rail").textContent.indexOf("驾驶舱")<0)bad.push(r+"/"+pj+" 项目栏无“驾驶舱”");
    if(/项目主页/.test(Q("#main").textContent+Q("#rail").textContent))bad.push(r+"/"+pj+" 仍有“项目主页”");});}
  if(USR[r].pf){go("projects");if(!Q("#main .tabs54"))bad.push(r+" 我的项目缺页签");}});
 ["kpano","kpano09","gap","metrics","qevents"].forEach(function(id){["sa","au"].forEach(function(r){if(V54[id].indexOf(r)>=0)return;UR=r;K_ROLE=r;go(id);if(Q("#f54"))bad.push(r+"/"+id+" 本应不可见");});});
 /* 内嵌页：逐个加载，等脚本回报 */
 var L=[["ld","kpano"],["ld","kpano09"],["ld","gap"],["ld","metrics"],["ld","qevents"],["gw","kpano"],["ex","gap"]],i=0;
 function nx(){if(i>=L.length)return fin();var x=L[i++];UR=x[0];K_ROLE=x[0];go(x[1]);var t0=Date.now();
  (function w(){var f=Q("#f54");if(f&&f.getAttribute("data-ok")){var ls=f.getAttribute("data-links").split("|").filter(Boolean);
    ls.forEach(function(g){if(!/^(toast|kentry):/.test(g)&&!VALID(g))bad.push(x.join("/")+" 内嵌页无效跳转 "+g);});
    if(parseInt(f.style.height||"0")<200)bad.push(x.join("/")+" 内嵌页高度 "+f.style.height);
    J.push(x.join("/")+" 内嵌页加载 · 链接 "+ls.length);nx();}
   else if(Date.now()-t0>4000){bad.push(x.join("/")+" 内嵌页未加载");nx();}else setTimeout(w,30);})();}
 function fin(){ERR54.forEach(function(e){bad.push("JS 错误 "+e);});
  document.title="ST54 "+(bad.length?"FAIL "+bad.length:"OK")+" · 检查 "+n+" 页次 · 内嵌页 "+L.length;
  var p=document.createElement("pre");p.id="st54";p.textContent=document.title+"\n"+bad.concat(J.filter(function(x){return typeof x=="string";})).join("\n");document.body.appendChild(p);}
 document.title='ST54 sync '+n+' bad '+bad.length+' '+bad.slice(0,3).join(';');nx();}

/* ---------- 启动：底稿 boot 已跑过，这里补上 54 的角色、新页面与自检 ---------- */
(function boot54(){var q={},nav=(performance.getEntriesByType("navigation")[0]||{}).name||location.href,qs=(nav.split("#")[0].split("?")[1]||"");qs.replace(/^\?/,"").split("&").forEach(function(s){var a=s.split("=");if(a[0])q[a[0]]=decodeURIComponent(a[1]||"");});
 if(q.role=="au"){UR="au";K_ROLE="au";K_OPSTAB="aud";}
 var id=nav.split("#")[1]||"";
 if(V54[id])go(id);else if(q.role=="au")go(USR.au.home);else go(cur,q.tab||"");
 if(q.st54)setTimeout(function(){try{st54();}catch(e){document.title='ST54 EXC '+e.message+' @ '+(e.stack||'').split(String.fromCharCode(10))[1];}},50);})();
