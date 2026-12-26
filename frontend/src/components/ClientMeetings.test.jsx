// #1363：客户会议表（issue 1376 移到计划页，54-v4 P6.plan）与团队转交（54-v4 f-handover）。接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "pm1" } }) }));
const { default: ClientMeetings, arrangeText } = await import("./ClientMeetings.jsx");
const { default: Handover } = await import("./Handover.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });
const btn = (n, t) => [...n.querySelectorAll("button")].find((b) => b.textContent === t);
function type(input, v) {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value").set;
  setter.call(input, v);
  input.dispatchEvent(new Event(input.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
}

const M = (o) => ({ name: "启动会", date: "2026-12-10", default_date: "2026-12-10", arrangement: "", merged_into: "",
  label: "", reason: "", changed: false, custom: false, ...o });
const view = (o) => ({ items: [M(), M({ name: "中期汇报", date: "2027-01-14" }),
  M({ name: "方案评审", date: "2027-02-04", arrangement: "merged", merged_into: "中期汇报", changed: true, reason: "客户要求" })],
small_project: true, hint: "4 周以内的小项目默认 3 场：启动、中期与评审合并、结项", can_edit: true, ...o });

test("安排列：日期显示月-日，合并显示并入哪场，跳过显示跳过", () => {
  expect(arrangeText(M())).toBe("12-10");
  expect(arrangeText(M({ arrangement: "merged", merged_into: "中期汇报" }))).toBe("与中期汇报合并");
  expect(arrangeText(M({ arrangement: "skipped" }))).toBe("跳过");
  expect(arrangeText(M({ date: null }))).toBe("待定");
});

test("项目经理：每场会有改日期/合并/跳过，改过的有恢复默认；加一场会；小项目提示", async () => {
  stub.clientMeetings = async () => view();
  const n = await render(<ClientMeetings code="BANK-A" />);
  const txt = n.textContent;
  expect(txt).toContain("与中期汇报合并");
  expect(txt).toContain("客户要求");
  expect(txt).toContain("4 周以内的小项目默认 3 场");
  expect(n.querySelectorAll("tbody tr")[2].textContent).toContain("恢复默认");
  expect(n.querySelectorAll("tbody tr")[0].textContent).not.toContain("恢复默认");
  expect(btn(n, "加一场会")).toBeTruthy();
});

test("合并：选并入的会、写理由后提交，只列要开的会作为并入对象", async () => {
  stub.clientMeetings = async () => view();
  const calls = [];
  stub.changeClientMeeting = async (code, name, body) => { calls.push([code, name, body]); return view(); };
  const n = await render(<ClientMeetings code="BANK-A" />);
  await act(async () => { n.querySelectorAll("tbody tr")[0].querySelectorAll("button")[1].click(); });
  const sel = n.querySelector('select[aria-label="并入"]');
  expect([...sel.options].map((o) => o.value)).toEqual(["", "中期汇报"]);
  expect(btn(n, "保存会议").disabled).toBe(true);
  await act(async () => { type(sel, "中期汇报"); });
  await act(async () => { type(n.querySelector('input[aria-label="理由"]'), "客户希望一次汇报"); });
  await act(async () => { btn(n, "保存会议").click(); });
  await flush();
  expect(calls).toEqual([["BANK-A", "启动会", { reason: "客户希望一次汇报", date: "2026-12-10", action: "merge", into: "中期汇报" }]]);
  expect(n.textContent).toContain("计划版本 +1");
});

test("成员只看：没有按钮", async () => {
  stub.clientMeetings = async () => view({ can_edit: false });
  const n = await render(<ClientMeetings code="BANK-A" />);
  expect(n.querySelectorAll("button").length).toBe(0);
  expect(n.textContent).toContain("你是只读");
});

const MEMBERS = [{ username: "pm1", display_name: "项目经理甲", project_role: "manager" },
  { username: "c1", display_name: "顾问乙", project_role: "member" }, { username: "c2", display_name: "顾问丙", project_role: "member" }];

test("转交：选交出人、接手人 → 摘要草稿可改 → 一并转交计数 → 确认转交", async () => {
  stub.members = async () => MEMBERS;
  stub.handovers = async () => ({ items: [] });
  stub.draftHandover = async (code, body) => ({ id: 7, ...body, summary: "主写 D2 起草中。", status: "draft", by_agent: true,
    counts: { todos: 2, deliverables: 1, interviews: 0 } });
  let sent;
  stub.confirmHandover = async (code, id, summary) => { sent = [code, id, summary]; return { id, from_user: "c1", to_user: "c2" }; };
  const n = await render(<Handover code="BANK-A" />);
  expect(btn(n, "生成交接摘要").disabled).toBe(true);
  await act(async () => { type(n.querySelector('select[aria-label="交出人"]'), "c1"); });
  await act(async () => { type(n.querySelector('select[aria-label="接手人"]'), "c2"); });
  await act(async () => { btn(n, "生成交接摘要").click(); });
  await flush();
  expect(n.textContent).toContain("Agent 草稿，可改");
  expect(n.textContent).toContain("待办 2 条 · 交付件主写 1 份 · 访谈场次 0");
  await act(async () => { type(n.querySelector("textarea"), "主写 D2 起草中，口径避免“不合规”。"); });
  await act(async () => { btn(n, "确认转交").click(); });
  await flush();
  expect(sent).toEqual(["BANK-A", 7, "主写 D2 起草中，口径避免“不合规”。"]);
  expect(n.textContent).toContain("已转交给顾问丙");
});

test("转交：非项目经理不出发起控件，只看记录", async () => {
  stub.members = async () => MEMBERS.map((m) => ({ ...m, project_role: "member" }));
  stub.handovers = async () => ({ items: [{ id: 1, from_user: "c1", to_user: "c2", status: "done", counts: { todos: 3, deliverables: 2, interviews: 0 } }] });
  const n = await render(<Handover code="BANK-A" />);
  expect(n.querySelectorAll("button").length).toBe(0);
  expect(n.textContent).toContain("顾问乙 → 顾问丙 · 已转交");
});

test("issue 1504 会议往后改日期：出“调整计划”关联，带起点与顺延工作日", async () => {
  const { MemoryRouter } = await import("react-router");
  stub.clientMeetings = async () => view();
  stub.changeClientMeeting = async () => view();
  await render(<MemoryRouter><ClientMeetings code="BANK-A" /></MemoryRouter>);
  const row = [...el.querySelectorAll("tr")].find((r) => r.textContent.includes("中期汇报"));
  await act(async () => { btn(row, "改日期").click(); });
  type(el.querySelector('input[aria-label="日期"]'), "2027-01-21");
  const why = el.querySelector('input[aria-label="理由"], textarea[aria-label="理由"]') || [...el.querySelectorAll("input")].find((i) => i.type !== "date");
  type(why, "客户推迟");
  await act(async () => { btn(el, "保存会议").click(); });
  await flush();
  const a = [...el.querySelectorAll("a.rel")].find((x) => x.textContent.includes("调整计划"));
  expect(a.getAttribute("href")).toBe("/project/BANK-A?adjust=1&reason=client&from=2027-01-14&days=5");
});
