/* ===================== v3：负责人 12-07 晚“全部按照建议”11 条 + 追加 7 问 + 统筹两次修正（B3 按字段、B5 驾驶舱项目管理三页签） ===================== */
var NOORD54=/selftest=1/.test(((performance.getEntriesByType("navigation")[0]||{}).name||location.href)+location.search)?1:0,TPJ54="",TCAT54="",FROMTASK54=0,GAPF54="",HASHBAD54=0,SIGN54={},CODES54=["BANK-A","GRID-B","MFG-C"];
function pcode54(k){var s=PROJ;PROJ=k;var c=k=="M"?"MFG-C":proj().code;PROJ=s;return c;}
function lk54(){return SI("lck");}function ed54(){return SI("ed");}
function viaChg54(){return '<a class="xs" data-go="change">经变更登记改 →</a>';}
function mark54(el){if(el.getAttribute("data-v"))return;el.setAttribute("data-v","1");el.insertAdjacentHTML("afterend",' <span class="chip c-c v54">已留痕 v+1</span>');}
function edt54(t){return '<span class="ed54" contenteditable="true" oninput="mark54(this)">'+t+'</span>';}

/* ---------- 第 1、7 条：可见性与左栏 ---------- */
V54.gap=["ex","km","ld"];
USR.pm.pf=0;USR.au.home="auditlog";K_ROLES.au.home="auditlog";
var R_RULE=I54("rules","规则与阈值","≡"),R_KOPS=I54("kopsk","知识运营","⚙"),R_PADM=I54("padmin","平台管理","⚙"),R_AUD=I54("auditlog","审计日志","▤"),R_DEL=I54("deletions","资料删除（只读）","⌫");
RAIL54.pm=[R_TASK,R_PRJ,C_KC,R_KP,R_HL,R_IN];
RAIL54.gw=[R_TASK,R_PRJ,C_KC,R_KP,R_HL,R_IN];
RAIL54.ex=[R_TASK,C_KC,R_KP,R_HL,R_GP,R_IN];
RAIL54.km=[R_TASK,C_KC,R_KP,R_HL,R_GP,R_IN,C_SYS,R_KOPS];
RAIL54.ld=[R_TASK,R_PRJ,C_KC,R_KP,R_HL,R_GP,R_IN,C_SYS,R_MT,R_QE];
RAIL54.sa=[R_TASK,C_SYS,R_PADM];
RAIL54.au=[C_SYS,R_AUD,R_DEL];
R_HL.on=["health","onto","pool","review"];
/* 第 4 条：设置入口只在左下账户区 */
acc54=(function(_a){return function(){var h=_a(),M=[];
 if(UR=="pm")M=[["规则与阈值","只读","go('rules')"],["保留期","只读","go('rules','dlv')"]];
 if(UR=="km")M=[["规则与阈值","提议","go('rules')"]];
 if(UR=="ld")M=[["规则与阈值","审批","go('rules')"],["保留期","审批","go('rules','dlv')"]];
 h=h.replace(/<div class="pi54" onclick="K_SETTAB[^"]*">[^<]*<span>[^<]*<\/span><\/div>/g,"");
 var add=M.map(function(m){return '<div class="pi54" onclick="'+m[2]+'">'+m[0]+'<span>'+m[1]+'</span></div>';}).join("");
 return h.replace('<div class="sep54">',add+'<div class="sep54">');};})(acc54);

/* ---------- 路由：旧入口按角色改道（运行与审计取消、平台设置拆分、48 缺口页统一到新页） ---------- */
var _go54v3=go;go=function(id,tab,f){
 if(id=="kops"){id={km:"kopsk",au:"auditlog",sa:"padmin",ld:"metrics"}[UR]||"health";if(id=="padmin"&&!tab)tab="run";}
 if(id=="psettings")id=UR=="sa"?"padmin":UR=="au"?"auditlog":"rules";
 if(id=="order"&&!NOORD54)id=V54.gap.indexOf(UR)>=0?"gap":"health";
 if(id=="tasks"){TPJ54=CODES54.indexOf(f)>=0?f:"";FROMTASK54=0;}
 if(!inProj(id)&&id!="tasks")FROMTASK54=0;
 return _go54v3.call(this,id,tab,f);};
var _selfTest54=selfTest;selfTest=function(){NOORD54=1;return _selfTest54.apply(this,arguments);};
["rules","padmin","kopsk","auditlog"].forEach(function(x){GLOBAL.push(x);});

/* ---------- 第 4 条：规则与阈值（产品与模块配置 + 交付规则 + 知识规则；知识管理员提议、业务负责人审批、敏感项审批卡） ---------- */
P.rules=function(){var md={pm:"ro",km:"prop",ld:"ap"}[UR];if(!md)return deny("规则与阈值");
 var act=md=="prop"?'<button class="btnp" onclick="K_om(\'prop\')">提议修改</button>':md=="ap"?'<button class="btnp" onclick="om(\'sens54\')">审批 r2（1 项敏感）</button>':'<span class="chip c-n">只读</span>';
 var S=function(){return ch("敏感 · 负责人审批卡","c-a");};
 var prod=tb([["SOC 安全运营中心建设评估","已上线 · 模块 v3","交付件 D1～D8 · 会议 5 场 · 工序 21 步",""],["IRE 应急响应能力评估","已上线 · 模块 v2","交付件 D1～D6 · 会议 4 场",""],["DSM、ISO、NSG","框架占位","需求未定义（v5.0 外）",""]],{h:["产品","状态","模块配置",""]})+
  '<div class="cap" style="margin:12px 0 6px">产品级流程模板（项目立项时按产品带入，项目里只改与默认不同的项）</div>'+
  tb([["工序模板","评估—设计类 21 步 · 收尾 验收 → 复盘 → 归档 → 处置","v3"],["会议模板","启动 · 访谈 · 中期汇报（含事实清单客户确认） · 方案评审 · 结项","v3"],["章节模板","差距报告 9 章 · 每章挂控制域与依据层","v3"],["内部评审链","顾问起草 → 项目经理复核 → 专家审阅 → 签署人签署","v2"]],{h:["模板","内容","版本"]});
 var dlv=tb([["质量门","签署前必过；勉强的段落只提示，不能写的段落要写理由",""],["资质边界","只出差距分析、符合性初判、整改建议",S()],["保留期","结项后 30 日内删除或返还（按告知模板）；r2 提议改 15 日",S()],["严格档","资料不出客户现场，只收客户书面同意后的去标识摘要卡",S()],["节点编号","顾问界面不显示；导出件、审计、依据清单保留",""]],{h:["规则","当前（r1 起）",""]});
 var kb='<div class="pnl flat"><table><tr><th>参数</th><th>说明</th><th>当前值</th></tr>'+K_RULES.map(function(r){return '<tr><td class="mono xs">'+r[0]+'</td><td>'+r[1]+'</td><td class="sm">'+r[2]+'</td></tr>';}).join("")+'</table></div>';
 var ver='<div class="pnl sm" style="line-height:2"><i class="l l-k"></i> <b class="mono">r1</b> 生效中<br><i class="l l-y"></i> <b class="mono">r2</b> 提议中（知识管理员 沈越 01-07）· 标签置信阈值 0.8 → 0.75 · 保留期 30 → 15 日（敏感）<br><span class="xs t3">改动写理由、升版本；敏感项生成业务负责人审批卡，批准前旧值继续生效；趋势线在生效当天打“口径变更”标记</span></div>';
 return head({crumb:"账户区 › 规则与阈值",title:"规则与阈值",sub:"产品与模块配置、交付规则（含保留期）、知识规则、公司模板合在一页 · 知识管理员提议 → 业务负责人审批 · 项目负责人只读",act:act})+
  tabs("rt",[["prod","产品与模块配置",prod],["dlv","交付规则",dlv],["kb","知识规则",kb],["tpl","公司模板",TPL54()],["ver","版本与审批",ver]]);};

