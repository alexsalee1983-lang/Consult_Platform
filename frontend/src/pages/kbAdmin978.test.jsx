// #978 知识管理员剩余项：投料箱起草成功/失败两种渲染、“现在最缺”无隐藏（#1224 按 54-v4）、入库批次只看结果重跑（守卫测试见 kbBatchesGuard.test.jsx）、来源与采集最近批次。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "km1", roles } }),
}));

const { default: KbIntake } = await import("./KbIntake.jsx");
const { default: KbBatches } = await import("./KbBatches.jsx");
const { default: KbSources } = await import("./KbSources.jsx");
const { SYSTEM_PAGES, KB_OPS_TABS } = await import("../systemTabs.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });

async function show(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>);
  });
}

const UP = { id: 7, filename: "复盘.md", kind: "markdown", size: 10, status: "deid_passed", error: "", page_count: 0,
  section_count: 1, chunk_count: 3, char_count: 10, uploaded_by: "u1", created_at: "2026-12-05T00:00:00Z",
  parsed_at: null, preview: [], pending_fields: [] };

function intakeStub(draftCount) {
  Object.assign(stub, {
    kbWanted: () => Promise.resolve([{ id: 3, label: "等保测评差距分析 · 第 2 章", need: "方法", demand: 2 }]),
    kbUploads: () => Promise.resolve([UP]), kbDeid: () => Promise.resolve(null),
    kbUpload1: () => Promise.resolve({ ...UP, draft_count: draftCount }),
  });
}

test("投料箱：自动起草成功时不给手填建条目表单，只说明已起草", async () => {
  intakeStub(2);
  await show(<KbIntake />, "/kb/intake?id=7");
  expect(el.querySelector('[aria-label="建知识条目"]')).toBeNull();
  expect(el.textContent).toContain("已按这份投料自动起草 2 条草稿");
  expect(el.textContent).not.toContain("chunk");
});

test("投料箱：自动起草没有产出时，手填表单作为兜底并说明原因", async () => {
  intakeStub(0);
  await show(<KbIntake />, "/kb/intake?id=7");
  const form = el.querySelector('[aria-label="建知识条目"]');
  expect(form).not.toBeNull();
  expect(form.textContent).toContain("没有自动起草出草稿");
});

test("投料箱：“现在最缺”按 54-v4 只有“补这个”，不再有“本次隐藏”（问题 1224）", async () => {
  intakeStub(0);
  await show(<KbIntake />, "/kb/intake");
  expect([...el.querySelectorAll("button")].some((b) => b.textContent === "本次隐藏")).toBe(false);
  expect([...el.querySelectorAll("button")].some((b) => b.textContent === "补这个")).toBe(true);
});

test("投料箱：知识角色也只列“我投的”，点名称只切进度、不出旧详情；任务卡带 ?id= 进来才出例外处理（总账 K1）", async () => {
  Object.assign(stub, {
    kbWanted: () => Promise.resolve([]), kbDeid: () => Promise.resolve(null),
    kbUploads: () => Promise.resolve([UP, { ...UP, id: 8, filename: "我的模板.docx", uploaded_by: "km1" }]),
    kbUpload1: (id) => Promise.resolve({ ...UP, id, filename: id === 8 ? "我的模板.docx" : UP.filename, uploaded_by: id === 8 ? "km1" : "u1", draft_count: 0 }),
  });
  await show(<KbIntake />, "/kb/intake");
  const list = el.querySelector('[aria-label="投料列表"]');
  expect(list.textContent).toContain("我投的");
  expect(list.textContent).not.toContain("全部投料");
  expect(list.textContent).toContain("我的模板.docx");
  expect(list.textContent).not.toContain("复盘.md");
  await act(async () => { list.querySelector(".tbl-btn").click(); });
  expect(el.querySelector('[aria-label="投料详情"]')).toBeNull();
  expect(el.querySelector('[aria-label="建知识条目"]')).toBeNull();
});

