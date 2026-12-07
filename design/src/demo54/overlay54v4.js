/* ===================== v4：复核 A 类 53 条 + 负责人 12-08 同意的 B 类 7 条（真值表 review_v3/truth_table.md） ===================== */
var GK54="",GSC54="mine",GAPC54=null,HL54="",TPJK54="",QEOPEN54=4,CLST54={},PK54={"BANK-A":"A","GRID-B":"G"},TXT54="";
function T4(f){return T49.filter(f)[0];}
function T4del(f){for(var i=T49.length-1;i>=0;i--)if(f(T49[i]))T49.splice(i,1);}
function T4set(f,o){T49.forEach(function(c){if(f(c))Object.keys(o).forEach(function(k){if(o[k]===null)delete c[k];else c[k]=o[k];});});}
function pkey54(c){return c.pk||c.pj||"";}
function twr54(root,L){if(!root)return;var w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT,null),n;while((n=w.nextNode()))L.forEach(function(x){if(n.nodeValue.indexOf(x[0])>=0)n.nodeValue=n.nodeValue.split(x[0]).join(x[1]);});}

/* ---------- 任务卡数据（P01 P11 P15 P17 P20 P25 F09 F20 F21 F23 F24 F27 F30 F31） ---------- */
T4set(function(c){return c.src=="MFG-C"&&c.who[0]=="pm"&&/制度附件意见/.test(c.t);},{src:"BANK-A",pj:"A",t:"差距报告意见：许晴未处理",p:"中期汇报 · 已冒泡给项目经理（你）",go:"n3-report"});
T4set(function(c){return c.src=="MFG-C"&&/验收单盖章/.test(c.t);},{src:"GRID-B",pj:"G",due:"01-11",dd:"周一",t:"启动会材料：客户确认件待上传",p:"启动会 01-11 · 只收客户书面同意后的摘要卡",go:"home"});
T4set(function(c){return c.src=="MFG-C"&&/复盘：3 条沉淀候选/.test(c.t);},{src:"BANK-A",pj:"A",t:"中期汇报会后：3 条沉淀候选待写去向和认可人",go:"home"});
T4set(function(c){return c.src=="MFG-C"&&c.who[0]=="gw";},{src:"BANK-A",pj:"A",t:"差距报告意见待处理",p:"中期汇报 · 已冒泡给项目经理 林舟",go:"n3-report"});
T4del(function(c){return c.src=="MFG-C"&&c.who[0]=="ld"&&c.t=="结项报告签发";});
T4set(function(c){return c.kid=="sg54";},{src:"BANK-A",pj:"A",due:"01-14",dd:"下周四",t:"签发中期汇报材料：BANK-A 数据安全管理体系",p:"质量门已过 · 签发须输入项目代号并勾选确认声明",go:"o:sign54|A"});
T4del(function(c){return c.kid=="blk54"||c.kid=="sens54"||/^用户开通/.test(c.t);});
T4set(function(c){return c.kid=="rv54";},{t:"改稿复核：差距报告 4.3 数据出境 专家意见 3 条",p:"顾问已按意见改稿，请复核改动处并认可",m:15});
T4set(function(c){return c.kid=="qe54";},{due:"剩 1:20",dd:"遏制时限 4 小时",t:"质量事件 P1 遏制中：QE-0108-01（BANK-A 泄漏）",p:"条目已自动隔离；时限内未完成自动升级给你",go:"qevents"});
T4set(function(c){return c.kid=="pre";},{i:"例"});
T4set(function(c){return c.kid=="pre54";},{pk:"AS"});
T4set(function(c){return c.kid=="delc";},{pk:"AD"});
T4set(function(c){return c.kid=="onto";},{need:null});
T4set(function(c){return c.kid=="rule";},{t:"审批规则变更 r2（含敏感项：保留期 30 → 15 日）",p:"知识管理员 沈越 提议 · 标签置信阈值 0.8 → 0.75 · 批准前 r1 继续生效 · 影响 4 个在办项目",go:"o:sens54"});
T4set(function(c){return c.kid=="conf";},{dd:"两周后周四"});
T4set(function(c){return c.kid=="arch";},{dd:"两周后周五"});
T4set(function(c){return c.kid=="xp54";},{t:"补经验：IRE × 事件响应与报告 演练踩坑案例 2 条",p:"GRID-B 项目组素材已去标识 · 你写做法并认可 · 补完可写率 +3.2%",go:"o:xp54",b:"去补"});
T49.push({who:["ex"],L:2,i:"审",src:"知识中心",kid:"spot54",due:"01-12",dd:"下周二",t:"抽检：本周已发布条目 5 条（SOC）",p:"知识运营按规则抽样派给专家；不通过的退回起草 Agent，计入抽检不通过率",m:15,go:"o:spot54",b:"去抽检"});
T49.forEach(function(c){if(c.m>15)c.m=15;});
K_GAP.push({id:"g18",p:"IRE",d:9,ctl:"IRE.RS.02 演练与复盘",cp:"演练踩坑案例",ly:"实践",sc:"电力",k:"sup",why:"没有",have:K_gA("0/2 条"),ch:"GRID-B ⑫ 第 6 章（02-21 开工）",s:3.2,
 path:[["专家写做法并认可","h","陈岩"],["两家模型审","a","审核 Agent"],["发布、格子重算","a","平台"]],at:function(){return K_DONE.xp54?3:0;},st:"01-06",eta:"01-13",wt:2,blk:"",eff:"可写率 +3.2%",go:"o:xp54",gr:["ex"]});
K_GAP.forEach(function(g){if(g.id=="g4")g.path[0][2]="采集机 · 批次 CB-0106-01";});
M.xp54=function(){return mh("补经验 · IRE × 事件响应与报告 演练踩坑案例")+'<div class="sm t2" style="line-height:1.9">素材：GRID-B 项目组去标识记录 2 段。每条写“情形 · 做法 · 依据”，约 15 分钟。</div><div class="col" style="gap:6px;margin-top:10px"><textarea class="in" rows="2" placeholder="案例 1：情形 · 做法 · 依据"></textarea><textarea class="in" rows="2" placeholder="案例 2：情形 · 做法 · 依据"></textarea><label class="sm"><input type="checkbox" checked> 本人认可以上做法可作为公司经验</label></div>'+mf("提交并认可","K_DONE.xp54=1;toast('已提交：进两家模型审，发布后格子重算');go(cur)");};
M.spot54=function(){var R=["KB-002317 告警分级四级评分锚定","KB-002590 金融行业告警误报压降做法","KB-001842 GB/T 22239 8.1.5.4 集中管控","KB-002611 值班与交接班记录要点","KB-002644 事件上报时限对照"];
 return mh("抽检 · 本周已发布条目 5 条（SOC）")+'<table id="spot54">'+R.map(function(r,i){return '<tr><td class="sm">'+r+'</td><td><select class="in"><option>通过</option><option>不通过</option></select></td><td><input class="in" placeholder="不通过写理由"></td></tr>';}).join("")+'</table><div class="xs t3" style="margin-top:6px">规则 spot_rate：每周按层抽样；结果进指标看板“抽检不通过率”</div>'+mf("提交","K_DONE.spot54=1;toast('已提交抽检结果');go(cur)");};

