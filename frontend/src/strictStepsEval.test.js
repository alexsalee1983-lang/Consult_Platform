// 六期 #2419：严格保护五步与保留期（总成 v3.5 5.11 AC-strict-01/02/03/05/06/10）评测题逐题跑。
// 题在 knowledge/eval/strict_steps.yaml（每行一条 JSON），样例在 knowledge/samples/_strict/（头部每个值是 JSON）；只用虚拟客户 GRID-B 与占位符。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { NO_BACKFLOW, retentionNote, strictSteps } from "./strictSteps.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const DIR = join(ROOT, "knowledge", "samples", "_strict");
const read = (p) => readFileSync(p, "utf8").replaceAll("\r\n", "\n");   // Windows 检出可能是 CRLF
const CASES = read(join(ROOT, "knowledge", "eval", "strict_steps.yaml"))
  .split("\n").filter((l) => l.startsWith("- ")).map((l) => JSON.parse(l.slice(2)));
const SAMPLES = Object.fromEntries(readdirSync(DIR).filter((f) => f.endsWith(".md") && f !== "README.md").map((f) => {
  const head = read(join(DIR, f)).split("---\n")[1];
  const h = Object.fromEntries(head.trim().split("\n").map((l) => {
    const i = l.indexOf(": ");
    return [l.slice(0, i), JSON.parse(l.slice(i + 2))];
  }));
  return [h.sample, h];
}));
const BAD = /undefined|NaN|null/;   // AC-strict-07：说明里不出现 undefined / NaN / null

test("strict_steps 评测题非空、样例齐", () => {
  assert.ok(CASES.length >= 8);
  for (const c of CASES) assert.ok(SAMPLES[c.sample], c.id);
});

for (const c of CASES) {
  test(`${c.id} ${c.sample}`, () => {
    const s = SAMPLES[c.sample].spec;
    if (c.check === "steps") {
      const steps = strictSteps(s.project, s.consents, s.cards);
      assert.deepEqual(steps.map((x) => x.state), c.expect.states);
      for (const x of steps) assert.ok(!BAD.test(x.note), `${c.id} ${x.key}`);
      if (c.expect.note) assert.ok(steps[c.expect.note[0]].note.includes(c.expect.note[1]), steps[c.expect.note[0]].note);
    } else {
      assert.equal(retentionNote(s.project), c.expect.text);
    }
  });
}

test("AC-strict-05 不回流：萃取不做、黄金样例不进、基线候选不产生、不被预填", () => {
  const m = Object.fromEntries(NO_BACKFLOW);
  assert.deepEqual([m["结项经验萃取"], m["黄金样例"], m["模板与产品基线候选"], m["被其他项目内容预填"]], ["不做", "不进", "不产生", "不被预填"]);
});
