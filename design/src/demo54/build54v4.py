"""54-全平台规划设计演示-v3：v2 + 负责人 12-07 晚“全部按照建议”11 条 + 追加 7 问 + 统筹修正。"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from extract import main_blocks, style  # noqa: E402

HERE = Path(__file__).parent
BASE = HERE / "inputs" / "51-平台整体演示-v1.0.html"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parents[1] / "screens" / "54-全平台规划设计演示-v4.html"
D50 = HERE / "inputs" / "50-知识全景-规划设计v3.html"
D51 = HERE / "inputs" / "51-指标看板与质量事件-v1.html"
D49 = HERE / "inputs" / "49-左栏与框架-v3.html"

s = BASE.read_text(encoding="utf-8")
LOG = []


def rep(old, new, n):
    global s
    c = s.count(old)
    if c != n:
        raise SystemExit(f"计数不符 {c}!={n}: {old[:60]}")
    s = s.replace(old, new)
    LOG.append((n, old[:50]))


# ---- 12-07 第 6 条：项目内统一称“驾驶舱” ----
rep("项目主页", "驾驶舱", 36)

# ---- 12-07 第 5 条：配色（只改颜色映射） ----
# 紫 → 只留严格档
rep('"管":"vio"', '"管":"cyan"', 1)
rep('c:"vio",i:"管"', 'c:"cyan",i:"管"', 1)
rep('style="background:var(--vio-d);color:var(--vio)">管</span>', 'style="background:var(--cyan-d);color:var(--cyan)">管</span>', 1)
rep('style="color:var(--vio)">v+1', 'style="color:var(--cyan)">v+1', 2)
rep('<div class="rcap" style="color:var(--vio)">演示说明', '<div class="rcap" style="color:var(--tx3)">演示说明', 1)
rep('stroke="var(--vio)" stroke-dasharray="2 3"', 'stroke="var(--tx2)" stroke-dasharray="2 3"', 1)
rep('fill="var(--vio)" font-size="10"', 'fill="var(--tx2)" font-size="10"', 1)
rep('<b style="color:var(--vio)">待定</b>', '<b style="color:var(--amber)">待定</b>', 1)
rep('flex:52;background:var(--vio)', 'flex:52;background:var(--amber)', 1)
rep('["部分符合",16,"vio"]', '["部分符合",16,"amber"]', 1)
rep('["部分符合",52,"vio"]', '["部分符合",52,"amber"]', 2)
rep('["低置信",3,"vio"]', '["低置信",3,"amber"]', 1)
rep('["低置信",6,"vio"]', '["低置信",6,"amber"]', 1)
rep('c:"vio",dash:1', 'c:"amber",dash:1', 1)
rep('["BG-02 +6（待判定）",6,"vio"]', '["BG-02 +6（待判定）",6,"amber"]', 1)
rep('["待判定",6,"vio"]', '["待判定",6,"amber"]', 1)
rep('<div class="pnl" style="border-color:var(--vio)"><b>v0.9', '<div class="pnl" style="border-color:var(--ln2)"><b>v0.9', 1)
rep('<div class="pnl" style="border-color:var(--vio);margin-bottom:14px"><b>v1.1', '<div class="pnl" style="border-color:var(--ln2);margin-bottom:14px"><b>v1.1', 1)
rep('"弹框":"c-v"', '"弹框":"c-n"', 1)
rep('"切换":"c-v"', '"切换":"c-n"', 1)
rep('<td><span class="chip c-v">\'+r[1]', '<td><span class="chip c-n">\'+r[1]', 1)
rep('<span class="chip c-v">\'+views[o.view]', '<span class="chip c-c">\'+views[o.view]', 1)
rep('<span class="chip c-v">统一工作台', '<span class="chip c-c">统一工作台', 1)
rep('ch("本会完成条件","c-v")', 'ch("本会完成条件","c-n")', 2)
rep('<div class="gate"><div class="row"><b>严格档 · ', '<div class="gate gs"><div class="row"><b>严格档 · ', 1)
rep('<span class="v-chip v-c-a" style="margin-left:auto">深度档 · 严格档', '<span class="v-chip v-c-s" style="margin-left:auto">深度档 · 严格档', 1)
rep('<span class="v-chip v-c-r">严格档</span>', '<span class="v-chip v-c-s">严格档</span>', 1)
# 绿 → 只留完成 / 已签
rep('<span class="v-chip v-c-k">未发现</span>', '<span class="v-chip v-c-n">未发现</span>', 2)
rep('<span class="v-chip v-c-k">高</span>', '<span class="v-chip v-c-c">高</span>', 2)
rep('<span class="v-chip v-c-k">在线</span>', '<span class="v-chip v-c-n">在线</span>', 1)
rep('<span class="v-chip v-c-k">进行中</span>', '<span class="v-chip v-c-c">进行中</span>', 1)
rep('ch("正常","c-g")', 'ch("正常","c-n")', 1)
rep('K_ch("正常","k")', 'K_ch("正常","n")', 1)
rep('ch("新增","c-g")', 'ch("新增","c-c")', 1)
rep('<span class="chip c-g">标准数据档</span>', '<span class="chip c-n">标准数据档</span>', 1)
rep('ch("标准数据档","c-g")', 'ch("标准数据档","c-n")', 1)
rep('K_ch("建议认可","k")', 'K_ch("建议认可","c")', 2)
rep('["白名单模型","2 / 2 在线","c-g"]', '["白名单模型","2 / 2 在线","c-n"]', 1)


# ======== v3 ========
def rep_any(old, new, mn=1):
    global s
    c = s.count(old)
    if c < mn:
        raise SystemExit(f"v3 计数不足 {c}<{mn}: {old[:60]}")
    s = s.replace(old, new)
    LOG.append((c, old[:50]))


# 第 5 条 用词
rep_any("近期可写率", "可写率")
rep_any("逐章“知识够不够写”的检查结果", "逐章可写率检查结果")
rep_any('"把握不大"', '"勉强"')
rep_any("商机", "业务机会")
rep_any("BAN=/可写率|业务机会|", "BAN=/近期可写率|商机|")
rep_any('if(cur!=a[1]&&a[1]!="chat")', 'if(cur!=a[1]&&a[1]!="chat"&&!(window.RED54&&RED54(a)))')
rep_any('if(/看不到本页/.test(Q("#main").textContent))', 'if(/看不到本页/.test(Q("#main").textContent)&&!(window.HID54&&HID54(a)))')
rep_any("近两周的客户会", "本周客户会 · 01-11～01-15")
rep_any("事实清单客户版迟签 3 天", "事实清单客户确认并入 01-14 中期汇报")
rep_any('[["审","审阅认可"],["签","签署决定"],["收","回收催收"],["补","补知识"],["例","例外"],["管","项目管理"]]', '[["签","签署与确认"],["审","审批与认可"],["例","例外与处置"],["管","例外与处置"],["补","补资料"],["收","补资料"]]')
# 第 9 条 状态色
rep_any('K_ring(91,"ok",76,"21/23")', 'K_ring(91,"cyan",76,"21/23")')
rep_any('K_ch("退回 · 原文未保存","k")', 'K_ch("退回 · 原文未保存","n")')
rep_any('K_ring(nv,nv>=70?"ok":"amber",82)', 'K_ring(nv,nv>=70?"cyan":"amber",82)')
rep_any('K_ch("知识管理员处置中","r")', 'K_ch("知识管理员处置中","y")')
rep_any('var K_STC={k:"k",', 'var K_STC={k:"c",')
# 追加第 4 问 图距
rep_any("justify-content:start;gap:18px", "justify-content:space-around;gap:40px")
# 统筹修正 B5：驾驶舱⑧⑨合成“项目管理”三页签；客户通讯录只一处维护
s2 = re.sub(r"\n h\+='<div class=\"pnl\"><b>⑧ 范围与变更</b>[^\n]*\n[^\n]*\n h\+='<div class=\"pnl\"><b>⑨ 商务与资源</b>[^\n]*\n",
            "\n h+=(window.PMBLK54?PMBLK54(g):'');\n", s, count=1)
if s2 == s:
    raise SystemExit("驾驶舱⑧⑨未替换")
s = s2
rep_any('J("客户通讯录","p0-team","cu")', 'J("客户通讯录（维护）","settings","team")')

# ---- v4 底稿替换（A 类 + 负责人 12-08 同意的 B 类） ----
exec((HERE / "patch54v4.py").read_text(encoding="utf-8"))
# ---- 标题 ----
s = re.sub(r"<title>.*?</title>", "<title>54-全平台规划设计演示-v4</title>", s, count=1, flags=re.S)


# ---- 新页面设计稿：原样取 div.main，只改配色、去掉右上重复的按钮、接上跳转 ----
def sub1(t, old, new, n):
    c = t.count(old)
    if c != n:
        raise SystemExit(f"设计稿计数不符 {c}!={n}: {old[:60]}")
    return t.replace(old, new)


def fix_css(c):
    c = sub1(c, ".up{color:var(--ok)", ".up{color:var(--cyan)", c.count(".up{color:var(--ok)") or 1)
    c = c.replace(".dn{color:var(--ok)}", ".dn{color:var(--cyan)}")
    c = c.replace(".light.ok i{background:var(--ok);box-shadow:0 0 8px var(--ok)}", ".light.ok i{background:var(--tx3);box-shadow:none}")
    c = sub1(c, "background:var(--ok);margin-right:6px}", "background:var(--cyan);margin-right:6px}", 1)
    c = sub1(c, "background:var(--vio-d);color:var(--vio);display:grid", "background:var(--s3);color:var(--tx);display:grid", 1)
    c = c.replace("box-shadow:0 12px 30px rgba(0,0,0,.5)", "box-shadow:0 12px 28px var(--obs)")
    return c


IFR_CSS = ("body{padding:0;background:var(--obs)}.main{padding:0 2px 8px}"
           "[data-g54]{cursor:pointer}[data-g54]:hover{text-decoration:underline}")
IFR_JS = ("<script>window.onerror=function(m){parent.postMessage({err54:String(m)},'*');};"
          "document.addEventListener('click',function(e){var a=e.target.closest('[data-g54]');"
          "if(a)parent.postMessage({g54:a.getAttribute('data-g54')},'*');});"
          "function h(){parent.postMessage({h54:document.documentElement.scrollHeight},'*');}"
          "addEventListener('load',function(){h();var l=[].map.call(document.querySelectorAll('[data-g54]'),"
          "function(e){return e.getAttribute('data-g54');});"
          "parent.postMessage({ok54:1,txt:document.body.textContent,links:l.filter(function(x,i){return l.indexOf(x)==i;})},'*');});"
          "addEventListener('resize',h);</script>")


def doc(css, main):
    main = re.sub(r'<div class="tr">.*?</div>', '<div class="tr"></div>', main, count=1, flags=re.S)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>' + css + IFR_CSS +
            "</style></head><body>" + main + IFR_JS + "</body></html>")


t50, t51, t49 = (p.read_text(encoding="utf-8") for p in (D50, D51, D49))
c50, c51, c49 = fix_css(style(t50)), fix_css(style(t51)), fix_css(style(t49))
m50, m51, m49 = main_blocks(t50), main_blocks(t51), main_blocks(t49)
assert len(m50) == 2 and len(m51) == 2 and len(m49) == 3

k1 = m50[0]
k1 = sub1(k1, "<small>看够不够 →</small>", '<small data-g54="health">看够不够 →</small>', k1.count("<small>看够不够 →</small>"))
k1 = sub1(k1, '<td class="dn">09 安全监测与运营', '<td class="dn" data-g54="kpano09">09 安全监测与运营', 1)
k1 = k1.replace('<td class="dn">', '<td class="dn" data-g54="toast:演示只展开“09 安全监测与运营”一个控制域">')
k2 = sub1(m50[1], '<span class="lk">知识全景</span>', '<span class="lk" data-g54="kpano">知识全景</span>', 1)
mt = sub1(m51[0], '<span class="lk2">看健康总览 →</span>', '<span class="lk2" data-g54="health">看健康总览 →</span>', 1)
mt = sub1(mt, '<div class="light bad">', '<div class="light bad" data-g54="qevents">', 1)
mt = sub1(mt, 'stroke="var(--ok)" stroke-dasharray="3 4"', 'stroke="var(--tx3)" stroke-dasharray="3 4"', 1)
mt = sub1(mt, 'stroke="var(--vio)"', 'stroke="var(--tx2)"', 1)
mt = sub1(mt, '<i style="background:var(--vio)"></i>抽检', '<i style="background:var(--tx2)"></i>抽检', 1)
qe = sub1(m51[1], '<span>投毒处置 <em class="n">1</em></span>', '<span data-g54="poison">投毒处置 <em class="n">1</em></span>', 1)
qe = sub1(qe, 'stroke="var(--vio)"', 'stroke="var(--tx2)"', 1)
qe = sub1(qe, '<i style="background:var(--vio)"></i>Agent 版本', '<i style="background:var(--tx2)"></i>Agent 版本', 1)
gp = m49[2]
gp = sub1(gp, '<span class="go">去处理</span>', '<span class="go" data-g54="tasks">去处理</span>', gp.count('<span class="go">去处理</span>'))
gp = sub1(gp, 'y2="46.0" stroke="var(--ok)"', 'y2="46.0" stroke="var(--tx3)"', 1)

def ban(t):
    for a, b in [("近期可写率", "可写率"), ("⛔不能写", "不能写"), ("⛔", ""), ("看够不够 →", "看缺口 →"),
                 ("够不够写看健康总览", "能不能写看健康总览"), ("够写", "可写"), ("有短板", "勉强"), ("把握不大", "勉强")]:
        t = t.replace(a, b)
    return t


k1 = k1.replace('<small data-g54="health">看够不够 →</small>', '<small data-g54="gap">看够不够 →</small>')
k2 = re.sub(r'<td><span class="code">(KB-\d+)</span></td><td>', r'<td><span class="code">\1</span></td><td data-g54="kentry:\1">', k2)
for a, b in [("10-26", "01-08"), ("王专家", "陈岩"), ("李专家", "陈岩"), ("12-15", "01-14"), ("12-20", "01-11"), ("12-11", "01-07")]:
    gp = gp.replace(a, b)
qe = qe.replace("#27", "QE-0108-01")
mt = mt.replace("#27", "QE-0108-01")
k1, k2, mt, qe, gp = (ban(x) for x in (k1, k2, mt, qe, gp))
exec((HERE / "iframe54v4.py").read_text(encoding="utf-8"))
D = {"kpano": doc(c50, k1), "kpano09": doc(c50, k2), "metrics": doc(c51, mt), "qevents": doc(c51, qe), "gap": doc(c49, gp)}
for k, v in D.items():
    if re.search(r"var\(--vio", re.sub(r"\.av\{[^}]*\}|--vio(-d)?:[^;]*;", "", v.split("</style>")[1])):
        raise SystemExit(f"{k} 仍有紫色")
djs = "var D54=" + json.dumps(D, ensure_ascii=False).replace("</", "<\\/") + ";\n"

css = (HERE / "overlay54v3.css").read_text(encoding="utf-8") + "\n" + (HERE / "overlay54v4.css").read_text(encoding="utf-8")
js = (HERE / "overlay54v3.js").read_text(encoding="utf-8")
js = js.replace("/* ---------- 启动", (HERE / "overlay54v3b.js").read_text(encoding="utf-8") + "\n" + (HERE / "overlay54v4.js").read_text(encoding="utf-8") + "\n/* ---------- 启动", 1)
dump = (HERE / "dump54.js").read_text(encoding="utf-8")

assert s.count('var UR="pm";') == 1 and s.count('var K_ROLE="km",') == 1
s = s.replace('var UR="pm";', 'var UR="ld";').replace('var K_ROLE="km",', 'var K_ROLE="ld",')  # 负责人 12-07：默认打开业务负责人（五块全显示）
assert s.count("</head>") == 1
s = s.replace("</head>", "<style>\n" + css + "\n</style>\n</head>")
i = s.rfind("</body>")
s = s[:i] + "<script>\n" + djs + js + "\n" + dump + "\n</script>\n" + s[i:]
exec((HERE / "final54v4.py").read_text(encoding="utf-8"))
OUT.write_text(s, encoding="utf-8")

print("写出", OUT, OUT.stat().st_size, "字节；替换", len(LOG), "组")
