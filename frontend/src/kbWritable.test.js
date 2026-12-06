// 六期 A90、A91：知识可写标识的显示口径
import { test } from "node:test";
import assert from "node:assert/strict";
import { kbLineLink, kbLineText, sectionMark } from "./kbWritable.js";

const view = { product: "SOC", sections: [
  { seq: 1, status: "blocked", slots: [{ slot: "d4-basis", layer: "依据", state: "missing", reasons: ["没有"] }], weak_refs: [] },
  { seq: 2, status: "weak", slots: [], weak_refs: [{ ref: "KB-000001", why: "即将生效（2027-01-01）" }] },
  { seq: 3, status: "writable", slots: [], weak_refs: [] },
  { seq: 4, status: "grey", slots: [], weak_refs: [] },
] };

test("章节：⛔ 与把握不大出标，可写和需求未定义不出", () => {
  assert.deepEqual(sectionMark(view, 1).chip, ["c-r", "知识⛔不能写"]);
  assert.match(sectionMark(view, 1).title, /写理由驳回：d4-basis（依据 · 没有）/);
  assert.deepEqual(sectionMark(view, 2).chip, ["c-a", "知识把握不大"]);
  assert.equal(sectionMark(view, 2).weakRefs[0].why, "即将生效（2027-01-01）");
  assert.equal(sectionMark(view, 3).chip, undefined);
  assert.equal(sectionMark(view, 4).chip, undefined);
  assert.equal(sectionMark(view, 9), null);
  assert.equal(sectionMark(null, 1), null);
});

test("项目页一行：知识与客户资料分开", () => {
  const line = { product: "SOC", defined: true, knowledge_blocked: 2, client_missing: 3, industry: "银行" };
  assert.equal(kbLineText(line), "知识：2 章不能写 · 客户资料：3 项未到");
  assert.equal(kbLineText({ ...line, defined: false }), "知识：需求未定义 · 客户资料：3 项未到");
  assert.equal(kbLineText(null), "");
  assert.equal(kbLineLink(line), "/kb/health?product=SOC&industry=%E9%93%B6%E8%A1%8C");
});
