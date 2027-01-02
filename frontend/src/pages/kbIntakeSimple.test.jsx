// 六期 A96：投料箱极简——只问“来自哪个项目”（无平台项目下拉）、现在最缺“补这个”预填、测试期免授权一行。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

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

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const WANTED = [{ id: 3, label: "SOC · SOC.MET.05-b", need: "方法", demand: 2 },
  { id: 4, label: "IRE · IRE.RSK.02-a", need: "实践", demand: 1 }];

async function render(url = "/kb/intake") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[url]}><KbIntake /></MemoryRouter>);
  });
}

test("只问来自哪个项目，不再列平台项目，授权一行免授权", async () => {
  const projects = vi.fn(() => Promise.resolve([{ code: "BANK-A" }]));
  Object.assign(stub, { projects, kbUploads: () => Promise.resolve([]), kbWanted: () => Promise.resolve([]) });
  await render();
  const up = el.querySelector('[aria-label="上传资料"]');
  const opts = [...up.querySelectorAll("option")].map((o) => o.textContent);
  expect(opts).toEqual(["平台外项目（填客户代号）", "不涉及客户"]);   // 54-v4 顺序
  expect(projects).not.toHaveBeenCalled();
  expect(up.textContent).toContain("测试期 · 免授权");
  expect(el.textContent).toContain("我投的");
  expect(el.textContent).not.toContain("授权编号");
});

test("现在最缺点补这个预填；?gap 从我的任务进来换成可读名称", async () => {
  Object.assign(stub, { kbUploads: () => Promise.resolve([]), kbWanted: () => Promise.resolve(WANTED) });
  await render("/kb/intake?gap=4");
  expect(el.querySelector('[aria-label="补缺口"]').textContent).toContain("IRE · IRE.RSK.02-a");
  const panel = el.querySelector('[aria-label="现在最缺"]');
  const pick = [...panel.querySelectorAll("button")].find((b) => b.textContent === "补这个");
  await act(async () => { pick.click(); });
  expect(el.querySelector('[aria-label="补缺口"]').textContent).toContain("SOC · SOC.MET.05-b");
  expect([...panel.querySelectorAll("button")].some((b) => b.textContent === "本次隐藏")).toBe(false);   // 54-v4 没有
});

test("问题 906：现在最缺显示中文章节名、内部键只放悬停；待确认写明原因", async () => {
  const rows = [{ id: 5, label: "SOC · ④ 现状评估报告初稿 第 3 章", key: "SOC.d4-ch3-method", need: "方法", demand: 6 }];
  const ups = [{ id: 9, filename: "复盘.md", status: "deid_pending", uploaded_by: "u1", size: 10,
    created_at: "2026-12-07T00:00:00Z", pending_reason: "未自动通过：审查结论“有条件通过”、风险低" }];
  Object.assign(stub, { kbUploads: () => Promise.resolve(ups), kbWanted: () => Promise.resolve(rows) });
  await render();
  const panel = el.querySelector('[aria-label="现在最缺"]');
  expect(panel.querySelector("b").textContent).toBe("SOC · ④ 现状评估报告初稿 第 3 章");
  expect(panel.textContent).toContain("缺方法 · 6 个项目要用");
  expect(panel.textContent).not.toContain("d4-ch3-method");
  expect(panel.querySelector('[title="SOC.d4-ch3-method"]')).not.toBeNull();
  expect(el.querySelector('[aria-label="待确认原因"]').textContent).toContain("有条件通过");
});

test("问题 1129：我投的显示已发布、退回原因和被引用次数", async () => {
  const rows = [
    { id: 1, filename: "告警分级模板.md", status: "deid_passed", published: true, cited: 5, uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 },
    { id: 2, filename: "值班交接规范.md", status: "deid_pending", published: false, cited: 0, uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 },
    { id: 3, filename: "网络图.md", status: "deid_rejected", published: false, cited: 0, reject_reason: "含完整网络拓扑，属机密级。", uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 },
  ];
  Object.assign(stub, { kbUploads: () => Promise.resolve(rows), kbWanted: () => Promise.resolve([]) });
  await render();
  const head = [...el.querySelectorAll('[aria-label="投料列表"] th')].map((th) => th.textContent);
  expect(head).toEqual(["名称", "状态", "被引用"]);
  const cells = [...el.querySelectorAll('[aria-label="投料列表"] tbody tr')].map((tr) => [...tr.children].map((td) => td.textContent));
  expect(cells[0][1]).toBe("已发布");
  expect(cells[0][2]).toBe("5");
  expect(cells[1][1]).not.toContain("已发布");
  expect(cells[1][2]).toBe("0");
  expect(cells[2][1]).toContain("退回 · 含完整网络拓扑，属机密级。");
  expect(cells[2][2]).toBe("—");
});

