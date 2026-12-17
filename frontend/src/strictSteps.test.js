// 六期 A220（issue 1516）严格保护五步进度：按总成 5.11；未审签的卡不进入后续步骤。只用虚拟数据。
import assert from "node:assert/strict";
import { test } from "node:test";
import { retentionNote, strictSteps } from "./strictSteps.js";

const consent = [{ id: 1, revoked: false, signed_on: "2026-12-02" }];
const card = (code, extra = {}) => ({ code, withdrawn: false, client_reviewed_on: "2026-12-03", client_sign_ref: "QZ-01", ...extra });
const proj = (sts) => ({ tier: "strict", deliverables: sts.map((status, i) => ({ code: `D${i + 1}`, status })) });
const states = (s) => s.map((x) => x.state);

test("五步顺序与名称按总成 5.11", () => {
  const s = strictSteps(proj([]), [], []);
  assert.deepEqual(s.map((x) => x.name), ["① 现场记录", "② 客户同意与逐份审签", "③ 上传摘要卡", "④ 占位符写稿", "⑤ 现场换回真名"]);
  assert.deepEqual(states(s), ["mine", "wait", "wait", "wait", "wait"]);
});

test("没有书面同意：停在第 ② 步，后续等前一步", () => {
  assert.deepEqual(states(strictSteps(proj(["drafting"]), [], [card("S-01")])), ["done", "mine", "wait", "wait", "wait"]);
  assert.deepEqual(states(strictSteps(proj(["drafting"]), [{ id: 1, revoked: true }], [card("S-01")])), ["done", "mine", "wait", "wait", "wait"]);
});

test("有一张卡未审签：停在第 ② 步，不进入上传和写稿", () => {
  const s = strictSteps(proj(["signed"]), consent, [card("S-01"), card("S-02", { client_reviewed_on: null })]);
  assert.deepEqual(states(s), ["done", "mine", "wait", "wait", "wait"]);
});

test("撤下的卡不计入", () => {
  const s = strictSteps(proj(["drafting"]), consent, [card("S-01"), card("S-02", { withdrawn: true, client_sign_ref: "" })]);
  assert.deepEqual(states(s), ["done", "done", "done", "mine", "wait"]);
  assert.ok(s[2].note.includes("已上传 1 张"));
  assert.ok(s[1].note.includes("2026-12-02"));
});

test("交付件全部签署后到第 ⑤ 步，第 ⑤ 步平台侧始终不算完成", () => {
  const s = strictSteps(proj(["signed", "signed"]), consent, [card("S-01")]);
  assert.deepEqual(states(s), ["done", "done", "done", "done", "mine"]);
  assert.ok(s[4].note.includes("真名版不回平台"));
  const dropped = { tier: "strict", deliverables: [{ code: "D1", status: "signed" }, { code: "D2", status: "drafting", dropped: true }] };
  assert.equal(states(strictSteps(dropped, consent, [card("S-01")]))[3], "done");
});

test("保留期提示：结项后 6 个月", () => {
  assert.ok(retentionNote({}).includes("结项后 6 个月删除"));
  assert.ok(retentionNote({ retention_months: 6, deletion_due_on: "2027-07-15" }).includes("2027-07-15"));
});
