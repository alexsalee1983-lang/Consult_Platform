// 六期 A181：全平台风格统一（设计稿 55-v3 D 页签）——公共组件 .u-* 进 theme.css，再逐页替换，只改样式。
// 结构守卫（A196 #1440 核对）：全仓样式与令牌扫描；按源码文本断言是有意的，行为测试替代不了。
// 选中态一律亮白（--tx），琥珀只表示“要你动手”；本文件随每页 PR 追加该页断言。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const THEME = readFileSync(join(SRC, "theme.css"), "utf8");
const rule = (sel) => {
  const esc = sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m = THEME.match(new RegExp(`(^|\\n|,\\s*|\\}\\s*)${esc}\\s*[,{][^}]*\\}`));
  assert.ok(m, `theme.css 缺 ${sel}`);
  return m[0];
};

test("公共组件齐全：按钮、标签、页签、分段、表格、指标卡、阶段条、圆点", () => {
  for (const c of [".u-btn", ".u-btn.pri", ".u-btn.ghost", ".u-btn.danger", ".u-btn.sm", ".u-chip", ".u-chip.o",
    ".u-tabs", ".u-seg", ".u-tbl", ".u-kpi .n", ".bar6", ".bar6 i.d", ".bar6 i.c", ".dot.c"]) rule(c);
  assert.match(rule(".u-btn"), /height:\s*var\(--ctl-h\)/);
  assert.match(rule(".u-btn.sm"), /height:\s*var\(--ctl-h-sm\)/);
  assert.match(rule(".u-btn.pri"), /background:\s*var\(--amber\)/, "主按钮 = 要你动手 = 琥珀");
});

test("选中态亮白不用琥珀：页签与分段的 .on 用 --tx", () => {
  for (const sel of [".u-tabs > .on", ".u-seg > .on"]) {
    const r = rule(sel);
    assert.match(r, /var\(--tx\)/, `${sel} 应为亮白`);
    assert.doesNotMatch(r, /--amber|--cyan/, `${sel} 不用琥珀/青`);
  }
});

