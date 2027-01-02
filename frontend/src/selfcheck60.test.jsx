// 六期 A252（#1609）：演示 v10 `?selfcheck=1` 自检断言（总成 2.11 七条 + 2.5 知识中心主图与信息卡等高）转前端测试。
// 演示稿 p9SelfCheck 断言的是演示自己的 DOM 与假数据；这里按同一条规则断言真实页面与组件。接口一律打桩，只用虚拟客户 BANK-A。
// 定稿弹框按签 / 审 / 看 / 免分级（2.11 第 7 条前半）随 A249（#1606）弹框落地时补用例；待你处理卡片 = 待办源（第 4 条 4b）随 A247（#1604）。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { byText, click, mount, unmount } from "./testUtils.jsx";

const stub = {};
vi.mock("./api.js", async (orig) => (await import("./testUtils.jsx")).apiStub(orig, () => stub));
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);

const { STEP_PAGES } = await import("./App.jsx");
const { NODES, MANAGE, DM_TABS, nodesOf } = await import("./cockpit/navTree.js");
const { Radar, textW } = await import("./components/charts.jsx");
const { default: KbReadiness } = await import("./components/KbReadiness.jsx");
const { SourceMapPanel } = await import("./components/SourceMap.jsx");
const { default: GateChecklist } = await import("./components/GateChecklist.jsx");
const { default: Disposal } = await import("./components/Disposal.jsx");
const { STATE_LAMP, nodeState } = await import("./cockpit/nodeState.js");

afterEach(() => { unmount(); for (const k in stub) delete stub[k]; });

const SRC = dirname(fileURLToPath(import.meta.url));
function sources(dir = SRC) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return sources(p);
    return /\.jsx?$/.test(f) && !/\.test\./.test(f) ? [p] : [];
  });
}
const code = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");
const FILES = sources().map((p) => [relative(SRC, p).replace(/\\/g, "/"), code(readFileSync(p, "utf8"))]);
const SEGS = [...new Set([...Object.values(NODES).flat().flatMap((n) => n[2].map((k) => k[0])), ...MANAGE.map((m) => m[0]), ...DM_TABS.map((m) => m[0])])];

