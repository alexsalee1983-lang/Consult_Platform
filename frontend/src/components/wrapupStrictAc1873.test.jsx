// 六期 issue 1873（总成 F.10 续第六批）：收尾与资料删除（5.10，p59-wrapup，平台路由 n5-close）与
// 严格保护五步页（5.11，strict）验收用例转前端测试。测试名带 AC 编号；接口打桩，只用虚拟客户 BANK-A（标准档）、GRID-B（严格档）。
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { byText, click, mount, unmount } from "../testUtils.jsx";

const stub = {};
vi.mock("../api.js", async (orig) => (await import("../testUtils.jsx")).apiStub(orig, () => stub));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "pm1" } }) }));
const { default: Closeout, CLOSE_TABS } = await import("./Closeout.jsx");
const { default: ClosingDeletion } = await import("./ClosingDeletion.jsx");
const { default: Disposal } = await import("./Disposal.jsx");
const { default: RetroCandidates } = await import("./RetroCandidates.jsx");
const { default: Deletions } = await import("../pages/Deletions.jsx");
const { StrictPage } = await import("../pages/StrictPage.jsx");

afterEach(() => { unmount(); for (const k in stub) delete stub[k]; });

const BAD = /undefined|NaN|null|N\/A/;
// 资质边界：不出现测评、认证结论类用语
const QUAL = /测评结论|认证结论|密评结论|经得起检查|迎检/;
function type(node, value) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
}
const CHAIN = [{ step: "发起", by: "项目经理", what: "输项目代号并勾确认声明" }, { step: "整理清单", by: "平台", what: "列清单" },
  { step: "核对引用", by: "平台", what: "核对引用" }, { step: "终确认", by: "业务负责人", what: "再输代号并勾声明" }];
const NODES = (done = [true, true, false, false]) => ["验收", "复盘", "归档", "处置"].map((name, i) => ({
  id: name, name, done: done[i], state: done[i] ? "ok" : done.indexOf(false) === i ? "cur" : "todo",
  ...(i === 3 ? { due_on: "2027-07-15", days_left: 180 } : {}),
}));
const closing = (ready, request = null, done) => ({
  steps: NODES(done).slice(0, 3), nodes: NODES(done || (ready ? [true, true, true, false] : undefined)),
  ready, blocked_reason: ready ? "" : "验收、复盘、归档完成后才能发起（还差：归档）", chain: CHAIN, request,
});
const LIST = { sign_proofs: [], acceptance_proof_missing: false, unsigned: [], open_cards: [], stale_sections: [],
  open_customizations: [], contract: null, retro: { state: "", can_submit: true }, ready: true, terminated_on: null,
  terminate_kind: "", paused_on: null, retro_summary: null, revisit: null, acceptance_items: [],
  archive: { deliverables_signed: 0, deliverables_total: 0, sign_proofs: 0, exports: 0 } };
const INV = { items: [{ key: "docs", name: "客户资料原件", count: 12, method: "delete", method_name: "删除" },
  { key: "pack", name: "归档包", count: 1, method: "archive", method_name: "按合同归档" }],
  retention: { deletion_due_on: "2027-07-15" }, archived: false, deletion: null, confirmed: null, statutory: [],
  who: { confirm: "项目经理确认清单", final: "业务负责人终确认" } };

// ---------- 收尾与资料删除（p59-wrapup）----------

test("AC-p59-wrapup-01 四步顺序锁定：页签与顺序条均为 验收 → 复盘 → 归档 → 处置，当前步高亮", async () => {
  expect(CLOSE_TABS.map(([, n]) => n)).toEqual(["验收", "复盘", "归档", "处置"]);
  stub.closeout = async () => LIST;
  stub.members = async () => [{ username: "pm1", project_role: "manager" }];
  stub.closingDeletion = async () => closing(false);
  const c = await mount(<Closeout p={{ code: "BANK-A" }} tab="accept" />, { path: "/?tab=accept" });
  expect([...c.querySelectorAll('[aria-label="收尾页签"] a')].map((a) => a.textContent)).toEqual(["验收", "复盘", "归档", "处置"]);
  const chips = [...c.querySelectorAll('[aria-label="收尾顺序"] .u-chip')];
  expect(chips.map((x) => x.textContent)).toEqual(["验收 ✓", "复盘 ✓", "归档", "处置"]);
  expect(chips[2].className).toContain("c-a");
  expect(c.textContent).not.toMatch(QUAL);
});

