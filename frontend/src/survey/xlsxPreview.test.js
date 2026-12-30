// issue 2427：问卷页“预览 Excel（封面 + 填写页）”的只读预览数据，与后端 client_excel 版式一致。只用虚拟数据。
import { test } from "node:test";
import assert from "node:assert/strict";
import { domainOf, xlsxPreview } from "./xlsxPreview.js";

const qs = [
  { qid: "SOC-X-001", control: "DS.RISK.01", kind: "closed", text: "评估覆盖处理活动", options: [{ key: "A", label: "是" }, { key: "X", label: "不清楚" }] },
  { qid: "SOC-X-002", control: "DS.RISK.02", kind: "open", text: "说明报告审议流程" },
  { qid: "SOC-X-003", control: "DS.LOG.01", kind: "closed", text: "日志留存", options: [{ key: "A", label: "满足" }] },
];

test("领域取控制项中段，与后端 _domain 一致", () => {
  assert.equal(domainOf("DS.RISK.01"), "RISK");
  assert.equal(domainOf("RISK-01"), "RISK");
  assert.equal(domainOf(""), "其他");
});

test("封面：标题、包号、填写说明与红线提示；填写页按领域分页，前几题带下拉与必填", () => {
  const p = xlsxPreview("BANK-A", { code: "P-02", questions: qs }, 1);
  assert.equal(p.title, "BANK-A 调研问卷");
  assert.equal(p.pack, "包号：P-02");
  assert.equal(p.notes.length, 4);
  assert.ok(p.redLine.includes("请勿填写口令"));
  assert.deepEqual(p.sheets.map((s) => [s.name, s.total]), [["RISK", 2], ["LOG", 1]]);
  assert.deepEqual(p.sheets[0].rows, [{ no: 1, text: "评估覆盖处理活动", hint: "A：是；X：不清楚", required: "是", choices: "A / X" }]);
  assert.equal(p.total, 3);
});

test("开放题：说明写开放题、非必填、没有下拉", () => {
  const p = xlsxPreview("BANK-A", { code: "P-02", questions: [qs[1]] });
  assert.deepEqual((({ required, choices, hint }) => ({ required, choices, hint }))(p.sheets[0].rows[0]), { required: "否", choices: "", hint: "开放题：在“回答”或“备注”列写文字" });
});