/* ---------- 第 4 条：平台管理（系统管理员；统筹修正 B6：模板库移出） ---------- */
P.padmin=function(){if(UR!="sa"&&UR!="ld")return deny("平台管理");
 var acct=tb([["用户","48 人 · 统一登录 · 待开通 2（新入职顾问）",""],["角色授予","顾问 / 项目负责人 / 知识管理员 / 专家 / 系统管理员 / 安全审计员 / 业务负责人",ch("敏感 · 负责人审批卡","c-a")],["项目成员","非成员看不到项目（返回 404）",""]],{h:["项","当前",""]});
 var gw=tb([["模型","公司私有化部署白名单模型 2 个 · 2 / 2 在线"],["网关","全部调用经网关；机密级检测；严格档拒外部；日志不记原文"]],{h:["项","当前"]});
 var cfg='<div class="pnl flat">'+tb([["网关排队门槛",'<input class="in" style="width:90px" value="20">',"超出出例外卡给系统管理员"],["Agent 自动重试",'<input class="in" style="width:90px" value="3">',"之后转“卡住任务”卡给项目负责人"],["备份时间",'<input class="in" style="width:90px" value="02:00">',"每日；保留 30 份"],["应用日志保留",'<input class="in" style="width:90px" value="180 天">',"缩短为敏感项"]],{h:["配置","值","说明"]})+'</div><div class="row" style="margin-top:8px"><span class="xs t3">改动写理由、升版本；敏感项生成业务负责人审批卡</span><span class="sp"></span><button class="btnp" onclick="toast(\'已保存（留痕 v+1）；敏感项已生成负责人审批卡\')">保存</button></div>';
 var RP=[["网关排队","26 / 20",[4,6,5,8,12,19,26],1],["模型调用（今天）","3 412",[2100,2500,2800,3000,3100,3300,3412]],["Agent 卡住任务","1",[0,0,1,0,0,2,1]],["机密级拦截（本周）","3",[1,0,2,1,0,1,3]]];
 var run='<div class="g4">'+RP.map(function(k){return '<div class="pnl"'+(k[3]?' style="border-color:var(--amber)"':'')+'><div class="xs t3">'+k[0]+'</div><div class="row"><b style="font-size:22px'+(k[3]?';color:var(--amber)':'')+'">'+k[1]+'</b><span class="sp"></span>'+K_spark(k[2])+'</div></div>';}).join("")+'</div><div class="pnl sm t2" style="margin-top:12px;line-height:1.9">备份：最近成功 01-08 02:00 · 对象存储 61% · 两套模型 2 / 2 在线 · 超门槛的只出例外卡到“我的任务”</div>';
 return head({crumb:"系统 › 平台管理",title:"平台管理",sub:"系统管理员：用户与权限、模型与网关、运行配置、运行状况；改动留痕，敏感项负责人审批。模板文件只负责存储与备份，界面上不经手模板"})+
  tabs("pa",[["acct","用户与权限",acct],["gw","模型与网关",gw],["cfg","运行配置",cfg],["run","运行状况",run]]);};

function TPL54(){var km=UR=="km",ld=UR=="ld";
 return '<div class="row" style="margin-bottom:8px"><b class="sm">公司模板（Word / PPT / Excel 母版）</b><span class="sp"></span>'+(km?'<button class="btnp" onclick="toast(\'上传后自动检查程序锁定区（资质边界页脚、密级标识、修订说明位），缺一项即拒收；通过后生成业务负责人审批卡\')">上传新版本</button>':ld?'<button class="btnp" onclick="om(\'tplap54\')">审批 v2026.3</button>':'<span class="chip c-n">只读</span>')+'</div><div class="pnl flat">'+
  tb([["Word 报告母版","v2026.2",ch("生效中","c-g"),"封面、版本页、页眉页脚、样式","<a onclick=\"om('tpl54','Word 报告母版 v2026.2')\">预览</a>"],["Word 报告母版","v2026.3",ch("待业务负责人审批","c-a"),"版本页加“密级”栏 · 锁定区检查通过","<a onclick=\"om('tpl54','Word 报告母版 v2026.3')\">试导出</a> · <a onclick=\"om('tplcmp54')\">与 v2026.2 对比</a>"],["PPT 汇报母版","v2026.1",ch("生效中","c-g"),"中期、方案、结项三套版式","<a onclick=\"om('tpl54','PPT 汇报母版 v2026.1')\">预览</a>"],["Excel 台账母版","v2026.1",ch("生效中","c-g"),"资料台账、差距清单","<a onclick=\"om('tpl54','Excel 台账母版 v2026.1')\">预览</a>"]],{h:["母版","版本","状态","内容",""]})+
  '</div><div class="pnl sm t2" style="margin-top:12px;line-height:1.9">'+SI("lck")+' 程序锁定区：资质边界页脚、密级标识、修订说明位——上传时自动检查，缺了就拒收<br>知识管理员上传并维护版本，可“试导出”看效果并与上一版对比 → 业务负责人审批卡批准后生效（批准前旧版继续用）<br><span class="xs t3">四层：公司模板在这里 · 产品级流程模板在“产品与模块配置” · 客户指定模板在项目“设置 › 对外格式”上传（客户资料，随项目删除） · 项目级只改与默认不同的项。系统管理员只负责模板文件存储与备份。</span></div>';}
M.tplap54=function(){return dec54("模板审批 · Word 报告母版 v2026.3","知识管理员 沈越 01-07 上传：版本页加“密级”栏。锁定区检查通过；试导出 BANK-A 差距报告样张无版式错乱。",["批准，新导出起用 v2026.3","退回并写理由"],"提交");};
M.tplcmp54=function(){return mh("对比 · Word 报告母版 v2026.3 与 v2026.2")+tb([["版本页","增加“密级”栏",ch("改动","c-a")],["封面","无变化",ch("一致","c-n")],["页眉页脚","无变化（资质边界页脚锁定）",ch("一致","c-n")],["修订说明位","无变化（锁定）",ch("一致","c-n")]],{h:["部位","变化",""]})+mf("关闭","");};
/* ---------- 第 6 条 + 缺口：知识运营（知识管理员） ---------- */
P.kopsk=function(){if(UR!="km"&&UR!="ld")return deny("知识运营");
 var src=tb([["SRC-S3-04","某行业协会事件报告指引（新来源）",K_ch("待知识管理员批","y"),'<button class="btn" onclick="toast(\'已批准，加入采集机白名单（下次下发生效）\')">批准</button>'],["SRC-S1-12","国家标准公开目录",K_ch("白名单 · 每周比对","n"),""],["SRC-S2-07","行业监管通知页",K_ch("白名单 · 每日比对","n"),""]],{h:["来源","说明","状态",""]})+'<div class="xs t3" style="margin-top:6px">采集只在平台外采集机进行，只下载下发包内且在白名单里的公开网址；回传按批次哈希核对后走审核入库</div>';
 var bat=tb([["CB-0110-02","事件响应依据 3 条（条款清单补齐）",K_ST?K_ch("哈希一致 · 已自动发布","k"):K_ch("已下发 · 预计 01-10 回传","c")],["CB-0106-01","电力依据 6 条",K_ch("4 条发布 · 2 条暂无可用来源，每月重试","y")],["IN-0109-07","投料 3 份",K_ch("去标识通过 · 抽检 1 份","n")],["QE-1229-01","投料 1 份（完整拓扑）",K_ch("退回 · 原文未保存","n")]],{h:["批次","内容","结果"]});
 var poi='<div class="pnl sm" style="line-height:1.9">'+(K_DONE.poiap?K_ch("负责人已批 · 已回滚","k"):K_DONE.poi?K_ch("待负责人审批","y"):K_ch("知识管理员处置中","y"))+' QE-0108-01 告警分级模板（修订）· 已自动隔离 · 引用 2 处已通知<div style="margin-top:6px">'+J("进入投毒处置","poison")+'</div></div>';
 var met='<div class="g4">'+[["护栏抽检不通过率","2%",[4,3,3,2,2,2,2]],["依据层可用率","91%",[86,87,88,90,90,91,91]],["需求已定义率","88%",[70,76,80,84,86,88,88]],["专家一致率","92%",[88,90,91,91,92,92,92]]].map(function(k){return '<div class="pnl"><div class="xs t3">'+k[0]+'</div><div class="row"><b style="font-size:22px">'+k[1]+'</b><span class="sp"></span>'+K_spark(k[2])+'</div></div>';}).join("")+'</div>'+
  '<div class="pnl" style="margin-top:12px"><b class="h2">保鲜 · 到期续期</b><div class="row" style="margin-top:8px;gap:18px">'+K_ring(91,"cyan",76,"21/23")+'<div class="sm t2" style="line-height:1.8">本月到期 23 条：无异常自动续期 <b>21</b>（记审计）· 有异常出复核卡 <b>2</b>（给专家）<br><span class="xs t3">归档候选（180 天零引用）已改为知识管理员任务卡</span></div></div></div>';
 return head({crumb:"系统 › 知识运营",title:"知识运营",sub:"原“运行与审计”的知识部分：来源与采集 · 入库批次 · 投毒处置 · 运营指标；人要做的事仍以任务卡出现"})+
  tabs("ko",[["src","来源与采集",src],["bat","入库批次",bat],["poi","投毒处置",poi],["met","运营指标",met]]);};