test("我的项目页：用公共组件，不再用旧按钮/页签类，且无内联样式", () => {
  const s = readFileSync(join(SRC, "pages", "Projects.jsx"), "utf8");
  assert.doesNotMatch(s, /className="(btn|btnp)"|className="tabs"/, "按钮改 .u-btn，页签改 .u-tabs");
  assert.doesNotMatch(s, /className=\{?`?chip /, "标签改 .u-chip");
  assert.match(s, /u-btn pri/);
  assert.doesNotMatch(s, /className="u-tabs/, "issue 2556：我的项目三页签与左栏重复，已删");
  assert.equal((s.match(/style=\{\{/g) || []).length, 0, "我的项目页内联样式清零（issue 1394 去 unsafe-inline）");
});

const COCKPIT = ["Overview.jsx", "ProjectPages.jsx", "StepPages2.jsx", "PrepPage.jsx", "FactsPage.jsx", "Delivery.jsx", "Deliverable.jsx"];

test("驾驶舱与项目内工序页：按钮/标签/页签全换公共组件", () => {
  for (const f of COCKPIT) {
    const s = readFileSync(join(SRC, "pages", f), "utf8");
    assert.doesNotMatch(s, /"(btn|btnp)( sm)?( on)?"|`btn |className="tabs"/, `${f} 仍用旧按钮/页签类`);
    assert.doesNotMatch(s, /className=\{?[`"]chip /, `${f} 仍用旧 .chip`);
  }
  assert.match(rule('.u-btn.on'), /border-color:\s*var\(--tx\)/, "切换按钮选中态亮白");
});

test("驾驶舱与工序页：内联样式只留动画序号 --i，颜色与布局改类", () => {
  for (const f of COCKPIT) {
    const s = readFileSync(join(SRC, "pages", f), "utf8");
    const bad = (s.match(/style=\{\{[^}]*\}\}/g) || []).filter((x) => !/^style=\{\{ "--i": i \}\}$/.test(x));
    assert.deepEqual(bad, [], `${f} 还有内联样式`);
  }
  for (const c of ['.tl6 > a[data-light="r"]', ".tx-a", ".lt-ok", ".fill-c"]) rule(c);
});

const KB = ["KbPanorama.jsx", "KbHealth.jsx", "KbHealthOverview.jsx", "KbHealthPlan.jsx", "KbOpsMetrics.jsx", "KbGaps.jsx", "KbIntake.jsx",
  "KbReview.jsx", "KbCard.jsx", "KbBatches.jsx", "KbSources.jsx", "KbPoison.jsx", "KbSignoff.jsx", "ExpertBench.jsx"];

test("知识中心：按钮/标签/页签全换公共组件，筛选选中态亮白不用青色标签", () => {
  for (const f of KB) {
    const s = readFileSync(join(SRC, "pages", f), "utf8");
    assert.doesNotMatch(s, /"(btn|btnp)( sm)?( on)?"|`btn |className="tabs"/, `${f} 仍用旧按钮/页签类`);
    assert.doesNotMatch(s, /className=\{?[`"]chip /, `${f} 仍用旧 .chip`);
  }
  const gaps = readFileSync(join(SRC, "pages", "KbGaps.jsx"), "utf8");
  assert.doesNotMatch(gaps, /\? "c-c" : ""/, "缺口筛选的选中态改 .u-btn.on（亮白）");
});

test("知识中心：内联样式只经自定义属性传数据几何，颜色与布局改类", () => {
  for (const f of KB) {
    const s = readFileSync(join(SRC, "pages", f), "utf8");
    const bad = (s.match(/style=\{\{[^}]*\}\}/g) || []).filter((x) => !/^style=\{\{ "--[a-z]+": [^,]+ \}\}$/.test(x));
    assert.deepEqual(bad, [], `${f} 还有内联样式`);
  }
  assert.match(rule(".rowsel[aria-selected=\"true\"]"), /var\(--s2\)/, "选中行底色走类");
  for (const c of [".kb-trend .mk", ".kb-split > span", ".hm-c", ".alert-r", ".tx-c", ".grid-side"]) rule(c);
});

const SYS = ["Indicators.jsx", "QualityIncidents.jsx", "Audit.jsx", "AuditDeletions.jsx", "Deletions.jsx", "Users.jsx", "Models.jsx",
  "RuntimeConfig.jsx", "AdminStatus.jsx", "AdminStorage.jsx", "Settings.jsx", "SettingsRules.jsx"];

test("系统块：按钮/标签/页签全换公共组件，状态筛选选中态亮白不靠禁用", () => {
  for (const f of SYS) {
    const s = readFileSync(join(SRC, "pages", f), "utf8");
    assert.doesNotMatch(s, /"(btn|btnp)( sm)?( on| mt6)?"|`btn |className="tabs/, `${f} 仍用旧按钮/页签类`);
    assert.doesNotMatch(s, /className=\{?[`"]chip[ "]/, `${f} 仍用旧 .chip`);
  }
  const qi = readFileSync(join(SRC, "pages", "QualityIncidents.jsx"), "utf8");
  assert.doesNotMatch(qi, /disabled=\{v === status\}/, "质量事件状态筛选选中态改 .u-btn.on");
  assert.match(qi, /aria-pressed=\{v === status\}/);
});

test("系统块：内联样式清零，颜色与布局改类", () => {
  for (const f of SYS) {
    const s = readFileSync(join(SRC, "pages", f), "utf8");
    assert.equal((s.match(/style=\{\{/g) || []).length, 0, `${f} 还有内联样式`);
  }
  for (const c of [".tx", ".bg-s2", ".brk", ".nw", ".ml-a", ".ai-e", ".fs0", ".ol-0", ".ta-72"]) rule(c);
  assert.match(rule(".tx"), /var\(--tx\)/);
});

const COMP = ["Intake.jsx", "Closeout.jsx", "Survey.jsx", "MeetingTabs.jsx", "ComponentEdit.jsx", "DirectionBar.jsx", "Evidence.jsx"];

test("组件层（issue 1406 第三批）：按钮/标签/页签全换公共组件", () => {
  for (const f of COMP) {
    const s = readFileSync(join(SRC, "components", f), "utf8");
    assert.doesNotMatch(s, /className=(\{[^}]*|"[^"]*)(?<![\w-])(btn|btnp|chip|tabs)(?![\w-])/, `${f} 仍用旧 .btn/.btnp/.chip/.tabs`);
  }
});

test("u-chip 默认底色零优先级，组合 .c-* 时语义色生效；纸面预览覆盖到 u-*", () => {
  assert.doesNotMatch(rule(".u-chip"), /background|color:/, ".u-chip 不直接定底色，免得压掉 .c-*");
  assert.match(THEME, /:where\(\.u-chip\)\s*\{[^}]*var\(--s3\)/);
  for (const c of [".paper .u-btn", ".paper .u-chip"]) rule(c);
});

test("全站（issue 1406 第四批）：源码不再用旧 .btn/.btnp/.chip/.tabs，theme.css 删掉旧类定义", () => {
  const bad = [];
  const walk = (d) => {
    for (const f of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, f.name);
      if (f.isDirectory()) walk(p);
      else if (/\.(jsx|js)$/.test(f.name) && !/\.test\./.test(f.name)) {
        const s = readFileSync(p, "utf8");
        if (/className=(\{[^}]*|"[^"]*)(?<![\w$.-])(btn|btnp|chip|tabs)(?![\w$.[-])/.test(s) || /["'`](btn|btnp|chip|tabs)( [\w -]*)?["'`]/.test(s)) bad.push(f.name);
      }
    }
  };
  walk(SRC);
  assert.deepEqual(bad, [], `仍用旧类：${bad.join("、")}`);
  assert.doesNotMatch(THEME, /(^|[\s,}])\.(btn|btnp|chip|tabs)(?![\w-])[^{\n]*\{/m, "theme.css 仍定义旧 .btn/.btnp/.chip/.tabs");
});

const SHELL = ["Portfolio.jsx", "PlanPolicy.jsx", "Password.jsx", "MyTasks.jsx"];

test("外壳（issue 1406 第五批）：项目总览、方案与制度、修改口令、首页内联样式只经自定义属性传数据", () => {
  for (const f of SHELL) {
    const s = readFileSync(join(SRC, "pages", f), "utf8");
    const bad = (s.match(/style=\{[^}]*\}\}?/g) || []).filter((x) => !/^style=\{\{ "--[a-z]+": [^,]+ \}\}$/.test(x));
    assert.deepEqual(bad, [], `${f} 还有内联样式`);
  }
  assert.match(rule("[data-focus]"), /outline:\s*2px solid var\(--amber\)/, "定位高亮走属性选择器");
  for (const c of [".bar > i.wv", ".dl-kv", ".deid-split > span", ".tx-ok", ".tx-a", ".op5", ".fw-b", ".lbl-blk", ".mt2", ".g2c", ".bg-ok", ".bg-r"]) rule(c);
  assert.match(rule(".bar > i.wv"), /var\(--w/);
});

test("令牌落地（issue 1406 第六批）：theme.css 间距、字重、胶囊圆角、短过渡都用令牌", () => {
  const body = THEME.replace(/:root\s*\{[^}]*\}/g, "");
  assert.doesNotMatch(body, /font-weight:\s*\d/, "字重用 --fw-*");
  assert.doesNotMatch(body, /999px/, "胶囊圆角用 --r-pill");
  const raw = [...body.matchAll(/(?<![\w-])(gap|row-gap|column-gap|padding(?:-\w+)?|margin(?:-\w+)?):\s*([^;}]+)/g)]
    .filter((m) => /(?<![-\d.])(4|8|12|16|24|32)px/.test(m[2])).map((m) => m[0]);
  assert.deepEqual(raw, [], "4/8/12/16/24/32px 间距用 --sp-*");
  const tr = [...body.matchAll(/transition:\s*([^;}]+)/g)].map((m) => m[1]).filter((v) => !/cubic-bezier|none|\.3s/.test(v));
  for (const v of tr) assert.doesNotMatch(v, /\d?\.\d+s/, `短过渡用 --dur：${v}`);
});

const COMP6 = ["MeetingTabs.jsx", "Assessment.jsx", "AdvisorChat.jsx"];

test("组件内联样式（issue 1406 第六批）：会议页签、评估、顾问对话只经自定义属性传数据", () => {
  for (const f of COMP6) {
    const s = readFileSync(join(SRC, "components", f), "utf8");
    const bad = (s.match(/style=\{[^}]*\}\}?/g) || []).filter((x) => !/^style=\{\{ "--[a-z]+": [^,]+(, "--[a-z]+": [^,]+)* \}\}$/.test(x));
    assert.deepEqual(bad, [], `${f} 还有内联样式`);
  }
});

const COMP7 = ["PmLine.jsx", "ProjectRail.jsx", "Sidebar.jsx", "Practice.jsx", "ComponentEdit.jsx", "TeamLoad.jsx"];

test("组件内联样式（issue 1406 第七批）：项目管理横线、左栏、练习项目、组件编辑、团队负载只经自定义属性传数据", () => {
  for (const f of COMP7) {
    const s = readFileSync(join(SRC, "components", f), "utf8");
    const bad = (s.match(/style=\{[^}]*\}\}?/g) || []).filter((x) => !/^style=\{\{ "--[a-z]+": [^,]+(, "--[a-z]+": [^,]+)* \}\}$/.test(x));
    assert.deepEqual(bad, [], `${f} 还有内联样式`);
  }
});

