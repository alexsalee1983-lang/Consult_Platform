"""六期 v10 对齐第 2 步：比对 v10 元素清单（v10-inventory.cjs 的 json）与平台实抽（e2e/v10-diff.spec.js 的 json），出差异表 md。

用法：python frontend/scripts/v10-diff-md.py v10inv.json v10app.json docs/v10对齐核对-2026-12-22.md
候选差异由本脚本自动产出；归类 A/B/C/D 的规则见 classify()，拿不准按 B；人工复核结论写在 OVERRIDES。
A 缺/不符  B 平台多出（合理改进，待批）  C 平台多余应删  D v10 自身占位或矛盾（待批）。
"""
import json
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

inv_f, app_f, out_f = sys.argv[1:4]
V = json.load(open(inv_f, encoding="utf-8"))
A = json.load(open(app_f, encoding="utf-8"))
ROOT = Path(__file__).resolve().parents[2]
RN = {"gw": "顾问", "pm": "项目经理", "ex": "知识专家", "km": "知识管理员", "ld": "部门负责人", "sa": "系统管理员", "au": "审计员"}

# v10 页 id → 平台路由（取自 src/v10Walk.js）
WALK = {m[0]: m[1] for m in re.findall(r'"?([\w-]+)"?:\s*(?:`|")([^`"]+)(?:`|")', (ROOT / "frontend/src/v10Walk.js").read_text(encoding="utf-8")) if m[0] != "P"}
WALK = {k: v.replace("${P}", "/project/C") for k, v in WALK.items()}

# 禁用旧词（术语表第二节第 4 列）
BANNED = set()
for ln in (ROOT / "docs/术语表.md").read_text(encoding="utf-8").splitlines():
    c = [x.strip() for x in ln.split("|")]
    if len(c) > 6 and re.match(r"^T\d+", c[1]) and c[4] not in ("", "—"):
        for w in re.split(r"[、，,；;/]", re.sub(r"[（(][^）)]*[）)]", "", c[4])):
            w = w.strip()
            if len(w) >= 2:
                BANNED.add(w)

ORDER = [
    ("首页", ["projects", "portfolio", "deletions"]),
    ("我的任务", ["tasks"]),
    ("驾驶舱", ["home", "docs", "plan", "change", "exc", "strict"]),
    ("工序页", ["p59-overview", "p59-sources", "p59-kickoff-pack", "p59-kickoff-mtg", "p59-survey-prep", "p59-onsite", "p59-mid-pack", "p59-import", "p59-mid-mtg", "p59-plan-pack", "p59-plan-mtg", "p59-close-pack", "p59-close-mtg", "p59-wrapup", "p59-monthly", "p59-team", "settings-custom", "settings-format"]),
    ("知识中心", ["kpano", "kprod", "kdom", "health", "gap", "intake", "kopsk"]),
    ("管理规则", ["me", "rules-prod", "rules-deliv", "rules-kb", "rules-ver", "p59-templates", "padmin", "auditlog", "metrics", "qevents", "403", "404"]),
]
PAGE_NO = {p: i + 1 for i, p in enumerate(p for _, ps in ORDER for p in ps)}
NAV = {"任务", "项目", "知识", "系统", "顾问对话", "1"}


def nz(s):
    return re.sub(r"[\d\s\W_]+", "", s, flags=re.U).lower()


def like(a, b):
    a, b = nz(a), nz(b)
    if not a or not b:
        return a == b
    return a == b or (min(len(a), len(b)) >= 2 and (a in b or b in a)) or SequenceMatcher(None, a, b).ratio() >= 0.75


def split_btn(s):
    t, _, d = s.partition(" ⟶ ")
    return t.strip(), d.strip()


def dyn(t):
    """卡片里的虚拟数据按钮（长文本、含中点、含项目代码），只比结构不比文字。"""
    return len(t) > 28 or "·" in t or re.search(r"[A-Z]{2,}-[A-Z0-9]|\d{2}-\d{2}|R-\d+|CR-\d+|QE-\d+", t) is not None


def v10_path(d):
    m = re.match(r"→([\w-]+)(?:#([\w-]+))?", d)
    if not m or m.group(1) not in WALK:
        return None
    return WALK[m.group(1)].split("?")[0].split("#")[0]


def app_path(d):
    return d.split("?")[0].split("#")[0]


def same_route(vp, ap):
    norm = lambda p: re.sub(r"/project/[^/]+", "/project/C", p).rstrip("/") or "/"
    return norm(vp) == norm(ap)


def strip_tab(t):
    return re.sub(r"\s*\d+\s*$", "", t).strip()


