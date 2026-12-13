// #1238（总成 7.1）：授角色走咨询业务负责人审批卡——用户列表上标“待业务负责人审批”与新增的角色。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test } from "vitest";
import { PendingRoles } from "./Users.jsx";

let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); });

function render(u) {
  el = document.createElement("div");
  document.body.appendChild(el);
  root = createRoot(el);
  act(() => root.render(<PendingRoles u={u} />));
  return el.textContent;
}

test("待审批的角色卡只列新增的角色，提示卡号", () => {
  const t = render({ roles: ["consultant"], pending_roles: ["consultant", "project_lead"], pending_approval: 7 });
  expect(t).toContain("待业务负责人审批：咨询业务负责人");
  expect(t).not.toContain("顾问");
  expect(el.querySelector(".u-chip").getAttribute("title")).toContain("#7");
});