test("问题 1224：按 54-v4——页头说明、拖放区文案、8 步处理进度跟最近一条投料走", async () => {
  const rows = [{ id: 2, filename: "值班交接规范.md", status: "deid_pending", cited: 0, uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 }];
  Object.assign(stub, { kbUploads: () => Promise.resolve(rows), kbWanted: () => Promise.resolve([]) });
  await render();
  expect(el.textContent).toContain("拖进来就行。类型、门槛、标签、流程都由 Agent 自动做，只在出例外时找你");
  expect(el.textContent).toContain("把文件拖到这里，或点一下选择");
  expect(el.textContent).toContain("只收方法结构，不收报价与客户信息");
  expect(el.textContent).toContain("测试期 · 免授权（只针对公司内部资料）");
  expect(el.textContent).not.toContain("选择左边的一条投料");
  const steps = [...el.querySelectorAll('[aria-label="处理进度"] div')];
  expect(steps.map((d) => d.textContent)).toEqual(["入口检查", "授权", "去标识", "类型与 8 标签", "挂本体", "去重选优", "两家模型审", "发布 / 认可卡"]);
  expect(steps.map((d) => d.className)).toEqual(["ok", "ok", "on", "", "", "", "", ""]);
});

test("问题 1224：没有投料时进度全灰；已发布全绿", async () => {
  const { stepOf } = await import("./KbIntake.jsx");
  expect(stepOf(undefined)).toBe(-1);
  expect(stepOf({ status: "deid_passed", published: true })).toBe(8);
  expect(stepOf({ status: "received" })).toBe(0);
});

test("54-v4 逐区块：默认平台外项目、拖放区不禁用、客户代号框常显，没填代号就投给出提示", async () => {
  const kbUpload = vi.fn(() => Promise.resolve({ id: 1 }));
  Object.assign(stub, { kbUpload, kbUploads: () => Promise.resolve([]), kbWanted: () => Promise.resolve(WANTED) });
  await render();
  const up = el.querySelector('[aria-label="上传资料"]');
  expect(up.querySelector("select").value).toBe("other");
  expect(up.querySelector(".drop.busy")).toBeNull();
  expect(up.querySelector('[aria-label="客户代号"]')).not.toBeNull();
  const file = new File(["x"], "a.md", { type: "text/markdown" });
  const input = up.querySelector('input[type="file"]');
  await act(async () => { Object.defineProperty(input, "files", { value: [file] }); input.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => {});
  expect(kbUpload).not.toHaveBeenCalled();
  expect(up.textContent).toContain("先填客户代号");
  const need = el.querySelector('[aria-label="现在最缺"]');
  expect(need.querySelectorAll(".tk").length).toBe(2);   // 54-v4 每条一张卡
});

test("54-v4：我投的只列名称/状态/被引用，已发布时进度下写一句小结", async () => {
  const rows = [{ id: 1, filename: "告警分级模板.md", status: "deid_passed", published: true, cited: 5, draft_count: 2,
    uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 }];
  Object.assign(stub, { kbUploads: () => Promise.resolve(rows), kbWanted: () => Promise.resolve([]) });
  await render();
  const tbl = el.querySelector('[aria-label="投料列表"]');
  expect(tbl.textContent).not.toContain("#1 ·");
  expect(el.querySelector('[aria-label="处理小结"]').textContent).toContain("已发布");
});

// issue 2617（v10 投料箱 c-2-1）：页头“知识中心 · 我来补”；左栏 拖放区 + 现在最缺，右栏 我投的；状态条与两层小标题
test("版面按 v10：左栏拖放区与现在最缺、右栏我投的；页头我来补、状态条写份数与最缺条数", async () => {
  Object.assign(stub, { kbUploads: () => Promise.resolve([{ id: 1, filename: "方法笔记.docx", status: "published", uploaded_by: "u1", cited: 2 }]),
    kbWanted: () => Promise.resolve(WANTED), myTasks: () => Promise.resolve({ tasks: [] }) });
  await render();
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(el.querySelector(".cap").textContent).toBe("知识中心 · 我来补");
  const grid = el.querySelector(".kbin.ch-pair.c-2-1");
  const [left, right] = grid.children;
  expect(left.querySelector('[aria-label="上传资料"]')).not.toBeNull();
  expect(left.querySelector('[aria-label="现在最缺"]')).not.toBeNull();
  expect(left.querySelector('[aria-label="投料列表"]')).toBeNull();
  expect(right.querySelector('[aria-label="投料列表"]').textContent).toContain("投进去的去向");
  expect(el.querySelector('[aria-label="状态条"]').textContent).toContain("我投的 1 份 · 现在最缺 2 条");
  expect([...el.querySelectorAll(".cap")].map((x) => x.textContent)).toEqual(expect.arrayContaining(["进展汇总 · 只读", "工作区"]));
});
