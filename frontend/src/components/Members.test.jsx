// 六期 A150（#965 LD22）：项目经理把自己降为成员要先确认；取消不发请求。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const rows = [{ username: "pm1", display_name: "经理甲", project_role: "manager" }, { username: "pm2", display_name: "经理乙", project_role: "manager" }];
vi.mock("../api.js", () => ({ api: { members: vi.fn(() => Promise.resolve(rows)), putMember: vi.fn(() => Promise.resolve(rows)), lookupUsers: vi.fn(() => Promise.resolve([])) } }));
vi.mock("../auth.jsx", () => ({ useAuth: () => ({ user: { username: "pm1" } }) }));
import { api } from "../api.js";
import Members from "./Members.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let host, root;
const dlg = () => document.querySelector("dialog.confirm-dlg");
const pick = (label, v) => {
  const el = host.querySelector(`select[aria-label],label`) && [...host.querySelectorAll("label.field")].find((l) => l.textContent.includes(label)).querySelector("select");
  const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set;
  set.call(el, v); el.dispatchEvent(new Event("change", { bubbles: true }));
};
beforeEach(async () => {
  api.putMember.mockClear();
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  await act(async () => root.render(<Members code="BANK-A-2026" />));
  await act(async () => {});
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); await act(async () => {}); });

test("AC-settings-08 把自己降为成员先确认，取消不发请求", async () => {
  await act(async () => pick("经理甲 的项目身份", "member"));
  expect(dlg().textContent).toContain("失去");
  await act(async () => [...dlg().querySelectorAll("button")].find((b) => b.textContent === "取消").click());
  await act(async () => {});
  expect(api.putMember).not.toHaveBeenCalled();
});

test("AC-settings-08 调整别人的身份不弹确认", async () => {
  await act(async () => pick("经理乙 的项目身份", "member"));
  await act(async () => {});
  expect(dlg()).toBeNull();
  expect(api.putMember).toHaveBeenCalledWith("BANK-A-2026", "pm2", "member");
});
