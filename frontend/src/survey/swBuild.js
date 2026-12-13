// 四期 E2②b：构建时生成 /sw.js 与 /manifest.webmanifest（由 vite.config.js 调用，node --test 覆盖）。
import { createHash } from "node:crypto";
import { precacheList } from "./offline.js";

export const stripExports = (src) => src.replace(/^export (?=(const|function|async function) )/gm, "");

export function buildSw(offlineSrc, templateSrc, files) {
  const precache = precacheList(files);
  const version = createHash("sha256").update(precache.join("\n")).digest("hex").slice(0, 12);
  const body = templateSrc
    .replace("const VERSION = __VERSION__;", `const VERSION = ${JSON.stringify(version)};`)
    .replace("const PRECACHE = __PRECACHE__;", `const PRECACHE = ${JSON.stringify(precache)};`);
  return { version, precache, code: `${stripExports(offlineSrc)}\n${body}` };
}

export const MANIFEST = {
  name: "安全咨询 Agent 平台",
  short_name: "安全咨询 Agent 平台",
  start_url: "/",
  scope: "/",
  display: "standalone",
  lang: "zh-CN",
  icons: [{ src: "/favicon.svg", sizes: "any", type: "image/svg+xml" }],
};

// issue 1406（57-v3）：安装后标题栏 / 启动底色取 theme.css 的 --s1（独立文件不能引 CSS 令牌，构建时从样式表读，不在 JS 里写颜色值）
export function buildManifest(themeCss) {
  const s1 = /--s1:\s*([^;]+);/.exec(themeCss)?.[1].trim();
  return s1 ? { ...MANIFEST, theme_color: s1, background_color: s1 } : MANIFEST;
}