/* ---------- 第 7 条 + 缺口：审计日志（安全审计员；筛选、时间范围、导出、哈希链校验、删除记录） ---------- */
P.auditlog=function(){if(UR!="au"&&UR!="ld")return deny("审计日志");
 var bar=HASHBAD54?'<div class="warn" style="border-color:var(--crim);margin-bottom:12px"><b style="color:var(--crim)">哈希链校验失败：第 12 377 条与上一条不连续（01-08 03:12）</b><div class="sm">已自动冻结该时段导出；业务负责人已收到任务卡。审计员只读，不能修改记录。</div></div>':'';
 var flt='<div class="pnl row" style="gap:10px;flex-wrap:wrap;margin-bottom:12px"><span class="sm t3">时间</span><select class="in" style="width:auto"><option>近 7 天</option><option>近 30 天</option><option>自定义…</option></select><span class="sm t3">动作</span><select class="in" style="width:auto"><option>全部</option><option>资料删除</option><option>签署</option><option>权限变更</option><option>自动发布</option><option>机密级拦截</option></select><input class="in" style="width:160px" placeholder="对象 / 项目代号"><input class="in" style="width:120px" placeholder="操作人"><button class="btn" onclick="toast(\'已筛选\')">筛选</button><span class="sp"></span><button class="btn" onclick="toast(\'哈希链校验通过：12 408 条，链头 sha256:7d2f…\')">校验哈希链</button><button class="btn" onclick="toast(\'已导出 CSV：只含时间、动作、长度、哈希、类别，不含原文\')">导出</button><a class="xs t3" onclick="HASHBAD54=1;go(\'auditlog\')">演示：模拟校验失败</a></div>';
 var log='<div class="pnl flat">'+tb([["01-08 10:12","自动发布","依据 3 条","长度 4 812 · sha256:9c1e… · 类别 SRC"],["01-08 09:40","自动续期","21 条","比对签字改动与反馈 · 无异常"],["01-08 09:02","资料删除","BANK-A 数据分级试点",DELD?"87 份 · 确认人 业务负责人 · sha256:51ab…":"项目负责人已发起 · 待业务负责人确认"],["01-07 17:20","权限变更","许晴 加入 BANK-A","审批卡 AP-0107-02"],["01-07 15:03","机密级拦截","投料 1 份","类别 拓扑 · 原文未保存"]],{h:["时间","动作","对象","记录（不记原文）"]})+'</div>';
 var del='<div class="row" style="margin-bottom:8px"><span class="sp"></span><button class="btn" onclick="toast(\'已导出删除记录（份数、哈希、确认人、确认书编号）\')">导出删除记录</button></div><div class="pnl flat">'+tb([["BANK-A 数据分级试点","87",DELD?"01-08 业务负责人":"待确认",DELD?"DC-0108-01":"—"],["MFG-C 历史试点","41","12-20 业务负责人","DC-1220-01"]],{h:["项目","份数","确认","确认书"]})+'</div>';
 return head({crumb:"系统 › 审计日志",title:"审计日志",sub:"只读；只记长度、摘要哈希、命中类别，不记客户原文"})+bar+flt+tabs("al",[["log","审计日志",log],["del","删除记录",del]]);};
T49.push({who:["ld"],L:0,i:"例",src:"系统",kid:"hash54",due:"今天",dd:"立即",t:"审计哈希链校验失败：第 12 377 条不连续",p:"已冻结该时段导出 · 请指定调查人并决定是否通报",go:"auditlog",b:"去处理"});

/* ---------- 第 2 条：资料删除（项目负责人在处置节点发起 → 业务负责人终确认 → 审计员只读） ---------- */
P.deletions=function(){if(UR!="ld"&&UR!="au")return deny("资料删除");var ro=UR=="au";
 var h=head({crumb:ro?"系统 › 资料删除":"我的项目 › 资料删除",title:"资料删除",sub:"兑现告知书承诺：项目负责人在收尾“处置”节点发起（输项目代号）→ 业务负责人在这里终确认（再输代号 + 确认声明）→ 生成删除确认书交客户签收；审计员只读",act:'<button class="btn" onclick="toast(\'已导出删除记录（份数、哈希、确认人、确认书编号）\')">导出删除记录</button>'});
 var R=[["BANK-A 数据分级试点","12-09 结项","01-08（今天）","87","林舟 01-07 发起",DELD?ch("已删除 · 确认书 DC-0108-01","c-g"):ch("待业务负责人确认","c-a"),!DELD&&!ro?'<button class="btnp" onclick="om(\'del54\')">删除确认</button>':""],
  ["MFG-C 数据分类分级","结项收尾","验收后 30 日内","193","—",ch("未到期","c-n"),""],
  ["GRID-B 数据安全合规差距","进行中 · 严格档","结项后 30 日内","摘要卡 4","—",ch("未到期","c-n"),""],
  ["BANK-A 数据安全管理体系","进行中","结项后 30 日内","146","—",ch("未到期","c-n"),""]];
 return h+'<div class="pnl flat">'+tb(R,{h:["项目","阶段","到期","份数","发起","状态",""]})+'</div><div class="dn" style="margin-top:12px">平台到期提醒、Agent 列清单；只有发起和终确认由人做。审计只记份数与哈希，不记原文。</div>';};
