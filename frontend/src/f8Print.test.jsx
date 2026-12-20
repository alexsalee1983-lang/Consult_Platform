// 六期 issue 1785（总成 v3.5 附录 F.8）：屏幕与打印核对补缺。
// 结构守卫：theme.css 的打印 / 宽度规则按源码文本断言（jsdom 不排版、不打印，行为测试替代不了）；其余是渲染断言。只用虚拟客户 BANK-A。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { printHeadText, setPrintPart } from "./printHead.js";

const { ObsPrint, printObs } = await import("./pages/PrepPage.jsx");
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "theme.css"), "utf8");
const f8 = css.slice(css.indexOf("/* 六期 issue 1785"), css.indexOf("/* 六期 A200：列表密度"));
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; ["code", "dept", "area"].forEach((k) => setPrintPart(k, "")); });

test("内容区最大宽 1680px 居中；记录台三栏、正文 14px（--fs-4），提示栏收起留两栏宽", () => {
  expect(f8).toMatch(/\.content \{[^}]*max-width: 1680px;[^}]*margin-inline: auto;/);
  expect(f8).toMatch(/\.rec3 \{[^}]*grid-template-columns: minmax\(0, 1fr\) minmax\(0, 1\.5fr\) minmax\(0, 1fr\);[^}]*font-size: var\(--fs-4\);/);
  expect(css).toMatch(/--fs-4: 14px;/);
  expect(f8).toMatch(/\.rec3\.fold \{ grid-template-columns: minmax\(0, 1fr\) minmax\(0, 1\.5fr\) auto; \}/);
});

test("打印：A4 纵向；页眉 代号 · 部门 · 区域 与 第 N / M 页；页脚资质边界声明与密级；表头每页重复；颜色只用纸面令牌", () => {
  const pr = f8.slice(f8.indexOf("@media print"));
  expect(pr).toMatch(/size: A4 portrait;/);
  expect(pr).toMatch(/@top-left \{ content: var\(--print-head, ""\);/);
  expect(pr).toContain('"第 " counter(page) " / " counter(pages) " 页"');
  expect(pr).toMatch(/@bottom-left \{ content: "本文件为差距分析、符合性初判与整改建议，不构成测评或认证结论。";/);
  expect(pr).toMatch(/@bottom-right \{ content: "密级：" var\(--print-level, "内部"\);/);
  expect(pr).toMatch(/thead \{ display: table-header-group; \}/);
  const vars = [...pr.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]).filter((v) => !/^--(fs|fw|sp)-/.test(v));   // 字号、字重、间距令牌不是颜色
  expect(vars.length).toBeGreaterThan(5);
  expect(vars.filter((v) => !/^--(paper|print-)/.test(v))).toEqual([]);
  expect(pr).not.toMatch(/#[0-9a-f]{3,8}\b|rgb\(/i);
  expect(css).toMatch(/\.side, \.topline, \.drawer, \.list-bar, \.batch-bar, \.no-print, \.content \.u-btn \{ display: none !important; \}/);   // 不印导航和按钮（A200 已有）
});

test("页眉文字：代号 · 部门 · 区域按顺序拼，空的不印；写到 <html> 的 --print-head，引号转义", () => {
  setPrintPart("dept", "信息科技部");
  setPrintPart("code", "BANK-A");
  expect(printHeadText()).toBe("BANK-A · 信息科技部");
  setPrintPart("area", '机房"一"');
  expect(document.documentElement.style.getPropertyValue("--print-head")).toBe('"BANK-A · 信息科技部 · 机房\\"一\\""');
  ["code", "dept", "area"].forEach((k) => setPrintPart(k, ""));
  expect(document.documentElement.style.getPropertyValue("--print-head")).toBe("");
});

test("观察表打印：一区域一页；每项 5mm 勾选框（四结论 + 已查看未记录）、两行新手提示、隐藏编号小字在右侧；屏幕不显示", async () => {
  expect(f8).toMatch(/\.obs-print \{ display: none; \}/);
  expect(f8).toMatch(/\.ck5 \{[^}]*width: 5mm; height: 5mm;/);
  expect(f8).toMatch(/\.obs-hint \{[^}]*-webkit-line-clamp: 2;/);
  expect(f8).toMatch(/\.obs-item \{[^}]*justify-content: space-between;/);
  expect(f8).toMatch(/\.obs-page \{ break-after: page; \}/);
  el = document.body.appendChild(document.createElement("div"));
  const areas = [{ area: "柜面", points: [
    { qid: "S-20", text: "看什么：证件号显示位数；合格：只显示后四位；常见坑：打印预览没遮蔽", control: "C-1", key_control: false },
    { qid: "S-21", text: "销毁登记是否与打印量对得上", control: "C-2", key_control: true }] },
  { area: "机房", points: [{ qid: "S-30", text: "门禁记录", control: "", key_control: false }] }];
  await act(async () => { root = createRoot(el); root.render(<ObsPrint areas={areas} />); });
  const pages = el.querySelectorAll(".obs-print > .obs-page");
  expect(pages).toHaveLength(2);
  const rows = pages[0].querySelectorAll("tbody tr");
  expect(rows).toHaveLength(2);
  expect(rows[0].querySelectorAll(".ck5")).toHaveLength(5);
  expect(rows[0].querySelector(".obs-marks").textContent).toBe("符合部分不符未看到已查看，未记录");
  expect(rows[0].querySelector(".obs-item > .hid-no").textContent).toBe("S-20");
  expect(rows[0].querySelector(".obs-hint").textContent).toContain("常见坑");
  expect(rows[1].querySelector(".obs-item").textContent).toContain("关键控制项");
  expect(pages[0].querySelector("thead th").textContent).toBe("观察项与新手提示");
  expect(pages[1].querySelector(".obs-item").textContent).toBe("S-30S-30");
});

test("打印观察表：打印时 body 带 print-obs（只印观察表），打完即去掉", () => {
  const seen = [];
  const spy = vi.spyOn(window, "print").mockImplementation(() => { seen.push(document.body.classList.contains("print-obs")); });
  printObs();
  expect(seen).toEqual([true]);
  expect(document.body.classList.contains("print-obs")).toBe(false);
  spy.mockRestore();
});
