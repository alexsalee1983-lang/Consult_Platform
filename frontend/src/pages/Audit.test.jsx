// 六期 A152（#967）：审计日志页——中文名、结果标签（越权被拒醒目）、最近自动校验、失败红条、空态、默认近 7 天。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const counts = [];
const state = { trend: null, rows: [], status: { auto: { at: "2027-01-08T03:00:00Z", ok: true, checked: 120 }, alert: null } };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    auditMeta: async () => ({
      prefixes: [{ value: "project.deletion.", label: "资料删除" }, { value: "kb.", label: "知识库" }],
      results: [{ value: "allowed", label: "通过", tone: "ok" }, { value: "denied", label: "越权被拒", tone: "danger" }],
      names: { "project.read": "查看项目", "kb.publish": "发布条目" }, detail_keys: { reason: "原因", length: "长度" },
    }),
    auditStatus: async () => state.status,
    auditTrend: async () => state.trend,
    auditHeads: async () => [{ at: "2027-01-08T02:00:00Z", stamp: "20270108T020000Z", head_id: 7, head_hash: "c".repeat(64) }],
    audit: async (p) => { calls.push(p); return state.rows; },
    auditCount: async (p) => { counts.push(p); return { total: 1208 }; },
    auditExport: async () => ({}),
    verifyAudit: async () => ({ ok: true, checked: 1, legacy: 0 }),
  },
}));
const { default: Audit, range, detailText, detailMeta } = await import("./Audit.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter><Audit /></MemoryRouter>);
  });
  await act(async () => {});
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); calls.length = 0; counts.length = 0; });

test("操作列显示中文名、悬停看代码；越权被拒醒目；详情键名翻译", async () => {
  state.rows = [{ id: 3, at: "2027-01-08T03:00:00Z", actor: "u1", action: "project.read", result: "denied",
    project_code: "BANK-A", detail: '{"reason": "not_member", "length": 12}', hash: "a".repeat(64) }];
  const c = await render();
  const td = [...c.querySelectorAll("td span")].find((x) => x.textContent === "查看项目");
  expect(td.title).toBe("project.read");
  expect(c.querySelector("td .u-chip b").textContent).toBe("越权被拒");
  expect(c.querySelector("tbody tr").title).toContain("原因：not_member；长度：12");
  expect([...c.querySelectorAll("option")].map((o) => o.textContent)).toContain("资料删除");
  expect(c.textContent).toContain("最近自动校验（每小时）");
  expect(c.textContent).toContain("备份 20270108T020000Z");
  expect(c.querySelector('[role="alert"]')).toBeNull();
  expect(calls[0].since).toBeTruthy();
  expect(new Date(calls[0].until) - new Date(calls[0].since)).toBe(7 * 86400000);
}, 30000);

test("校验失败：页面顶部红条", async () => {
  state.rows = [];
  state.status = { auto: { at: "2027-01-08T03:00:00Z", ok: false }, alert: { at: "2027-01-08T03:00:00Z", ok: false, error_id: 12377 } };
  const c = await render();
  expect(c.querySelector(".blocked[role=alert]").textContent).toContain("第 12377 条记录起对不上");
  expect(c.textContent).toContain("没有符合条件的记录");
}, 30000);

test("日期换算与详情兜底", () => {
  const r = range("2027-01-01", "2027-01-01");
  expect(new Date(r.until) - new Date(r.since)).toBe(86400000);
  expect(detailText("not json", {})).toBe("not json");
});

test("六期 2009 近 7 天事件按类别：四类图例带合计，机密级命中写结论句", async () => {
  const days = ["01-02", "01-03", "01-04", "01-05", "01-06", "01-07", "01-08"];
  state.trend = { days, series: [
    { key: "auth", label: "登录与权限", values: [1, 0, 0, 0, 0, 0, 2] },
    { key: "llm", label: "网关调用", values: [0, 0, 0, 0, 0, 5, 0] },
    { key: "guard", label: "机密级命中", values: [0, 0, 2, 1, 0, 3, 0] },
    { key: "rules", label: "规则与删除", values: [0, 0, 0, 0, 0, 0, 1] },
  ] };
  const e = await render();
  const p = e.querySelector('[aria-label="近 7 天事件"]');
  expect(p.textContent).toContain("按类别");
  expect(p.textContent).toContain("登录与权限 3");
  expect(p.textContent).toContain("机密级命中 6 次");
  expect(p.querySelectorAll("rect").length).toBe(7);
  state.trend = null;
});

test("六期 2448 v10 事件表：七列、长度/摘要哈希首4…尾4/命中类别从详情取，标题条共 N 条", async () => {
  state.status = { auto: null, alert: null };
  state.rows = [{ id: 9, at: "2027-01-08T01:12:00Z", actor: "zl", action: "kb.publish", result: "blocked",
    project_code: "BANK-A", detail: '{"length": 412, "sha256": "9f3a00000000c21e", "kinds": ["IP 规划"]}', hash: "b".repeat(64) }];
  const c = await render();
  expect([...c.querySelectorAll("thead th")].map((x) => x.textContent))
    .toEqual(["时间", "操作人", "事件", "对象", "长度", "摘要哈希", "命中类别"]);
  const tds = [...c.querySelectorAll("tbody td")].map((x) => x.textContent);
  expect(tds.slice(3)).toEqual(["BANK-A", "412", "9f3a…c21e", "IP 规划"]);
  expect(c.textContent).toContain("共 1208 条");
}, 30000);

test("六期 2448 detailMeta：没有元数据回“—”、摘要哈希退回链哈希、类别字段兼容 categories", () => {
  expect(detailMeta('{"reason": "x"}', "")).toEqual({ length: "—", digest: "—", cats: [] });
  expect(detailMeta("", "4b07".padEnd(60, "0") + "e9d0").digest).toBe("4b07…e9d0");
  expect(detailMeta('{"len": 3, "categories": "密钥"}', null)).toEqual({ length: 3, digest: "—", cats: ["密钥"] });
  expect(detailMeta("not json", null).cats).toEqual([]);
});

test("表头分段：点“机密级命中”按 guard. 前缀查询，点“全部”清空", async () => {
  state.rows = [];
  const c = await render();
  const btn = (n) => [...c.querySelectorAll('[aria-label="快速筛选"] button')].find((b) => b.textContent === n);
  expect(btn("全部").getAttribute("aria-pressed")).toBe("true");
  await act(async () => { btn("机密级命中").click(); });
  expect(calls[calls.length - 1].action).toBe("guard.");
  expect(btn("机密级命中").getAttribute("aria-pressed")).toBe("true");
  await act(async () => { btn("删除").click(); });
  expect(calls[calls.length - 1].action).toBe("project.deletion.");
  await act(async () => { btn("全部").click(); });
  expect(calls[calls.length - 1].action).toBeFalsy();
}, 30000);