def app_views(page, tab, roles):
    """返回 (合并后的平台元素, 说明, 无权限身份)。"""
    ap = A.get(page)
    out = {"h1": [], "panels": [], "tabs": [], "segs": [], "buttons": [], "tables": [], "charts": 0}
    miss_tab, denied = False, []
    if not ap:
        return None, "平台无此落点", denied
    use = [r for r in roles if r in ap["roles"]]
    note = ""
    if page == "403":
        use = [r for r in use if r == "gw"]
    if not use:
        use = list(ap["roles"])
        note = "v10 该页的身份在平台无测试账号，改用 " + "、".join(RN[r] for r in use) + " 近似比对"
    for r in use:
        b = ap["roles"][r]["base"]
        if b.get("error") or any("只有" in h or "无权限" in h for h in b.get("h1", [])) and page != "403":
            denied.append(r)
            continue
        src = b
        if tab:
            tabs = ap["roles"][r].get("tabs", {})
            hit = next((k for k in tabs if like(strip_tab(k), tab) and not tabs[k].get("error")), None)
            if hit:
                src = tabs[hit]
            else:
                miss_tab = True
                for k, tv in tabs.items():  # 取不到页签：并入该页所有页签，避免大量误报
                    for f in ("panels", "segs", "buttons", "tables"):
                        out[f] += tv.get(f, [])
        for f in ("h1", "panels", "tabs", "segs", "buttons", "tables"):
            out[f] += src.get(f, [])
        out["charts"] = max(out["charts"], src.get("charts", 0))
    for f in out:
        if isinstance(out[f], list):
            out[f] = list(dict.fromkeys(out[f]))
    if not [r for r in use if r not in denied]:
        return None, note, denied
    out["_miss_tab"] = miss_tab
    return out, note, denied


items = defaultdict(list)  # page → [(cls, element, v10, app, advice)]
stat = defaultdict(lambda: defaultdict(int))
elcnt = {}


def add(page, cls, el, v, a, adv):
    items[page].append((cls, el, v, a, adv))
    stat[page][cls] += 1


by_page = defaultdict(list)
for k, v in V["inv"].items():
    pg, _, tab = k.partition(" · ")
    by_page[pg].append((tab, v))