PJC.forEach(function(p){if(p.k=="M"){p.cur="结项汇报准备";p.meet="01-15 结项汇报";p.gate="关口③ 结项汇报 01-15 → 验收";p.exp="—";p.todo=0;p.lt="y";p.iss=[["客户",[]],["我方",[["y","结项汇报材料已定稿，01-15 汇报后进入验收","n5-close"]]],["知识",[]]];}if(p.k=="G")p.pct=9;});
/* ---------- F19：认可弹框逐条认可或退回 ---------- */
(function(){var f=K_MD.ack;K_MD.ack=function(){var r=f();
 r[1]+='<div class="cap" style="margin:10px 0 4px">逐条处理</div><table id="ack54">'+["第 1 条","第 2 条","第 3 条（Agent 建议改稿）"].map(function(t,i){return '<tr data-i="'+i+'"><td class="sm">'+t+'</td><td><select class="in"><option>认可</option><option'+(i==2?' selected':'')+'>退回</option></select></td><td><input class="in" placeholder="退回理由（必填，审计只记哈希）"></td></tr>';}).join("")+'</table>';
 r[3]="if(!ack54ok())return;"+r[3];return r;};})();
function ack54ok(){var bad=0,back=[];QA("#ack54 tr").forEach(function(tr){var s=tr.querySelector("select"),t=tr.querySelector("input");if(s.value=="退回"){back.push(+tr.getAttribute("data-i")+1);if(!t.value.trim())bad=1;}});
 if(bad){toast("退回须写理由");return false;}if(back.length)toast("第 "+back.join("、")+" 条已退回起草 Agent 改稿，其余已认可");return true;}

/* ---------- 路由（F01 F02 F08 P10）---------- */
var GKMAP54={onto:"onto",pool:"pool",review:"rev"};
var _go54v4=go;go=function(id,tab,f){
 if(!NOORD54&&GKMAP54[id]){GK54=GKMAP54[id];id=V54.gap.indexOf(UR)>=0?"gap":"health";}
 if(id!="gap"&&id!="order"){GAPF54="";GAPC54=null;GK54="";GSC54="mine";}
 if(id=="tasks")TPJK54=PK54[f]||(["A","G","AS","AD"].indexOf(f)>=0?f:"");
 return _go54v4.call(this,id,tab,f);};
mine=function(){return mine0_54().filter(function(c){return (!TCAT54||CAT54[c.i]==TCAT54)&&(!TPJK54||pkey54(c)==TPJK54);});};

/* ---------- 可见性（P21 P23 F32）---------- */
["tasks","idx","audit","health"].forEach(function(id){var f=P[id];if(!f)return;P[id]=function(){
 if(id=="tasks"&&UR=="au")return deny("我的任务");
 if((id=="idx"||id=="audit")&&UR!="ld")return deny(id=="idx"?"页面目录":"角色走查");
 if(id=="health"&&(UR=="sa"||UR=="au"))return deny("健康总览");
 return f.apply(this,arguments);};});
V54.kpano=V54.kpano.filter(function(r){return r!="sa"&&r!="au";});V54.kpano09=V54.kpano09.filter(function(r){return r!="sa"&&r!="au";});
Object.defineProperty(R_QE,"b",{get:function(){return QEOPEN54;},configurable:true});
var _HID54v4=HID54;HID54=function(a){return _HID54v4(a)||((a[0]=="sa"||a[0]=="au")&&["health","kpano","kpano09"].indexOf(a[1])>=0)||(a[0]=="au"&&a[1]=="tasks")||(a[0]!="ld"&&(a[1]=="idx"||a[1]=="audit"));};

/* ---------- 缺口与补齐（F04～F10 F02 F15）：同一份 K_GAP 现算 ---------- */
function rel54(g){var gr=typeof g.gr=="function"?g.gr():(g.gr||[]);return gr.indexOf("ex")>=0||g.path.some(function(x){return x[2]=="陈岩";});}
function gapSel54(){var o=K_gopen();
 if(GAPC54)o=o.filter(function(g){return g.p==GAPC54.p&&g.d==GAPC54.d;});
 if(GK54=="pool")o=o.filter(function(g){return g.ly=="本体";});
 else if(GK54=="onto")o=o.filter(function(g){return g.path.some(function(x){return x[0].indexOf("本体变更")>=0;});});
 else if(GK54=="rev")o=o.filter(function(g){return K_gown(g)=="h"&&/认可|裁决|复核|批/.test(K_gstep(g)[0]);});
 else if(GK54=="fix")o=o.filter(function(g){return g.ly!="本体";});
 if(GK54=="pool"&&UR=="ex")o=o.filter(function(g){return g.p=="SOC"||g.p=="IRE";});
 if(UR=="ex"&&GSC54=="mine")o=o.filter(rel54);
 if(!GAPC54&&!GK54)o=o.filter(function(g){return K_gown(g)=="h";});
 return o.slice().sort(function(a,b){return b.s-a.s;});}
function gapCnt54(){var o=K_gopen(),c=function(k){return o.filter(function(g){return K_gown(g)==k;}).length;};return {o:o.length,h:c("h"),a:c("a"),u:c("def"),d:K_GAP.length-o.length};}
function gapRow54(g){var st=K_gstep(g),own=K_gown(g),oth=K_gopen().filter(function(x){return x.p==g.p&&x.d==g.d&&x.id!=g.id;}).length,n=(g.ch.match(/第 \d+ 章|⑮ [\d.]+/g)||[]).length||1;
 return '<tr><td><b>'+g.p+' × '+(K_DOM[g.d]||"—")+'</b></td><td>'+g.cp+' · '+g.ly+'（'+g.why+'）</td><td><span class="ty">'+st[0]+'</span></td><td>'+st[2]+'</td><td class="'+(g.wt>=7?"late":"")+'">'+g.wt+' 天'+(g.wt>=7?" 逾期":"")+'</td><td class="sub">'+g.ch.split(" · ")[0]+'</td><td class="up">'+(oth?'离解锁还差 '+oth+' 项':'补完解锁 '+n+' 章（'+g.eff+'）')+'</td><td>'+(own=="h"?'<span class="go" data-v4="task:'+g.id+'">去处理</span>':'<span class="sub">'+(own=="def"?"待定义":"平台在补")+'</span>')+'</td></tr>';}
