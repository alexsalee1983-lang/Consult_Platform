// 六期 #2564：v10.2 版面门禁的比对函数与配置一致性（node --test）。
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import { chartFamily, diffSig } from "../e2e/layoutSig.js";

const CFG = JSON.parse(readFileSync(new URL("../e2e/v102-layout.pages.json", import.meta.url), "utf8"));
const SIG = JSON.parse(readFileSync(new URL("../e2e/v102-layout.json", import.meta.url), "utf8"));
const base = { panels: ["趋势", "热力", "明细"], grids: [{ cols: "3:2", panels: ["趋势", "热力"] }], charts: ["line", "heat"],
  tables: ["编号|状态|影响"], details: [], hover: {}, accordion: { details: [], groups: null }, keep: ["知识取舍"] };

test("八页都在配置里且都有演示签名；enforce 只取布尔", () => {
  assert.deepEqual(Object.keys(CFG.pages), ["kpano", "health", "gap", "projects", "portfolio", "deletions", "rail", "workbench"]);
  for (const [k, p] of Object.entries(CFG.pages)) {
    assert.equal(typeof p.enforce, "boolean", k);
    assert.ok(SIG.pages[k] && !SIG.pages[k].error, `${k} 缺演示签名`);
    assert.ok(CFG.scopes[p.scope || "page"], k);
  }
  assert.ok(SIG.pages.rail.groups.length >= 5, "工序栏分组");
});

test("签名与演示文件同版：演示改了要重跑 node e2e/v102-extract.mjs", () => {
  const f = new URL(`../../${CFG.demo}`, import.meta.url);
  if (!existsSync(f)) return;
  assert.equal(createHash("sha256").update(readFileSync(f)).digest("hex"), SIG.sha256);
});

test("一致时无差异", () => {
  assert.deepEqual(diffSig(base, structuredClone(base)).diffs, []);
});

test("面板缺、多、顺序，保留平台项不算差异", () => {
  const app = { ...structuredClone(base), panels: ["热力", "趋势", "知识取舍", "多余面板"] };
  const { diffs, kept } = diffSig(base, app);
  assert.ok(diffs.includes("面板缺：明细"));
  assert.ok(diffs.includes("面板多：多余面板"));
  assert.ok(diffs.some((x) => x.startsWith("面板顺序：")));
  assert.deepEqual(kept, ["面板多：知识取舍"]);
});

test("栅格比例、图表族、表格列、悬停、手风琴", () => {
  const app = { ...structuredClone(base), grids: [{ cols: "1:1", panels: ["趋势", "热力"] }], charts: ["line", "bar"], tables: ["编号|影响"],
    hover: { btn: { n: 4, probed: 3, changed: 1 } }, accordion: { details: ["同时展开"], groups: "同时展开" }, details: [{ n: 3, open: 2 }] };
  const { diffs } = diffSig(base, app);
  for (const s of ["栅格比例：趋势｜热力 应为 3:2，平台 1:1", "图表缺：heat ×1", "图表多：bar ×1", "表格列：应为 编号|状态|影响，平台 编号|影响",
    "悬停无变化：btn 2/3", "手风琴：第 1 组 details 同时展开", "手风琴：第 1 组默认展开 2 张", "手风琴：工序栏节点同时展开"]) assert.ok(diffs.includes(s), s);
});

test("图表归族：演示 data-ch 与平台推断同族即算同类", () => {
  assert.equal(chartFamily("donut"), chartFamily("rings"));
  assert.equal(chartFamily("hbar"), chartFamily("stack"));
  assert.equal(chartFamily("flow"), "sankey");
  assert.equal(chartFamily("svg"), "other");
});

test("工序栏分组与子项", () => {
  const demo = { ...structuredClone(base), groups: [{ name: "调研", items: ["调研准备", "现场调研"] }] };
  const app = { ...structuredClone(base), groups: [{ name: "调研", items: ["调研准备"] }] };
  assert.ok(diffSig(demo, app).diffs.includes("工序栏 调研 子项：应为 调研准备|现场调研，平台 调研准备"));
});