test("AC-p59-wrapup-02 前三步未完：发起资料删除置灰，写还差哪一步", async () => {
  stub.closingDeletion = async () => closing(false);
  const c = await mount(<ClosingDeletion code="BANK-A" isManager />);
  const b = byText(c, "发起资料删除");
  expect(b.disabled).toBe(true);
  expect(b.title).toContain("验收、复盘、归档完成后才能发起");
  expect(c.textContent).toContain("还差：归档");
});

test("AC-p59-wrapup-03 项目经理发起：须输对项目代号并勾声明，发起后等业务负责人终确认", async () => {
  stub.closingDeletion = async () => closing(true);
  stub.startClosingDeletion = vi.fn(async () => ({}));
  const c = await mount(<ClosingDeletion code="BANK-A" isManager />);
  await click(byText(c, "发起资料删除"));
  const go = () => [...c.querySelectorAll("button")].find((b) => b.textContent === "发起");
  await act(async () => type(c.querySelector('[aria-label="项目代号"]'), "GRID-B"));
  await act(async () => c.querySelector('[aria-label="确认声明"]').click());
  expect(go().disabled).toBe(true);   // 代号不符
  await act(async () => type(c.querySelector('[aria-label="项目代号"]'), "BANK-A"));
  expect(go().disabled).toBe(false);
  stub.closingDeletion = async () => closing(true, { id: 5, kind: "closing", status: "pending", certificate_no: "" });
  await click(go());
  expect(stub.startClosingDeletion).toHaveBeenCalledWith("BANK-A", "BANK-A", true);
  expect(c.textContent).toContain("已发起，等业务负责人终确认");
  expect(byText(c, "发起资料删除")).toBeUndefined();
});

test("AC-p59-wrapup-04 非项目经理：不出发起按钮，只写分工；处置分工四步链", async () => {
  stub.closingDeletion = async () => closing(true);
  const c = await mount(<ClosingDeletion code="BANK-A" isManager={false} />);
  expect(byText(c, "发起资料删除")).toBeUndefined();
  expect(c.textContent).toContain("项目经理发起，业务负责人终确认");
  expect([...c.querySelectorAll('[aria-label="处置分工"] b')].map((b) => b.textContent)).toEqual(["发起", "整理清单", "核对引用", "终确认"]);
});

const ROW = { id: 5, project_code: "BANK-A", tier: "standard", kind: "closing", status: "pending", requested_by: "pm1",
  due_by: "2027-01-08", overdue: false, flowback_allowed: true, certificate_no: "" };

