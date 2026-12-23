// A196（#1440）：工序子项路由挂哪一页——渲染 StepRoute 看实际落到的页面（替代原先按字符串读 App.jsx 的断言）。只用虚拟客户
import { Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => (await import("./testUtils.jsx")).apiStub(orig, () => stub));
const page = (name) => ({ code, seg }) => <p data-page={name}>{name}:{code}{seg ? `:${seg}` : ""}</p>;
vi.mock("./pages/FactsPage.jsx", () => ({ FactsPage: page("FactsPage") }));
vi.mock("./pages/PrepPage.jsx", () => ({ PrepPage: page("PrepPage") }));
vi.mock("./pages/ProjectPages.jsx", async (orig) => ({ ...(await orig()), MeetingPage: page("MeetingPage"), StepPending: page("StepPending") }));
const { StepRoute, STEP_SEGS } = await import("./App.jsx");
const { mount, unmount } = await import("./testUtils.jsx");
afterEach(unmount);

async function landing(seg) {
  const c = await mount(<Routes><Route path="/project/:code/:seg" element={<StepRoute seg={seg} />} /></Routes>,
    { path: `/project/BANK-A/${seg}` });
  await vi.waitFor(() => expect(c.querySelector("[data-page]")).not.toBeNull(), { timeout: 5000 });
  return c.querySelector("[data-page]").textContent;
}

test("中期材料的事实清单页签落事实清单工作台（不再是四期分析页；issue 2024 起 n3-facts 并入 n3-report?part=facts）", async () => {
  const c = await mount(<Routes><Route path="/project/:code/n3-report" element={<StepRoute seg="n3-report" />} /></Routes>,
    { path: "/project/BANK-A/n3-report?part=facts" });
  await vi.waitFor(() => expect(c.querySelector("[data-page]")).not.toBeNull(), { timeout: 15000 });
  expect(c.querySelector("[data-page]").textContent).toBe("FactsPage:BANK-A");
}, 30000);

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

// A237（总成 5.13）：调研段收成两项，旧地址与演示旧锚点兼容跳转一个版本（且要在左栏路由表里，否则落 404）
function Where() {
  const l = useLocation();
  return <p data-page="where">{l.pathname}{l.search}</p>;
}
async function jump(old) {
  const seg = old.split("?")[0];
  const c = await mount(<Routes><Route path={`/project/:code/${seg}`} element={<StepRoute seg={seg} />} /><Route path="/project/:code/:to" element={<Where />} /></Routes>,
    { path: `/project/BANK-A/${old}` });
  await vi.waitFor(() => expect(c.querySelector('[data-page="where"]')).not.toBeNull(), { timeout: 5000 });
  return c.querySelector('[data-page="where"]').textContent;
}

test("A237：旧回收、验证地址与演示旧锚点跳到 调研准备 / 现场调研 的页签", async () => {
  for (const seg of ["n2-back", "n2-verify", "p59-schedule", "p59-collect", "p59-tech", "p59-assistant"]) expect(STEP_SEGS).toContain(seg);
  expect(await jump("n2-back?tab=follow")).toBe("/project/BANK-A/n2-run?tab=collect");
  unmount();
  expect(await jump("n2-verify")).toBe("/project/BANK-A/n2-run?tab=sess&kind=tech");
  unmount();
  expect(await jump("p59-schedule")).toBe("/project/BANK-A/n2-prep?tab=cal");
  unmount();
  expect(await jump("p59-collect")).toBe("/project/BANK-A/n2-run?tab=collect");
  unmount();
  expect(await jump("p59-tech")).toBe("/project/BANK-A/n2-run?tab=sess&kind=tech");
  unmount();
  expect(await jump("p59-assistant")).toBe("/project/BANK-A/n2-run?tab=sess&view=fill");
});
