// issue 2009（60-v10 系统页逐屏对照）：403 / 404 为整页大号代码 + 主按钮“回首页”；404 文案不区分“不存在”和“不是成员”（红线 6）。
import { MemoryRouter } from "react-router";
import { afterEach, expect, test } from "vitest";
import { NoPermission, NotFound } from "./auth.jsx";
import { mount, unmount } from "./testUtils.jsx";

afterEach(unmount);

test("404：大号 404、标题“找不到这个页面”、文案按 v10、主按钮回首页", async () => {
  const c = await mount(<MemoryRouter initialEntries={["/no-such"]}><NotFound /></MemoryRouter>);
  const box = c.querySelector('.errp[aria-label="找不到页面"]');
  expect(box).not.toBeNull();
  expect(box.querySelector(".code").textContent).toBe("404");
  expect(box.querySelector("h1").textContent).toBe("找不到这个页面");
  expect(box.textContent).toContain("项目不存在，或你不是这个项目的成员。");
  const a = box.querySelector("a.u-btn.pri");
  expect(a.textContent).toBe("回首页");
});

test("403：大号 403、原因作标题、说明在段落、主按钮回首页", async () => {
  const c = await mount(<MemoryRouter initialEntries={["/indicators"]}><NoPermission title="只有业务负责人能看指标看板">去我的项目。</NoPermission></MemoryRouter>);
  const box = c.querySelector('.errp[aria-label="无权限"]');
  expect(box).not.toBeNull();
  expect(box.querySelector(".code").textContent).toBe("403");
  expect(box.querySelector("h1").textContent).toBe("只有业务负责人能看指标看板");
  expect(box.querySelector("p").textContent).toBe("去我的项目。");
  expect(box.querySelector("a.u-btn.pri").textContent).toBe("回首页");
});
