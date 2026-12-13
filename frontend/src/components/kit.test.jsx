// 六期 A89：全站公共组件（PageHeader、TaskCard、StatusChip、EmptyState、Drawer）。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { Drawer, EmptyState, PageHeader, StatusChip, TaskCard, TONES } from "./kit.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); });

test("PageHeader：眉题、标题、说明、操作区", async () => {
  const c = await render(<PageHeader cap="知识中心" title="投毒事件处置" desc="条目当场冻结"><button>刷新</button></PageHeader>);
  expect(c.querySelector(".cap").textContent).toBe("知识中心");
  expect(c.querySelector("h1").textContent).toBe("投毒事件处置");
  expect(c.querySelector(".sub").textContent).toBe("条目当场冻结");
  expect(c.querySelector("button").textContent).toBe("刷新");
});

test("StatusChip：语义色只映射到令牌类，未知语义按中性", async () => {
  expect(TONES).toEqual({ ok: "c-g", warn: "c-a", danger: "c-r", info: "c-c", meeting: "c-c", muted: "c-n" });
  const c = await render(<><StatusChip tone="danger">已冻结</StatusChip><StatusChip tone="乱写">其他</StatusChip><StatusChip>默认</StatusChip></>);
  const chips = [...c.querySelectorAll(".u-chip")];
  expect(chips.map((x) => x.className)).toEqual(["u-chip c-r", "u-chip c-n", "u-chip c-n"]);
  expect(chips.every((x) => !x.getAttribute("style"))).toBe(true);   // 不写硬编码颜色
});

test("EmptyState：标题、说明和可选操作，读屏可读", async () => {
  const c = await render(<EmptyState title="没有事件" action={<a href="#x">去报告</a>}>疑似投毒会自动出现在这里</EmptyState>);
  const box = c.querySelector(".empty");
  expect(box.getAttribute("role")).toBe("status");
  expect(box.textContent).toContain("没有事件");
  expect(box.textContent).toContain("疑似投毒会自动出现在这里");
  expect(box.querySelector("a").textContent).toBe("去报告");
});

test("TaskCard：状态、标题、元信息、主操作链接和受阻提示", async () => {
  const c = await render(
    <ul><TaskCard tone="warn" status="待批准" title="投毒事件 #9 待批准" meta="BANK-A · 约 5 分钟" to="/kb/poison?id=9"
      action="去审批" blocked="你提出了处置意见，需另一位咨询业务负责人批准">补充说明</TaskCard></ul>);
  const li = c.querySelector("li.task-card");
  expect(li.getAttribute("aria-label")).toBe("任务卡");
  expect(li.querySelector(".u-chip").className).toBe("u-chip c-a");
  expect(li.textContent).toContain("投毒事件 #9 待批准");
  expect(li.textContent).toContain("BANK-A · 约 5 分钟");
  expect(li.textContent).toContain("补充说明");
  expect(li.querySelector("a").getAttribute("href")).toBe("/kb/poison?id=9");
  expect(li.querySelector("a").textContent).toBe("去审批");
  expect(li.querySelector(".task-blocked").textContent).toContain("需另一位");
});

test("TaskCard：没有链接时不出主操作，默认文案“去处理”", async () => {
  let c = await render(<ul><TaskCard title="只读提醒" /></ul>);
  expect(c.querySelector("a")).toBeNull();
  act(() => root.unmount()); el.remove();
  c = await render(<ul><TaskCard title="有链接" to="/x" /></ul>);
  expect(c.querySelector("a").textContent).toBe("去处理");
});

test("Drawer 从公共组件导出，Esc 关闭", async () => {
  const onClose = vi.fn();
  const c = await render(<Drawer title="变化摘要" onClose={onClose}>正文</Drawer>);
  expect(c.querySelector("dialog").getAttribute("aria-label")).toBe("变化摘要");
  await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  expect(onClose).toHaveBeenCalled();
});

test("issue 1406 PageHeader 同步浏览器标题“页名 · 安全咨询 Agent 平台”，离开页面还原", async () => {
  const c = await render(<PageHeader title="交付管理" />);
  expect(document.title).toBe("交付管理 · 安全咨询 Agent 平台");
  expect(c.querySelector("h1").textContent).toBe("交付管理");
  act(() => root.unmount());
  expect(document.title).toBe("安全咨询 Agent 平台");
});