function gapTitle54(n){return GAPC54?GAPC54.p+' × '+K_DOM[GAPC54.d]+' 未关闭的 '+n+' 个':GK54?{fix:"补齐",pool:"待挂载池",onto:"本体变更",rev:"知识审批"}[GK54]+' '+n+' 个':(UR=="ex"&&GSC54=="mine"?"与我相关、卡在人身上的 ":"卡在人身上的 ")+n+' 个';}
function gapDoc54(){var c=gapCnt54(),L=gapSel54(),nv=K_nearV();
 var kpi='<div><b>'+c.o+'</b>未补缺口</div><div><b class="a">'+c.h+'</b>卡在人身上</div><div><b class="g">'+c.d+'</b>本周补齐</div><div><b>4.2 天</b>平均补齐时长</div><div class="filt">产品 全部 ▾　行业 全部 ▾　地区 全部 ▾</div>';
 var op=K_gopen(),ag=op.filter(function(g){return K_gown(g)!="h";}),rv=op.filter(function(g){return /审核|发布/.test(K_gstep(g)[0]);}).length,cj=ag.filter(function(g){return /采集/.test(K_gstep(g)[0]);}).length;
 var R={"@@KPI@@":kpi,"@@FO@@":c.o,"@@FA@@":ag.length,"@@FAS@@":"采集 "+cj+" · 核对 "+(ag.length-cj),"@@FH@@":c.h,"@@FR@@":rv,"@@FD@@":c.d,"@@NEAR@@":nv,"@@TT@@":'可写率（全部产品） <span class="sub">— 实线已发生，虚线按当前补齐速度预计；验收线 70%，预计 2 月中下旬达标</span>',
  "@@HT@@":gapTitle54(L.length)+' <span class="sub">— 按 紧迫度 ÷ 预估工时 排序；每行写明补完解锁几章或离解锁还差几项</span>',
  "@@ROWS@@":L.length?L.map(gapRow54).join(""):'<tr><td colspan="8" class="sub">当前筛选下没有缺口</td></tr>',
  "@@NOTE@@":"健康总览点热力格 → 跳到本页并只显示该格；“去处理”打开对应任务卡。平台在补的 "+(c.a+c.u)+" 个只给数字，选类别“全部”才看明细（界面只放人要做的事）。"},d=D54.gap;
 Object.keys(R).forEach(function(k){d=d.split(k).join(R[k]);});return d;}
P.gap=function(){if(V54.gap.indexOf(UR)<0)return deny("缺口与补齐");
 var K=[["","默认"],["fix","补齐"],["pool","待挂载池"],["onto","本体变更"],["rev","知识审批"]];
 var bar='<div class="row gf54" style="gap:6px;margin-top:8px;flex-wrap:wrap"><span class="xs t3">类别</span>'+K.map(function(k){return '<span class="chip '+(GK54==k[0]?"c-c":"c-n")+'" data-gk="'+k[0]+'" onclick="GK54=\''+k[0]+'\';go(\'gap\')">'+k[1]+'</span>';}).join("")+
  (UR=="ex"?'<span class="xs t3" style="margin-left:10px">范围</span><span class="chip '+(GSC54=="mine"?"c-c":"c-n")+'" onclick="GSC54=\'mine\';go(\'gap\')">与我相关</span><span class="chip '+(GSC54=="all"?"c-c":"c-n")+'" onclick="GSC54=\'all\';go(\'gap\')">全部</span>'+(GK54=="pool"?'<span class="xs t3">待挂载池只列本专业（SOC、IRE）</span>':''):'')+
  (GAPF54?'<span class="chip c-a cf54">只看 '+GAPF54+'</span><a class="xs" onclick="GAPF54=\'\';GAPC54=null;go(\'gap\')">清除</a>':'')+'</div>';
 return '<div class="pnl" style="margin-bottom:12px"><b>缺口怎么来的</b><div class="sm t2" style="margin-top:6px;line-height:1.9">① <b>按产品定义识别</b>：产品视图里选中的控制项 × 三问（有没有、新不新、靠不靠谱），任一不过就是缺口，不等项目来触发。<br>② <b>项目决定先补哪个</b>：按近期开工的项目加权，排序值 = 紧迫度 ÷ 预估工时。<br>③ <b>立项预检</b>只列与本项目章节相关的缺口。待挂载池、本体变更、知识审批不另设页面，在这里按类别筛。</div>'+bar+'</div>'+_Pgap54();};
var _koc54v4=K_openCell;K_openCell=function(p,d){
 if(V54.gap.indexOf(UR)>=0){GAPC54={p:p,d:d};GAPF54=p+" × "+K_DOM[d];GK54="";go("gap");return;}
 if(UR=="pm"||UR=="gw"){var o=K_gopen().filter(function(g){return g.p==p&&g.d==d;}),chs=[];o.forEach(function(g){g.ch.split(" · ").forEach(function(c){if(chs.indexOf(c)<0)chs.push(c);});});
  var s=K_cst?K_cst(p,d):"";s={r:"不能写",y:"勉强",k:"可写",c:"可写"}[s]||"见热力格";
  K_Q("#kdrw").innerHTML='<div class="row"><b class="h2">'+p+' × '+K_DOM[d]+'</b><span class="sp"></span><button class="btnt" onclick="K_closeDrw()">关闭</button></div><div class="sm" style="margin-top:10px">状态：<b>'+s+'</b> · 平台在补，补齐后自动重算</div><div class="cap" style="margin:10px 0 4px">影响的章节</div><div class="sm t2" style="line-height:1.9">'+(chs.length?chs.join("<br>"):"无")+'</div><div class="xs t3" style="margin-top:10px">缺口明细和补齐过程不在项目侧显示；要你做的事经“我的任务”送达。</div>';
  K_Q("#kdrw").classList.add("on");return;}
 return _koc54v4(p,d);};