function conf54(title,body,code,ok){return mh(title)+'<div class="sm t2" style="line-height:1.9">'+body+'</div><div class="col" style="gap:8px;margin-top:12px"><label class="sm">输入项目代号 <b class="mono">'+code+'</b> 以确认<input class="in" id="c54" style="margin-top:4px" placeholder="'+code+'"></label><label class="sm"><input type="checkbox" id="k54"> '+ok[0]+'</label></div><div class="row" style="margin-top:14px"><span class="sp"></span><button class="btn" onclick="cm()">取消</button><button class="btnp" onclick="ok54(\''+code+'\',\''+ok[1]+'\')">'+ok[2]+'</button></div>';}
function ok54(code,kind){var v=(Q("#c54")||{}).value,k=(Q("#k54")||{}).checked;if(v!=code||!k){toast("项目代号不符，或未勾选确认声明");return;}cm();
 if(kind=="del"){DELD=1;toast("已删除 87 份；删除确认书 DC-0108-01 已生成，审计记份数与哈希");go(cur);}
 else if(kind=="deli"){toast("已发起；删除确认卡已到业务负责人“我的任务”");}
 else if(kind=="sign"){SIGN54[cur]=1;toast("已签署（代号与声明记入审计）");if(PG[cur])_fin54();}}
M.del54=function(){return conf54("删除确认 · BANK-A 数据分级试点","将删除 87 份客户资料（对象存储、项目区、知识区引用；备份按保留期轮转）。删除不可撤回；完成后生成删除确认书交客户签收。","BANK-A",["本人已核对删除清单，确认按告知书承诺删除并对此负责","del","确认删除"]);};
M.deli54=function(){return conf54("发起资料删除 · "+proj().code,"保留期到期后删除本项目客户资料；发起后由业务负责人终确认。客户签回的验收单、删除确认书不在删除范围。",proj().code,["本人确认验收、复盘、归档已完成，可以进入处置","deli","发起"]);};
M.sign54=function(a){var c=a?pcode54(a):proj().code;return conf54("签署 · "+c,"签署表示以签署人身份对本交付件担责；质量门已全部通过。签署后客户版只读，再改须起新版本。",c,["本人已审阅全文，确认内容为差距分析、符合性初判与整改建议，不构成测评或认证结论","sign","签署"]);};
var _fin54=fin;fin=function(){var o=PG[cur];if(o&&/签/.test((o.fin||"")+o.title)&&!SIGN54[cur]){om("sign54");return;}_fin54();};

/* ---------- 缺口：新任务卡、排序值、四类筛选、项目筛选 ---------- */
T49.push(
 {who:["ex"],L:2,i:"补",src:"知识中心",kid:"xp54",due:"01-13",dd:"下周三",t:"补经验：IRE × 应急响应 2 个演练踩坑案例",p:"GRID-B 项目组素材已去标识 · 你写 2 段做法并认可 · 补完可写率 +3.2%",m:40,go:"gap",b:"去补"},
 {who:["ex"],L:1,i:"审",src:"BANK-A",pj:"A",kid:"rv54",due:"今天",dd:"18:00",t:"改稿：差距报告第 6 章 专家意见 3 条",p:"顾问已按意见改稿，请复核改动处并认可",m:20,go:"n3-report",b:"去改稿"},
 {who:["pm"],L:1,i:"例",src:"BANK-A",pj:"A",kid:"blk54",due:"今天",dd:"中期前",t:"卡点例外：第 6 章知识不能写，选处理方式",p:"等补齐（预计 01-12）/ 本章改为访谈结论 / 删减本章并登记变更",m:10,go:"o:blk54",b:"去决定"},
 {who:["ld"],L:0,i:"例",src:"知识中心",kid:"qe54",due:"超时 2 小时",dd:"遏制时限 4 小时",t:"质量事件遏制超时：QE-0108-01",p:"条目已自动隔离，处置未在时限内完成；请升级或延长时限",m:10,go:"qevents",b:"去处理"},
 {who:["ld"],L:1,i:"审",src:"系统",kid:"sens54",due:"今天",dd:"敏感设置",t:"敏感设置审批：保留期 30 日 → 15 日（规则 r2）",p:"知识管理员 沈越 提议 · 批准前旧值继续生效 · 影响 4 个在办项目",m:10,go:"o:sens54",b:"去审批"},
 {who:["ld"],L:1,i:"审",src:"BANK-A",pj:"A",kid:"pre54",due:"01-09",dd:"明天",t:"先行启动：BANK-A SOC 建设评估（合同未签回）",p:"项目负责人申请 · 先行期间只做内部准备、不接收客户资料",m:10,go:"o:pre54",b:"去批"},
 {who:["ld"],L:1,i:"签",src:"MFG-C",pj:"M",kid:"sg54",due:"01-15",dd:"结项会",t:"签发结项报告：MFG-C 数据分类分级",p:"质量门已过 · 签发须输入项目代号并勾选确认声明",m:15,go:"o:sign54|M",b:"去签发"});
T49.forEach(function(c){if(c.who.length==1&&c.who[0]=="sa")c.i="例";});
function dec54(t,body,opts,ok){return mh(t)+'<div class="sm t2" style="line-height:1.9">'+body+'</div><div class="col" style="gap:6px;margin-top:10px">'+opts.map(function(o,i){return '<label class="sm"><input type="radio" name="d54"'+(i?"":" checked")+'> '+o+'</label>';}).join("")+'<textarea class="in" rows="2" placeholder="理由（审计只记哈希）"></textarea></div>'+mf(ok,"toast('已提交，留痕')");}
M.blk54=function(){return dec54("卡点例外 · BANK-A 第 6 章","差距报告第 6 章 事件响应与报告：知识不能写（依据缺 3 条，采集批次 CB-0110-02 预计 01-10 回传）。中期汇报 01-14。",["等补齐，本章最后写（预计 01-12 可写）","本章改为访谈结论，标注“依据待补”","删减本章，登记变更 BG-04"],"提交");};
M.sens54=function(){return dec54("敏感设置审批 · 规则 r2","知识管理员 沈越 提议：保留期 30 日 → 15 日；标签置信阈值 0.8 → 0.75。保留期是对客户的承诺，缩短只对新立项生效。",["批准（新立项起生效）","退回并写理由"],"提交");};
M.pre54=function(){return dec54("先行启动 · BANK-A SOC 建设评估","合同预计 01-15 签回；项目负责人申请 01-09 起先行内部准备（团队、计划、知识预检）。",["批准先行：只做内部准备，不接收客户资料","不批准，等合同签回"],"提交");};
M.tpl54=function(a){return mh("模板预览 · "+a)+'<div class="g2" style="grid-template-columns:1fr 1fr;gap:16px"><div class="pnl" style="min-height:220px"><div class="xs t3">封面</div><div style="margin-top:50px;text-align:center"><b>【客户名】数据安全差距分析报告</b><div class="xs t3" style="margin-top:8px">【公司名】 · 2027 年 1 月</div><div class="xs t3">密级：内部资料 · 仅限【客户名】</div></div></div><div class="pnl" style="min-height:220px"><div class="xs t3">版本页</div>'+tb([["v1.0","01-14","许晴","林舟"],["v0.9","01-10","许晴","陈岩"]],{h:["版本","日期","编写","审核"]})+'</div></div>'+mf("关闭","");};
M.ke54=function(a){var E={"KB-001842":["GB/T 22239-2019 8.1.5.4 集中管控","外部公共","S1","2019 版","长期",312],"KB-002317":["告警分级四级评分锚定","公司方法","专家认可（陈岩）","v3","2027-06",204],"KB-002590":["金融行业告警误报压降做法","公司实践","专家认可（陈岩）","v1","2027-03",88],"KB-003011":["某机构 SOC 成熟度白皮书要点","行业参考","S4","2025","2026-12",12]}[a]||["条目","—","—","—","—",0];
 return mh(a+" · "+E[0])+tb([["层",E[1]],["来源 / 认可",E[2]],["版本",E[3]],["有效期",E[4]],["近 90 天引用",String(E[5])],["挂到",'SOC.MET.05 告警分级与研判 · 检查点 1']],{h:["项","值"]})+'<div class="xs t3" style="margin-top:8px">引用来自哪些项目只对项目成员显示；原文只读</div>'+mf("关闭","");};
