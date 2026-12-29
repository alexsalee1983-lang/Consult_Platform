// 六期 A241（#1598）：调研准备 › 问卷页签页内增删改与增量补发（总成 5.13.2，演示 60-v10 p59-survey-prep?tab=q）。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { default: QuestionnaireEditor } = await import("./QuestionnaireEditor.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<QuestionnaireEditor code="BANK-A" />); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, t) => [...c.querySelectorAll("button, [role=button]")].find((b) => b.textContent === t || b.getAttribute("aria-label") === t);
const click = async (b) => { await act(async () => { b.click(); }); await tick(); };
const type = async (input, v) => {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, v);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const O = (t) => t.split("/").map((x, i) => ({ key: String.fromCharCode(65 + i), level: i + 1, text: x }));
const R = (id, code, text, extra = {}) => ({ id, code, origin: "standard", status: "active", control: "SOC.PRC.01", text, kind: "closed",
  options: O("没有/有并执行"), role: "", skip_if: "", dept: "运维部", position: id, human: false, draft: false, drafting: false,
  changed: false, delete_reason: "", ...extra });
const VIEW = (over = {}) => ({ human: 1, depts: [
  { dept: "运维部", name: "运维部", code: "D-1A2B", issued: 1, version: 2, changed: 1, label: "v2 · 改动 1 题 · 只增量补发", removed: [],
    rows: [R(1, "Q-01", "是否有告警分级规则", { human: true, changed: true, role: "安全运营负责人", skip_if: "选“没有”跳到 Q-02" }),
      R(2, "Q-02", "是否有 7×24 值守")], ...over },
  { dept: "审计部", name: "审计部", code: "D-3C4D", issued: 0, version: 1, changed: 0, label: "v1 · 未发放", removed: [], rows: [] },
] });

test("按部门分页签、一题一行；人改与本版改动标记；页签头版本与“只增量补发”", async () => {
  stub.surveyQ = async () => VIEW();
  const c = await render();
  expect([...c.querySelectorAll('[aria-label="部门"] button')].map((b) => b.textContent)).toEqual(["运维部（2）", "审计部（0）"]);
  expect(c.querySelector('[data-testid="qver"]').textContent).toBe("v2 · 改动 1 题 · 只增量补发");
  const rows = [...c.querySelectorAll(".qe-row")];
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("人改");
  expect(rows[0].textContent).toContain("本版改动");
  expect(rows[0].textContent).toContain("没有 / 有并执行 · 建议填写：安全运营负责人 · 跳题：选“没有”跳到 Q-02");
  expect(rows[1].textContent).not.toContain("人改");
  await click(btn(c, "审计部（0）"));
  expect(c.querySelector('[data-testid="qver"]').textContent).toBe("v1 · 未发放");
  expect(btn(c, "生成增量补发件").disabled).toBe(true);
});

test("issue 2385（总成 2.12 第 4 条）：范围变更纳入后受影响部门页签标“需更新”角标并给原因，没受影响的不标", async () => {
  stub.surveyQ = async () => VIEW({ stale: "范围变更 BG-03 纳入后需更新：改完只增量补发 v2" });
  const c = await render();
  const tabs = [...c.querySelectorAll('[aria-label="部门"] button')];
  expect(tabs[0].querySelector('[data-testid="qstale"]').textContent).toBe("需更新");
  expect(tabs[1].querySelector('[data-testid="qstale"]')).toBeNull();
  expect(c.querySelector('[data-testid="qstale-why"]').textContent).toContain("范围变更 BG-03 纳入后需更新：改完只增量补发 v2");
  await click(tabs[1]);
  expect(c.querySelector('[data-testid="qstale-why"]')).toBeNull();
});

