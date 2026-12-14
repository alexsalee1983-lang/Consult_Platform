// A196（#1440）：工序子项路由挂哪一页——渲染 StepRoute 看实际落到的页面（替代原先按字符串读 App.jsx 的断言）。只用虚拟客户
import { Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => (await import("./testUtils.jsx")).apiStub(orig, () => stub));
const page = (name) => ({ code, seg }) => <p data-page={name}>{name}:{code}{seg ? `:${seg}` : ""}</p>;
vi.mock("./pages/FactsPage.jsx", () => ({ FactsPage: page("FactsPage") }));
vi.mock("./pages/PrepPage.jsx", () => ({ PrepPage: page("PrepPage") }));
vi.mock("./pages/ProjectPages.jsx", async (orig) => ({ ...(await orig()), MeetingPage: page("MeetingPage"), StepPending: page("StepPending") }));
const { StepRoute } = await import("./App.jsx");
const { mount, unmount } = await import("./testUtils.jsx");
afterEach(unmount);

async function landing(seg) {
  const c = await mount(<Routes><Route path="/project/:code/:seg" element={<StepRoute seg={seg} />} /></Routes>,
    { path: `/project/BANK-A/${seg}` });
  await vi.waitFor(() => expect(c.querySelector("[data-page]")).not.toBeNull());
  return c.querySelector("[data-page]").textContent;
}

test("n3-facts 落事实清单工作台（不再是四期分析页）", async () => {
  expect(await landing("n3-facts")).toBe("FactsPage:BANK-A");
});

test("n2-prep 落访谈准备页（不再是四期输入页）", async () => {
  expect(await landing("n2-prep")).toBe("PrepPage:BANK-A");
});

test("n1-meet 落会议页；其余会议节点同一会议页带工序", async () => {
  expect(await landing("n1-meet")).toBe("MeetingPage:BANK-A");
  unmount();
  expect(await landing("n4-meet")).toBe("MeetingPage:BANK-A:n4-meet");
});

test("没有页面的工序子项显示待上线", async () => {
  expect(await landing("zz-none")).toBe("StepPending:BANK-A");
});