var CAT54={"签":"签署与确认","审":"审批与认可","例":"例外与处置","管":"例外与处置","补":"补资料","收":"补资料"};
var _mine54=mine;function mine0_54(){return _mine54().filter(function(c){return c.kid!="hash54"||HASHBAD54;});}
mine=function(){return mine0_54().filter(function(c){return (!TCAT54||CAT54[c.i]==TCAT54)&&(!TPJ54||c.src==TPJ54);});};
topen=function(){return mine0_54().filter(function(c){return !tdone(c);}).length;};
var _tcard54=tcard;tcard=function(c){var h=_tcard54(c),u=[8,4,2,1][c.L],v=(u/((c.m||30)/60)).toFixed(1);
 return h.replace('</span></div>','</span><span class="xs t3 rk54" title="排序值 = 紧迫度 ÷ 预估工时">排序值 '+v+'</span></div>');};
var _tgo54=tgo;tgo=function(i,j){var c=T49[i],to=j==null?c.go:c.sub[j][2];
 if(to.indexOf("o:")==0){var a=to.slice(2).split("|");om(a[0],a[1]);return;}
 _tgo54(i,j);if(inProj(cur)){FROMTASK54=1;post54();}};
var _om54v3=om;om=function(k,a){var m=Q("#mdl");if(m)m.classList.toggle("w54",["new","sched","tpl54"].indexOf(k)>=0);_om54v3(k,a);};
var _omd54v3=omd;omd=function(k,a){var m=Q("#mdl");if(m)m.classList.remove("w54");_omd54v3(k,a);
 if(k=="export"&&m){var g=PROJ=="G";m.querySelector(".row").insertAdjacentHTML("afterend",'<div class="pnl row" style="margin:10px 0"><span class="sm">本次用模板：<b>'+(g?"公司 Word 报告母版 v2026.2":"BANK-A 指定模板 v1（客户上传 12-08，已过机密级检测）")+'</b></span><span class="sp"></span><a class="sm" onclick="om(\'tpl54\',\''+(g?"Word 报告母版 v2026.2":"BANK-A 指定模板 v1")+'\')">预览封面与版本页</a><a class="sm" data-go="settings" data-gt="fmt">换模板 →</a></div>');}};

/* ---------- 追加第 7 问 + 缺口：缺口与补齐顶部说明、热力格跳转、专家“与我相关” ---------- */
var _Pgap54=P.gap;P.gap=function(){if(V54.gap.indexOf(UR)<0)return deny("缺口与补齐");
 return '<div class="pnl" style="margin-bottom:12px"><div class="row"><b>缺口怎么来的</b><span class="sp"></span>'+(UR=="ex"?'<span class="chip c-c">与我相关 ✓（默认）</span><a class="xs" onclick="toast(\'演示：切到“全部”\')">看全部</a>':'')+(GAPF54?'<span class="chip c-a">只看 '+GAPF54+'</span><a class="xs" onclick="GAPF54=\'\';go(\'gap\')">清除</a>':'')+'</div>'+
  '<div class="sm t2" style="margin-top:6px;line-height:1.9">① <b>按产品定义识别</b>：产品视图里选中的控制项 × 三问（有没有、新不新、靠不靠谱），任一不过就是缺口，不等项目来触发。<br>② <b>项目决定先补哪个</b>：按近期开工的项目和业务机会加权，排序值 = 紧迫度 ÷ 预估工时。<br>③ <b>立项预检</b>只列与本项目章节相关的缺口。</div></div>'+_Pgap54();};
var _koc54=K_openCell;K_openCell=function(p,d){if(V54.gap.indexOf(UR)<0||NOORD54){_koc54(p,d);return;}
 var n="";try{n=(K_DOM||[])[d]||"";}catch(e){}GAPF54=p+" × "+(typeof n=="string"&&n?n:"控制域 "+(d+1));go("gap");toast("已跳到缺口与补齐，只显示该格");};
/* 第 6 条：引用·复用、集中度并入知识全景 */
var _Pkp54=P.kpano;P.kpano=function(){var h=_Pkp54();if(V54.kpano.indexOf(UR)<0)return h;
 return h+'<div class="blk" style="grid-template-columns:repeat(2,minmax(0,1fr));gap:16px"><div class="pnl"><b class="h2">引用 · 复用</b>'+tb([["告警分级模板","37","01-07"],["SOC 事件分级与上报（依据摘录）","22","01-08"],["值班交接规范","0","新入库"]],{h:["条目","引用","最后引用"]})+'<div class="xs t3" style="margin-top:6px">180 天零引用 → 归档候选，以任务卡给知识管理员</div></div>'+
  '<div class="pnl"><b class="h2">专家 / 来源集中度</b><div class="sm t2" style="margin-top:6px;line-height:1.8">SOC × 监测与运营：实践知识 9 条里 8 条由陈岩一人认可<br>IRE × 事件响应：做法只来自 1 个项目</div><div class="xs t3" style="margin-top:6px">单点时提示并触发萃取任务；优先级低，先只显示</div></div></div>';};

/* ---------- 统筹修正 B5：驾驶舱“项目管理”块三页签；团队与客户关键人只在 设置 › 团队与转交 维护 ---------- */
function PMBLK54(g){
 var plan=g?'<div class="sm t2">人日 6 / 64 · 第 1 / 10 周 · 按计划</div>':'<div class="row" style="gap:18px;margin:2px 0 4px"><span><span class="kpi">46</span><span class="t3"> / 96 人日</span></span><span class="sm t2">进度 48% · 预测 102（超 6，待 BG-02 判定）</span></div>'+BURN(520);
 var biz=tb(g?[["合同金额",lk54()+" 立项后只读","—"],["启动 30%","关口① 后",ch("未到","c-n")]]:[["合同金额",lk54()+" 立项后只读","—"],["启动 30%","12-16",ch("已到账","c-g")],["中期 40%","关口②",ch("未到","c-n")],["验收 30%","关口③",ch("未到","c-n")]],{h:["项","挂在","状态"]})+'<div class="xs t3" style="margin-top:6px">金额与付款节点只能'+viaChg54()+'</div>';
 var risk='<div class="sm">'+(g?'<span class="chip c-c">基线草案</span> 启动会确认单签回后锁定':'<span class="chip c-g">基线 v1.0 已锁定</span> 12-16 确认单与授权书签回<div class="sm t2" style="margin-top:6px">锁定后的改动 3 条：BG-01 已纳入 · BG-02 待判定（+6 人日）· BG-03 已纳入</div><div class="sm t2" style="margin-top:6px"><span class="l l-y"></span> 风险：R-18 出境自评估报告未回收，影响 F-44</div>')+'</div>';
 return '<div class="pnl" style="grid-column:1/-1"><div class="row"><b>⑧ 项目管理</b><span class="sp"></span><a class="sm" data-go="plan">计划 →</a><a class="sm" data-go="change">变更登记册 →</a></div>'+tabs("pm54",[["plan","计划与人日",plan],["biz","商务与付款",biz],["risk","风险与变更",risk]])+'</div>';}
var _home54=P.home;P.home=function(){var h=_home54(),g=PROJ=="G";
 h=h.replace(/<div class="pnl"><b>⑥ 客户关键人<\/b>/,'<div class="pnl"><div class="row"><b>⑥ 团队与客户关键人</b><span class="chip c-n">只读</span><span class="sp"></span><a class="sm" data-go="settings" data-gt="team">维护 →</a></div>');
 h=h.replace('<b>⑤ 在等谁</b>','<div class="row"><b>⑤ 在等谁</b><span class="sp"></span><a class="sm" data-go="settings" data-gt="team">维护相关人 →</a></div>');
 return h;};

