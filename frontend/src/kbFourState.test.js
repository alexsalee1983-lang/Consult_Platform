// 六期 A178（X8）：存量界面知识四态统一为 可写 / 勉强 / 不能写 / 未定义；界面源码（注释除外）不出现 v4 禁用词。
// 结构守卫（A196 #1440 核对）：全仓禁词扫描；按源码文本断言是有意的，行为测试替代不了。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const BANNED = /近期可写率|商机|⛔|够写|有短板|把握不大|够不够|勉强能写/;

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return files(p);
    return /\.jsx?$/.test(n) && !/\.test\./.test(n) && n !== "v4Terms.js" ? [p] : [];
  });
}
// 去掉块注释、JSX 注释与行注释（“http://”这类冒号后的不算）
const code = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");

test("界面源码（注释除外）不出现 v4 禁用词与旧四态称呼", () => {
  const hits = files(SRC).flatMap((p) => code(readFileSync(p, "utf8")).split("\n")
    .map((l, i) => [relative(SRC, p), i + 1, l.match(BANNED)?.[0]]).filter((x) => x[2]).map((x) => x.join(":")));
  assert.deepEqual(hits, []);
});

// K3（#1228）：A178 存量清理——kbWritable.js、Deliverable.jsx 连注释也不留旧符号与旧称呼
test("kbWritable.js、Deliverable.jsx 全文无 ⛔ 与“把握不大”", () => {
  for (const f of ["kbWritable.js", "pages/Deliverable.jsx"]) assert.doesNotMatch(readFileSync(join(SRC, f), "utf8"), /⛔|把握不大/, f);
});