window.addEventListener("message",function(e){var d=e.data||{};if(typeof d!="object")return;if(d.ok54)TXT54=d.txt||"";if(d.v4&&d.v4.indexOf("task:")==0)gapTask54(d.v4.slice(5));});
function gapTask54(id){var g=K_GAP.filter(function(x){return x.id==id;})[0];if(!g)return;var to=K_gv(g,"go");
 if(!to){toast("平台在补，无需人处理");return;}
 if(to.indexOf("m:")!=0&&to.indexOf("o:")!=0){go(to);return;}
 var c=T49.filter(function(x){return x.go==to&&!tdone(x);})[0];
 if(!c){toast("对应任务卡已处理");return;}
 if(c.who.indexOf(UR)<0){toast("这张卡在 "+c.who.map(function(r){return USR[r].who;}).join("、")+" 的“我的任务”里："+c.t);return;}
 TCAT54="";go("tasks");HL54=c.kid||c.t;var el=QA("#main .tk").filter(function(x){return x.textContent.indexOf(c.t)>=0;})[0];
 if(el){el.classList.add("hl54");if(el.scrollIntoView)el.scrollIntoView({block:"center"});}}

/* ---------- 任务侧栏（F04）：同一份 K_GAP ---------- */
var _kt54v4=ktile0;ktile0=function(){if(UR!="km"&&UR!="ld")return _kt54v4();var c=gapCnt54(),nv=K_nearV(),B=K_gopen().filter(function(g){return g.blk;}).sort(function(x,y){return y.wt-x.wt;}).slice(0,3);
 return '<div class="pnl"><div class="row"><b>知识中心 · 今天</b><span class="sp"></span><a data-go="health" class="sm">健康总览 →</a></div><div class="row" style="gap:12px;margin-top:8px">'+K_ring(nv,nv>=70?"cyan":"amber",82)+'<div class="sm t2" style="line-height:1.8">可写率<br><span class="xs t3">未关闭缺口 '+c.o+' · 等人做 '+c.h+' · 平台在补 '+c.a+' · 未定义 '+c.u+'</span></div></div>'+
  '<div class="cap" style="margin-top:10px">卡点前 3 名</div>'+B.map(function(g){return '<div class="row sm" style="margin-top:4px"><b style="color:var(--amber)">'+g.wt+' 天</b><span>'+g.blk+'</span></div>';}).join("")+'<div style="margin-top:8px"><a data-go="gap" class="sm">缺口与补齐 →</a></div></div>';};

/* ---------- 收尾与删除（P02 P03 P04 P05）---------- */
M.deli54=function(){return conf54("发起资料删除 · "+proj().code,"保留期到期后删除本项目客户资料；发起后由业务负责人终确认。客户签回的验收单、删除确认书不在删除范围。",proj().code,["本人确认验收、复盘、归档已完成，可以进入处置","deli4","发起"]);};
M.del54b=function(){return conf54("删除确认 · BANK-A 数据安全管理体系","将删除 146 份客户资料（对象存储、项目区、知识区引用；备份按保留期轮转）。删除不可撤回；完成后生成删除确认书交客户签收。","BANK-A",["本人已核对删除清单，确认按告知书承诺删除并对此负责","delA","确认删除"]);};
var _ok54v4=ok54;ok54=function(code,kind){if(kind!="deli4"&&kind!="delA")return _ok54v4(code,kind);
 var v=(Q("#c54")||{}).value,k=(Q("#k54")||{}).checked;if(v!=code||!k){toast("项目代号不符，或未勾选确认声明");return;}cm();
 if(kind=="deli4"){var pk=PROJ;CLST54[pk]=5;T4del(function(c){return c.kid=="deli4"+pk;});
  T49.push({who:["ld"],L:0,i:"签",src:code,pj:pk,kid:"deli4"+pk,due:"今天",dd:"终确认",t:"删除终确认："+code+" "+proj().name,p:"项目负责人 林舟 已在处置节点发起 · 输入代号 + 确认声明后删除",m:5,go:"deletions",b:"去确认"});
  toast("已发起；删除终确认卡已到业务负责人“我的任务”");go(cur);}
 else{CLST54.A=6;K_DONE.deli4A=1;toast("已删除 146 份；删除确认书 DC-0108-02 已生成，审计记份数与哈希");go(cur);}};
P.deletions=function(){if(UR!="ld"&&UR!="au")return deny("资料删除");var ro=UR=="au",a=CLST54.A||0;
 var h=head({crumb:ro?"系统 › 资料删除":"我的项目 › 资料删除",title:"资料删除",sub:"兑现告知书承诺：项目负责人在收尾“处置”节点发起（输项目代号）→ 业务负责人在这里终确认（再输代号 + 确认声明）→ 生成删除确认书交客户签收；审计员只读",act:'<button class="btn" onclick="toast(\'已导出删除记录（份数、哈希、确认人、确认书编号）\')">导出删除记录</button>'});
 var R=[["BANK-A 数据分级试点","12-09 结项","01-08（今天）","87","林舟 01-07 发起",DELD?ch("已删除 · 确认书 DC-0108-01","c-g"):ch("待业务负责人确认","c-a"),!DELD&&!ro?'<button class="btnp" onclick="om(\'del54\')">删除确认</button>':""],
  ["BANK-A 数据安全管理体系",a>=5?"处置":"进行中","结项后 30 日内","146",a>=5?"林舟 01-08 发起":"—",a==6?ch("已删除 · 确认书 DC-0108-02","c-g"):a==5?ch("待业务负责人确认","c-a"):ch("未到期","c-n"),a==5&&!ro?'<button class="btnp" onclick="om(\'del54b\')">删除确认</button>':""],
  ["MFG-C 数据分类分级","结项汇报准备","结项后 30 日内","193","—",ch("未到期","c-n"),""],
  ["GRID-B 数据安全合规差距","进行中 · 严格档","结项后 30 日内","摘要卡 4","—",ch("未到期","c-n"),""]];
 return h+'<div class="pnl flat">'+tb(R,{h:["项目","阶段","到期","份数","发起","状态",""]})+'</div><div class="dn" style="margin-top:12px">平台到期提醒、Agent 列清单；只有发起和终确认由人做。审计只记份数与哈希，不记原文。</div>';};