/* ---------- 统筹修正 B3：按字段的可编辑矩阵（立项录入，之后只在 设置 › 团队与转交 维护） ---------- */
function FM54(){var g=PROJ=="G",pm=UR=="pm"||UR=="ld";
 var row=function(f,v,how){return [f,v,how];};
 var K=g?[["分管领导（决策）","【姓名A】","授权书签字人"],["数据管理部（牵头）","【姓名B】",""]]:[["分管副行长（决策）","【姓名1】","授权书签字人"],["科技部总经理（牵头）","【姓名2】","已在签回确认单"],["风险部负责人（参与）","【姓名3】",""]];
 var R=[];
 K.forEach(function(k){var signed=!!k[2];R.push(row("客户关键人 · "+k[0],k[1]+(signed?' '+lk54():'')+' · 电话 '+(pm?edt54("010-****-1201"):"010-****-1201")+' · 角色 '+(pm?edt54(k[0].split("（")[0]):k[0].split("（")[0]),
  k[2]=="授权书签字人"?'联系方式、角色可改 · 姓名 '+lk54()+' 授权书签字人只能'+viaChg54():signed?'联系方式、角色可改 · 已在签回文件中：不能删、不能改名，只能 <a class="xs" onclick="toast(\'已登记客户换人：原人标“离任”，新人待补签\')">标离任 / 换人</a>':ed54()+' 全部可改，可删除'));});
 R.push(row("客户关键人 · 新增",pm?'<a class="xs" onclick="toast(\'已新增一行（留痕 v+1）\')">＋ 新增关键人</a>':"—",ed54()+" 可新增"));
 R.push(row("团队成员","林舟（项目经理 · 签署人）· 许晴 · 周宁 · 王立（记录）· 陈岩（专家）",ed54()+' 可增减；有未完成任务的人不能直接移除，先在上方“转交”'));
 [["项目代号",proj().code],["客户名",g?"【单位A】":"BANK-A（虚拟）"],["合同金额与付款节点","启动 30% · 中期 40% · 验收 30%"],["档位",(g?"严格档":"标准数据档")+"（升严格档另需客户书面同意）"],["范围与交付件清单","基线 v1.0"]].forEach(function(x){R.push(row(x[0],x[1],lk54()+" 立项后只读 · "+viaChg54()));});
 R.push(row("日程与会议","未开的会 "+ed54()+" 可改 · 已开的会 "+lk54()+" 只读",'未开的会在 <a class="xs" data-go="plan">计划</a> 改；已开的会纪要只能追加更正'));
 return '<div class="pnl flat" style="margin-top:12px"><div class="row" style="padding:12px 16px 4px"><b>项目主数据 · 按字段可改</b><span class="sp"></span><span class="xs t3">'+ed54()+' 可直接改，改动显示“已留痕 v+1”；'+lk54()+' 只读或经变更登记改</span></div>'+tb(R,{h:["字段","当前","能怎么改"]})+'</div>';}
function WHAT54(){return '<details class="exp" style="margin:0 0 12px"><summary>哪些能改（立项后）</summary><div class="sm t2" style="line-height:1.9;margin-top:6px">'+ed54()+' 客户关键人：可新增，联系方式和角色可改；已出现在签回文件里的人不能删、不能改名，只能标“离任 / 换人”；授权书签字人只能经变更登记改<br>'+ed54()+' 团队成员：可增减，转交走“团队与转交”；有未完成任务的人不能直接移除<br>'+lk54()+' 项目代号、客户名、合同金额与付款节点、档位、范围、交付件清单：立项后只读，只能经变更登记册改（升严格档另需客户书面同意）<br>'+ed54()+' 日程与会议：未开的会可改；已开的会只读，纪要只能追加更正<br>维护位置只有一处：项目 设置 › 团队与转交；驾驶舱、立项页只读并链过去。其余按框架第十六节第 6 条。</div></details>';}
/* 每个节点页按字段标（可改 / 只读 / 经变更登记改） */
var FR54={"p0-contract":[["范围要点、合同金额、付款节点","c"],["合同原件、已签回变更单","l"]],"p0-team":[["团队与客户关键人（在 设置 › 团队与转交 维护）","e"],["授权书签字人","c"]],"p0-kb":[["预检结果（平台按缺口自动更新）","l"]],
 "n1-meet":[["纪要正文（起新版本）","e"],["会上已确认结果、签回的授权书和确认单","l"]],"n2-prep":[["未开的访谈日程","e"],["已开的访谈","l"]],"n2-run":[["受访人书面更正的那一题","e"],["已确认的原始记录、导入的观察表原件","l"]],
 "n2-back":[["新到资料版本、回收状态","e"],["已归入原件、已拦截记录","l"]],"n3-facts":[["受影响的事实条目","e"],["客户在中期汇报上确认的事实","l"]],"n3-report":[["受影响章节（解锁写原因）","e"],["已发给客户的版本","l"]],
 "n5-close":[["归档包补件","e"],["已签回的验收单、已执行的处置","l"]]};
function fbar54(){var r=FR54[cur]||[["本页草稿（起新版本，逐处留痕）","e"],["已签回、客户已确认的记录，导入原件，外发登记","l"]];
 return '<div class="fb54">'+r.map(function(x){return '<span>'+(x[1]=="e"?ed54()+" 可改：":lk54()+(x[1]=="c"?" 只读 · ":" 只读，只能追加更正："))+x[0]+(x[1]=="c"?" "+viaChg54():"")+'</span>';}).join("")+'</div>';}

