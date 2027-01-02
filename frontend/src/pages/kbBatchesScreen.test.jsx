// 六期 #2176 → issue 2617（负责人 01-02 五处冲突结论：初筛按来源列，位置按演示 v10.2 在来源与采集页签）：
// 入库批次页签不再出初筛小表；来源与采集页签“初筛”列 来源 / 新增 · 修订 / 初筛 / 结果，待来源确认的行带“来源确认”。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: KbBatches } = await import("./KbBatches.jsx");
const { ScreenPanel } = await import("./KbSources.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const box = (c) => c.querySelector('[aria-label="初筛"]');

test("入库批次页签：不出初筛小表，例外清单在入库批次表之前，批次表按演示六列", async () => {
  Object.assign(stub, {
    kbBatches: () => Promise.resolve([]), kbBatchSources: () => Promise.resolve({ dirs: [], questions: [] }),
    kbIngestExceptions: () => Promise.resolve({ items: [] }), kbBatchScreen: vi.fn(() => Promise.resolve({ items: [], dropped: 0 })) });
  const c = await render(<KbBatches />);
  expect(box(c)).toBeNull();
  expect(stub.kbBatchScreen).not.toHaveBeenCalled();
  const exc = c.querySelector('[aria-label="例外清单"]');
  const bat = c.querySelector('[aria-label="批次列表"]');
  expect(exc.compareDocumentPosition(bat) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect([...bat.querySelectorAll("thead th")].map((x) => x.textContent)).toEqual(["批次", "条数", "回归评测", "Agent 抽检", "例外", ""]);
});

test("来源与采集 · 初筛：按来源列，待来源确认的行带“来源确认”去来源确认卡", async () => {
  stub.kbBatchScreen = () => Promise.resolve({ items: [], dropped: 0, by_source: [
    { kind: "法律法规库", created: 6, revised: 2, screen: "Agent 初筛（经网关）", result: "8 条进下发包", confirm: false },
    { kind: "国家标准公开目录", created: 3, revised: 0, screen: "Agent 初筛（经网关）", result: "1 条付费标准 · 待来源确认", confirm: true },
  ] });
  const c = await render(<ScreenPanel />);
  const t = box(c);
  expect(t.querySelector("h2").textContent).toBe("初筛");
  expect(t.textContent).toContain("平台内经网关初筛；采集机不调用模型");
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["来源", "新增 / 修订", "初筛", "结果"]);
  const rows = [...t.querySelectorAll("tbody tr")];
  expect([...rows[0].querySelectorAll("td")].map((x) => x.textContent)).toEqual(["法律法规库", "新增 6 · 修订 2", "Agent 初筛（经网关）", "8 条进下发包"]);
  expect(rows[0].querySelector("a")).toBeNull();
  expect(rows[1].cells[1].textContent).toBe("新增 3");
  const a = rows[1].querySelector("a");
  expect(a.textContent).toBe("来源确认");
  expect(a.getAttribute("href")).toBe("/kb/card/source");
});

test("后端还没出 by_source：表头照演示，正文写“待后端补字段”", async () => {
  stub.kbBatchScreen = () => Promise.resolve({ items: [], dropped: 3 });
  const c = await render(<ScreenPanel />);
  const t = box(c);
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["来源", "新增 / 修订", "初筛", "结果"]);
  expect(t.querySelector("tbody").textContent).toBe("待后端补字段");
});