// ---------- 断言 1：data-go 目标页都存在 → 站内链接都落到已有路由，左栏每个子项都有页面 ----------
describe("2.11-1 去向页都存在", () => {
  const app = FILES.find(([f]) => f === "App.jsx")[1];
  const ROUTES = [...app.matchAll(/path=\{?["`]([^"`*]+)["`]/g)].map((m) => m[1]).filter((p) => p.startsWith("/"));
  const re = (p) => new RegExp(`^${p.replace(/:[a-z]+/gi, "[^/]+")}$`);
  const PATS = [...ROUTES, ...SEGS.map((s) => `/project/:code/${s}`), "/project/:code/deliverables", "/"].map(re);
  test("左栏工序树（标准、深度）与项目管理每个子项都有真实页面（不落“待上线”）", () => {
    expect(SEGS.filter((s) => !STEP_PAGES[s])).toEqual([]);
  });
  test("界面源码里写死的站内地址都能对上路由（模板变量按任意一段算）", () => {
    const miss = [];
    for (const [f, s] of FILES) {
      for (const m of s.matchAll(/(?:\bto=\{?|navigate\(|href=\{?|\bto:\s*|link:\s*|go:\s*)["'`](\/[^"'`]*)["'`]/g)) {
        const path = m[1].split(/[?#]/)[0].replace(/\$\{[^}]*\}/g, "X");
        if (/\/X$/.test(path) && path.split("/").length > 3) continue;   // 末段整段是变量（如 /project/X/${to}），由各自的路由段表兜底
        if (!PATS.some((r) => r.test(path))) miss.push(`${f}: ${m[1]}`);
      }
    }
    expect(miss).toEqual([]);
  });
});

// ---------- 断言 2：按钮不能只弹占位提示 ----------
describe("2.11-2 按钮都有真实去向", () => {
  test("每个 <button> 都有点击处理、提交或置灰（不留空按钮）", () => {
    const bad = [];
    for (const [f, s] of FILES.filter(([f]) => f.endsWith(".jsx"))) {
      for (let i = s.indexOf("<button"); i >= 0; i = s.indexOf("<button", i + 1)) {
        let d = 0, j = i + 7;
        for (; j < s.length; j++) { const c = s[j]; if (c === "{") d++; else if (c === "}") d--; else if (c === ">" && d === 0) break; }
        const tag = s.slice(i, j + 1);
        if (!/onClick|type=["{]?"?submit|\{\.\.\.|disabled|form=/.test(tag)) bad.push(`${f}:${s.slice(0, i).split("\n").length}`);
      }
    }
    expect(bad).toEqual([]);
  });
  test("没有空处理函数、alert 或“演示 / 即将上线”一类占位", () => {
    const bad = FILES.filter(([, s]) => /onClick=\{\(\) => (\{\s*\}|null|undefined)\}|\balert\(|（演示）|即将上线|敬请期待|暂未开放/.test(s)).map(([f]) => f);
    expect(bad).toEqual([]);
  });
});

// ---------- 断言 3：图表文字不出界（最多两行，超出省略并悬停显示全称） ----------
const LONG = "数据安全与个人信息保护治理体系建设与持续运营";
function overflow(svg) {
  const W = +svg.getAttribute("viewBox").split(" ")[2];
  return [...svg.querySelectorAll("text")].flatMap((t) => {
    const fs = +t.getAttribute("font-size");
    const spans = t.querySelectorAll("tspan").length ? [...t.querySelectorAll("tspan")] : [t];
    const lines = spans.map((s) => [...s.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(""));
    const errs = [];
    if (lines.length > 2) errs.push(`${lines[0]}…：${lines.length} 行`);
    for (const [k, l] of lines.entries()) {
      const tr = /translate\(([-\d.]+)/.exec(t.closest("g")?.getAttribute("transform") || "");
      const x = +(spans[k].getAttribute("x") ?? t.getAttribute("x")) + (tr ? +tr[1] : 0), w = textW(l, fs), a = t.getAttribute("text-anchor") || "start";
      const [lo, hi] = a === "middle" ? [x - w / 2, x + w / 2] : a === "end" ? [x - w, x] : [x, x + w];
      if (lo < -2 || hi > W + 2) errs.push(`${l}：${lo.toFixed(0)}～${hi.toFixed(0)} 超出 0～${W}`);
    }
    if (lines.join("").endsWith("…") && !t.querySelector("title")?.textContent) errs.push(`${lines.join("")}：省略了但没有悬停全称`);
    return errs;
  });
}
describe("2.11-3 图表文字不出界", () => {
  test("雷达图轴名再长也不越出画布，超出两行省略并悬停显示全称", async () => {
    const items = ["进度", LONG, "质量", "知识准备度与可写率", "客户满意"].map((axis, i) => ({ axis, score: 40 + i * 10, light: "ok" }));
    for (const [size, pad] of [[150, 26], [220, 26], [260, 50]]) {
      const c = await mount(<Radar items={items} size={size} pad={pad} label="五维" />);
      expect(overflow(c.querySelector("svg")), `size ${size}`).toEqual([]);
      const t = [...c.querySelectorAll("svg > g > text")].find((x) => x.querySelector("title")?.textContent === LONG);
      expect(t, "长轴名有悬停全称").toBeTruthy();
      unmount();
    }
  });
  test("知识准备度热力格行名不压进格子（八类交付件全列）", async () => {
    const pre = { defined: true, product: "P", chapters: ["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"].map((d) => ({ chapter: `P.${d}.ch1`, status: "writable" })).concat([{ chapter: "P.x", status: "writable" }]) };
    const c = await mount(<KbReadiness code="BANK-A" pre={pre} />, { path: "/" });
    const svg = c.querySelector('svg[aria-label="交付件 × 章节热力格"]');
    expect(svg.querySelectorAll("text").length).toBe(9);
    const firstCell = +svg.querySelector("rect").getAttribute("x");
    for (const t of svg.querySelectorAll("text")) expect(textW(t.textContent, +t.getAttribute("font-size")), t.textContent).toBeLessThanOrEqual(firstCell - 2);
  });
  test("同步规则流程图节点文字按宽度折行，不越出画布", async () => {
    const data = { departments: [], rules: [1, 2, 3, 4, 5].map((i) => ({ name: `${LONG}${i}`, text: `${LONG}的说明${i}` })) };
    const c = await mount(<SourceMapPanel code="BANK-A" data={data} />, { path: "/" });
    const svg = c.querySelector('svg[aria-label="五条同步规则"]');
    expect(svg).toBeTruthy();
    expect(overflow(svg)).toEqual([]);
    const step = 980 / 5;
    for (const g of svg.querySelectorAll("g")) {
      for (const t of g.querySelectorAll("text")) {
        const fs = +t.getAttribute("font-size");
        for (const s of t.querySelectorAll("tspan").length ? t.querySelectorAll("tspan") : [t]) {
          const l = [...s.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join("");
          expect(textW(l, fs), l).toBeLessThanOrEqual(step - 8);
        }
      }
    }
  });
});

// ---------- 断言 4：同一事实各页一致（待办同源已在 selftest54“一数一源”；这里补节点灯） ----------
describe("2.11-4 同一事实一致", () => {
  test("左栏节点灯与工序页页头灯同一个源（node-states）同一套灯", () => {
    const rail = FILES.find(([f]) => f === "components/ProjectRail.jsx")[1];
    expect(rail).toMatch(/import \{[^}]*NodeLamp[^}]*\} from "\.\/NodeHeader\.jsx"/);
    expect(rail).toMatch(/api\.nodeStates\(/);
    const own = FILES.filter(([f, s]) => f !== "cockpit/nodeState.js" && /\{\s*blocked:\s*"g"/.test(s)).map(([f]) => f);
    expect(own, "别处不另写状态 → 灯的对照").toEqual([]);
    for (const s of Object.keys(STATE_LAMP)) expect(nodeState([{ state: s }])).toBe(s);   // 单子项节点灯 = 子项灯
  });
});

// ---------- 断言 5：关口与节点状态与其条件一致（2.12 ②） ----------
describe("2.11-5 关口状态由条件算出", () => {
  const checks = (met) => [{ key: "a", label: "资料回收完成", met: true, detail: "" }, { key: "b", label: "追问清单闭合", met, detail: "2 条未闭合", to: "n2-back" }];
  const chips = (c) => [...c.querySelectorAll(".u-chip")].map((x) => x.textContent);
  test("条件未全满足：不显示“可放行”，放行置灰", async () => {
    const c = await mount(<GateChecklist code="BANK-A" checks={checks(false)} canRelease onRelease={() => {}} />, { path: "/" });
    expect(chips(c)).toContain("未满足");
    expect(chips(c)).not.toContain("可放行");
    expect(byText(c, "放行").disabled).toBe(true);
  });
  test("已放行后条件被推翻：不能再显示“已放行”，标“条件被推翻”并保留放行快照", async () => {
    const released = { by: "虚拟项目经理", at: "2027-01-06T09:00:00+08:00" };
    const c = await mount(<GateChecklist code="BANK-A" checks={checks(false)} released={released} />, { path: "/" });
    expect(chips(c)).not.toContain("已放行");
    expect(chips(c).some((t) => /条件被推翻/.test(t))).toBe(true);
    expect(c.textContent).toMatch(/虚拟项目经理 于 .* 放行/);
  });
  test("已放行且条件仍全满足：显示“已放行”", async () => {
    const c = await mount(<GateChecklist code="BANK-A" checks={checks(true)} released={{ by: "虚拟项目经理", at: "2027-01-06T09:00:00+08:00" }} />, { path: "/" });
    expect(chips(c)).toContain("已放行");
  });
});

// ---------- 断言 6：标准深度不出现深度交付专属项 ----------
describe("2.11-6 标准深度无技术验证 / 月度例会", () => {
  const names = (nodes) => nodes.flatMap(([, n, kids]) => [n, ...kids.map((k) => k[1])]);
  const segs = (nodes) => nodes.flatMap(([, , kids]) => kids.map((k) => k[0]));
  test.each([["standard"], [undefined], ["light"]])("档位 %s 的左栏没有月度例会、验证", (d) => {
    expect(names(nodesOf(d)).filter((n) => /例会|验证/.test(n))).toEqual([]);
    expect(segs(nodesOf(d))).not.toContain("mm");
    expect(segs(nodesOf(d))).not.toContain("n2-verify");
  });
  test("深度交付才有月度例会（验证已并入现场调研，issue 1595）", () => {
    expect(segs(nodesOf("deep"))).toContain("mm");
    expect(segs(nodesOf("deep"))).not.toContain("n2-verify");
  });
});

// ---------- 断言 7：收尾处置有权限说明和二次确认 ----------
describe("2.11-7 收尾处置", () => {
  const inv = { items: [{ key: "files", name: "客户资料", count: 3, method: "delete" }], confirmed: null, retention: {} };
  test("非项目经理：不渲染确认按钮，看得到谁能确认", async () => {
    stub.disposal = async () => inv;
    const c = await mount(<Disposal code="BANK-A" isManager={false} />);
    expect(byText(c, "确认处置清单")).toBeUndefined();
    expect(c.textContent).toMatch(/删除需项目经理确认/);
  });
  test("项目经理：勾声明并输入项目代号后才能确认", async () => {
    stub.disposal = async () => inv;
    stub.disposalConfirm = vi.fn(async () => ({}));
    const c = await mount(<Disposal code="BANK-A" isManager />);
    await click(byText(c, "确认处置清单"));
    const ok = () => [...c.querySelectorAll("button")].find((b) => b.textContent === "确认");
    expect(ok().disabled).toBe(true);
    const box = c.querySelector('[aria-label="确认声明"]');
    await click(box);
    expect(ok().disabled).toBe(true);
    const inp = c.querySelector('[aria-label="项目代号"]');
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "BANK-A");
      inp.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(ok().disabled).toBe(false);
    await click(ok());
    expect(stub.disposalConfirm).toHaveBeenCalledWith("BANK-A", "BANK-A");
  });
});

// ---------- 2.5 知识中心主图与同排信息卡等高（演示自检：高度差 ≤4px） ----------
describe("2.5 主图与信息卡等高", () => {
  const css = readFileSync(join(SRC, "theme.css"), "utf8");
  const rule = (sel) => (css.match(new RegExp(`(^|\\})\\s*${sel.replace(/[.>]/g, (c) => `\\${c}`)}\\s*\\{([^}]*)\\}`, "m")) || [])[2] || "";
  test("主图行是 6/12 + 6/12 两栏，两栏拉伸同高、顶部对齐", () => {
    const r = rule(".ch-pair");
    expect(r).toMatch(/display:\s*grid/);
    expect(r).toMatch(/grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
    expect(r).toMatch(/align-items:\s*stretch/);
  });
  test("图表三档（12-17 上调）：主图 240～280px、详情图 300～400px 随卡宽伸缩，信息卡不定高", () => {
    expect(rule(".ch-main")).toMatch(/height:\s*clamp\(240px,[^)]*,\s*280px\)/);
    expect(rule(".ch-detail")).toMatch(/height:\s*clamp\(300px,[^)]*,\s*400px\)/);
    expect(css).not.toMatch(/\.ch-main svg\s*\{/);
    expect(rule(".ch-pair > *")).not.toMatch(/(^|[^-])height:/);
  });
  test("知识中心页面里的主图都放在主图行里（同排是信息卡或另一张主图）", () => {
    const bad = FILES.filter(([f]) => /^pages\/Kb/.test(f)).flatMap(([f, s]) => {
      const mains = (s.match(/className="[^"]*\bch-main\b/g) || []).length, pairs = (s.match(/className="[^"]*\bch-pair\b/g) || []).length;
      const infos = (s.match(/className="[^"]*\bch-info\b/g) || []).length;
      return mains && (pairs * 2 < mains || pairs * 2 > mains + infos) ? [`${f}: 主图 ${mains} · 主图行 ${pairs} · 信息卡 ${infos}`] : [];
    });
    expect(bad).toEqual([]);
  });
  test("首屏先见待你处理和指标行：缺口与补齐的说明段放到工作区，不压在指标行前", () => {
    const s = readFileSync(join(SRC, "pages", "KbGaps.jsx"), "utf8");
    const at = (k) => s.indexOf(k, s.indexOf("<PageHeader"));
    expect(at("<KbPending")).toBeGreaterThan(-1);
    expect(at("<KbPending")).toBeLessThan(at("<Kpis"));
    expect(at("<Kpis")).toBeLessThan(at("ch-pair"));
    // issue 2617（v10.2）：“缺口怎么来的”说明段删去（每条缺口的“怎么来的”在列表行里）；两层小标题 进展汇总 → 工作区
    expect(s).not.toContain("<GapIntro");
    expect(at("进展汇总 · 只读")).toBeLessThan(at("<Kpis"));
    expect(at("ch-pair")).toBeLessThan(at(">工作区<"));
  });
});