/* ---------- 追加第 6 问：项目设置三页签可编辑 ---------- */
P.settings=function(){var g=PROJ=="G",c=g?"【单位A】":"BANK-A",ro=!(UR=="pm"||UR=="ld");
 var team=F("handover")+FM54();
 var R=g?[["现场模式","严格档现场工具","离线包","随数据档位自动"],["交付件文字","一律占位符","客户真名","随数据档位自动"]]:[["现场模式","离线包","现场在线（内网接入）","林舟 · 客户现场不允许接入外部设备"],["访谈场次上限","20 场","标准档 12～20 场","林舟 · 按合同上限，含两家分行"],["内部评审","专家 ×2","专家 ×1（默认）","交付总监 · 专家负载超常值"]];
 var cust='<div class="pnl flat"><div class="row" style="padding:12px 16px 4px"><b>与默认不同的项</b>'+ch(String(R.length),"c-n")+'<span class="sp"></span><span class="xs t3">其余与产品默认一致，不列出</span><button class="btn" onclick="toast(\'从产品默认项里选一项改（留痕 v+1）\')">＋ 新增定制项</button></div>'+
  tb(R.map(function(r){return [r[0],'<b>'+edt54(r[1])+'</b>','<span class="t3">'+r[2]+'</span>','<span class="t2">'+r[3]+'</span>','<button class="btnt" onclick="toast(\'已恢复默认（留痕）\')">恢复默认</button>'];}),{h:["项","本项目（可改）","默认","谁改 · 理由",""]})+'</div>'+
  '<div class="pnl sm" style="margin-top:12px">'+lk54()+' 数据档位、范围、交付件清单不在这里改：'+viaChg54()+'（升严格档另需客户书面同意）</div>'+
  '<details class="exp"><summary>继承自（只读）</summary><div class="pnl flat" style="margin-top:8px">'+tb([["公司模板","Word 报告母版 v2026.2（规则与阈值 › 公司模板）"],["产品级流程模板","评估—设计类 v3（规则与阈值 › 产品与模块配置）"]],{h:["层级","内容"]})+'</div></details>';
 var fmt='<div class="g2" style="grid-template-columns:minmax(0,1fr) 300px;gap:16px"><div class="pnl flat">'+tb([
  ["报告模板",'<label class="sm"><input type="radio" name="tp54"'+(g?" checked":"")+'> 公司默认 Word 报告母版 v2026.2</label><br><label class="sm"><input type="radio" name="tp54"'+(g?"":" checked")+'> 客户指定：'+(g?"（未上传）":"BANK-A 指定模板 v1 · 12-08 上传")+'</label> <button class="btn" onclick="toast(\'上传后先过机密级检测；客户模板属客户资料，随项目删除\')">上传客户模板</button>',"客户级"],
  ["密级标注",'<input class="in" value="内部资料 · 仅限 '+c+'">',"客户级"],
  ["术语与客户叫法",'“不合规”→“差距”等 6 条 · 我方“数据出境”＝客户 '+edt54("“跨境传输”")+' <a class="xs" onclick="toast(\'已新增一条映射（留痕）\')">＋ 新增</a>',"客户级 + 公司级"],
  ["交付语言",'<select class="in" style="width:auto"><option>中文</option><option>中英对照</option><option>英文</option></select>',"客户级"],
  ["联合署名",'<label class="sm"><input type="checkbox"> 封面加客户联合署名</label> '+edt54("【客户牵头部门】"),"客户级"],
  ["修订说明","每次导出相对客户上次收到的版本自动生成","公司级 · 只读"]],{h:["项","本项目","层级"]})+'</div>'+
  '<div class="pnl"><div class="xs t3">预览 · 封面</div><div style="text-align:center;margin:26px 0"><b class="sm">'+c+' 数据安全差距分析报告</b><div class="xs t3" style="margin-top:6px">内部资料 · 仅限 '+c+'</div></div><div class="xs t3">版本页：版本 · 日期 · 编写 · 审核 · 密级（自动填）</div><a class="sm" onclick="om(\'tpl54\',\''+(g?"Word 报告母版 v2026.2":"BANK-A 指定模板 v1")+'\')">看大图 →</a></div></div>'+
  '<div class="xs t3" style="margin-top:6px">导出弹框显示“本次用模板”；客户级设置属客户资料，随项目删除；公司模板由知识管理员在“账户区 › 规则与阈值 › 公司模板”上传，业务负责人审批。</div>';
 var h=head({crumb:"项目管理",title:"设置",sub:"团队与转交（主数据唯一维护处）· 定制（只显示与默认不同的项）· 对外格式 · "+(ro?"你是只读":"可改，改动留痕 v+1")})+tabs("st",[["team","团队与转交",team],["custom","定制",cust],["fmt","对外格式",fmt]]);
 return ro?'<div class="ro">'+h+'</div>':h;};

/* ---------- 项目内左栏（第 3 条、追加第 1 / 5 问） ---------- */
var PMT54=[["docs","交付件"],["plan","计划与人日"],["change","变更"],["exc","异常处理"],["settings","设置"]];
var _railProj54=railProj;railProj=function(){var h=_railProj54(),on=PMT54.some(function(x){return x[0]==cur;});
 return h.replace(/<div class="rcap">项目管理<\/div><div class="pmg">[\s\S]*$/,'<div class="rcap">项目管理</div><div class="ri'+(on?" on":"")+'" data-go="docs">交付件 · 计划 · 变更 · 异常 · 设置<span class="sp"></span>'+(PROJ=="A"?'<span class="rn">1</span>':'')+'</div>');};
var _rail54v3=rail;rail=function(){_rail54v3();var u=USR[UR];if(!(inProj(cur)&&u.proj))return;
 var q=Q("#rail .gq");if(q){QA("span",q).forEach(function(s){if(/ai\(\)/.test(s.getAttribute("onclick")||""))s.remove();});q.style.gridTemplateColumns="repeat(3,1fr)";
  q.insertAdjacentHTML("beforebegin",'<div class="ri m1 back54" data-go="projects">← 我的项目</div>');}};

/* ---------- 每页后处理：面包屑、项目管理页签、任务筛选、隐藏节点编号、字段标注、发起删除 ---------- */
function hideNo54(root){var w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT,null),n,L=[];while((n=w.nextNode()))L.push(n);
 L.forEach(function(t){var s=t.nodeValue;if(!/[①-⑳㉑]/.test(s))return;var p=t.parentNode;
  if(p&&p.tagName=="B"&&/^[①-⑨] /.test(s))return;
  t.nodeValue=s.replace(/(关口)?([①-⑳㉑])\s?/g,function(m,g1,c){return g1?m:"";});});}
var _post54v3=post54;post54=function(){var f=Q("#f54");
 if(f&&!f.getAttribute("srcdoc")){var d=D54[f.getAttribute("data-d")];if(UR=="pm"||UR=="gw")d=d.replace(/<span class="sub"> 未挂 142 →<\/span>/,"");f.srcdoc=d;}
 _post54v3();var sec=Q("#main section.pg")||Q("#main");if(!sec)return;
 if(UR=="ld"&&["projects","portfolio","deletions"].indexOf(cur)>=0){var t=Q("#main .tabs54");
  if(!t){var a=Q("#main .hd");if(a)a.insertAdjacentHTML("afterend",'<div class="tabs tabs54"></div>');t=Q("#main .tabs54");}
  if(t)t.innerHTML=[["projects","项目列表"],["portfolio","项目总览"],["deletions","资料删除"]].map(function(x){return '<div class="tab'+(cur==x[0]?" on":"")+'" data-go="'+x[0]+'">'+x[1]+'</div>';}).join("");}
 if(inProj(cur)){var cr=Q("#main .crumb");
  if(cr&&!Q("#main .bc54")){var code=proj().code;
   cr.innerHTML='<span class="bc54">'+(FROMTASK54?'<a data-go="tasks">我的任务</a> › ':'<a data-go="projects">我的项目</a> › ')+'<b>'+code+'</b> <span class="sw54" title="切换项目" onclick="var m=Q(\'#pjm54\');m.style.display=m.style.display==\'block\'?\'none\':\'block\'">⇅</span> › </span>'+cr.innerHTML.replace(code+" › ","").replace(/^项目管理$/,"项目管理")+
    '<div id="pjm54" class="pjm54">'+PJL.map(function(x){return '<div onclick="pjGo(\''+x[0]+'\',\'home\')">'+x[1]+'</div>';}).join("")+'</div>'+(FROMTASK54?' <a class="sm back54b" data-go="tasks">← 回到我的任务</a>':'');}
  if(PMT54.some(function(x){return x[0]==cur;})&&!Q("#main .pmt54"))sec.insertAdjacentHTML("afterbegin",'<div class="tabs pmt54">'+PMT54.map(function(x){return '<div class="tab'+(cur==x[0]?" on":"")+'" data-go="'+x[0]+'">'+x[1]+(x[0]=="change"&&PROJ=="A"?' <span class="rn">1</span>':'')+'</div>';}).join("")+'</div>');
  if(PG[cur]&&stOf(cur)!="todo"&&!Q("#main .fb54")){var hd=Q("#main .hd");if(hd)hd.insertAdjacentHTML("afterend",fbar54());}
  if(/^p0-/.test(cur)&&!Q("#main details.w54")){var hd2=Q("#main .fb54")||Q("#main .hd");if(hd2)hd2.insertAdjacentHTML("afterend",WHAT54().replace('class="exp"','class="exp w54"'));}
  if(cur=="p0-team"&&!Q("#main .lk54")){var hd3=Q("#main details.w54");if(hd3)hd3.insertAdjacentHTML("afterend",'<div class="pnl sm lk54" style="margin-bottom:12px">'+lk54()+' 本页是立项时的录入记录（只读）。之后团队与客户关键人只在一处维护：<a data-go="settings" data-gt="team">设置 › 团队与转交 →</a></div>');}
  if(cur=="n5-close"&&!Q("#main .cl54")){var hd4=Q("#main .fb54")||Q("#main .hd");
   if(hd4)hd4.insertAdjacentHTML("afterend",'<div class="pnl cl54" style="margin-bottom:12px"><div class="row" style="gap:6px"><b>收尾顺序</b>'+[["验收","c-g"],["复盘","c-g"],["归档","c-c"],["处置","c-n"]].map(function(x){return ch(x[0],x[1]);}).join('<span class="t3">→</span>')+'<span class="sp"></span><span class="sm t2">处置按保留期倒计时：结项后 30 日（剩 30 天）</span>'+(UR=="pm"?'<button class="btnp" onclick="om(\'deli54\')">发起资料删除</button>':'<span class="xs t3">由项目负责人发起，业务负责人终确认</span>')+'</div></div>');}}
 if(cur=="tasks"&&!Q("#main .cat54")){var s=Q("#main .sum");var A=mine0_54().filter(function(c){return !TPJ54||c.src==TPJ54;});
  var cats=["签署与确认","审批与认可","例外与处置","补资料"],h='<div class="row cat54" style="gap:6px;margin:4px 0 10px"><span class="sm t3">分类</span>'+
   ["",].concat(cats).map(function(k){var n=A.filter(function(c){return !k||CAT54[c.i]==k;}).length;return '<span class="chip '+(TCAT54==k?"c-c":"c-n")+'" style="cursor:pointer" onclick="TCAT54=\''+k+'\';go(\'tasks\',\'\',TPJ54)">'+(k||"全部")+' '+n+'</span>';}).join("")+
   (TPJ54?'<span class="sp"></span><span class="chip c-a">只看 '+TPJ54+'</span><a class="xs" onclick="go(\'tasks\')">✕ 看全部</a>':'')+'</div>';
  if(s)s.insertAdjacentHTML("afterend",h);}
 if(UR=="pm"||UR=="gw"){hideNo54(Q("#main"));hideNo54(Q("#rail"));}};

