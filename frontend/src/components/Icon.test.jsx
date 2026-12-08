// 六期 A124（示意 54-v4）：入口图标都有图形、未知名字有兜底、线宽 1.75；Logo 是盾牌加书页，不带对勾
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { ACCOUNT_ICON, navGroups, RAIL_ICONS } from "../nav.js";
import Icon, { BrandMark, ICONS } from "./Icon.jsx";

const all = { roles: ["consultant", "project_lead", "knowledge_expert", "knowledge_admin", "security_auditor", "sys_admin"] };

test("A124 用到的图标名都在图标表里", () => {
  const names = [...navGroups(all, 0).flatMap((g) => [g.icon, ...g.items.map((it) => it.icon)]), ...Object.values(RAIL_ICONS), ACCOUNT_ICON];
  for (const n of names) expect(ICONS[n], n).toBeTruthy();
});

test("A124 未知图标名用兜底图形，不留空白；线宽 1.75", () => {
  const html = renderToStaticMarkup(<Icon name="没有这个图标" />);
  expect(html).toMatch(/<(path|circle|rect)/);
  expect(html).toContain('stroke-width="1.75"');
});

test("A124 Logo 盾牌加书页、不带对勾，颜色只用令牌", () => {
  const html = renderToStaticMarkup(<BrandMark />);
  expect(html).not.toContain("M8.5 12l2.5 2.5");
  expect(html).toContain("M9 9.5h6");
  expect(html).not.toMatch(/#[0-9a-f]{3,6}/i);
});
