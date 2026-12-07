# v4 内嵌页改造：在 build54v4.py 里 exec（ban 之后、组装 D54 之前）
def one(t, a, b, n=1):
    if t.count(a) != n:
        raise SystemExit(f"内嵌页计数不符 {t.count(a)}!={n}: {a[:50]}")
    return t.replace(a, b)

# F14 已挂到本体：142 / 2821 未挂 ≈ 5%，已挂 95%
i = k1.find("已挂到本体")
j = k1.rfind("87%", 0, i)
if i < 0 or j < 0 or i - j > 300:
    raise SystemExit("F14 未找到 87% 已挂到本体")
k1 = k1[:j] + "95%" + k1[j + 3:]
# F18 文案按角色说清链接去向
k1, nf = re.subn(r"能不能写看健康总览[^<]{0,40}", "能不能写：每格“看缺口 →”，专家、知识管理员、业务负责人直达缺口与补齐，其他角色到健康总览", k1, count=1)
if nf != 1:
    raise SystemExit("F18 文案未替换")
# F15 未挂 142 → 链到待挂载池（缺口页类别筛选）；pm/gw 由宿主去掉
k1 = one(k1, '<span class="sub"> 未挂 142 →</span>', '<span class="sub" data-g54="pool"> 未挂 142 →</span>')
# F16 条目编号必须在
if 'data-g54="kentry:KB-' not in k2 or 'data-g54="kentry:"' in k2:
    raise SystemExit("F16 条目编号仍为空")
# P18 指标看板可写率由宿主按当前进度填入
if mt.count(">63%<") < 1:
    raise SystemExit("P18 指标看板 63% 未找到")
mt = mt.replace(">63%<", ">@@NEAR@@%<")
# P17 质量事件编号统一
for a, b in [("#26", "QE-0106-02"), ("#24", "QE-0105-01"), ("#21", "QE-1230-01")]:
    qe = qe.replace(a, b)
    mt = mt.replace(a, b)
if re.search(r"#2[0-9]\b", qe):
    raise SystemExit("质量事件仍有旧编号")
# F04～F09 缺口页：数字、流向、趋势、行全部由宿主从 K_GAP 现算
gp, n1 = re.subn(r'<div class="kpis">.*?</div></div>', '<div class="kpis">@@KPI@@</div>', gp, count=1, flags=re.S)
svgs = re.findall(r"<svg.*?</svg>", gp, flags=re.S)
if n1 != 1 or len(svgs) < 2:
    raise SystemExit("缺口页结构变了")
# 负责人 12-08：流向图与趋势图保留 49 原样式，只把数字换成占位，由宿主从 K_GAP 现算
fl0 = svgs[0]
for a, b in [('class="big">42</text>', 'class="big">@@FO@@</text>'),
             ('class="big c">24</text>', 'class="big c">@@FA@@</text>'),
             ('>采集 15 · 核对 9</text>', '>@@FAS@@</text>'),
             ('class="big a">12</text>', 'class="big a">@@FH@@</text>'),
             ('class="big">6</text>', 'class="big">@@FR@@</text>'),
             ('class="big g">9</text>', 'class="big g">@@FD@@</text>'),
             ('>本周补齐</text>', '>已补齐</text>')]:
    fl0 = one(fl0, a, b)
tr0 = svgs[1]
for a, b in [('>目标 80%</text>', '>验收线 70%</text>'), ('>63%</text>', '>@@NEAR@@%</text>'),
             ('>预计 01-06～01-12 达标</text>', '>预计 2 月中下旬达标</text>')]:
    tr0 = one(tr0, a, b)
# 曲线整体下移 5 个点（今天 58%），目标线移到 70%（刻度 2.6px/点：80%→y46，70%→y72）
tr0 = re.sub(r'points="([^"]+)"', lambda m: 'points="' + " ".join(f"{x},{float(y) + 13:.1f}" for x, y in (q.split(",") for q in m.group(1).split())) + '"', tr0)
tr0 = one(tr0, '420,59.0"', '420,72.0"')
tr0 = one(tr0, 'y1="46.0" x2="430" y2="46.0"', 'y1="72.0" x2="430" y2="72.0"')
tr0 = one(tr0, '<text x="300" y="40.0"', '<text x="300" y="66.0"')
tr0 = one(tr0, '<rect x="374" y="42.0"', '<rect x="374" y="68.0"')
tr0 = re.sub(r'cy="90\.1+9*"', 'cy="103.2"', tr0)
tr0 = re.sub(r'<text x="246" y="80\.1+9*"', '<text x="246" y="93.2"', tr0)
tr0 = one(tr0, '<text x="280" y="90.0"', '<text x="280" y="103.0"')
tr0 = one(tr0, '<text x="20" y="166" class="t3">01-08</text>', '<text x="20" y="166" class="t3">11-27</text>')
gp = gp.replace(svgs[0], fl0, 1).replace(svgs[1], tr0, 1)
gp, n2 = re.subn(r'<div class="ch">SOC [^<]*可写率 <span class="sub">[^<]*</span></div>', '<div class="ch">@@TT@@</div>', gp, count=1)
gp, n3 = re.subn(r'<div class="ch">卡在人身上的 \d+ 个 <span class="sub">[^<]*</span></div>', '<div class="ch">@@HT@@</div>', gp, count=1)
gp, n4 = re.subn(r"(<table class=\"tbl\"><tr>.*?</tr>).*?</table>", r"\1@@ROWS@@</table>", gp, count=1, flags=re.S)
gp, n5 = re.subn(r'<p class="note">.*?</p>', '<p class="note">@@NOTE@@</p>', gp, count=1, flags=re.S)
gp = one(gp, "<th>补完 ↑</th>", "<th>补完解锁</th>")
if (n2, n3, n4, n5) != (1, 1, 1, 1):
    raise SystemExit(f"缺口页占位失败 {(n2, n3, n4, n5)}")
gp += ("<script>document.addEventListener('click',function(e){var a=e.target.closest('[data-v4]');"
       "if(a)parent.postMessage({v4:a.getAttribute('data-v4')},'*');});</script>")