test("AC-p59-survey-prep-11：点题行内改：题干、选项（/ 分隔按顺序锚定）、角色、跳题一起保存", async () => {
  stub.surveyQ = async () => VIEW();
  stub.surveyQEdit = vi.fn(async () => VIEW());
  const c = await render();
  await click(btn(c, "是否有 7×24 值守"));
  const box = c.querySelector('[aria-label="改题 Q-02"]');
  const [stem, opts, role, skip] = box.querySelectorAll("input");
  await type(stem, "夜间是否有人值守告警");
  await type(opts, "没有 / 白天有 / 7×24");
  await type(role, "运维负责人");
  await type(skip, "选“没有”结束本节");
  await click(btn(c, "保存"));
  expect(stub.surveyQEdit).toHaveBeenCalledWith("BANK-A", 2, { text: "夜间是否有人值守告警", role: "运维负责人", skip_if: "选“没有”结束本节",
    options: ["没有", "白天有", "7×24"] });
  expect(c.textContent).toContain("已保存 Q-02，标“人改”");
});

test("issue 2194（总成 2.7）：改题先显示新题干；失败回滚到原题并给“没保存上 · 原因 · 重试”", async () => {
  stub.surveyQ = async () => VIEW();
  let release;
  stub.surveyQEdit = vi.fn(() => new Promise((ok, no) => { release = { ok, no }; }));
  const c = await render();
  await click(btn(c, "是否有 7×24 值守"));
  await type(c.querySelector('[aria-label="改题 Q-02"] input'), "夜间是否有人值守告警");
  await click(btn(c, "保存"));
  expect(c.querySelector('[aria-label="改题 Q-02"]')).toBeNull();
  expect(btn(c, "夜间是否有人值守告警")).toBeTruthy();                      // 服务端还没回，本地先变
  expect(c.querySelectorAll(".qe-row")[1].textContent).toContain("人改");
  await act(async () => { release.no(new Error("网络不通")); }); await tick();
  expect(btn(c, "是否有 7×24 值守")).toBeTruthy();                          // 回滚
  const alert = c.querySelector('[role="alert"]');
  expect(alert.textContent).toContain("没保存上 · 网络不通");
  stub.surveyQEdit = vi.fn(async () => VIEW());
  await click(btn(alert, "重试"));
  expect(stub.surveyQEdit).toHaveBeenCalledWith("BANK-A", 2, expect.objectContaining({ text: "夜间是否有人值守告警" }));
  expect(c.querySelector('[role="alert"]')).toBeNull();
});

