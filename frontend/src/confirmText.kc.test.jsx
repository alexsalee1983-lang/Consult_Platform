// 六期 F.9（#2214）：按钮写动作名不写“确定”；askConfirm 必带 okText，标题以“？”结尾。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const FILES = ["pages/KbHealthPlan.jsx", "pages/MyTasks.jsx", "pages/KbIntake.jsx", "pages/KbReview.jsx",
  "components/SourceConfirm.jsx", "pages/Users.jsx", "pages/QualityIncidents.jsx", "pages/RuntimeConfig.jsx"];
const src = (f) => readFileSync(join(dirname(fileURLToPath(import.meta.url)), f), "utf8");

describe("F.9 按钮与确认框文案", () => {
  for (const f of FILES) {
    it(`${f}：无“确定”按钮`, () => {
      expect(src(f)).not.toMatch(/>\s*确定\s*</);
      expect(src(f)).not.toMatch(/title: [`"]确定/);
    });
    it(`${f}：askConfirm 带 okText 且标题以“？”结尾`, () => {
      const s = src(f);
      const calls = [...s.matchAll(/askConfirm\(\{([^}]*(?:\{[^}]*\}[^}]*)*)\}\)/g)].map((m) => m[1]);
      const bare = [...s.matchAll(/askConfirm\((?!\{)/g)].length;
      expect(bare).toBe(0);
      for (const c of calls) {
        expect(c).toMatch(/okText/);
        if (!/^\s*\.\.\./.test(c)) expect(c).toMatch(/title: [`"][^`"]*？[`"]/); // 展开调用的标题由 CONFIRM 表项断言
      }
    });
  }
  it("Users：CONFIRM 表项标题以“？”结尾", () => {
    const s = src("pages/Users.jsx");
    for (const m of s.matchAll(/title: `([^`]*)`, risk/g)) expect(m[1]).toMatch(/？$/);
  });
});
