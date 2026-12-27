// #1869（总成附录 F.10 续第四批）：投料箱（6.4，AC-kfeed）与产品页（6.6，AC-kprod）验收用例里前端可判的条件；虚拟数据
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { ApiError } from "../api.js";
import { navGroups } from "../nav.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));
const { default: KbIntake } = await import("./KbIntake.jsx");
const { default: KbProduct } = await import("./KbProduct.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node, url = "/kb/intake") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}>{node}</MemoryRouter>); });
  await flush();
}
const BAD = /undefined|NaN|null/;
const UP = (o) => ({ uploaded_by: "u1", size: 10, created_at: "2026-12-01T00:00:00Z", cited: 0, published: false, ...o });

// ---- 投料箱 ----
test("AC-kfeed-01：我投的只有名称、状态、被引用三列；已发布 / 退回加一句原因 / 被引用次数", async () => {
  Object.assign(stub, {
    kbWanted: async () => [], kbRouted: async () => [],
    kbUploads: async () => [UP({ id: 1, filename: "告警分级做法.md", status: "deid_passed", published: true, cited: 4 }),
      UP({ id: 2, filename: "网络图.md", status: "deid_rejected", reject_reason: "含完整网络拓扑，属机密级。" })],
  });
  await render(<KbIntake />);
  const t = el.querySelector('[aria-label="投料列表"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["名称", "状态", "被引用"]);
  const rows = [...t.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((d) => d.textContent));
  expect(rows[0]).toEqual(["告警分级做法.md", "已发布", "4"]);
  expect(rows[1][1]).toBe("退回 · 含完整网络拓扑，属机密级。");
  expect(rows[1][2]).toBe("—");
});

test("AC-kfeed-02：还在取数时有加载提示的位置，不出 undefined", async () => {
  Object.assign(stub, { kbWanted: () => new Promise(() => {}), kbRouted: () => new Promise(() => {}), kbUploads: () => new Promise(() => {}) });
  await render(<KbIntake />);
  expect(el.textContent).toContain("投料箱");
  expect(el.querySelector('[aria-label="上传资料"]')).not.toBeNull();   // 拖放区先出
  expect(el.textContent).not.toMatch(BAD);
});

test("AC-kfeed-03：现在最缺取数失败不当成“暂时不缺”；我投的失败写原因", async () => {
  Object.assign(stub, { kbWanted: async () => { throw new Error("网关超时"); }, kbRouted: async () => [],
    kbUploads: async () => { throw new Error("服务暂不可用"); } });
  await render(<KbIntake />);
  expect(el.textContent).toContain("“现在最缺”加载失败：网关超时");
  expect(el.querySelector('[aria-label="投料列表"]').textContent).toContain("服务暂不可用");
});

test("AC-kfeed-04：没有投料、不缺时写“还没有投料”“暂时不缺”，不出 undefined / NaN / null", async () => {
  Object.assign(stub, { kbWanted: async () => [], kbRouted: async () => [], kbUploads: async () => [] });
  await render(<KbIntake />);
  expect(el.textContent).toContain("还没有投料");
  expect(el.textContent).toContain("暂时不缺");
  expect(el.querySelector('[aria-label="进展汇总"]').textContent).toContain("暂无投料份数");
  expect(el.textContent).not.toMatch(BAD);
});

test("AC-kfeed-05：现在最缺最多 3 条，点“补这个”预填挂载位置", async () => {
  const rows = [1, 2, 3].map((i) => ({ id: i, label: `SOC · 第 ${i} 章`, need: "方法", demand: i }));
  Object.assign(stub, { kbWanted: async () => rows, kbRouted: async () => [], kbUploads: async () => [] });
  await render(<KbIntake />);
  const panel = el.querySelector('[aria-label="现在最缺"]');
  const picks = [...panel.querySelectorAll("button")].filter((b) => b.textContent === "补这个");
  expect(picks.length).toBeLessThanOrEqual(3);
  await act(async () => { picks[1].click(); });
  expect(el.querySelector('[aria-label="补缺口"]').textContent).toContain("已预填：挂到 SOC · 第 2 章");
});

test("AC-kfeed-06：严格保护项目投料被拒收，队列里显示后端一句原因", async () => {
  const kbUpload = vi.fn(async () => { throw new ApiError(422, "严格保护项目资料不出现场，不收投料"); });
  Object.assign(stub, { kbWanted: async () => [], kbRouted: async () => [], kbUploads: async () => [], kbUpload });
  await render(<KbIntake />);
  const up = el.querySelector('[aria-label="上传资料"]');
  await act(async () => {
    const i = up.querySelector('[aria-label="客户代号"]');
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(i, "MFG-C");
    i.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const input = up.querySelector('input[type="file"]');
  await act(async () => {
    Object.defineProperty(input, "files", { value: [new File(["x"], "做法.md")], configurable: true });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await flush(); await flush();
  expect(kbUpload).toHaveBeenCalled();
  expect(up.textContent).toContain("严格保护项目资料不出现场，不收投料");
});

test("AC-kfeed-08：误投的公司模板在我投的留一行“已转模板候选 → 公司模板”，链到版本与审批", async () => {
  Object.assign(stub, { kbWanted: async () => [], kbUploads: async () => [],
    kbRouted: async () => [{ template_candidate: 7, label: "v2026.3", status: "已转模板候选 → 公司模板",
      stage_name: "候选，待知识管理员审", link: "/settings/rules?tab=ver" }] });
  await render(<KbIntake />);
  const row = el.querySelector('[aria-label="去向"]');
  expect(row.textContent).toContain("公司模板 v2026.3");
  expect(row.textContent).toContain("已转模板候选 → 公司模板");
  expect(row.querySelector("a").getAttribute("href")).toBe("/settings/rules?tab=ver");
  expect(el.textContent).not.toContain("还没有投料");
});

test("AC-kfeed-10 / AC-kprod-08：左栏知识中心仍是 4 项，没有产品、没有新项", () => {
  const user = { username: "u1", roles: ["knowledge_admin"] };
  const kb = navGroups(user, {}).find((g) => g.key === "kb").items;
  expect(kb.map((x) => x.label)).toEqual(["知识全景", "健康总览", "缺口与补齐", "投料箱"]);
});

// ---- 产品页 ----
const PROD = (o = {}) => ({
  code: "SOC", name: "SOC 运营体系设计",
  coverage: { rate: 0, covered: 0, total: 0 }, baseline: { version: "v0" }, in_use: 0,
  tabs: { scope: [], roles: [], questions: [], observe: [], docs: [], outputs: [] }, samples: [], ...o,
});

test("AC-kprod-02：取数中只出加载提示", async () => {
  stub.kbProduct = () => new Promise(() => {});
  await render(<KbProduct code="SOC" />);
  expect(el.textContent).toContain("加载中");
  expect(el.querySelector("[role=tab]")).toBeNull();
});

test("AC-kprod-03：主接口出错“产品页：这部分没取到 · 重试”，重试成功出页签", async () => {
  let n = 0;
  stub.kbProduct = vi.fn(async () => { n += 1; if (n === 1) throw new ApiError(500, "内部错误"); return PROD(); });
  await render(<KbProduct code="SOC" />);
  const alert = el.querySelector('[role="alert"]');
  expect(alert.textContent).toContain("产品页：这部分没取到");
  await act(async () => { alert.querySelector("button").click(); });
  await flush();
  expect(stub.kbProduct).toHaveBeenCalledTimes(2);
  expect([...el.querySelectorAll("[role=tab]")].map((x) => x.textContent)).toEqual(["范围", "分工", "问卷", "观察", "资料", "交付件结构"]);
});

test("AC-kprod-04：产品配置全空时各页签与黄金样例给空态，不出 undefined / NaN / null", async () => {
  stub.kbProduct = async () => PROD();
  await render(<KbProduct code="SOC" />);
  expect(el.textContent).toContain("产品配置里还没有这一项");
  expect(el.textContent).toContain("还没有黄金样例");
  expect(el.textContent).not.toMatch(BAD);
});

test("AC-kprod-05：没有这个产品（404）写“没有这个产品”，不给重试", async () => {
  stub.kbProduct = async () => { throw new ApiError(404, "没有这个产品"); };
  await render(<KbProduct code="NOPE" />);
  expect(el.textContent).toContain("没有这个产品");
  expect(el.querySelector('[role="alert"]')).toBeNull();
});

test("AC-kfeed-11：进展汇总环与我投的列表同一份数据，合计等于行数", async () => {
  Object.assign(stub, { kbWanted: async () => [], kbRouted: async () => [],
    kbUploads: async () => [UP({ id: 1, filename: "a.md", status: "deid_passed", published: true }),
      UP({ id: 2, filename: "b.md", status: "parsed" }), UP({ id: 3, filename: "c.md", status: "failed" })] });
  await render(<KbIntake />);
  const rows = el.querySelectorAll('[aria-label="投料列表"] tbody tr').length;
  expect(rows).toBe(3);
  const ring = el.querySelector('[aria-label="进展汇总"]').textContent;
  expect(ring.startsWith(String(rows))).toBe(true);
  expect(ring).toContain("已发布 1处理中 1退回 1");
});