for pg, lst in by_page.items():
    v10tabs = [t for t, _ in lst if t]
    for tab, v in lst:
        label = pg + (f" · {tab}" if tab else "")
        roles = v["roles"]
        app, note, denied = app_views(pg, tab, roles)
        if denied and not any(i[1] == f"{pg} 身份" for i in items[pg]):
            if note:  # #2037：v10 该页不限身份（账户区规则页等），比对时借用全部身份；平台按页面权限表拒绝的身份不算缺，记 D 待负责人确认
                add(pg, "D", f"{pg} 身份", "v10 未限身份（借用 " + "、".join(RN[r] for r in denied) + " 比对）", "平台按页面权限表不开放", "按三权分立保持不开放，待负责人确认")
            else:
                add(pg, "A", f"{pg} 身份", "、".join(RN[r] for r in denied) + " 可进入", "平台拒绝访问或抽取失败", "核对页面权限与演示身份表，开放或写明理由")
        if app is None:
            if not denied and not any(i[1] == f"{pg} 整页" for i in items[pg]):
                add(pg, "A", f"{pg} 整页", "页面存在", note or "平台无落点", "补页面或落点")
            continue
        if app.pop("_miss_tab"):
            add(pg, "A", f"{pg} 页签", f"页签「{tab}」", "平台无同名页签", "补页签或改名")
            if tab != v10tabs[0]:
                continue  # 平台无此页签：内容只在首个页签处与整页比一次，避免重复条目
        pre = f"{label}："
        # 标题
        vh = [h for h in v["h1"] if not re.match(r"(早上|下午|晚上|中午)好", h)]
        for h in vh:
            if not any(like(h, x) for x in app["h1"] + app["panels"]):
                add(pg, "A", pre + "标题", h, " / ".join(app["h1"]) or "（无）", "改标题与 v10 一致")
        # 区块
        for p in v["panels"]:
            if not nz(p):
                continue
            if not any(like(p, x) for x in app["panels"] + app["h1"] + app["segs"]):
                add(pg, "A", pre + "区块", p, "（无）", "补区块")
        for p in app["panels"]:
            if nz(p) and not any(like(p, x) for x in v["panels"] + v["h1"]) and not dyn(p):
                add(pg, "B", pre + "区块", "（无）", p, "平台多出区块，待批")
        # 切换
        for s in v["segs"]:
            vo = [o for o in s.split("|") if nz(o)]
            best = max(app["segs"], key=lambda g: sum(any(like(o, x) for x in g.split("|")) for o in vo), default="")
            ao = best.split("|") if best else []
            for o in vo:
                if not any(like(o, x) for x in ao):
                    add(pg, "A", pre + "切换项", o + f"（{s}）", "（无）" if not best else f"同组：{best}", "补切换项")
            for o in ao:
                if best and nz(o) and not any(like(o, x) for x in vo):
                    add(pg, "B", pre + "切换项", f"同组：{s}", o, "平台多出切换项，待批")
        # 页签（页面级）
        if v10tabs and tab == v10tabs[0]:
            at = [x for g in app["tabs"] for x in g.split("|")]
            for t in v10tabs:
                if not any(like(strip_tab(t), strip_tab(x)) for x in at):
                    add(pg, "A", f"{pg} 页签条", t, "（无）：" + "|".join(at), "补页签")
            for x in at:
                if not any(like(strip_tab(t), strip_tab(x)) for t in v10tabs):
                    add(pg, "B", f"{pg} 页签条", "（无）", x, "平台多出页签，待批")
        # 表头
        for t in v["tables"]:
            cols = [c for c in t.split("|") if nz(c)]
            best = max(app["tables"], key=lambda g: sum(any(like(c, x) for x in g.split("|")) for c in cols), default="")
            ac = best.split("|") if best else []
            hit = sum(any(like(c, x) for x in ac) for c in cols)
            if hit == 0:
                add(pg, "A", pre + "表格", t, "（无对应表格）", "补表格")
            else:
                for c in cols:
                    if not any(like(c, x) for x in ac):
                        add(pg, "A", pre + "表头缺列", c, f"同表：{best}", "补列")
            for c in ac:
                if best and nz(c) and not any(like(c, x) for x in cols):
                    add(pg, "B", pre + "表头", f"同表：{t}", c, "平台多出列，待批")
        for t in app["tables"]:
            if not any(sum(like(c, x) for x in t.split("|") for c in vt.split("|")) for vt in v["tables"]) and t:
                add(pg, "B", pre + "表格", "（无）", t, "平台多出表格，待批")
        # 图表
        if v["charts"] > 0 and app["charts"] == 0:
            add(pg, "A", pre + "图表", f"{v['charts']} 个", "0 个", "补图表")
        # 按钮
        vb = [split_btn(b) for b in v["buttons"]]
        ab = [split_btn(b) for b in app["buttons"]]
        for t, d in vb:
            if not nz(t) or t in NAV or dyn(t):
                continue
            hits = [(at, ad) for at, ad in ab if like(t, at)]
            if not hits:
                add(pg, "A", pre + "按钮/链接", t + (f" ⟶ {d}" if d else ""), "（无）", "补按钮")
                continue
            vp = v10_path(d) if d else None
            if vp and not any(ad and same_route(vp, app_path(ad)) for _, ad in hits):
                add(pg, "A", pre + "去向", f"{t} ⟶ {d}（{vp}）", f"{t} ⟶ " + "、".join(ad or "无链接" for _, ad in hits[:2]), "去向改为 v10 所指页面")
        for at, ad in ab:
            if not nz(at) or at in NAV or dyn(at) or "禁用" in ad or re.search(r"\d|%E|我的项目|顾问对话|先去设置|章不能写", at + ad):
                continue
            if not any(like(at, t) for t, _ in vb):
                add(pg, "B", pre + "按钮/链接", "（无）", at + (f" ⟶ {ad}" if ad else ""), "平台多出按钮，待批")
        # D：v10 自身占位
        for s in v["panels"] + v["h1"] + [b for b in v["buttons"]] + v["segs"]:
            if re.search(r"示例|TODO|XXX|演示[：:]|占位文字", s) and not dyn(s.split(" ⟶ ")[0]) or s.startswith("演示"):
                add(pg, "D", pre + "占位", s, "—", "v10 含演示专用元素/占位，待负责人定平台是否保留")
        # D：去向指向 v10 里不存在的页或页签
        for b in v["buttons"]:
            m = re.search(r"⟶ →([\w-]+)(?:#([\w-]+))?", b)
            if m and m.group(1) not in V["pages"] and not m.group(1).startswith("v5"):
                add(pg, "D", pre + "去向悬空", b, "—", "v10 去向指向不存在的页，待负责人定应指向哪页")
        # C：禁用旧词
        for s in app["h1"] + app["panels"] + app["segs"] + [x for x, _ in ab] + app["tables"]:
            for w in BANNED:
                if w in s:
                    add(pg, "C", pre + "用词", "（无）", f"{s}（含禁用词「{w}」）", "按术语表改词")
                    break

# D：v10 同名按钮不同去向（跨页面，只看静态短文本）
dest = defaultdict(lambda: defaultdict(set))
for k, v in V["inv"].items():
    pg = k.split(" · ")[0]
    for b in v["buttons"]:
        t, d = split_btn(b)
        vp = v10_path(d) if d else None
        if vp and len(t) >= 3 and not dyn(t) and t not in NAV:
            dest[t][vp].add(pg)
