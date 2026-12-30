// 四期 A42：结项面板——缺验收单签字凭证列为待办；暂停要写原因、暂停中显示恢复；提前结项带 kind。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "pm1" } }) }));
const { default: Closeout } = await import("./Closeout.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const LIST = { sign_proofs: [], acceptance_proof_missing: true, unsigned: [], open_cards: [], stale_sections: [],
  open_customizations: [], contract: null, retro: null, ready: false, terminated_on: null, terminate_kind: "", paused_on: null };
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
function type(node, value) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
}
function setup(p = { code: "BANK-A", paused_on: null }) {
  stub.closeout = vi.fn(async () => LIST);
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "manager" }]);
  return render(<Closeout p={p} onChange={() => {}} />);
}

test("缺验收单签字凭证列为待办，登记区只说存状态与哈希", async () => {
  const c = await setup();
  expect(c.textContent).toContain("缺验收单签字凭证");
  expect(c.textContent).toContain("文件和正文不保存");
  expect(btn(c, "登记签字页").disabled).toBe(true);
});

test("暂停须写原因；暂停中显示恢复", async () => {
  stub.pauseProject = vi.fn(async () => ({}));
  const c = await setup();
  await act(async () => btn(c, "暂停项目").click());
  expect(btn(c, "确认暂停").disabled).toBe(true);
  await act(async () => type(c.querySelector('label input.inp'), "客户内部调整"));
  await act(async () => btn(c, "确认暂停").click());
  expect(stub.pauseProject).toHaveBeenCalledWith("BANK-A", "客户内部调整");
  act(() => root.unmount()); el.remove();
  stub.resumeProject = vi.fn(async () => ({}));
  const c2 = await setup({ code: "BANK-A", paused_on: "2026-11-20" });
  expect(c2.textContent).toContain("关口与提醒已冻结");
  await act(async () => btn(c2, "恢复项目").click());
  expect(stub.resumeProject).toHaveBeenCalledWith("BANK-A");
});

test("提前结项把 kind 传给终止接口", async () => {
  stub.terminateProject = vi.fn(async () => ({}));
  const c = await setup();
  await act(async () => btn(c, "终止或提前结项").click());
  await act(async () => c.querySelector('input[value="early_close"]').click());
  const inputs = [...c.querySelectorAll("label input.inp")];
  await act(async () => type(inputs[inputs.length - 1], "客户预算调整"));
  await act(async () => btn(c, "下一步")?.click());
  const ok = btn(c, "确认提前结项");
  expect(ok).toBeDefined();
  await act(async () => ok.click());
  expect(stub.terminateProject).toHaveBeenCalledWith("BANK-A", "客户预算调整", "early_close");
});

test("结项清单列出未处理的变更单和未落实的修订指令（工作项 1087：不出来源卡编号）", async () => {
  stub.closeout = vi.fn(async () => ({ ...LIST,
    open_change_orders: [{ id: 3, code: "CO-3", request: "D6 加一份值班手册", status_name: "待项目经理确认" }],
    open_revisions: [{ route_name: "上游变更", deliverable: "D4", section: null, source_card: 9 },
      { route_name: "客户意见", deliverable: "D4", section: 1, source_card: null }] }));
  stub.members = vi.fn(async () => []);
  const c = await render(<Closeout p={{ code: "BANK-A", paused_on: null }} onChange={() => {}} />);
  expect(c.textContent).toContain("D6 加一份值班手册（待项目经理确认）");
  expect(c.textContent).not.toContain("CO-3");
  expect(c.textContent).toContain("上游变更 · 差距分析报告");
  expect(c.textContent).not.toContain("来源卡");
  expect(c.textContent).toContain("客户意见 · 差距分析报告 第 1 章");
});

test("五期 A79：合同验收标准逐条勾选，未勾的列为待办；只有项目经理能勾", async () => {
  stub.closeout = vi.fn(async () => ({ ...LIST, acceptance_unchecked: 1, acceptance_items: [
    { key: "k1", text: "D4 经甲方书面确认", checked: true }, { key: "k2", text: "D5 经甲方书面确认", checked: false }] }));
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "manager" }]);
  stub.tickAcceptance = vi.fn(async () => ({ items: [] }));
  const c = await render(<Closeout p={{ code: "BANK-A", paused_on: null }} onChange={() => {}} />);
  const box = c.querySelector('[aria-label="合同验收标准逐条对照"]');
  expect(box.textContent).toContain("未勾 1");
  const boxes = [...box.querySelectorAll('input[type="checkbox"]')];
  expect(boxes.map((b) => b.checked)).toEqual([true, false]);
  await act(async () => boxes[1].click());
  expect(stub.tickAcceptance).toHaveBeenCalledWith("BANK-A", "k2", true);
});