test("入库批次：页头在知识运营外壳（issue 2617），只看结果，失败批次可重跑，技术词不外露", async () => {
  const start = vi.fn(() => Promise.resolve({ job_id: 42 }));
  Object.assign(stub, {
    kbBatches: () => Promise.resolve([
      { kind: "import", name: "导入", status: "failed", source: "page", created_by: "km1", created_at: "2026-12-06T00:00:00Z",
        finished_at: null, job_id: 41, path: "items/bank", counts: {}, error: "目录为空" },
    ]),
    kbBatchSources: () => Promise.resolve({ dirs: ["items/bank"], questions: [] }),
    kbBatchStart: start,
  });
  await show(<KbBatches />);
  expect(el.querySelector("h1")).toBeNull();
  expect(el.textContent).not.toMatch(/#41|worker|kb-import|kb-eval|--submit/);
  const rerun = [...el.querySelectorAll("button")].find((b) => b.textContent === "重跑");
  await act(async () => { rerun.click(); });
  expect(start).toHaveBeenCalledWith({ kind: "import", path: "items/bank", submit: true, compare: false });
  expect(el.textContent).toContain("已开始处理");
  expect(el.textContent).not.toContain("#42");
});

test("来源与采集：页头在外壳（issue 2617），最近采集批次只读块折叠保留，显示哈希前缀、条数、核对结果；登记表单为兜底", async () => {
  Object.assign(stub, {
    kbSources: () => Promise.resolve([]), kbAlarms: () => Promise.resolve([]),
    kbReturns: () => Promise.resolve([
      { at: "2026-12-06T01:00:00Z", batch: "abc123def456", ok: true, files: 5, closed: 3, manual: 0, problems: 0 },
      { at: "2026-12-05T01:00:00Z", batch: "fff000aaa111", ok: false, files: 0, closed: 0, manual: 0, problems: 2 },
    ]),
  });
  await show(<KbSources />);
  expect(el.querySelector("h1")).toBeNull();
  const box = el.querySelector('[aria-label="最近采集批次"]');
  expect(box.closest("details")).not.toBeNull();
  expect(box.textContent).toContain("abc123def456");
  expect(box.textContent).toContain("核对通过");
  expect(box.textContent).toContain("2 处问题");
  const reg = el.querySelector('[aria-label="登记来源"]');
  expect(reg.closest("details")).not.toBeNull();
});

test("来源与采集 D29：知识管理员可导出下发包、导入回传批次 zip；知识专家看不到按钮", async () => {
  const dispatch = vi.fn(() => Promise.resolve({ name: "dispatch.json" }));
  const upload = vi.fn(() => Promise.resolve({ job_id: 3 }));
  const returns = vi.fn(() => Promise.resolve([]));
  Object.assign(stub, { kbSources: () => Promise.resolve([]), kbAlarms: () => Promise.resolve([]), kbReturns: returns,
    kbDispatch: dispatch, kbReturnUpload: upload });
  await show(<KbSources />);
  const box = el.querySelector('[aria-label="采集下发与回传"]');
  const btn = [...box.querySelectorAll("button")].find((b) => b.textContent === "导出下发包");
  await act(async () => { btn.click(); });
  expect(dispatch).toHaveBeenCalled();
  expect(box.textContent).toContain("下发包已导出");
  const input = box.querySelector('input[type="file"]');
  const file = new File(["zip"], "batch.zip", { type: "application/zip" });
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(upload).toHaveBeenCalledWith(file);
  expect(box.textContent).toContain("后台核对批次哈希");
  expect(returns.mock.calls.length).toBeGreaterThanOrEqual(2);
  act(() => root.unmount());
  el.remove();
  roles = ["knowledge_expert"];
  await show(<KbSources />);
  expect(el.querySelector('[aria-label="采集下发与回传"]')).toBeNull();
});

test("系统入口不再承诺按批次清除（使用统计页已并入知识全景，页头见 KbPanorama 测试）", () => {
  expect(JSON.stringify([...SYSTEM_PAGES, ...KB_OPS_TABS].map((p) => [p.label, p.desc]))).not.toContain("清除");   // A142 入库批次在知识运营页签里
});
