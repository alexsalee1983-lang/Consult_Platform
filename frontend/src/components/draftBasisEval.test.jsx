// 六期 #2421：各工序页“让 Agent 起草”前置依据齐（总成 v3.5 附录 F.10 AC-draft-basis-01～03）评测题逐题跑。
// 题在 knowledge/eval/draft_basis.yaml（每行一条 JSON），样例在 knowledge/samples/_draftbasis/（头部每个值是 JSON）；只用虚拟客户。
// 调 draftBasis、basisTip（本目录 draftBasis.js）与 fillLink（gate0.js）：判定与去向都是纯函数，不渲染、不调接口。
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, vi } from "vitest";

vi.mock("../api.js", () => ({ api: {} }));
vi.mock("../auth.jsx", () => ({ useAuth: () => null }));
const { basisTip, draftBasis } = await import("./draftBasis.js");
const { fillLink } = await import("../gate0.js");

const ROOT = join(process.cwd(), "..");
const DIR = join(ROOT, "knowledge", "samples", "_draftbasis");
const read = (p) => readFileSync(p, "utf8").replaceAll("\r\n", "\n");   // Windows 检出可能是 CRLF
const CASES = read(join(ROOT, "knowledge", "eval", "draft_basis.yaml"))
  .split("\n").filter((l) => l.startsWith("- ")).map((l) => JSON.parse(l.slice(2)));
const SAMPLES = Object.fromEntries(readdirSync(DIR).filter((f) => f.endsWith(".md") && f !== "README.md").map((f) => {
  const head = read(join(DIR, f)).split("---\n")[1];
  const h = Object.fromEntries(head.trim().split("\n").map((l) => {
    const i = l.indexOf(": ");
    return [l.slice(0, i), JSON.parse(l.slice(i + 2))];
  }));
  return [h.sample, h];
}));

test("draft_basis 评测题非空、样例齐", () => {
  expect(CASES.length).toBeGreaterThanOrEqual(8);
  for (const c of CASES) expect(SAMPLES[c.sample], c.id).toBeTruthy();
});

for (const c of CASES) {
  test(`${c.id} ${c.sample}`, () => {
    const { pre, dcode, roles } = SAMPLES[c.sample].spec;
    const b = draftBasis(pre, dcode);
    expect(b.ok).toBe(c.expect.ok);
    if (c.expect.ok) { expect(b.missing).toEqual([]); expect(b.card).toBeNull(); return; }   // 放行：不出“去补齐”
    expect(b.missing).toEqual(c.expect.missing);
    expect(basisTip(b)).toBe(c.expect.tip);
    expect(fillLink(b.card, { roles })).toBe(c.expect.to);
    expect(basisTip(b)).not.toMatch(/undefined|NaN|null/);
  });
}