test("六期 A155：结项清单按收尾四步排，顺序为 验收 → 复盘 → 归档 → 处置", async () => {
  const c = await setup();
  const hs = [...c.querySelectorAll("h3")].map((h) => h.textContent);
  expect(hs).toEqual(["验收对照", "复盘与沉淀", "归档", "数据处置"]);   // #1087：54-v4 不带圈数字
  for (const w of ["近期可写率", "商机", "⛔", "够写", "D1", "全景", "运行与审计"]) expect(c.textContent).not.toContain(w);
});

test("六期 A151：结项清单加载失败显示原因和重试，不再静默空白", async () => {
  stub.closeout = vi.fn(async () => { throw new Error("网络错误"); });
  stub.members = vi.fn(async () => []);
  const c = await render(<Closeout p={{ code: "BANK-A", paused_on: null }} onChange={() => {}} />);
  expect(c.querySelector('[role="alert"]').textContent).toContain("结项清单加载失败：网络错误");
  stub.closeout = vi.fn(async () => LIST);
  await act(async () => btn(c, "重试").click());
  expect(c.textContent).toContain("缺验收单签字凭证");
});

test("工作项 1087：需更新的章、未落实的修订指令只写交付件中文名，不出编号和来源卡号", async () => {
  stub.closeout = vi.fn(async () => ({ ...LIST,
    stale_sections: [{ deliverable_code: "D4", seq: 2, title: "现状差距" }],
    open_revisions: [{ route_name: "回流修订", deliverable: "D4", section: 3, source_card: 17 }] }));
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "manager" }]);
  const c = await render(<Closeout p={{ code: "BANK-A", paused_on: null }} onChange={() => {}} />);
  expect(c.textContent).toContain("差距分析报告 第 2 章 现状差距");
  expect(c.textContent).toContain("回流修订 · 差距分析报告 第 3 章");
  expect(c.textContent).not.toMatch(/D4|来源卡|#17/);
});

test("issue 2493：事实清单客户确认未闭环列为结项清单待办（从调研 → 分析关口移到收尾）", async () => {
  stub.closeout = vi.fn(async () => ({ ...LIST, d3_confirm_missing: ["D3 客户确认版还有 2 条客户未回"] }));
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "manager" }]);
  const c = await render(<Closeout p={{ code: "BANK-A", paused_on: null }} onChange={() => {}} />);
  expect(c.textContent).toContain("事实清单客户确认未闭环");
  expect(c.textContent).toContain("客户确认版还有 2 条客户未回");
  expect(c.textContent).not.toMatch(/D3/);
});

// issue 1933：归档登记签字页可选数据处置确认书；处置清单确认有效后才可选
const kindOpt = (c) => c.querySelector('select[aria-label="凭证类型"] option[value="disposal"]');
test("issue 1933 凭证类型含数据处置确认书，清单未确认时不可选", async () => {
  stub.disposal = vi.fn(async () => ({ items: [], confirmed: null }));
  const c = await setup();
  const o = kindOpt(c);
  expect(o.textContent).toContain("数据处置确认书");
  expect(o.disabled).toBe(true);
  expect(c.textContent).toContain("处置清单确认后才能登记数据处置确认书");
});

test("issue 1933 清单确认有效后可登记数据处置确认书", async () => {
  stub.disposal = vi.fn(async () => ({ items: [], confirmed: { by: "pm1", at: "2026-12-20", valid: true } }));
  stub.addSignProof = vi.fn(async () => ({}));
  const c = await setup();
  expect(kindOpt(c).disabled).toBe(false);
  const sel = c.querySelector('select[aria-label="凭证类型"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, "disposal");
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => type(c.querySelector('input[aria-label="签字日期"]'), "2026-12-21"));
  const f = c.querySelector('input[aria-label="签字页文件"]');
  const file = new File(["x"], "sign.pdf", { type: "application/pdf" });
  Object.defineProperty(f, "files", { value: [file] });
  await act(async () => f.dispatchEvent(new Event("change", { bubbles: true })));
  await act(async () => btn(c, "登记签字页").click());
  expect(stub.addSignProof).toHaveBeenCalledWith("BANK-A", "disposal", "2026-12-21", 1, file);
});
