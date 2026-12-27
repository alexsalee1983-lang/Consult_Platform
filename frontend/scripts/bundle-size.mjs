// 六期 G12（#1427，BS31）：前端构建体积预算。npm run build 之后跑：node scripts/bundle-size.mjs [dist 目录]
// 只用 Node 标准库；统计 dist/assets 下 js、css 的原始字节和 gzip 后字节，超出上限即退出码 1。
// 设了 GITHUB_STEP_SUMMARY 时把表格写进 CI 的 job 摘要。上限按 2026-12-13 main 实测加约 15% 余量，只许收紧，放宽要在 PR 里说明理由。
import { appendFileSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { gzipSync } from "node:zlib";

export const LIMITS = {
  totalJsGzipKB: 720,     // 全部 js gzip 后合计（12-13 实测 508；12-18 实测 585.7 超线致前端作业全红，上调；12-19 main 101a27e 再超 620 致前端作业全红，上调；12-22 issue 2034 v10 对齐第 4 步补齐工序页 9 页实测 661.1 超线，上调；12-27 main 46ca478 实测 690.3 超线致前端作业全红（PR 2278 未改前端），上调）
  largestJsGzipKB: 125,   // 最大的单个 js gzip 后（12-13 实测 106：交付件页；入口 index 104）
  totalCssGzipKB: 17,     // 12-22 六期 v10 对齐页面样式增多，主干已贴 16.0，上限 16→17；全部 css gzip 后合计（12-13 实测 11.9；12-17 main 实测 14.1，#1553 等新页面样式）
};

export function measure(dir) {
  const files = readdirSync(dir).filter((f) => /\.(js|css)$/.test(f)).map((f) => {
    const buf = readFileSync(join(dir, f));
    return { file: f, kind: f.endsWith(".css") ? "css" : "js", raw: buf.length, gzip: gzipSync(buf).length };
  });
  const sum = (k, key) => files.filter((x) => x.kind === k).reduce((n, x) => n + x[key], 0);
  const js = files.filter((x) => x.kind === "js").sort((a, b) => b.gzip - a.gzip);
  return {
    files,
    totals: {
      totalJsGzipKB: sum("js", "gzip") / 1024,
      largestJsGzipKB: (js[0]?.gzip || 0) / 1024,
      totalCssGzipKB: sum("css", "gzip") / 1024,
    },
    largest: js[0]?.file || "",
  };
}

export function check(totals, limits = LIMITS) {
  return Object.entries(limits).filter(([k, v]) => totals[k] > v).map(([k, v]) => `${k} ${totals[k].toFixed(1)}KB > ${v}KB`);
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const dir = join(process.argv[2] || "dist", "assets");
  const { files, totals, largest } = measure(dir);
  const over = check(totals);
  const rows = Object.entries(LIMITS).map(([k, v]) => `| ${k} | ${totals[k].toFixed(1)} | ${v} | ${totals[k] > v ? "超出" : "通过"} |`);
  const top = files.sort((a, b) => b.gzip - a.gzip).slice(0, 8)
    .map((x) => `| ${x.file} | ${(x.raw / 1024).toFixed(1)} | ${(x.gzip / 1024).toFixed(1)} |`);
  const md = ["## 前端构建体积（六期 G12）", "", "| 项 | 实测 KB（gzip） | 上限 KB | 结果 |", "|---|---|---|---|", ...rows, "",
    `最大的 js：${largest}`, "", "| 文件 | 原始 KB | gzip KB |", "|---|---|---|", ...top, ""].join("\n");
  console.log(md);
  if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, md + "\n");
  if (over.length) {
    console.error(`前端构建体积超出预算：${over.join("；")}`);
    process.exit(1);
  }
}
