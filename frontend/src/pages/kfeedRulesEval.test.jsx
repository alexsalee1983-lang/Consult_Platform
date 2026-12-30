// 六期 #2446：投料箱进展汇总与 8 步进度（总成 v3.5 6.4 AC-kfeed-01/02/04/11）评测题逐题跑。
// 题在 knowledge/eval/kfeed_rules.yaml（每行一条 JSON），样例在 knowledge/samples/_kfeed/（头部每个值是 JSON）；只用虚拟客户。
// 调 KbIntake.jsx 的 intakeSummary、stepOf：纯函数，不渲染、不调接口。
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, vi } from "vitest";

vi.mock("../api.js", () => ({ api: {} }));
vi.mock("../auth.jsx", () => ({ useAuth: () => null, hasRole: () => false, isKnowledge: () => false }));
const { STEPS, intakeSummary, stepOf } = await import("./KbIntake.jsx");

const ROOT = join(process.cwd(), "..");
const DIR = join(ROOT, "knowledge", "samples", "_kfeed");
const read = (p) => readFileSync(p, "utf8").replaceAll("\r\n", "\n");   // Windows 检出可能是 CRLF
const CASES = read(join(ROOT, "knowledge", "eval", "kfeed_rules.yaml"))
  .split("\n").filter((l) => l.startsWith("- ")).map((l) => JSON.parse(l.slice(2)));
const SAMPLES = Object.fromEntries(readdirSync(DIR).filter((f) => f.endsWith(".md") && f !== "README.md").map((f) => {
  const head = read(join(DIR, f)).split("---\n")[1];
  const h = Object.fromEntries(head.trim().split("\n").map((l) => {
    const i = l.indexOf(": ");
    return [l.slice(0, i), JSON.parse(l.slice(i + 2))];
  }));
  return [h.sample, h];
}));

test("kfeed_rules 评测题非空、样例齐", () => {
  expect(CASES.length).toBeGreaterThanOrEqual(8);
  for (const c of CASES) expect(SAMPLES[c.sample], c.id).toBeTruthy();
});

for (const c of CASES) {
  test(`${c.id} ${c.sample}`, () => {
    const { spec } = SAMPLES[c.sample];
    if (c.check === "summary") {
      const s = intakeSummary(spec.ups);
      expect(s).toEqual(c.expect);
      expect(JSON.stringify(s)).not.toMatch(/undefined|NaN|null/);
      return;
    }
    const n = stepOf(spec.u);
    expect(n).toBe(c.expect.step);
    expect(n >= -1 && n <= STEPS.length).toBe(true);
  });
}