function cl54v4(){var st=CLST54[PROJ]||0,N=["验收","复盘","归档","处置"];
 var chip=function(i){var done=i<3?st>i+1:st==6,curr=i<3?st==i+1:(st==4||st==5);return ch(N[i]+(done?" ✓":curr?" · 进行中":""),done?"c-g":curr?"c-c":"c-n");};
 var msg=st==0?"还不能开始：验收、复盘、归档完成后才能发起处置（保留期：结项后 30 日内）":st<4?"正在"+N[st-1]+"；完成后进入下一步":st==4?"可以发起资料删除":st==5?"已发起，等业务负责人终确认":"已删除 · 删除确认书 DC-0108-02 待客户签收";
 var act=(UR=="pm"&&st>=1&&st<4?'<button class="btn adv54" onclick="CLST54[PROJ]++;go(cur)">完成'+N[st-1]+'</button>':'')+
  (UR=="pm"?'<button class="btnp"'+(st==4?'':' disabled title="验收、复盘、归档完成后才能发起"')+' onclick="om(\'deli54\')">发起资料删除</button>':'<span class="xs t3">项目负责人发起，业务负责人终确认</span>');
 return '<div class="pnl cl54" style="margin-bottom:12px"><div class="row" style="gap:6px;flex-wrap:wrap"><b>收尾顺序</b>'+[0,1,2,3].map(chip).join('<span class="t3">→</span>')+'<span class="sp"></span><label class="xs t3"><input type="checkbox" class="rdy54"'+(st?" checked":"")+' onchange="CLST54[PROJ]=this.checked?1:0;go(cur)"> 演示：已就绪</label></div><div class="row" style="margin-top:8px;gap:8px"><span class="sm t2">'+msg+'</span><span class="sp"></span>'+act+'</div></div>';}

/* ---------- 顶部图标条（P08）---------- */
function tb54(){var G=[["任务","▣",[]],["项目","◧",[]],["知识","◈",[]],["系统","⚙",[]]],k=-1;
 (RAIL54[UR]||[]).forEach(function(x){if(x.cap){k=x===C_SYS?3:2;return;}var g=x.id=="tasks"?0:x.id=="projects"?1:k<0?0:k;G[g][2].push(x);});
 return '<div class="tb54">'+G.filter(function(g){return g[2].length;}).map(function(g){return '<div class="g" data-tb="'+g[0]+'" onclick="go(\''+g[2][0].id+'\')"><span>'+g[1]+' '+g[0]+'</span><div class="mn">'+g[2].map(function(x){return '<div onclick="event.stopPropagation();go(\''+x.id+'\')">'+x.t+'</div>';}).join("")+'</div></div>';}).join("")+'</div>';}

/* ---------- 页面后处理 ---------- */
var _post54v4=post54;post54=function(){var f=Q("#f54");
 if(f&&!f.getAttribute("srcdoc")){var dd=f.getAttribute("data-d");if(dd=="gap")f.srcdoc=gapDoc54();else if(dd=="kpano")f.srcdoc=(UR=="pm"||UR=="gw")?D54.kpano.replace('<span class="sub" data-g54="pool"> 未挂 142 →</span>',""):D54.kpano;else if(dd=="metrics")f.srcdoc=D54.metrics.split("@@NEAR@@").join(K_nearV());}
 _post54v4();var m=Q("#main"),sec=Q("#main section.pg")||m;if(!m)return;
 var top=Q(".top");if(top){var o=Q(".top .tb54");if(o)o.remove();var vb=Q(".top .vs54");if(vb)vb.insertAdjacentHTML("beforebegin",tb54());else top.insertAdjacentHTML("beforeend",tb54());}
 /* P06 面包屑逐段可点；P07 ⇅ 不列进不去的 MFG-C */
 var bc=Q("#main .bc54"),cr0=bc&&bc.parentNode;if(bc&&!bc.getAttribute("data-v4")){bc.setAttribute("data-v4","1");var b=bc.querySelector("b");if(b)b.outerHTML='<a data-go="home">'+b.textContent+'</a>';
  var TN=[].filter.call(cr0.childNodes,function(n){return n.nodeType==3&&n.nodeValue.replace(/[›\s]/g,"");});
  TN.forEach(function(n,k){var seg=n.nodeValue.split("›").map(function(x){return x.trim();}).filter(Boolean),sp=document.createElement("span");
   sp.innerHTML=(/^\s*›/.test(n.nodeValue)?" › ":"")+seg.map(function(t,i){return '<a data-go="'+(k==TN.length-1&&i==seg.length-1?cur:"plan")+'">'+t+'</a>';}).join(" › ")+(/›\s*$/.test(n.nodeValue)?" › ":"");cr0.replaceChild(sp,n);});
  QA("#pjm54 div").forEach(function(d){if(/MFG-C/.test(d.textContent))d.remove();});}
 if(cur=="home"){var el=Q('#main [data-go="tasks"][data-f]');if(el){var pk=PROJ,L=mine0_54().filter(function(c){return pkey54(c)==pk&&!tdone(c);}),od=L.filter(function(c){return /逾期|超时/.test(c.due||"");}).length,bb=el.querySelector("b");
  el.setAttribute("data-n",L.length);if(bb)bb.textContent="本项目待办 "+L.length+" · 逾期 "+od+" →";}}
 if(cur=="n5-close"){var c0=Q("#main .cl54");if(c0)c0.remove();var hd=Q("#main .fb54")||Q("#main .hd");if(hd)hd.insertAdjacentHTML("afterend",cl54v4());}
 if(cur=="tasks"&&UR=="ex")QA("#main .pnl").forEach(function(p){var t=p.querySelector("b");if(t&&/^我要写的章节/.test(t.textContent))p.remove();});
 if(cur=="projects"){if(!Q("#main .soc54")){var c1=Q("#main .col");if(c1&&c1.firstElementChild)c1.firstElementChild.insertAdjacentHTML("afterend",'<div class="pnl soc54"><div class="row" style="gap:8px"><b>BANK-A SOC 建设评估</b>'+ch("未开工 · 01-16 开工","c-n")+'<span class="sp"></span><span class="xs t3">先行启动待业务负责人审批 · 立项预检 1 个不能写格（第 6 章，预计 01-12 可写）</span></div></div>');}
  if(UR=="gw"||UR=="ex")QA("#main .pnl").forEach(function(p){var t=p.querySelector("b");if(t&&/^团队负载/.test(t.textContent))p.remove();});}
 if(cur=="portfolio"||cur=="projects")twr54(m,[["42%","48%"]]);
 if(cur=="health"&&(UR=="pm"||UR=="gw")){QA('#main [data-go="order"],#main [data-go="gap"]').forEach(function(a){a.remove();});QA("#main [onclick]").forEach(function(a){if(/order|K_gopen|'gap'/.test(a.getAttribute("onclick")))a.removeAttribute("onclick");});}
 if(cur=="p0-kb"&&PROJ=="G")twr54(m,[["GRID-B SOC 建设评估 · 01-16 开工","GRID-B IRE 评估 · 02-21 开工"],["对照：SOC × ","对照：IRE × "]]);
 if(cur=="kopsk"&&!Q("#main .spot54n"))sec.insertAdjacentHTML("afterbegin",'<div class="pnl spot54n" style="margin-bottom:10px"><span class="sm">抽检：按规则每周抽样，派给专家（陈岩“我的任务”抽检卡）；不通过的退回起草 Agent，不通过率进指标看板</span></div>');};

