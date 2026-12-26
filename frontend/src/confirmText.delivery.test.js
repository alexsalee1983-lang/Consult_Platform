// 六期 F.9（#2215）：项目交付界面按钮写动作名不写“确定”；askConfirm 传 okText，标题是问句。
import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";

const FILES = ["components/ApproveCards.jsx", "components/ChangeRegister.jsx", "components/ClientMeetings.jsx", "components/CollectSummary.jsx",
  "components/DocsBoard.jsx", "components/GateSign.jsx", "components/LeaveGuard.jsx", "components/ListTools.jsx", "components/Members.jsx",
  "components/MidPack.jsx", "components/OnsiteResearch.jsx", "components/PrepCalDist.jsx", "components/StepHead.jsx", "components/StrictCards.jsx",
  "components/V10Tail.jsx", "pages/Deliverable.jsx", "pages/ProjectFactsPage.jsx", "delivModes.js"];
const src = (f) => readFileSync(new URL(`./${f}`, import.meta.url), "utf8");

// 取 askConfirm( / signConfirm 返回值里的对象字面量（按花括号配平）
function objects(text) {
  const out = [];
  for (const m of text.matchAll(/askConfirm\(\s*(?:[a-z]+\s*\?\s*)?\{/g)) out.push(grab(text, m.index + m[0].length - 1));
  for (const m of text.matchAll(/return \{ title: [^\n]*okText[^\n]*\};/g)) out.push(m[0]);
  for (const m of text.matchAll(/:\s*\{ title: `把[^\n]*?okText: "[^"]*" \}/g)) out.push(m[0]);
  return out;
}
function grab(t, i) {
  let d = 0;
  for (let j = i; j < t.length; j++) { if (t[j] === "{") d++; else if (t[j] === "}" && --d === 0) return t.slice(i, j + 1); }
  return t.slice(i);
}

for (const f of FILES) {
  test(`F.9 ${f}：无“确定”按钮`, () => {
    assert.doesNotMatch(src(f), />\s*确定\s*</);
    assert.doesNotMatch(src(f), /okText:\s*"确定"/);
  });
  test(`F.9 ${f}：askConfirm 带 okText 且标题以？结尾`, () => {
    for (const o of objects(src(f))) {
      assert.match(o, /okText:/, o);
      assert.match(o, /title:\s*(?:"[^"]*？"|`[^`]*？`)/, o);
    }
  });
}