for t, m in dest.items():
    if len(m) > 1 and t not in {"去补齐", "去处理", "查看", "详情", "打开"}:
        pgs = sorted({p for s in m.values() for p in s})
        add(pgs[0], "D", f"同名按钮「{t}」", "；".join(f"{p}→{'/'.join(sorted(s))}" for p, s in m.items()), "—", "同名元素在不同页去向不同，待负责人确认是否统一")

# 输出：同页同类同元素同建议的条目合并为一行（多个值用“；”连接），汇总括号内为元素数
ROWS = {}
for p_ in PAGE_NO:
    gr = {}
    for cls, el, v, a, adv in items[p_]:
        g = gr.setdefault((cls, el, adv), [[], []])
        g[0].append(v)
        g[1].append(a)
    ROWS[p_] = sorted(((c, el, "；".join(dict.fromkeys(g[0])), "；".join(dict.fromkeys(g[1])), adv, len(g[0])) for (c, el, adv), g in gr.items()), key=lambda r: r[0])
L = ["# v10 对齐核对（第 2 步差异表，2026-12-22）", "",
     "> 来源：v10 元素清单（`docs/v10元素清单.md` 同源 json）× 平台实抽（`frontend/e2e/v10-diff.spec.js`，顾问/系统管理员/部门负责人/审计员 4 身份 × 47 页）；脚本 `frontend/scripts/v10-diff-md.py`，不手改。",
     "> 口径：比结构（标题、页签、区块、表头、按钮文字与去向、图表有无），不比虚拟数据；卡片类长文本按钮不逐条比。项目经理、知识专家、知识管理员无测试账号，v10 仅这些身份可见的页用其他身份近似；平台拒绝访问的身份该页内容无法比对，只记一条“身份”差异。",
     "> 归类：A 缺/不符须改；B 平台多出且属合理改进，待负责人批；C 平台多余应删（含禁用旧词）；D v10 自身占位或矛盾，待负责人批。拿不准 B 还是 C 的标 B。条目编号 `类-页码-序号`；同类元素同页合并成一行，汇总表“条（元素数）”。", ""]
tot = defaultdict(int)
tot_el = defaultdict(int)
L += ["## 汇总", "", "| 页码 | 区 | 页面 | A 条（元素） | B 条（元素） | C 条（元素） | D 条（元素） |", "|---|---|---|---|---|---|---|"]
for grp, ps in ORDER:
    for p in ps:
        cells = []
        for c in "ABCD":
            n = sum(1 for r in ROWS[p] if r[0] == c)
            e = sum(r[5] for r in ROWS[p] if r[0] == c)
            tot[c] += n
            tot_el[c] += e
            cells.append(f"{n}（{e}）")
        L.append(f"| {PAGE_NO[p]} | {grp} | {p} | " + " | ".join(cells) + " |")
L.append("| | | 合计 | " + " | ".join(f"{tot[c]}（{tot_el[c]}）" for c in "ABCD") + " |")
L.append("")
pending = []
def esc(x):
    x = x.replace("|", chr(92) + "|").replace(chr(10), " ")
    return x if len(x) <= 320 else x[:320] + "…（略）"
for grp, ps in ORDER:
    L += [f"## {grp}", ""]
    for p in ps:
        L += [f"### {PAGE_NO[p]} {p}", ""]
        if not ROWS[p]:
            L += ["无差异。", ""]
            continue
        L += ["| 编号 | 元素 | v10 值 | 平台值 | 建议 |", "|---|---|---|---|---|"]
        seq = defaultdict(int)
        for cls, el, v, a, adv, _n in ROWS[p]:
            seq[cls] += 1
            no = f"{cls}-{PAGE_NO[p]}-{seq[cls]}"
            L.append(f"| {no} | {esc(el)} | {esc(v)} | {esc(a)} | {esc(adv)} |")
            if cls in "BD":
                pending.append((no, cls, el, v, a))
        L.append("")
L += ["## 待负责人批（B、D 清单）", "", f"共 {len(pending)} 行（B {sum(1 for x in pending if x[1]=='B')}，D {sum(1 for x in pending if x[1]=='D')}）。每行批注“同意保留/删除/按 v10 改”即可。", ""]
for no, cls, el, v, a in pending:
    L.append(f"- {no}｜{el}｜v10：{v[:50]}｜平台：{a[:80]}｜批：")
Path(out_f).write_text(chr(10).join(L) + chr(10), encoding="utf-8", newline=chr(10))
print({c: (tot[c], tot_el[c]) for c in "ABCD"}, len(pending))
