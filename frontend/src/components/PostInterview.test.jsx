// 六期 A110：访谈后补充（问答型）——逐题点选，“改为…”须写内容，没有题目时不占位；只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: PostInterview } = await import("./PostInterview.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const EV = { key: "evidence", text: "再补证" };
const VIEW = {
  open: 2, kinds: [],
  questions: [
    { id: "c:Q-03", kind: "conflict", kind_name: "矛盾定案", title: "Q-03（控制项 值守）各方说法不一，请定案", detail: "",
      evidence: ["Q-03·运维", "Q-03·安全"], options: [{ key: "a1", text: "以运维说法为准：有" }, { key: "a2", text: "以安全说法为准：无" }, EV] },
    { id: "p:7", kind: "pending", kind_name: "启动会待定项", title: "启动会待定：访谈窗口", detail: "会上建议：周三",
      evidence: ["会议1·范围·window"], options: [{ key: "confirm", text: "按原建议定：周三" }, { key: "change", text: "改为…" }] },
  ],
  history: [{ id: 5, kind: "访谈后补充", title: "Q-01 只有一方说法", choice: "confirm", resolution: "确认" }],
};

test("访谈后补充：按类分组、逐题给证据与选项，点选即提交", async () => {
  stub.postInterview = async () => VIEW;
  const sent = [];
  stub.postInterviewAnswer = async (code, qid, body) => { sent.push([code, qid, body]); return {}; };
  const c = await render(<PostInterview code="BANK-A" />);
  expect(c.textContent).toContain("访谈后补充");
  expect(c.querySelector('[aria-label="矛盾定案"]').textContent).toContain("Q-03·运维");
  expect(c.querySelector('[aria-label="启动会待定项"]').textContent).toContain("会上建议：周三");
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent === "以运维说法为准：有");
  await act(async () => btn.click());
  expect(sent).toEqual([["BANK-A", "c:Q-03", { choice: "a1", value: "" }]]);
});

test("“改为…”先写内容才能提交；定过的进记录默认折叠", async () => {
  stub.postInterview = async () => VIEW;
  const sent = [];
  stub.postInterviewAnswer = async (code, qid, body) => { sent.push(body); return {}; };
  const c = await render(<PostInterview code="BANK-A" />);
  const change = [...c.querySelectorAll("button")].find((b) => b.textContent === "改为…");
  await act(async () => change.click());
  const submit = [...c.querySelectorAll("button")].find((b) => b.textContent === "提交");
  expect(submit.disabled).toBe(true);
  const ta = c.querySelector('textarea[aria-label="改后的内容"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "周四下午");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => submit.click());
  expect(sent).toEqual([{ choice: "change", value: "周四下午" }]);
  const rec = c.querySelector("details");
  expect(rec.open).toBe(false);
  expect(rec.textContent).toContain("Q-01 只有一方说法");
});

test("没有题目也没有记录时不占位", async () => {
  stub.postInterview = async () => ({ open: 0, kinds: [], questions: [], history: [] });
  const c = await render(<PostInterview code="BANK-A" />);
  expect(c.textContent).toBe("");
});

test("页头（issue 1336，f-m2-follow）：已答 x / y 与“去事实清单”链接", async () => {
  stub.postInterview = async () => VIEW;
  const c = await render(<PostInterview code="BANK-A" />);
  await act(async () => {});
  expect(c.textContent).toContain("已答 1 / 3");
  const a = [...c.querySelectorAll("a")].find((x) => x.textContent.includes("去事实清单"));
  expect(a.getAttribute("href")).toBe("/project/BANK-A/n3-report?part=facts");
});

test("issue 1328 走查：取数失败给错误态和重试，不静默消失", async () => {
  let n = 0;
  stub.postInterview = async () => { n += 1; if (n === 1) throw new Error("500"); return { open: 0, kinds: [], questions: [], history: [] }; };
  const c = await render(<PostInterview code="BANK-A" />);
  expect(c.textContent).toContain("访谈后补充：这部分没取到");
  await act(async () => c.querySelector("button").click());
  expect(c.textContent).toBe("");
});
