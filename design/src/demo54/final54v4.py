# v4 全站文本统一：在 build54v4.py 里 exec（对整份输出，含 v3 叠加层与内嵌页）
def fin(a, b, mn=1):
    global s
    c = s.count(a)
    if c < mn:
        raise SystemExit(f"全站替换计数不足 {c}<{mn}: {a[:50]}")
    s = s.replace(a, b)
    LOG.append((c, a[:50]))

fin("受益章节严重度 ÷ 预估工时", "紧迫度 ÷ 预估工时", 1)                      # F03
fin("SOC.MO.04 告警处置", "SOC.MET.05 告警分级与研判", 1)                     # F17
fin("SOC.MO.02 值班与交接", "SOC.OPS.02 值班与交接班", 1)                     # F17
fin("QE-1229-01", "IN-1229-03", 1)                                           # F26
fin("QE-0108-01 告警分级模板（修订）", "QE-0106-02 告警分级模板（修订）", 1)  # P17
fin("项目 ㉑ 复盘与沉淀", "项目 ⑳ 复盘与沉淀", 1)                             # F29
fin("验收后 30 日内", "结项后 30 日内", 2)                                    # P24
fin("过程在 运行与审计 · 指标看板", "过程在 指标看板（业务负责人）", 1)        # P26 / F13
fin("默认组合由负责人在平台设置定", "默认组合由业务负责人在 账户区 › 规则与阈值 定", 1)  # F13
fin("（负责人在 平台设置 › 知识规则 定）", "（业务负责人在 账户区 › 规则与阈值 定）", 1)  # F13
fin(">B-0104<", ">CB-0104-01<", 0)                                   # F25
fin(">B-0106<", ">CB-0106-01<", 0)
fin("B-0108", "CB-0110-02", 0)
fin('["头像","个人设置","me",A]', '["账户区","个人设置","me",A]', 1)  # P23
for a in ["B-0108", "SOC.MO.0", "受益章节严重度"]:
    if a in s:
        raise SystemExit("全站仍有旧口径 " + a)

# 负责人 12-08：“项目管理”改为“交付管理”（交付件/计划/变更/异常）+“交付设置”
for a, b in [
    ("项目管理 › 设置 › ", "交付设置 › "),
    ("项目管理 › ", "交付管理 › "),
    ('crumb:"项目管理",title:"设置"', 'crumb:"交付设置",title:"交付设置"'),
    ('crumb:"项目管理"', 'crumb:"交付管理"'),
    ('["项目管理",b[1],b[0],PJ]', '[b[0]=="settings"?"交付设置":"交付管理",b[0]=="plan"?"计划与人日":b[0]=="settings"?"交付设置":b[1],b[0],PJ]'),
    ("左栏下方“项目管理”", "左栏下方“交付管理”“交付设置”"),
    ("<b>项目管理</b><br>", "<b>交付管理 · 交付设置</b><br>"),
    ("<b>⑧ 项目管理</b>", "<b>⑧ 交付管理</b>"),
    ("工序树 · 项目管理", "工序树 · 交付管理 · 交付设置"),
    ("管</span>项目管理", "管</span>交付管理"),
]:
    assert a in s, a
    s = s.replace(a, b)

# 负责人 12-08：交付管理一页四页签——页签放在面包屑下面、标题上面
_a = 'sec.insertAdjacentHTML("afterbegin",\'<div class="tabs pmt54">\''
assert s.count(_a) == 1, _a
s = s.replace(_a, '(Q("#main .crumb")||sec).insertAdjacentHTML(Q("#main .crumb")?"afterend":"afterbegin",\'<div class="tabs pmt54">\'')