const COMP8 = ["PlanRoadmap.jsx", "kb.jsx", "KbLine.jsx", "AccountMenu.jsx", "Tradeoffs.jsx", "PostInterview.jsx", "Members.jsx", "KbPrecheck.jsx", "Intake.jsx", "BasisChanged.jsx"];

test("组件内联样式（issue 1406 第八批）：路线图、知识可写小条、账户菜单、取舍、成员、知识预检、材料导入、依据换版只经自定义属性传数据", () => {
  for (const f of COMP8) {
    const s = readFileSync(join(SRC, "components", f), "utf8");
    const bad = (s.match(/style=\{[^}]*\}\}?/g) || []).filter((x) => !/^style=\{\{ "--[a-z]+": [^,]+(, "--[a-z]+": [^,]+)* \}\}$/.test(x));
    assert.deepEqual(bad, [], `${f} 还有内联样式`);
  }
});

test("tx-c 未传 --c 时回落青色（知识健康总览“平台在补”仍是青色）", () => {
  const css = readFileSync(join(SRC, "theme.css"), "utf8");
  const defs = [...css.matchAll(/\.tx-c \{ color: ([^;]+); \}/g)].map((m) => m[1]);
  assert.equal(defs.at(-1), "var(--c, var(--cyan))");
});

const walk = (d) => readdirSync(d, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? walk(join(d, e.name)) : [join(d, e.name)]);

test("全站内联样式（issue 1406 第九批收尾）：源码 jsx 只经自定义属性传数据", () => {
  const bad = [];
  for (const f of walk(SRC).filter((p) => p.endsWith(".jsx") && !/\.test\./.test(p))) {
    const s = readFileSync(f, "utf8");
    for (const x of s.match(/style=\{[^}]*\}\}?/g) || []) {
      if (!/^style=\{\{ "--[a-z]+": [^,]+(, "--[a-z]+": [^,]+)* \}\}$/.test(x)) bad.push(`${f.slice(SRC.length + 1)}: ${x.slice(0, 80)}`);
    }
  }
  assert.deepEqual(bad, [], "还有内联样式");
});
