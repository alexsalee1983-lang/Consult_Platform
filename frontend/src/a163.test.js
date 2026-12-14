// 六期 A163：视觉与可访问性细节——次要文字对比度、表格横向滚动容器、可点击行键盘可达、页头统一、链接编码。
// 结构守卫（A196 #1440 核对）：配色令牌与页面结构的全仓扫描；按源码文本断言是有意的，行为测试替代不了。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const THEME = readFileSync(join(SRC, "theme.css"), "utf8");

function jsxFiles(dir = SRC, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) jsxFiles(p, out);
    else if (n.endsWith(".jsx") && !n.includes(".test.")) out.push(p);
  }
  return out;
}
const FILES = jsxFiles().map((p) => ({ p: p.slice(SRC.length + 1), s: readFileSync(p, "utf8") }));

function hexVar(name) {
  const m = THEME.match(new RegExp(`${name}:\\s*#([0-9a-fA-F]{6})`));
  assert.ok(m, `theme.css 缺 ${name}`);
  return m[1];
}
function lum(hex) {
  const c = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function ratio(a, b) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

test("次要文字 --tx3 在四层底色上对比度都 ≥ 4.5（WCAG AA）", () => {
  const tx3 = hexVar("--tx3");
  for (const bg of ["--obs", "--s1", "--s2", "--s3"]) {
    const r = ratio(tx3, hexVar(bg));
    assert.ok(r >= 4.5, `--tx3 在 ${bg} 上对比度 ${r.toFixed(2)} < 4.5`);
  }
});

test("theme.css 定义 .tbl-wrap 横向滚动容器", () => {
  assert.match(THEME, /\.tbl-wrap\s*\{[^}]*overflow-x:\s*auto/);
});

test("全站每个 <table> 都套在 .tbl-wrap 里", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    const lines = s.split("\n");
    lines.forEach((ln, i) => {
      if (!/<table[\s>]/.test(ln)) return;
      const prev = lines.slice(Math.max(0, i - 2), i).join("\n");
      if (!/className="tbl-wrap"/.test(prev)) bad.push(`${p}:${i + 1}`);
    });
  }
  assert.deepEqual(bad, [], `未套横向滚动容器的表格：${bad.join("，")}`);
  assert.ok(!FILES.some(({ s }) => /style=\{\{\s*overflowX:\s*"auto"\s*\}\}/.test(s)), "表格外层改用 .tbl-wrap，不再写内联 overflowX");
});

test("可点击表格行有 tabIndex 和键盘处理", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/<tr\b/g)) {
      const tag = s.slice(m.index, m.index + 400).split(/<td|<th|<\/tr/)[0];   // 行标签本身（可能跨行）
      if (/onClick/.test(tag) && (!/tabIndex/.test(tag) || !/onKeyDown/.test(tag))) bad.push(p);
    }
  }
  assert.deepEqual(bad, [], `可点击行不能用键盘操作：${bad.join("，")}`);
});

test("页头统一用 PageHeader，TopBar 别名已删", () => {
  const users = FILES.filter(({ s }) => /\bTopBar\b/.test(s)).map(({ p }) => p);
  assert.deepEqual(users, [], `仍在用 TopBar：${users.join("，")}`);
});

test("ProjectLayout 内层不再重复 .content", () => {
  const s = FILES.find(({ p }) => p.endsWith("ProjectPages.jsx")).s;
  assert.ok(!/<div className="content">/.test(s));
});

