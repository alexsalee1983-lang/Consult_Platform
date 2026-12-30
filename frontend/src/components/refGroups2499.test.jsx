// 六期 issue 2499：回答引用分两类显示（决策记录 2026-12-30 两步法）——“知识库依据”可作依据，“网络参考”未入库、不可作依据
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const uploads = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
  assistSection: (...a) => stub.assistSection(...a),
  sendMessage: async (id, message, onDelta) => {
    onDelta("草稿回复");
    return {
      message_id: 99, landings: [],
      references: [{ doc_id: "KB-1", version: 2, title: "等保基本要求", heading: "8.1.4", citation: "GB/T 22239-2019 8.1.4" },
        { kind: "web", url: "https://www.gov.cn/zhengce/mock-1.html", title: "（模拟）公开法规" }],
      web_refs: [{ url: "https://std.samr.gov.cn/mock-2", title: "（模拟）国家标准", summary: "公开标准要点" }],
    };
  },
}));
const { splitRefs, RefGroups } = await import("./RefGroups.jsx");
const { default: AdvisorChat } = await import("./AdvisorChat.jsx");
const { default: AssistPanel } = await import("./AssistPanel.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = null; el = null; for (const k in stub) delete stub[k]; uploads.length = 0; });

test("splitRefs：带网址没有条目编号的算网络参考，不进依据", () => {
  const { basis, web } = splitRefs(
    [{ doc_id: "KB-1", version: 1, title: "甲" }, { kind: "web", doc_id: "X", url: "https://a.gov.cn/1", title: "乙" },
      { url: "https://b.gov.cn/2", title: "丙" }],
    [{ url: "https://b.gov.cn/2", title: "丙" }, { url: "https://c.gov.cn/3", title: "丁" }]);
  expect(basis.map((r) => r.doc_id)).toEqual(["KB-1"]);
  expect(web.map((r) => r.url)).toEqual(["https://a.gov.cn/1", "https://b.gov.cn/2", "https://c.gov.cn/3"]);
});

test("两类分区：知识库依据带条款号与版本，网络参考标未入库、不可作依据", async () => {
  const c = await render(<RefGroups refs={[{ doc_id: "KB-1", version: 3, title: "等保基本要求", heading: "8.1.4", citation: "GB/T 22239-2019 8.1.4" }]}
    webRefs={[{ url: "https://www.gov.cn/zhengce/mock-1.html", title: "（模拟）公开法规" }]} />);
  const kb = c.querySelector('[aria-label="知识库依据"]');
  const web = c.querySelector('[aria-label="网络参考"]');
  expect(kb.textContent).toContain("KB-1 v3");
  expect(kb.textContent).toContain("8.1.4");
  expect(kb.textContent).not.toContain("www.gov.cn");
  expect(web.textContent).toContain("未入库，不可作依据");
  expect(web.textContent).toContain("www.gov.cn");
  expect(web.textContent).not.toContain("KB-1");
});

test("网络参考一键提交入库候选：走投料箱，提交后显示已提交", async () => {
  stub.kbUpload = async (file, opts) => { uploads.push([file.name, file, opts]); return { id: 7 }; };
  const c = await render(<RefGroups refs={[]} webRefs={[{ url: "https://std.samr.gov.cn/mock-2", title: "（模拟）国家标准", summary: "要点" }]} />);
  expect(c.querySelector('[aria-label="知识库依据"]')).toBeNull();
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent === "提交入库候选");
  await act(async () => { btn.click(); });
  expect(uploads.length).toBe(1);
  expect(uploads[0][0]).toMatch(/\.md$/);
  const md = await new Promise((ok) => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsText(uploads[0][1]); });
  expect(md).toContain("https://std.samr.gov.cn/mock-2");
  expect(md).toContain("网络参考");
  expect(uploads[0][2]).toEqual({});
  expect(c.textContent).toContain("已提交入库候选");
});

test("顾问对话：回复的网络参考单列，不进依据原文卡", async () => {
  stub.createConversation = async () => ({ id: 1 });
  const c = await render(<AdvisorChat code="BANK-A" page="cockpit" />);
  const box = c.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, "等保日志留存要求");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { c.querySelector('button[type="submit"]').click(); });
  const kb = c.querySelector('[aria-label="知识库依据"]');
  const web = c.querySelector('[aria-label="网络参考"]');
  expect(kb.textContent).toContain("知识库依据 1 条");
  expect(kb.textContent).not.toContain("gov.cn");
  expect(web.textContent).toContain("网络参考 2 条");
  expect(web.textContent).toContain("std.samr.gov.cn");
});

test("写稿助手：起草结果的网络参考单列，不算进来源统计", async () => {
  stub.assistSection = async () => ({ text: "补充：日志留存不少于六个月。", sources: { counts: { knowledge: 1 }, unresolved: [] },
    web_refs: [{ url: "https://www.gov.cn/zhengce/mock-1.html", title: "（模拟）公开法规" }] });
  const c = await render(<AssistPanel code="BANK-A" dcode="D4" seq={1} getContext={() => "正文"} getRange={() => null}
    onInsert={() => {}} onReplace={() => true} request={null} />);
  const box = c.querySelector('textarea[aria-label="给写稿助手的要求"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, "补日志留存");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const go = [...c.querySelectorAll("button")].find((b) => b.textContent === "提问");
  await act(async () => { go.click(); });
  const web = c.querySelector('[aria-label="网络参考"]');
  expect(web.textContent).toContain("未入库，不可作依据");
  expect(c.textContent).toContain("知识 1");
});
