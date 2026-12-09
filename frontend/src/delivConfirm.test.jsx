// 六期 A150（#965 LD4）：交付件签署、核对并签署、全部按推荐处理都要先确认；其余动作不弹。
import { expect, test } from "vitest";
import { signConfirm } from "./delivModes.js";

test("签署类动作给出确认内容：交付件、阻断 0、责任声明", () => {
  for (const a of ["sign", "merged"]) {
    const o = signConfirm(a, "差距分析报告", 3);
    expect(o.title).toContain("差距分析报告");
    expect(o.risk).toContain("阻断问题 0");
    expect(o.risk).toContain("对签署内容负责");
    expect(o.okText).toBe("确认签署");
  }
});

test("全部按推荐处理写明条数", () => {
  expect(signConfirm("accept-all", "差距分析报告", 3).title).toContain("3 条");
});

test("其余动作不弹确认", () => {
  for (const a of ["submit", "review", "return"]) expect(signConfirm(a, "x", 0)).toBeNull();
});