test("跳转项目的链接对项目代号做 encodeURIComponent", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/to=\{`\/project\/\$\{([^}]+)\}/g)) {
      if (!/encodeURIComponent/.test(m[1])) bad.push(`${p}：${m[1]}`);
    }
  }
  assert.deepEqual(bad, [], bad.join("，"));
});

// —— 第二批：CX15 字号 6 令牌、圆角 2 令牌；CX36 输入框标签；CX22 RelLink；CX12 页头 cap ——
const FS = { "--fs-1": "28px", "--fs-2": "21px", "--fs-3": "16px", "--fs-4": "14px", "--fs-5": "13px", "--fs-6": "12px" };
const RADIUS = { "--r-1": "6px", "--r-2": "10px" };

test("theme.css 定义字号 6 个令牌、圆角 2 个令牌，取值按 v1.2 规范", () => {
  for (const [k, v] of Object.entries({ ...FS, ...RADIUS })) assert.match(THEME, new RegExp(`${k}: *${v}`), `${k} 应为 ${v}`);
});

// 六期 A179：品牌元素另有展示字号令牌 --fs-d1/--fs-d2 与字标比例 --fs-wm-en（设计稿 55-v3），同样只经令牌
test("theme.css 的字号只用 --fs-* 令牌、圆角只用 --r-* 令牌（0 和 50% 除外）", () => {
  const body = THEME.replace(/:root\s*\{[\s\S]*?\}/g, "");
  const fs = [...body.matchAll(/font-size:\s*([^;}]+)/g)].map((m) => m[1].trim()).filter((v) => !/^var\(--fs-([1-6]|d[12]|wm-en)\)$/.test(v) && v !== "inherit");
  assert.deepEqual(fs, [], `字号未用令牌：${fs.join("，")}`);
  const rs = [...body.matchAll(/border-radius:\s*([^;}]+)/g)].map((m) => m[1].trim())
    .filter((v) => !v.split(/\s+/).every((x) => x === "0" || x === "50%" || /^var\(--r-([12]|pill)\)$/.test(x)));
  assert.deepEqual(rs, [], `圆角未用令牌：${rs.join("，")}`);
});

test("JSX 内联样式不写字号数值和圆角数值，只引用令牌", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/\b(fontSize|borderRadius):\s*([^,}\n]+)/g)) {
      if (!/var\(--(fs-[1-6]|r-[12])\)/.test(m[2]) && !/^"?(50%|0)"?\s*$/.test(m[2].trim())) bad.push(`${p}：${m[0]}`);
    }
  }
  assert.deepEqual(bad, [], bad.join("，"));
});

test("输入框、文本框、下拉框都有 aria-label 或包在 <label> 里", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/<(input|textarea|select)\b/g)) {
      const tag = s.slice(m.index, m.index + 600).split(/(?<!=)\/?>/)[0];   // 跳过箭头函数里的 =>
      if (/type="(hidden|file|checkbox|radio)"/.test(tag) || /aria-label|aria-labelledby|\bid=/.test(tag)) continue;
      const before = s.slice(Math.max(0, m.index - 300), m.index);
      const open = before.lastIndexOf("<label"), close = before.lastIndexOf("</label>");
      if (open > close) continue;
      bad.push(`${p}:${s.slice(0, m.index).split("\n").length}`);
    }
  }
  assert.deepEqual(bad, [], `缺标签的输入控件：${bad.join("，")}`);
});

test("跨页链接用 RelLink 胶囊，不再手写“文字 →”链接", () => {
  assert.match(THEME, /\.rel\s*\{[^}]*border-radius/);
  const bad = FILES.filter(({ s }) => /<Link\b[^>]*>[^<]*→\s*<\/Link>/.test(s)).map(({ p }) => p);
  assert.deepEqual(bad, [], `手写箭头链接：${bad.join("，")}`);
  for (const f of ["Drawer.jsx", "KbHealthOverview.jsx", "Overview.jsx"]) {
    assert.match(FILES.find(({ p }) => p.split(/[\\/]/).pop() === f).s, /<RelLink\b/, `${f} 未用 RelLink`);
  }
});

// CX16：每屏一个琥珀主按钮——选中态切换按钮用 .u-btn.on，列表每行的操作用 .u-btn（issue 1406 起旧 .btn 已删）。
test("选中态切换按钮不用 u-btn pri，用 u-btn + on", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    const re = /className=\{[^}]*\?\s*"u-btn pri[^"]*"\s*:\s*"u-btn[^"]*"\s*\}/g;
    let m;
    while ((m = re.exec(s))) {
      const tail = s.slice(m.index, m.index + 260).split(/<\/button>|\/>/)[0];
      if (/aria-pressed|aria-selected|role="tab"|onClick=\{\(\) => set[A-Z]/.test(tail)) bad.push(`${p}：${m[0]}`);
    }
  }
  assert.deepEqual(bad, [], `切换按钮选中态用了主按钮：${bad.join("；")}`);
  assert.match(THEME, /\.u-btn\.on\s*,\s*\.u-btn\[aria-pressed="true"\]\s*\{/, "theme.css 缺全站 .u-btn.on 选中态");
});

test("待办列表每行的操作按钮不用主按钮（MyTasks 任务行、KbReview 角色行）", () => {
  const my = FILES.find((f) => f.p.endsWith("MyTasks.jsx")).s;
  assert.doesNotMatch(my, /className="u-btn pri sm" (?:onClick=\{\(\) => onTrade|to=\{(?:fromTasks\()?t\.link\)?\})/);
  const kr = FILES.find((f) => f.p.endsWith("KbReview.jsx")).s;
  assert.doesNotMatch(kr, /className="u-btn pri"[^>]*act\(role, "approve"\)/);
});

// CX34：固定宽度改 CSS 类并加断点。
test("JSX 内联样式不写 ≥100px 的固定宽度（width/minWidth），改用 CSS 类", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/\b(?:minWidth|width|maxWidth):\s*(\d+)\b/g)) {
      if (Number(m[1]) >= 100) bad.push(`${p}：${m[0]}`);
    }
  }
  assert.deepEqual(bad, []);
  assert.match(THEME, /\.w-fill\s*\{/, "theme.css 缺 .w-fill");
  assert.match(THEME, /@media \(max-width: 760px\)[^}]*\.w-(?:fill|s|m)/, "固定宽度类缺窄屏断点");
});

test("kb3 三栏在 1280 宽以下就收成两栏，中间栏不被挤窄", () => {
  assert.match(THEME, /@media \(max-width: 1280px\) \{ \.kb3 \{/);
});

// CX12：页头 cap 只写“所在区 · 可见角色”，说明文字放 desc。
test("页头 cap 只写“所在区 · 可见角色”，不写说明句", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/<PageHeader\s+cap="([^"]*)"/g)) {
      if (!/^[\p{Script=Han}A-Za-z0-9 ①-⑳]+ · [\p{Script=Han}A-Za-z0-9、①-⑳]+$/u.test(m[1])) bad.push(`${p}：${m[1]}`);
    }
  }
  assert.deepEqual(bad, []);
  const my = FILES.find((f) => f.p.endsWith("MyTasks.jsx")).s;
  assert.doesNotMatch(my, /cap=\{[^}]*紧迫度/, "我的任务的排序说明不进 cap");
});

// CX14：内联样式沉淀成工具类；新代码不在内联样式里写颜色字面量和字号，内联样式总数只降不升。
test("工具类齐全，内联样式只降不升，内联不写颜色字面量", () => {
  for (const c of ["col", "wrap", "mw0", "f1", "pre", "g4", "g6", "g8", "g10", "g12", "g14", "mt6", "mt8", "mt10", "ml6", "fs3", "fs5"]) {
    assert.match(THEME, new RegExp(`\\.${c} \\{`), `theme.css 缺 .${c}`);
  }
  let n = 0;
  const bad = [];
  for (const { p, s } of FILES) {
    n += (s.match(/style=\{\{/g) || []).length;
    for (const m of s.matchAll(/style=\{\{[^}]*\b(?:color|background|borderColor):\s*"(?:#|rgb)[^"]*"/g)) bad.push(`${p}：${m[0]}`);
  }
  assert.deepEqual(bad, []);
  assert.ok(n <= 300, `内联样式 ${n} 处，超过上限 300（只降不升，新代码用工具类）`);
});

// CS15：交付件页左栏只常驻“现在要你做”和目录，其余次要面板收进默认收起的“更多资料”。
test("交付件页左栏：NowTodo 与目录常驻，次要面板默认收起", () => {
  const s = readFileSync(join(SRC, "pages", "Deliverable.jsx"), "utf8");
  const i = s.indexOf('<details className="pnl pad" aria-label="更多资料"');
  assert.ok(i > 0, "缺“更多资料”折叠区");
  const j = s.indexOf("</details>", i);
  const fold = s.slice(i, j);
  assert.ok(!/\sopen[\s>]/.test(fold.split(">")[0]), "更多资料须默认收起");
  for (const x of ["{!(ask > 0) && profile}", "<StrictBasis", "<BasisPanel", "<D2Pack", "<D3Facts", "<PlanRoadmap", "<DocFiles", "<ClientAck"]) {
    assert.ok(fold.includes(x), `${x} 应收进更多资料`);
  }
  for (const x of ["<NowTodo", "<Toc "]) assert.ok(s.includes(x) && !fold.includes(x), `${x} 应常驻`);
});

// CS28：文字墙改“一行 + 详情折叠”。
test("交付件页文字墙：严格档横幅、编辑器占位符、写签分离、客户确认说明都是一行", async () => {
  const s = readFileSync(join(SRC, "pages", "Deliverable.jsx"), "utf8");
  const strict = s.slice(s.indexOf('className="note-vio"'), s.indexOf('className="note-vio"') + 600);
  assert.match(strict, /<details/, "严格档横幅应一行 + 详情");
  for (const m of s.matchAll(/placeholder="([^"]*)"/g)) assert.ok(m[1].length <= 40, `占位符过长：${m[1]}`);
  const { separationNote } = await import("./delivModes.js");
  const n = separationNote({ drafters: ["u2"], last_modifiers: ["u3"] });
  assert.ok(n.length <= 40, `写签分离提示过长：${n}`);
  const ack = readFileSync(join(SRC, "components", "ClientAck.jsx"), "utf8");
  assert.match(ack, /<details[^>]*>\s*<summary[^>]*>详情<\/summary>/, "客户确认说明应一行 + 详情");
});