/* ---------- v3 来源说明与自检补充 ---------- */
VS54.splice(VS54.length-2,2,
 ["规则与阈值（账户区；含产品与模块配置、交付规则、知识规则、公司模板）","v3 新画：负责人 12-07 晚第 4 条；公司模板按统筹修正 B6（负责人已同意）"],
 ["平台管理（系统管理员四页签）、知识运营（知识管理员）、审计日志 / 资料删除只读（安全审计员）","v3 新画：第 4、6、7 条拆分“运行与审计”"],
 ["驾驶舱 ⑧ 项目管理三页签、设置三页签可改、按字段可改矩阵","v3 新画：追加第 3、5、6 问 + 统筹修正 B3、B5"],
 ["配色","12-07 第 5、9 条：紫 = 严格档、绿 = 完成 / 已签、琥珀 = 要你动手、红 = 逾期 / 阻断 / 红线；令牌 frontend/src/theme.css 暗色版"]);
(function(){var t=Q("#vs54m table");if(t)t.innerHTML='<tr><th>区域</th><th>设计文件 · 版本</th></tr>'+VS54.map(function(r){return '<tr><td>'+r[0]+'</td><td>'+r[1]+'</td></tr>';}).join("");})();
NEWSRC.gap="12-07 第 4 条 + v3 追加第 7 问（缺口识别说明） · 来源：49-左栏与框架-v3 ③";
var _src54v3=src54;src54=function(id){var M={rules:"v3 新画 · 负责人 12-07 晚第 4 条（规则与阈值并入账户区）",padmin:"v3 新画 · 第 4 条（平台管理：系统管理员）",kopsk:"v3 新画 · 第 6 条（知识运营：原运行与审计知识部分）",auditlog:"v3 新画 · 第 7 条（审计日志：筛选、导出、哈希链校验）",deletions:"51-v1.0 资料删除 · v3 第 2 条（发起 / 终确认 / 只读）",settings:"51-v1.0 项目设置 · v3 追加第 6 问（三页签可改）+ 统筹修正 B3",home:"51-v1.0 驾驶舱 · v3 统筹修正 B5（⑧ 项目管理三页签）"};return M[id]||_src54v3(id);};
var _st54v3=st54;st54=function(){var E=[];function C(r,id,tag){UR=r;K_ROLE=r;try{go(id);}catch(e){E.push(tag+" 异常 "+e.message);return;}var tx=Q("#main").textContent;
  if(/undefined|NaN|\[object /.test(tx))E.push(tag+" undefined");if(/近期可写率|商机|⛔|够写|有短板|把握不大|够不够/.test(tx))E.push(tag+" 禁用词");if(/看不到本页/.test(tx)!=(tag.indexOf("拒")>=0))E.push(tag+" 可见性不符");}
 [["pm","rules"],["km","rules"],["ld","rules"],["sa","padmin"],["km","kopsk"],["au","auditlog"],["ld","auditlog"],["au","deletions"],["ld","deletions"],["ex","gap"],["ld","gap"],["sa","tasks"]].forEach(function(x){C(x[0],x[1],x.join("/"));});
 [["gw","rules"],["pm","gap"],["gw","gap"],["pm","deletions"],["pm","portfolio"],["gw","padmin"],["sa","rules"]].forEach(function(x){C(x[0],x[1],x.join("/")+" 拒");});
 PROJ="A";TIER="std";["pm","gw"].forEach(function(r){["home","settings","docs","plan","p0-team","p0-contract","n5-close","n3-report","tasks"].forEach(function(id){C(r,id,r+"/A/"+id);
  if(/[①-⑳㉑]\s?第/.test(Q("#main").textContent))E.push(r+"/"+id+" 节点编号未隐藏");});});
 UR="pm";go("home");if(!Q("#main [data-tab='pm54-biz']"))E.push("驾驶舱缺项目管理页签");if(/对话/.test(Q("#rail .gq").textContent))E.push("项目栏仍有对话");
 go("settings");if(!Q("#main .ed54"))E.push("设置无可改字段");go("n5-close");if(!Q("#main .cl54 .btnp"))E.push("处置节点缺发起删除");
 ["new","del54","deli54","sign54","blk54","sens54","pre54","tpl54","tplap54","tplcmp54","ke54"].forEach(function(k){try{om(k,"KB-002317");if(!Q("#mdl").innerHTML)E.push("弹框空 "+k);cm();}catch(e){E.push("弹框 "+k+" "+e.message);}});
 om("new");if(!Q("#mdl").classList.contains("w54"))E.push("新建项目弹框未加宽");cm();
 UR="ld";go("tasks");if(!Q("#main .cat54"))E.push("任务缺四类筛选");if(!Q("#main .rk54"))E.push("任务卡缺排序值");
 go("tasks","","BANK-A");if(QA("#main .tk").length&&mine().some(function(c){return c.src!="BANK-A";}))E.push("项目筛选无效");
 E.forEach(function(e){ERR54.push("v3 "+e);});_st54v3();};

/* 51 自检目录：v3 有意改道 / 收起的入口不算失败 */
function RED54(a){return ["kops","psettings","order"].indexOf(a[1])>=0;}
function HID54(a){return a[0]=="pm"&&(a[1]=="deletions"||a[1]=="portfolio");}
