// 六期 A179（设计稿 55-v3 A）：Logo「对话之盾」标准版与小版、字标三段、颜色只用令牌、不带对勾；信标蓝只在 Logo 与登录页
// 结构守卫（A196 #1440 核对）：品牌令牌、favicon 的全仓扫描，其余用例是渲染断言；按源码文本断言是有意的，行为测试替代不了。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { LogoMark, LogoTile, MARK_PATHS, Wordmark } from "./Logo.jsx";

test("A179 标准版：引号、盾尖两笔 + 信标点，32 单位网格，不带对勾", () => {
  const html = renderToStaticMarkup(<LogoMark size={32} />);
  expect(html).toContain('viewBox="0 0 32 32"');
  expect(html).toContain(MARK_PATHS.quote);
  expect(html).toContain(MARK_PATHS.shield);
  expect(html).toContain('class="logo-dot');
  expect(html).not.toMatch(/M8\.5 12l2\.5 2\.5|m9 12 2\.2 2\.2/);   // 对勾会暗示“通过”
  expect(html).not.toMatch(/#[0-9a-f]{3,8}\b/i);
  expect(html).toContain('aria-hidden="true"');
});

test("A179 20 像素及以下换小版，21 像素起用标准版", () => {
  for (const s of [16, 19, 20]) expect(renderToStaticMarkup(<LogoMark size={s} />)).toContain('data-ver="small"');
  expect(renderToStaticMarkup(<LogoMark size={21} />)).toContain('data-ver="std"');
  expect(renderToStaticMarkup(<LogoTile />)).toContain('data-ver="small"');
});

test("A179 描画版：两笔 pathLength=1、带光晕点；静态版没有光晕点", () => {
  const anim = renderToStaticMarkup(<LogoMark size={37} anim />);
  expect(anim).toContain("mark-anim");
  expect(anim.match(/pathLength="1"/g)).toHaveLength(2);
  expect(anim).toContain("s4");
  expect(renderToStaticMarkup(<LogoMark size={37} />)).not.toContain("s4");
});

test("A179 字标：写法固定“安全咨询 Agent 平台”，三段层次", () => {
  const el = document.createElement("div");
  el.innerHTML = renderToStaticMarkup(<Wordmark />);
  expect(el.textContent).toBe("安全咨询Agent平台");   // issue 1406：三段之间不放空格字符，间距走样式
  expect(el.querySelector(".wm-b").textContent).toBe("安全咨询");
  expect(el.querySelector(".wm-en").textContent).toBe("Agent");
  expect(el.querySelector(".wm-r").textContent).toBe("平台");
});

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..");
const files = (d) => readdirSync(d).flatMap((n) => {
  const p = join(d, n);
  return statSync(p).isDirectory() ? files(p) : /\.(jsx?|css)$/.test(n) && !/\.test\.jsx?$/.test(n) ? [p] : [];
});

test("A179 信标蓝 --brand 只用于 Logo 高亮点与登录页光效", () => {
  const bad = [];
  for (const f of files(SRC)) {
    readFileSync(f, "utf8").split("\n").forEach((l, i) => {
      if (!/--brand\b/.test(l)) return;
      const ok = /^\s*--(brand|acc):/.test(l) || /^\.(login-b|login-net|lg-card)\b/.test(l.trim()) || /^\s*background: radial-gradient\(closest-side, color-mix\(in srgb, var\(--brand\)/.test(l);
      if (!ok) bad.push(`${relative(SRC, f).replaceAll("\\", "/")}:${i + 1}`);
    });
  }
  expect(bad).toEqual([]);
});

test("A179 theme.css 新增 --brand 与非颜色公共令牌，旧令牌都在", () => {
  const css = readFileSync(join(SRC, "theme.css"), "utf8");
  for (const t of ["--brand:", "--r-3:", "--r-pill:", "--sp-4:", "--fw-b:", "--ctl-h:", "--sh-3:", "--dur:", "--acc: var(--brand)",
    "--fs-1:", "--r-1:", "--r-2:", "--amber:", "--paper:"]) expect(css, t).toContain(t);
});

test("A179 favicon 换成 Logo 小版", () => {
  const html = readFileSync(join(SRC, "..", "index.html"), "utf8");
  expect(html).toContain('<link rel="icon" type="image/svg+xml" href="/favicon.svg" />');
  const svg = readFileSync(join(SRC, "..", "public", "favicon.svg"), "utf8");
  expect(svg).toContain("M3 9V3h5");
  expect(svg).toContain("M13 6v3c0 2.7-2 4.4-5 5.6");
});
