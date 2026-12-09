// 六期 A161（#975）：红、绿、琥珀语义收紧（走查 52 决定 2；CS16、LD27、CX4～CX8）。
// 琥珀 = 要你动手；绿 = 已完成 / 已签；红 = 逾期 / 风险 / 阻断 / 红线；青 = 在推进；灰 = 中性 / 未就绪。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { scoreTone } from "./colors.js";

const SRC = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(SRC, p), "utf8");

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return files(p);
    return /\.(jsx?|css)$/.test(n) && !/\.test\.jsx?$/.test(n) ? [p] : [];
  });
}

function scan(re) {
  const bad = [];
  for (const f of files(SRC)) {
    readFileSync(f, "utf8").split("\n").forEach((line, i) => {
      if (re.test(line)) bad.push(`${relative(SRC, f).replaceAll("\\", "/")}:${i + 1}`);
    });
  }
  return bad;
}

test("CX6：theme.css 除 :root 令牌定义外不写硬编码颜色", () => {
  const css = read("theme.css");
  const body = css.replace(/:root\s*\{[\s\S]*?\n\}/, "");
  const bad = body.split("\n").map((l, i) => [l, i + 1])
    .filter(([l]) => /#[0-9a-fA-F]{3,8}\b|rgba?\(/.test(l)).map(([, n]) => n);
  assert.deepEqual(bad, []);
});

test("CX7：没有未定义的色类（c-ok、tag）", () => {
  const VALID = new Set(["a", "r", "c", "g", "v", "n"]);
  const bad = [];
  for (const f of files(SRC)) {
    if (f.endsWith(".css")) continue;
    readFileSync(f, "utf8").split("\n").forEach((line, i) => {
      const loc = `${relative(SRC, f).replaceAll("\\", "/")}:${i + 1}`;
      if (/className="tag"/.test(line)) bad.push(loc);
      for (const m of line.matchAll(/["` ]c-([a-z]+)["` ]/g)) if (!VALID.has(m[1])) bad.push(`${loc} c-${m[1]}`);
    });
  }
  assert.deepEqual(bad, []);
});

test("CX8：错误 / 成功提示只用 .err / .ok-msg，不写内联颜色", () => {
  assert.match(read("theme.css"), /\.ok-msg\s*\{\s*color:\s*var\(--ok\)/);
  assert.deepEqual(scan(/style=\{\{ color: "var\(--(crim|ok)\)" \}\}/), []);
});

test("CX4：要人处理（勉强、待核对、待核、跨角色矛盾、先登记来源）用琥珀，不用红", () => {
  assert.deepEqual(scan(/c-r">(勉强|把握不大|待核对|待核|跨角色矛盾|网址不在正式来源里)/), []);
});

test("CX4 / CS16：确认卡类型都是“等你确认”，一律琥珀", () => {
  const m = read("api.js").match(/export const KIND_CLS = \{([^}]*)\}/);
  assert.ok(m);
  assert.deepEqual([...m[1].matchAll(/"(c-\w)"/g)].map((x) => x[1]).filter((c) => c !== "c-a"), []);
});

test("CS16：关口合签标题、人工定稿不用琥珀", () => {
  assert.doesNotMatch(read("components/GateSign.jsx"), /chip c-a">关口合签/);
  assert.doesNotMatch(read("pages/Deliverable.jsx"), /c-a">人工定稿/);
});

test("CX5：项目代号、编辑器标题、筛选选中态不用琥珀", () => {
  assert.doesNotMatch(read("pages/Projects.jsx"), /fontWeight: 700, color: "var\(--amber\)" \}\}>\{p\.code\}/);
  assert.doesNotMatch(read("components/DocEditor.jsx"), /tags\.heading, color: "var\(--amber\)"/);
  assert.doesNotMatch(read("pages/Overview.jsx"), /onlyMine === v \? \{ borderColor: "var\(--amber\)"/);
});

test("LD27：态势分三档——<60 红、60～79 琥珀、≥80 绿，无分灰", () => {
  assert.equal(scoreTone(null), "var(--tx3)");
  assert.equal(scoreTone(59), "var(--crim)");
  assert.equal(scoreTone(60), "var(--amber)");
  assert.equal(scoreTone(79), "var(--amber)");
  assert.equal(scoreTone(80), "var(--ok)");
  assert.match(read("pages/Projects.jsx"), /scoreTone\(p\.posture_score\)/);
});