test("AC-p59-wrapup-05 业务负责人终确认：再输代号并勾声明，确认后出 DC-编号待客户签收", async () => {
  stub.deletions = async () => [ROW];
  stub.deletion = async () => ({ ...ROW, pending_counts: { documents: 3 }, flowback_suggested: [] });
  stub.confirmDeletion = vi.fn(async () => ({}));
  const c = await mount(<Deletions />, { path: "/" });
  await click(byText(c, "查看"));
  await act(async () => {
    const sel = c.querySelector("select");
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, "none");
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
  const ok = () => byText(c.querySelector('[aria-label^="删除申请 "]'), "终确认删除");   // issue 2032：英雄区另有“终确认删除…”
  expect(ok().disabled).toBe(true);
  await act(async () => type(c.querySelector('[aria-label="项目代号"]'), "BANK-A"));
  expect(ok().disabled).toBe(true);   // 未勾声明
  await act(async () => c.querySelector('[aria-label="确认声明"]').click());
  expect(ok().disabled).toBe(false);
  stub.deletions = async () => [{ ...ROW, status: "confirmed", certificate_no: "DC-0108-05" }];
  stub.deletion = async () => ({ ...ROW, status: "confirmed", confirmed_by: "lead1", certificate_no: "DC-0108-05" });
  await click(ok());
  expect(stub.confirmDeletion).toHaveBeenCalledWith(5, "none", [], "BANK-A", true);
  expect(c.textContent).toContain("DC-0108-05");
  expect(c.textContent).toContain("待客户签收");
});

test("AC-p59-wrapup-07 安全审计员只读：无终确认、无撤销", async () => {
  stub.deletions = async () => [ROW];
  stub.deletion = async () => ({ ...ROW, pending_counts: { documents: 3 }, flowback_suggested: [] });
  const c = await mount(<Deletions readOnly />, { path: "/" });
  await click(byText(c, "查看"));
  expect(byText(c, "终确认删除")).toBeUndefined();
  expect(byText(c, "撤销申请")).toBeUndefined();
});

test("AC-p59-wrapup-08 数据处置：清单表 + 保留期到期日；确认清单须输代号勾声明", async () => {
  stub.disposal = async () => INV;
  stub.disposalConfirm = vi.fn(async () => ({}));
  const c = await mount(<Disposal code="BANK-A" isManager />);
  expect([...c.querySelectorAll('[aria-label="处置清单表"] th')].map((x) => x.textContent)).toEqual(["客户资料", "数量", "处置方式", "状态"]);
  expect(c.textContent).toContain("07-15 到期");
  expect(c.textContent).toContain("清单待项目经理确认");
  await click(byText(c, "确认处置清单"));
  const ok = () => [...c.querySelectorAll("button")].find((b) => b.textContent === "确认");
  expect(ok().disabled).toBe(true);
  await act(async () => type(c.querySelector('[aria-label="项目代号"]'), "BANK-A"));
  await act(async () => c.querySelector('[aria-label="确认声明"]').click());
  stub.disposal = async () => ({ ...INV, confirmed: { valid: true } });
  await click(ok());
  expect(stub.disposalConfirm).toHaveBeenCalledWith("BANK-A", "BANK-A");
  expect(c.textContent).toContain("清单已确认");
});

test("AC-p59-wrapup-09 复盘沉淀候选：项目经理预览去标识候选，人只勾掉不要的，提交条数随勾选变", async () => {
  stub.retroPreview = async () => ({ items: [
    { id: "a", kind_name: "常见坑", title: "夜间告警无人响应", text: "- 签署稿：明确值班交接" },
    { id: "b", kind_name: "公司做法", title: "值班交接写进制度", text: "- 签署稿：值班表" }] });
  stub.retroSubmit = vi.fn(async () => ({}));
  const c = await mount(<RetroCandidates code="BANK-A" retro={{ state: "", can_submit: true }} hasAnswers={false} isManager />);
  await click(byText(c, "预览去标识结果"));
  expect(c.querySelectorAll('[aria-label="去标识候选"] li')).toHaveLength(2);
  expect(byText(c, "提交（2 条")).toBeTruthy();
  await act(async () => c.querySelector('[aria-label="去标识候选"] input[type="checkbox"]').click());
  await click(byText(c, "提交（1 条"));
  expect(stub.retroSubmit).toHaveBeenCalledWith("BANK-A", [{ title: "值班交接写进制度", text: "- 签署稿：值班表" }]);
});

test("AC-p59-wrapup-15 沉淀候选只列四类：公司做法、常见坑、异议应答、黄金样例候选，人只勾掉不要的", async () => {
  const kinds = ["公司做法", "常见坑", "异议应答", "黄金样例候选"];
  stub.retroPreview = async () => ({ items: kinds.map((k, n) => ({ id: `k${n}`, kind_name: k, title: `${k}：样例`, text: "- 签署稿：x" })) });
  const c = await mount(<RetroCandidates code="BANK-A" retro={{ state: "", can_submit: true, kinds }} hasAnswers={false} isManager />);
  expect(c.querySelector('[aria-label="候选四类"]').textContent).toContain(kinds.join(" · "));
  await click(byText(c, "预览去标识结果"));
  const shown = [...c.querySelectorAll('[aria-label="去标识候选"] label')].map((l) => l.textContent.trim());
  expect(shown).toEqual(kinds);
  expect(c.textContent).not.toContain("题库改写");
});

test("AC-p59-wrapup-16 提交后一行只读“沉淀去向：已发布 N · 退回 N · 被引用 N”，取 retro.flow（与投料箱“我投的”同源）", async () => {
  const retro = { state: "submitted", upload_id: 7, can_submit: true, flow: { published: 2, returned: 1, cited: 5 } };
  const c = await mount(<RetroCandidates code="BANK-A" retro={retro} hasAnswers isManager />);
  const line = c.querySelector('[aria-label="沉淀去向"]');
  expect(line.textContent).toBe("沉淀去向：已发布 2 · 退回 1 · 被引用 5");
  expect(line.querySelector("input,button")).toBeNull();
});

test("AC-p59-wrapup-17 基线候选只一句“已生成 N 条基线候选，已转公司模板 › 版本与审批”，不让人勾", async () => {
  stub.retroPreview = async () => ({ items: [], retro: { baseline_candidates: 3 } });
  const c = await mount(<RetroCandidates code="BANK-A" retro={{ state: "", can_submit: true, baseline_candidates: 0 }} hasAnswers isManager />,
    { path: "/project/BANK-A" });
  expect(c.querySelector('[aria-label="基线候选"]')).toBeNull();
  await click(byText(c, "预览去标识结果"));
  const line = c.querySelector('[aria-label="基线候选"]');
  expect(line.textContent).toContain("已生成 3 条基线候选，已转");
  expect(line.querySelector("a").getAttribute("href")).toBe("/settings/rules?tab=ver");
  expect(line.querySelector("input")).toBeNull();
});

test("AC-p59-wrapup-10 严格档复盘：不出预览与提交，只能“本项目无可沉淀”，写明严格保护", async () => {
  const c = await mount(<RetroCandidates code="GRID-B" retro={{ state: "", can_submit: false }} hasAnswers isManager />);
  expect(byText(c, "预览去标识结果")).toBeUndefined();
  expect(byText(c, "提交")).toBeUndefined();
  expect(byText(c, "本项目无可沉淀")).toBeTruthy();
  expect(c.textContent).toContain("严格保护");
});

test("AC-p59-wrapup-11 五种态：加载中、出错重试、空态、只读、正常", async () => {
  // 加载中
  let c = await mount(<ClosingDeletion code="BANK-A" isManager />);
  expect(c.textContent).toContain("收尾顺序");
  expect(c.querySelector('[aria-label="收尾顺序"]')).toBeNull();
  unmount();
  // 出错 → 重试
  let fail = true;
  stub.closingDeletion = async () => { if (fail) throw new Error("500"); return closing(true); };
  c = await mount(<ClosingDeletion code="BANK-A" isManager />);
  expect(c.textContent).toContain("收尾顺序与资料删除：这部分没取到");
  fail = false;
  await click(byText(c, "重试"));
  expect(c.querySelector('[aria-label="收尾顺序"]')).not.toBeNull();
  unmount();
  stub.disposal = async () => { throw new Error("500"); };
  c = await mount(<Disposal code="BANK-A" isManager />);
  expect(c.textContent).toContain("处置清单：这部分没取到");
  unmount();
  // 空态：归档页无可归档件
  stub.closeout = async () => LIST;
  stub.members = async () => [];
  stub.closingDeletion = async () => closing(false);
  c = await mount(<Closeout p={{ code: "BANK-A" }} tab="archive" />, { path: "/?tab=archive" });
  expect(c.textContent).toContain("还没有可归档的交付件");
  // 只读：非项目经理不出生成归档包、发起删除、终止
  expect(byText(c, "生成归档包")).toBeUndefined();
  expect(byText(c, "发起资料删除")).toBeUndefined();
  expect(c.textContent).not.toMatch(BAD);
});

test("AC-p59-wrapup-13 一致性：顺序条节点状态读后端 nodes（与工序树同源），处置节点带保留期倒计时", async () => {
  stub.closingDeletion = async () => closing(false, null, [true, false, false, false]);
  const c = await mount(<ClosingDeletion code="BANK-A" isManager />);
  expect([...c.querySelectorAll('[aria-label="收尾顺序"] .u-chip')].map((x) => x.textContent)).toEqual(["验收 ✓", "复盘", "归档", "处置"]);
  expect(c.querySelector('[aria-label="保留期倒计时"]').textContent).toBe("保留期还剩 180 天（2027-07-15 到期）");
});

test("AC-p59-wrapup-14 红线 4：删除界面不回显声明以外的客户原文，确认书只出编号", async () => {
  stub.closingDeletion = async () => closing(true, { id: 5, kind: "closing", status: "confirmed", certificate_no: "DC-0108-05" });
  const c = await mount(<ClosingDeletion code="BANK-A" isManager />);
  expect(c.textContent).toContain("已删除 · 删除确认书 DC-0108-05 待客户签收");
  expect(byText(c, "发起资料删除")).toBeUndefined();
  expect(c.textContent).not.toMatch(BAD);
});

// ---------- 严格保护（strict）----------

const GRID = { code: "GRID-B", tier: "strict", retention_months: 6, deletion_due_on: null, deliverables: [{ code: "D1", status: "drafting" }] };
const card = (code, extra = {}) => ({ code, item: "值班制度", withdrawn: false, client_reviewed_on: "2026-12-03", client_sign_ref: "QZ-01", ...extra });
const states = (el) => [...el.querySelectorAll("[data-state]")].map((n) => n.dataset.state);
function strictStub(cards, consents = [{ id: 1, revoked: false, signed_on: "2026-12-02" }], p = GRID) {
  stub.project = async () => p;
  stub.consents = async () => consents;
  stub.summaryCards = async () => cards;
}

test("AC-strict-01 五步进度：①～⑤ 顺序，已完成在前、当前一步、其后等前一步", async () => {
  strictStub([card("S-01"), card("S-02")]);
  const c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  const names = [...c.querySelectorAll('[aria-label="五步进度"] [role="listitem"] b')].map((b) => b.textContent);
  expect(names).toEqual(["① 现场记录", "② 客户同意与逐份审签", "③ 上传摘要卡", "④ 占位符写稿", "⑤ 现场换回真名"]);
  expect(states(c)).toEqual(["done", "done", "done", "mine", "wait"]);
  expect(c.textContent).toContain("下一步：④ 占位符写稿");
});

test("AC-strict-02 有卡未经对接人审签：停在第 ② 步，后续不进入", async () => {
  strictStub([card("S-01"), card("S-02", { client_reviewed_on: null, client_sign_ref: "" })]);
  const c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  expect(states(c)).toEqual(["done", "mine", "wait", "wait", "wait"]);
  expect(c.textContent).toContain("待审签");
});

test("AC-strict-03 没登记客户书面同意：第 ② 步写明未登记，③ 起不进入", async () => {
  strictStub([card("S-01")], []);
  const c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  expect(states(c)).toEqual(["done", "mine", "wait", "wait", "wait"]);
  expect(c.textContent).toContain("还没有登记客户书面同意");
});

test("AC-strict-04 提示条：只见占位符〔部门 1〕〔系统 1〕，真名只在现场，真名版不回平台", async () => {
  strictStub([card("S-01")]);
  const c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  const note = c.querySelector('[aria-label="严格保护说明"]').textContent;
  expect(note).toContain("〔部门 1〕〔系统 1〕");
  expect(note).toContain("真名只在现场加密对照表里");
  expect(note).toContain("真名版不回平台");
  expect(c.textContent).not.toMatch(QUAL);
});

test("AC-strict-05 不回流与保留期：不萃取、不进黄金样例、不产生模板候选；结项后 6 个月删除同标准保护", async () => {
  strictStub([card("S-01")]);
  const c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  const t = c.querySelector('[aria-label="不回流与保留期"]').textContent;
  for (const s of ["结项经验萃取不做", "黄金样例不进", "模板与产品基线候选不产生", "被其他项目内容预填不被预填"]) expect(t).toContain(s);
  expect(t).toContain("结项后 6 个月删除，与标准保护相同");
});

test("AC-strict-06 空态：还没有摘要卡；标准档项目 BANK-A 不显示五步", async () => {
  strictStub([]);
  let c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  expect(c.textContent).toContain("还没有上传摘要卡");
  expect(states(c)[0]).toBe("mine");
  unmount();
  strictStub([], [], { ...GRID, code: "BANK-A", tier: "standard" });
  c = await mount(<StrictPage code="BANK-A" />, { path: "/" });
  expect(c.textContent).toContain("本项目是标准保护");
  expect(states(c)).toEqual([]);
});

test("AC-strict-07 加载与出错：取数失败显示“严格保护：这部分没取到 · 重试”，重试成功出五步", async () => {
  let fail = true;
  stub.project = async () => { if (fail) throw new Error("404"); return GRID; };
  stub.consents = async () => [];
  stub.summaryCards = async () => [];
  const c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  expect(c.textContent).toContain("严格保护：这部分没取到");
  fail = false;
  await click(byText(c, "重试"));
  expect(c.textContent).toContain("五步进度");
  expect(c.textContent).not.toMatch(BAD);
});

test("AC-strict-10 一致性：③ 已上传张数 = 摘要卡审签表行数（撤下的卡不计）", async () => {
  strictStub([card("S-01"), card("S-02"), card("S-03", { withdrawn: true })]);
  const c = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  const rows = c.querySelectorAll('[aria-label="摘要卡审签"] tbody tr').length;
  expect(rows).toBe(2);
  expect(c.textContent).toContain(`已上传 ${rows} 张`);
});
