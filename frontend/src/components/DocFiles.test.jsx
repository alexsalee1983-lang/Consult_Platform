// 五期 A61：D6 本次文件清单与导出全部（接口打桩，只用虚拟客户）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const LIST = {
  deliverable: "D6", component: "D6-C01", baseline: "v0", built: true, count: 2, drafted: 2, failed: 0, pending: [],
  files: [
    { id: 1, file_key: "SOC-F02", tier: "办法", title: "安全运营管理办法", action: "新建", included: true, custom: false },
    { id: 2, file_key: "SOC-F06", tier: "规程", title: "安全监测与告警处置规程", action: "修订", included: true, custom: false },
    { id: 3, file_key: "SOC-F04", tier: "办法", title: "安全运营外包服务管理办法", action: "新建", included: false, reason: "D5 未定外包" },
  ],
};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    deliverableFiles: async () => LIST,
    changeDeliverableFiles: async (code, dcode, body) => { calls.push(["change", body]); return { ...LIST, pending: [{ id: 9, action: "remove", title: "安全运营管理办法" }] }; },
    exportDeliverableFiles: async () => { calls.push(["export"]); return { job_id: 7 }; },
    deliverableFilesExport: async () => ({ status: "done" }),
    downloadDeliverableFiles: async (code, dcode, jid) => { calls.push(["download", jid]); return {}; },
  },
}));
const { default: DocFiles } = await import("./DocFiles.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); calls.length = 0; });
const byText = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

test("列出本次文件清单和不出的理由，增减记待项目经理确认，导出全部下载 zip", async () => {
  el = document.body.appendChild(document.createElement("div"));
  root = createRoot(el);
  await act(async () => { root.render(<DocFiles code="BANK-A" dcode="D6" editable onChanged={() => {}} />); });
  await flush();
  expect(el.textContent).toContain("本次文件清单（2 份）");
  expect(el.textContent).toContain("D5 未定外包");
  await act(async () => { byText("增减").click(); });
  await act(async () => { byText("去掉").click(); });
  await flush();
  expect(calls[0]).toEqual(["change", { remove: [1] }]);
  expect(el.textContent).toContain("待项目经理确认：去掉《安全运营管理办法》");
  await act(async () => { byText("导出全部").click(); });
  await flush();
  expect(calls.slice(1)).toEqual([["export"], ["download", 7]]);
});

test("不是多文件交付件时不显示", async () => {
  el = document.body.appendChild(document.createElement("div"));
  root = createRoot(el);
  const { api } = await import("../api.js");
  api.deliverableFiles = async () => { throw new Error("404"); };
  await act(async () => { root.render(<DocFiles code="BANK-A" dcode="D4" editable />); });
  await flush();
  expect(el.innerHTML).toBe("");
});