/* ---------- v4 自检（F34 内嵌页禁用词 + 每个断流程修复一条断言） ---------- */
var BAN54=/近期可写率|商机|⛔|够写|有短板|把握不大|够不够/;
var _st54v4=st54;st54=function(){var E=[],NA=0,NM={},A=function(ok,name){NA++;NM[name.split(" ")[0]]=1;if(!ok)E.push(name);};
 function as(r,pj){UR=r;K_ROLE=r;if(pj){PROJ=pj;TIER="std";}}
 function wf(cb){var t0=Date.now();(function w(){var f=Q("#f54");if(f&&f.getAttribute("data-ok"))return cb(TXT54);if(Date.now()-t0>4000){E.push("内嵌页未加载 "+UR+"/"+cur);return cb("");}setTimeout(w,30);})();}
 var S=[];
 [["ld","kpano"],["ld","kpano09"],["ld","gap"],["ld","metrics"],["ld","qevents"],["gw","kpano"],["ex","gap"],["km","gap"],["pm","kpano"]].forEach(function(x){S.push(function(nx){as(x[0]);TXT54="";go(x[1]);wf(function(t){
  A(t.length>50,"iframe文本 "+x.join("/"));A(!BAN54.test(t),"iframe禁用词 "+x.join("/")+" "+(t.match(BAN54)||[""])[0]);A(!/undefined|NaN|@@/.test(t),"iframe占位 "+x.join("/"));
  if(x[1]=="metrics")A(t.indexOf(K_nearV()+"%")>=0&&t.indexOf("63%")<0,"P18 指标看板可写率");
  if(x[1]=="kpano"){A(t.indexOf("95%")>=0,"F14 已挂比例");A((x[0]=="pm"||x[0]=="gw")==(t.indexOf("未挂 142")<0),"F15 未挂入口按角色");}
  if(x[1]=="qevents")A(!/#2\d/.test(t)&&t.indexOf("QE-0106-02")>=0,"P17 质量事件编号");
  if(x[1]=="gap"){var c=gapCnt54();A(t.indexOf(c.o+"未补缺口")>=0,"F04 缺口页未补缺口数="+c.o);A(/2 月中下旬/.test(t)&&!/01-06～01-12|目标 80/.test(t),"F05 预计达标");A(t.indexOf("产品 全部")>=0,"F06 默认全部产品");
   A(/补完解锁|离解锁还差/.test(t),"F07 解锁说明");A(!/ISO × 供应链|日志与审计|王专家|李专家/.test(t),"F09 行来自 K_GAP");
   if(x[0]=="ex")A(gapSel54().every(rel54)&&gapSel54().length>0,"F08 专家默认与我相关");}
  nx();});});});
 /* 按格筛选生效、离开后不残留（F08） */
 S.push(function(nx){as("ld");K_openCell("SOC",9);var n=K_gopen().filter(function(g){return g.p=="SOC"&&g.d==9;}).length;A(cur=="gap"&&GAPC54&&gapSel54().length==n&&gapSel54().every(function(g){return g.p=="SOC"&&g.d==9;}),"F08 按格筛选生效");
  wf(function(t){A(t.indexOf("未关闭的 "+n+" 个")>=0,"F08 内嵌页只列该格");go("tasks");go("gap");A(!GAPF54&&!GAPC54&&!Q("#main .cf54"),"F08 离开后不残留");nx();});});
 S.push(function(nx){as("ex");GK54="pool";go("gap");A(gapSel54().every(function(g){return g.p=="SOC"||g.p=="IRE";}),"F15 专家待挂载池只本专业");GK54="";as("ex");go("pool");A(cur=="gap"&&GK54=="pool","F15 专家可进待挂载池");
  as("km");go("pool");A(cur=="gap"&&GK54=="pool","F01/F02 旧待挂载池入口改到新缺口页");go("onto");A(cur=="gap"&&GK54=="onto","F02 本体变更类别");go("review");A(cur=="gap"&&GK54=="rev","F02 知识审批类别");go("tasks");nx();});
 S.push(function(nx){fin4();nx();});
 function fin4(){
  /* F10 去处理打开对应任务卡 */
  as("ld");go("gap");gapTask54("g7");A(cur=="tasks"&&!!Q("#main .tk.hl54"),"F10 去处理定位任务卡");
  /* F11 F12 健康总览对 pm/gw 无死链、不越权 */
  ["pm","gw"].forEach(function(r){as(r);go("health");A(!QA('#main [data-go="order"],#main [data-go="gap"]').length,"F11 "+r+" 健康总览无缺口链接");
   A(!QA("#main [onclick]").some(function(a){return /order|K_gopen|'gap'/.test(a.getAttribute("onclick"));}),"F11 "+r+" 无卡点跳转");
   K_openCell("SOC",9);var dr=K_Q("#kdrw");A(cur=="health"&&dr&&!/批次|采集机|补齐方案/.test(dr.textContent)&&!dr.querySelector("[data-go]"),"F12 "+r+" 抽屉不越权");K_closeDrw&&K_closeDrw();});
  as("gw","G");go("p0-kb");A(!/× 电网|SOC 建设评估 · 01-16/.test(Q("#main").textContent),"F33 GRID-B 立项预检口径");
  as("ld");go("health");A(!/运行与审计|平台设置/.test(Q("#main").textContent),"F13/P26 健康总览旧页名");
  /* F16 F17 F19 F20 F21 F22 F24 F25 F27 F28 F30 F31 */
  A(D54.kpano.indexOf("每格“看缺口 →”")>=0,"F18 链接去向文案");A(["kpano","kpano09","metrics","qevents","gap"].every(function(k){return !BAN54.test(D54[k].replace(/<[^>]+>/g,""));}),"F34 内嵌页禁用词");A(D54.kpano09.indexOf('data-g54="kentry:KB-')>=0,"F16 条目编号");A(!K_GAP.some(function(g){return /SOC\.MO\./.test(g.ctl);}),"F17 控制项编号");
  A(K_MD.ack()[1].indexOf("退回")>=0,"F19 认可弹框可逐条退回");A(!T4(function(c){return c.kid=="onto";}).need,"F20 本体卡不随认可收卡");
  A(!T4(function(c){return c.kid=="blk54";}),"F21/P11 删除 DSM 第 6 章卡点卡");A(/01-12/.test(T4(function(c){return c.kid=="pre";}).ch),"F22 预计日统一");
  A(!T4(function(c){return c.kid=="sens54";})&&T4(function(c){return c.kid=="rule";}).go=="o:sens54","F24 r2 一张审批卡");
  A(/CB-0110-02/.test(K_GAP[0].path[0][2]),"F25 批次号");as("ex");go("tasks");A(/抽检/.test(Q("#main").textContent),"F27 专家抽检卡");as("km");go("kopsk");A(/派给专家/.test(Q("#main").textContent)&&!/QE-1229|QE-0108-01 告警/.test(Q("#main").textContent),"F26/F27/P17 知识运营");
  as("gw");go("intake");var ts=QA("#main #need button").map(function(b){return b.getAttribute("onclick");});A(ts.length>=2&&ts.every(function(x,i){return ts.indexOf(x)==i;}),"F28 现在最缺提示各不同");A(!/㉑ 复盘/.test(Q("#main").textContent),"F29 复盘编号");
  A(!T49.some(function(c){return /^01-(1[89]|2\d)$/.test(c.due)&&/下周/.test(c.dd);}),"F30 日期标签");A(T49.every(function(c){return !c.m||c.m<=15;}),"F31 卡片时长");
  as("ld");go("rules");A(!/受益章节/.test(Q("#main").textContent),"F03 排序口径");
  /* F32 健康总览、知识全景只给业务角色 */
  ["sa","au"].forEach(function(r){as(r);go("health");A(/看不到本页/.test(Q("#main").textContent),"F32 "+r+" 健康总览不可见");go("kpano");A(!Q("#f54"),"F32 "+r+" 知识全景不可见");});
  /* 项目侧 */
  A(!T49.some(function(c){return c.src=="MFG-C";}),"P01 无挂在 MFG-C 的卡");
  as("pm","A");CLST54.A=0;go("n5-close");var bt=Q("#main .cl54 .btnp");A(bt&&bt.disabled,"P03 未就绪不能发起删除");
  Q("#main .rdy54").click();for(var i=0;i<3;i++){var ad=Q("#main .adv54");if(ad)ad.click();}bt=Q("#main .cl54 .btnp");A(CLST54.A==4&&bt&&!bt.disabled,"P02 验收→复盘→归档→处置可走通");
  om("deli54");Q("#c54").value="BANK-A";Q("#k54").checked=true;ok54("BANK-A","deli4");
  as("ld");go("tasks");A(/删除终确认：BANK-A/.test(Q("#main").textContent),"P04 删除发起后业务负责人收到卡");go("deletions");A(!!QA("#main .btnp").filter(function(b){return /del54b/.test(b.getAttribute("onclick"));}).length,"P04 资料删除页出现待确认行");
  om("del54b");Q("#c54").value="BANK-A";Q("#k54").checked=true;ok54("BANK-A","delA");A(CLST54.A==6&&tdone(T4(function(c){return c.kid=="deli4A";})),"P04 终确认后收卡");
  T4del(function(c){return c.kid=="deli4A";});CLST54.A=0;delete K_DONE.deli4A;
  as("pm","A");go("n5-close");A(/业务负责人终确认/.test(Q("#main").textContent),"P05 处置分工");
  go("n3-report");var cr=Q("#main .bc54");cr=cr&&cr.parentNode;var loose=cr?[].filter.call(cr.querySelectorAll("*"),function(e){return e.id!="pjm54"&&!e.closest("#pjm54");}).reduce(function(L,e){[].forEach.call(e.childNodes,function(n){if(n.nodeType==3&&n.nodeValue.replace(/[›⇅\s]/g,"")&&n.parentNode.tagName!="A"&&!n.parentNode.classList.contains("sw54"))L.push(n.nodeValue);});return L;},[].filter.call(cr.childNodes,function(n){return n.nodeType==3&&n.nodeValue.replace(/[›\s]/g,"");}).map(function(n){return n.nodeValue;})):["无面包屑"];A(cr&&QA("#main .crumb a[data-go]").length>=3&&!loose.length,"P06 面包屑逐段可点 "+loose.join("|"));
  A(!QA("#pjm54 div").some(function(d){return /MFG-C/.test(d.textContent);}),"P07 切换列表不列 MFG-C");
  A(QA(".top .tb54 .g").length>=2&&!!Q('.top .tb54 [data-tb="系统"]')===false,"P08 pm 顶部图标条");as("ld");go("tasks");A(!!Q('.top .tb54 [data-tb="系统"] .mn div'),"P08 ld 顶部图标条含系统菜单");
  ["pm","gw","ld"].forEach(function(r){["A","G"].forEach(function(pj){as(r,pj);go("home");var el=Q('#main [data-go="tasks"][data-f]');var n=el?+el.getAttribute("data-n"):-1;go("tasks","",pj=="A"?"BANK-A":"GRID-B");
   A(n==mine().filter(function(c){return !tdone(c);}).length,"P09 "+r+"/"+pj+" 驾驶舱待办数与筛选一致");});});
  as("ld");go("tasks","","BANK-A");A(!mine().some(function(c){return c.kid=="pre54"||c.kid=="delc";}),"P10 项目筛选按项目");
  A(!/第 6 章/.test(T4(function(c){return c.kid=="rv54";}).t),"P11 改稿卡对上 DSM");
  go("projects");A(/SOC 建设评估/.test(Q("#main").textContent),"P12 我的项目有 BANK-A SOC");var pt=Q("#main").textContent;go("portfolio");pt+=Q("#main").textContent;A(!/42%|12%/.test(pt),"P13 进度一数一源");
  A(!/验收单盖章|逾期 2 天/.test(pt.split("MFG-C").slice(1).join("").slice(0,300)),"P14 MFG-C 阶段顺序");
  A(!T49.some(function(c){return c.who[0]=="ld"&&c.t=="结项报告签发";}),"P15 重复签发卡");
  as("gw");go("projects");A(!/团队负载/.test(Q("#main").textContent),"P16 顾问不看团队负载");
  A(/遏制中/.test(T4(function(c){return c.kid=="qe54";}).t),"P17 质量事件卡口径");
  as("ld");go("tasks");A(/质量事件\s*4/.test(Q("#rail").textContent),"P19 左栏未关闭数");
  as("sa");go("tasks");A(!/用户开通/.test(Q("#main").textContent)&&!Q('#main [data-go="kops"]'),"P20 系统管理员任务");
  as("au");go("tasks");A(/看不到本页/.test(Q("#main").textContent),"P21 审计员无任务页");
  as("ex");go("tasks");A(!/我要写的章节/.test(Q("#main").textContent),"P22 专家无章节块");
  as("pm");go("idx");A(/看不到本页/.test(Q("#main").textContent),"P23 页面目录仅业务负责人");as("ld");go("idx");A(!/运行与审计|头像/.test(Q("#main").textContent),"P23 页面目录新页名");
  go("deletions");A(!/验收后 30/.test(Q("#main").textContent),"P24 保留期口径");
  A(T4(function(c){return c.kid=="pre";}).i=="例","P25/F23 取舍卡归例外");
  as("ld","A");go("tasks");}
 var k=0;(function run(){if(k<S.length){var f=S[k++];try{f(run);}catch(e){E.push("v4 步骤异常 "+k+" "+e.message);run();}}
  else{E.forEach(function(e){ERR54.push("v4 "+e);});window.V4N54=E.length;var pr=document.createElement("pre");pr.id="st54v4";pr.textContent="V4 断言 "+NA+" 条 · 失败 "+E.length+" · 覆盖 "+Object.keys(NM).sort().join(",")+String.fromCharCode(10)+E.join(String.fromCharCode(10));document.body.appendChild(pr);UR="ld";K_ROLE="ld";PROJ="A";go("tasks");_st54v4();}})();};

/* ---------- 负责人 12-08“项目管理还是挤在一起”：项目栏项目管理五项各占一行 ---------- */
var _railProj54v4=railProj;railProj=function(){var h=_railProj54v4();
 var items=PMT54.map(function(x){var on=cur==x[0]||(x[0]=="docs"&&/^(docs|deliv)/.test(cur));
  return '<div class="ri'+(on?" on":"")+'" data-go="'+x[0]+'">'+x[1]+'<span class="sp"></span>'+(x[0]=="change"&&PROJ=="A"?'<span class="rn">1</span>':'')+'</div>';}).join("");
 return h.replace(/<div class="rcap">项目管理<\/div>[\s\S]*$/,'<div class="rcap">项目管理</div>'+items);};
/* ---------- 负责人 12-08 第二次“项目管理还是挤在一起”：与工序树分开成独立一组（分隔线 + 间距 + 图标 + 行高） ---------- */
var _railProj54v4b=railProj;railProj=function(){var h=_railProj54v4b(),IC={docs:"ed",plan:"cal",change:"flg",exc:"al",settings:"set"};
 h=h.replace('<div class="rcap">项目管理</div>','<div class="rsep pm54sep"></div><div class="rcap pm54cap">项目管理</div>');
 return h.replace(/<div class="ri(?: on)?" data-go="(docs|plan|change|exc|settings)">/g,function(m,k){return m.replace('class="ri','class="ri pm54ri')+SI(IC[k]);});};
/* ---------- 负责人 12-08：父子关系重排——“交付管理”（交付件/计划/变更/异常，可折叠）+“交付设置”（单项） ---------- */
var DM54=true;
var _railProj54v4c=railProj;railProj=function(){var h=_railProj54v4c(),KID=[["docs","交付件","ed"],["plan","计划与人日","cal"],["change","变更","flg"],["exc","异常处理","al"]];
 var isOn=function(k){return cur==k||(k=="docs"&&/^(docs|deliv|data)/.test(cur))||(k=="plan"&&cur=="weekly");};
 var inKid=KID.some(function(x){return isOn(x[0]);}),open=DM54||inKid;
 var kids=KID.map(function(x){return '<div class="ri pm54ri'+(isOn(x[0])?" on":"")+'" data-go="'+x[0]+'">'+SI(x[2])+x[1]+'<span class="sp"></span>'+(x[0]=="change"&&PROJ=="A"?'<span class="rn">1</span>':'')+'</div>';}).join("");
 var son=cur=="settings"||cur=="handover";
 var blk='<div class="rsep pm54sep"></div><div class="nd pm54nd'+(open?" open":"")+'" onclick="DM54=!DM54;rail()"><span class="car">'+SI("car")+'</span>交付管理'+(!open&&PROJ=="A"?'<span class="rn" style="margin-left:auto">1</span>':'')+'</div><div class="kids">'+kids+'</div>'+
  '<div class="nd pm54set'+(son?" on":"")+'" data-go="settings"><span class="car"></span>交付设置</div>';
 return h.replace(/<div class="rsep pm54sep"><\/div>[\s\S]*$/,blk);};
PMT54=PMT54.filter(function(x){return x[0]!="settings";}); /* 交付设置独立：页顶横条只留交付管理四项 */
/* ---------- 负责人 12-08 定：左栏只两项——“交付管理”（一页四页签：交付件/计划与人日/变更/异常处理）+“交付设置”（另一页） ---------- */
var _railProj54v4d=railProj;railProj=function(){var h=_railProj54v4d();
 var dm=/^(docs|deliv|data|plan|weekly|change|exc)/.test(cur),son=cur=="settings"||cur=="handover";
 var blk='<div class="rsep pm54sep"></div>'+
  '<div class="ri pm54ri pm54top'+(dm?" on":"")+'" data-go="docs">'+SI("ed")+'交付管理<span class="sp"></span>'+(PROJ=="A"?'<span class="rn">1</span>':'')+'</div>'+
  '<div class="ri pm54ri pm54top'+(son?" on":"")+'" data-go="settings">'+SI("set")+'交付设置<span class="sp"></span></div>';
 return h.replace(/<div class="rsep pm54sep"><\/div>[\s\S]*$/,blk);};
/* ---------- 负责人 12-08：交付管理、交付设置作为“项目管理”的子项展示（与“工序”同级的组标题） ---------- */
var _railProj54v4e=railProj;railProj=function(){var h=_railProj54v4e();
 return h.replace('<div class="rsep pm54sep"></div>','<div class="rsep pm54sep"></div><div class="rcap">项目管理</div>').replace(/ pm54top/g,' pm54top pm54kid');};
