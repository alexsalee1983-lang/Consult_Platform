// 五期 A70 严格档交付件页：依据只显示去标识摘要卡（S-xx），客户意见不收 Word 批注、只收占位符版本；合同生成不出现。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => []) }),
}));
vi.mock("react-router", () => ({ Link: ({ children }) => children }));
const { default: StrictBasis } = await import("./StrictBasis.jsx");
const { ClientFeedback } = await import("./DeliverableModes.jsx");
const { StartChoices } = await import("./DeliverableForm.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

test("依据只列在用的摘要卡，不列撤下的", async () => {
  stub.consents = async () => [{ id: 1, revoked: false, doc_ref: "TY-01", signed_on: "2026-11-30" }];
  stub.summaryCards = async () => [
    { code: "S-01", item: "值班制度", finding: "【客户】夜间由【人员1】兼管", magnitude: "约 10 人", withdrawn: false },
    { code: "S-02", item: "已撤下", finding: "", magnitude: "", withdrawn: true },
  ];
  const c = await render(<StrictBasis code="BANK-A" />);
  expect(c.textContent).toContain("S-01");
  expect(c.textContent).toContain("值班制度");
  expect(c.textContent).not.toContain("S-02");
  expect(c.textContent).toContain("1 张");
});

test("没有有效同意或没有摘要卡：提示去驾驶舱，不能起草", async () => {
  stub.consents = async () => [{ id: 1, revoked: true }];
  stub.summaryCards = async () => [];
  const c = await render(<StrictBasis code="BANK-A" />);
  expect(c.textContent).toContain("没有有效的客户书面同意");
  expect(c.textContent).toContain("驾驶舱");
});

test("严格档客户意见：没有 Word 批注导入，提示只写占位符", async () => {
  const c = await render(<ClientFeedback code="BANK-A" dcode="D4" sections={[]} onChanged={() => {}} strict />);
  expect(c.querySelector('[aria-label="导入客户批注 Word"]')).toBeNull();
  expect(c.textContent).toContain("占位符");
});

test("标准档客户意见仍可导入 Word 批注", async () => {
  const c = await render(<ClientFeedback code="BANK-A" dcode="D4" sections={[]} onChanged={() => {}} />);
  expect(c.querySelector('[aria-label="导入客户批注 Word"]')).not.toBeNull();
});

test("严格档 D1 不出现按合同生成", async () => {
  const c = await render(<StartChoices form={{ code: "D1", writable: true }} onForm={() => {}} onContract={null} />);
  expect(c.textContent).toContain("按表单成稿");
  expect(c.textContent).not.toContain("按合同生成");
});