test("AC-p59-survey-prep-11：拖动把手 Alt+↓ 等价排序", async () => {
  stub.surveyQ = async () => VIEW();
  stub.surveyQOrder = vi.fn(async () => VIEW());
  const c = await render();
  await act(async () => { btn(c, "排序 Q-01").dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", altKey: true, bubbles: true })); });
  await tick();
  expect(stub.surveyQOrder).toHaveBeenCalledWith("BANK-A", "运维部", [2, 1]);
});

test("AC-p59-survey-prep-12、AC-p59-survey-prep-14：加题三种：从题库挑（按本部门）、Agent 按检查点出题、手写必须挂检查点", async () => {
  stub.surveyQ = async () => VIEW();
  stub.surveyQBank = vi.fn(async () => [{ qid: "Q-09", control: "SOC.PRC.01", text: "告警规则多久复核一次" }]);
  stub.surveyQAdd = vi.fn(async () => VIEW());
  const c = await render();
  await click(btn(c, "+ 从题库加题"));
  expect(stub.surveyQBank).toHaveBeenCalledWith("BANK-A", "运维部");
  await click(btn(c, "加入"));
  expect(stub.surveyQAdd).toHaveBeenLastCalledWith("BANK-A", { dept: "运维部", source: "bank", qid: "Q-09" });
  await click(btn(c, "+ Agent 出题"));
  expect(btn(c, "生成").disabled).toBe(true);
  await type(c.querySelector('[aria-label="Agent 出题"] input'), "SOC.PRC.03");
  await click(btn(c, "生成"));
  expect(stub.surveyQAdd).toHaveBeenLastCalledWith("BANK-A", { dept: "运维部", source: "agent", control: "SOC.PRC.03" });
  await click(btn(c, "+ 手写一题"));
  const [stem, ctl, opts] = c.querySelectorAll('[aria-label="手写一题"] input');
  await type(stem, "值班交接是否有记录");
  expect(btn(c, "加入").disabled).toBe(true);
  await type(ctl, "SOC.PRC.04");
  await type(opts, "无 / 有");
  await click(btn(c, "加入"));
  expect(stub.surveyQAdd).toHaveBeenLastCalledWith("BANK-A", { dept: "运维部", source: "manual", text: "值班交接是否有记录",
    control: "SOC.PRC.04", role: "", options: ["无", "有"] });
});

test("AC-p59-survey-prep-13：Agent 草稿行：起草中不可改；草稿出来后确认 / 放弃", async () => {
  stub.surveyQ = async () => VIEW({ rows: [R(5, "A-1", "起草中", { draft: true, drafting: true }), R(6, "A-2", "审计整改是否按期验证", { draft: true })] });
  stub.surveyQConfirm = vi.fn(async () => VIEW());
  const c = await render();
  expect(c.textContent).toContain("起草中…");
  expect(c.textContent).toContain("Agent 草稿");
  await click(btn(c, "确认"));
  expect(stub.surveyQConfirm).toHaveBeenCalledWith("BANK-A", 6, true);
});

test("AC-p59-survey-prep-15：删题：只靠问卷取证时弹“覆盖会下降，改成访谈吗？”三选", async () => {
  stub.surveyQ = async () => VIEW();
  stub.surveyQImpact = async () => ({ id: 2, questionnaire_only: true, prompt: "覆盖会下降，改成访谈吗？" });
  stub.surveyQRemove = vi.fn(async () => VIEW());
  const c = await render();
  await click(btn(c, "删题 Q-02"));
  const dlg = c.querySelector('[aria-label="删题 Q-02"][role="alertdialog"]');
  expect(dlg.textContent).toContain("覆盖会下降，改成访谈吗？");
  expect(btn(c, "仍删除").disabled).toBe(true);
  expect(btn(c, "取消")).toBeTruthy();
  await click(btn(c, "改成访谈"));
  expect(stub.surveyQRemove).toHaveBeenCalledWith("BANK-A", 2, { choice: "interview", reason: "" });
  expect(c.textContent).toContain("已改成访谈");
});

test("已发放且有改动：生成增量补发件只含改动的题", async () => {
  stub.surveyQ = async () => VIEW();
  stub.surveyQIssue = vi.fn(async () => {});
  const c = await render();
  await click(btn(c, "生成增量补发件"));
  expect(stub.surveyQIssue).toHaveBeenCalledWith("BANK-A", "运维部", "delta");
  expect(c.textContent).toContain("已生成增量补发件（运维部 v2，1 题）");
});

// issue 2195（总成 2.7 长列表虚拟化）：一个部门超 100 题只渲染可见窗口，排序仍按全表下标
test("问卷 150 题只渲染可见窗口，上下占位撑高；窗口外的题键盘排序仍按全表位置", async () => {
  const rows = Array.from({ length: 150 }, (_, i) => R(i + 1, `Q-${i + 1}`, `题 ${i + 1}`));
  const ord = [];
  stub.surveyQ = async () => VIEW({ rows });
  stub.surveyQOrder = async (c, dept, ids) => { ord.push(ids); return VIEW({ rows }); };
  const c = await render();
  const real = c.querySelectorAll("ol.qe-list > li.qe-row");
  expect(real.length).toBeGreaterThan(0);
  expect(real.length).toBeLessThan(60);
  expect(c.querySelector("ol.qe-list > li.vpad[aria-hidden]")).toBeTruthy();
  const box = c.querySelector("[data-vbox]");
  expect(box).toBeTruthy();
  await act(async () => { box.scrollTop = 64 * 100; box.dispatchEvent(new Event("scroll")); });
  const hd = btn(c, "排序 Q-101");
  expect(hd).toBeTruthy();
  await act(async () => { hd.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", altKey: true, bubbles: true })); });
  await tick();
  expect(ord[0].indexOf(101)).toBe(99);
});
