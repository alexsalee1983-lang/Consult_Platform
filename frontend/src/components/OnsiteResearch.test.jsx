// 六期 v3.5 5.15（issue 1587）：现场调研三条界面——总成附录 F.10 验收用例 AC-p59-onsite-* 与演示 v10 自检 8、10、11 转前端测试。
// 接口打桩，只用虚拟客户 BANK-A；后端条件（应收入台账、追问派到下一场、审计不记文字、非成员 404）在 backend/tests/test_onsite_research_1585.py。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
let sess, pts, mx, failMatrix = false, markGate = null, sessList = null, legacy = null;
const NOTE = (o) => ({ kind: "note", seq: 1, label: "", rev: 0, to_dept: "", lead_name: "", locked: false, checkpoint_by: "agent", ...o });
const fresh = () => {
  sess = {
    id: 3, seq: 3, kind: "interview", kind_name: "访谈", dept: "信息科技部", day: "2027-03-09", lead: "pm1", scribe: "c1",
    status: "live", status_name: "进行中", points_pending: 0, receivables: 0,
    first_confirm: [{ id: 9, code: "A-001", kind_name: "本场先确认", checkpoint: "ORG.02", text: "" }],
    tag_names: [],
    items: [
      { id: 11, kind: "card", seq: 1, key: "", name: "", label: "漏洞扫描频率", checkpoint: "ORG.01", rev: 0, locked: false },
      NOTE({ id: 12, seq: 2, key: "fact", name: "现状事实", text: "每季度扫描一次", checkpoint: "ORG.01" }),
      NOTE({ id: 13, seq: 3, key: "fact", name: "现状事实", text: "网关不可用时记的", checkpoint: "ORG.01", checkpoint_by: "default" }),
    ],
  };
  pts = { total: 3, pending: 3, groups: [
    { checkpoint: "ORG.01", points: [
      { id: 1, code: "I-03-01", statement: "季度扫描", checkpoint: "ORG.01", dept: "信息科技部", role_layer: "主管", evidence_state: "said",
        evidence_state_name: "有说法", sessions: [3], merged_from: 2, conflict_with: [], rev: 0, agent_made: false, status: "draft" }] },
    { checkpoint: "RSK.01", points: [
      { id: 2, code: "I-03-02", statement: "有评估", checkpoint: "RSK.01", dept: "信息科技部", evidence_state: "conflict", evidence_state_name: "矛盾",
        sessions: [3], merged_from: 1, conflict_with: [4], rev: 0, status: "draft" },
      { id: 4, code: "I-05-01", statement: "没评估", checkpoint: "RSK.01", dept: "风险管理部", evidence_state: "conflict", evidence_state_name: "矛盾",
        sessions: [5], merged_from: 1, conflict_with: [2], rev: 0, status: "draft" }] }] };
  const cell = (source, state, extra = {}) => ({ source, state, state_name: "", pending: false, manual: false, ...extra });
  mx = {
    columns: [{ key: "survey", name: "问卷" }, { key: "interview:信息科技部", name: "访谈 · 信息科技部", group: "interview" },
      { key: "observe", name: "观察" }, { key: "docs", name: "资料" }],
    rows: [
      { checkpoint: "ORG.01", state: "said", state_name: "已答未证", open_asks: 0, waived: false,
        cells: [cell("survey", "said"), cell("interview:信息科技部", "none"), cell("observe", "none"), cell("docs", "none")] },
      { checkpoint: "ORG.02", state: "verified", state_name: "已证实", open_asks: 0, waived: false,
        cells: [cell("survey", "verified"), cell("interview:信息科技部", "none"), cell("observe", "none"), cell("docs", "verified")] },
      { checkpoint: "RSK.01", state: "conflict", state_name: "有冲突", open_asks: 2, waived: false,
        cells: [cell("survey", "none"), cell("interview:信息科技部", "conflict", { pending: true }), cell("observe", "none"), cell("docs", "none")] },
    ],
    counts: { none: 7, said: 1, evidenced: 0, verified: 2, conflict: 1 },
    coverage: { total: 4, verified: 3, ratio: 0.75, threshold: 0.8, untouched: [], waived: [] },
  };
};
fresh();

const who = vi.hoisted(() => ({ user: null }));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: who.user }) }));
vi.mock("./Survey.jsx", () => ({ default: () => <div aria-label="陪填问卷">陪填</div> }));
vi.mock("./kit.jsx", async (orig) => ({ ...(await orig()), askConfirm: async () => true }));
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    cofill: async () => ({ questions: [], unanswered: 19, open: true }),
    interviewExport: async (c) => { calls.push(["interviewExport", c]); },
    research: {
      sessions: async () => ({ sessions: sessList || [{ ...sess, points_pending: 3, receivables: 2 }], legacy }),
      legacyPoints: async (c, ev) => { calls.push(["legacy", ev]); return { session: { id: 9 } }; },
      session: async () => sess,
      step: async (c, mid, s) => { calls.push(["step", s]); return sess; },
      note: async (c, mid, body) => { calls.push(["note", body]); return {}; },
      anchor: async (c, mid, iid, cp) => { calls.push(["anchor", iid, cp]); return {}; },
      mark: async (c, mid, body) => { calls.push(["mark", body]); if (markGate) await markGate(); return {}; },
      offlineXlsx: async (c, mid) => { calls.push(["offlineXlsx", mid]); },
      sessionPack: async (c, mid) => { calls.push(["sessionPack", c, mid]); },
      wrapView: async () => ({ session: 3, receivables: [
        { source: "note:20", name: "漏洞扫描报告 2026Q3.xlsx", checkpoint: "ORG.01", due_on: "2027-03-12" },
        { source: "card:21", name: "补证：备份记录", checkpoint: "ORG.03", due_on: "2027-03-12" }],
      unasked: [{ item_id: 11, label: "漏洞扫描频率", checkpoint: "ORG.01" }], next_session: 8, points_hint: "速记 2 条将整理为要点，收工时确认" }),
      wrap: async (c, mid, body) => { calls.push(["wrap", body]); return {}; },
      points: async (c, s, st) => { calls.push(["points", s, st]); return pts; },
      point: async (c, pid, body) => { calls.push(["point", pid, body]); return {}; },
      confirmAll: async (c, s) => { calls.push(["all", s]); return { confirmed: 1 }; },
      matrix: async () => { if (failMatrix) throw new Error("网络不通"); return mx; },
      cell: async (c, cp, src) => ({ checkpoint: cp, source: src, refs: [{ ref: "Q-12", kind: "问卷" }], manual: null }),
      setCell: async (c, body) => { calls.push(["cell", body]); return {}; },
      asks: async () => ({ asks: [{ id: 1, code: "A-002", checkpoint: "RSK.01", dept: "风险管理部", kind_name: "本场先确认", written: false }] }),
      daily: async () => ({ day: "2027-03-09", sessions: 3, points: { confirmed: 4, edited: 1, deleted: 0 }, verified: 3, total: 4, conflicts: 1,
        untouched: 0, new_asks: 2, new_receivables: 2, next_day: "2027-03-10", next_sessions: 2, text: "2027-03-09 场次 3 场；…" }),
    },
  },
}));
const { onDuty } = await import("../quiet.js");
const { SessionsTab, EvidenceMatrix, DailySummaryCard, DayConfirm, ResearchOverview } = await import("./OnsiteResearch.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; failMatrix = false; markGate = null; sessList = null; legacy = null; fresh(); });
const btn = (t, box = el) => [...box.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const render = async (node, url = "/project/BANK-A/n2-run?tab=sess&s=3") => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}>{node}</MemoryRouter>); });
};
const key = async (k, o = {}) => { await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...o })); }); };
const type = async (input, v) => {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, v);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

test("AC-p59-onsite-01：不在输入框按 2 → 证据线索，输入文件名 Enter 保存（只记文件名）", async () => {
  await render(<SessionsTab code="BANK-A" />);
  await key("2");
  expect(el.querySelector('[role="radio"][aria-checked="true"]').textContent).toContain("证据线索");
  const box = el.querySelector('input[aria-label="速记"]');
  await type(box, "漏洞扫描报告 2026Q3.xlsx");
  await act(async () => { box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
  expect(calls).toContainEqual(["note", { tag: "lead", text: "", card_id: 11, lead_name: "漏洞扫描报告 2026Q3.xlsx" }]);
});

test("AC-p59-onsite-02：网关不可用时挂的默认检查点标“默认”；挂点标签点一下可改", async () => {
  await render(<SessionsTab code="BANK-A" />);
  const list = el.querySelector('[aria-label="速记列表"]');
  expect(list.textContent).toContain("ORG.01 · 默认");
  expect(list.textContent).toContain("ORG.01 · Agent");
  await act(async () => { btn("ORG.01 · Agent", list).click(); });
  const sel = el.querySelector('select[aria-label="改挂检查点"]');
  expect([...sel.options].map((o) => o.value)).toEqual(["", "ORG.01", "ORG.02", "RSK.01"]);
  await act(async () => { sel.value = "RSK.01"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(calls).toContainEqual(["anchor", 12, "RSK.01"]);
});

test("AC-p59-onsite-03：Ctrl+Enter 开收尾一屏三块，完成收尾按应收与没问完提交；角标 要点待确认 / 应收", async () => {
  await render(<SessionsTab code="BANK-A" />);
  expect(btn("要点待确认 3")).toBeTruthy();
  expect(el.querySelector('a[href="/project/BANK-A/n2-run?tab=collect&src=S-03"]').textContent).toContain("应收 2");
  await key("Enter", { ctrlKey: true });
  const w = el.querySelector('[aria-label="收尾"]');
  expect(w.textContent).toContain("① 应收 · 2 份");
  expect(w.textContent).toContain("② 没问完 · 1 题 → 本部门下一场（场次 8）会前");
  expect(w.textContent).toContain("速记 2 条将整理为要点");
  await act(async () => { btn("完成收尾", w).click(); });
  expect(calls).toContainEqual(["wrap", {
    receivables: [{ name: "漏洞扫描报告 2026Q3.xlsx", due_on: "2027-03-12" }, { name: "补证：备份记录", due_on: "2027-03-12" }],
    unasked: [{ item_id: 11, drop: false }], elapsed_ms: expect.any(Number) }]);   // #1844：收尾用时只报毫秒数
});

test("AC-p59-onsite-04：已收尾的场次没有速记输入，只能追加更正；挂点不可改", async () => {
  sess = { ...sess, status: "points_pending", status_name: "要点待确认", items: sess.items.map((i) => ({ ...i, locked: true })) };
  await render(<SessionsTab code="BANK-A" />);
  expect(el.querySelector('input[aria-label="速记"]')).toBeNull();
  expect(el.textContent).toContain("只能追加更正");
  expect(btn("ORG.01 · Agent").disabled).toBe(true);
  expect(btn("收尾")).toBeFalsy();
});

test("AC-p59-onsite-07 / 自检 8、10：访谈会上五个访谈标签，分段只有 会前 / 会上，没有会后与纪要入口", async () => {
  await render(<SessionsTab code="BANK-A" />);
  const tags = [...el.querySelectorAll('[role="radiogroup"] [role="radio"]')].map((b) => b.textContent);
  expect(tags).toEqual(["1 现状事实", "2 证据线索", "3 疑似差距", "4 待追问·转其他部门", "5 敏感措辞"]);
  const segs = [...el.querySelectorAll('[aria-label="场次分段"] [role="tab"]')].map((b) => b.textContent);
  expect(segs).toEqual(["会前", "会上"]);
  expect(el.textContent).not.toContain("会后");
  expect(el.textContent).not.toContain("纪要");
  expect(btn("导入")).toBeFalsy();                       // AC-06：场次页没有导入
  await act(async () => { btn("会前").click(); });
  expect(el.textContent).toContain("本场先确认 · 1 题");
  await act(async () => { btn("下载离线记录表").click(); });   // issue 1789：场次页只导出，导入在回收页签
  expect(calls.at(-1)[0]).toBe("offlineXlsx");
  expect(btn("导入")).toBeFalsy();
  expect(el.textContent).toContain("填好后到 回收 页签导入");
});

test("题卡四键：证实 / 推翻 / 部分 / 需补证", async () => {
  await render(<SessionsTab code="BANK-A" />);
  const card = el.querySelector('[aria-label="题卡"]');
  expect([...card.querySelectorAll("button.u-btn")].map((b) => b.textContent)).toEqual(["证实", "推翻", "部分", "需补证"]);
  await act(async () => { btn("需补证", card).click(); });
  expect(calls).toContainEqual(["mark", { kind: "card", checkpoint: "ORG.01", result: "need_evidence", label: "漏洞扫描频率" }]);
});

test("issue 2194（总成 2.7）：题卡证实先亮、服务端未回先显示；失败回滚并给“没保存上 · 原因 · 重试”", async () => {
  let release;
  markGate = () => new Promise((ok, no) => { release = { ok, no }; });
  await render(<SessionsTab code="BANK-A" />);
  const card = () => el.querySelector('[aria-label="题卡"]');
  await act(async () => { btn("证实", card()).click(); });
  expect(btn("证实", card()).getAttribute("aria-pressed")).toBe("true");    // 服务端还没回，本地先变
  await act(async () => { release.no(new Error("网络不通")); await new Promise((r) => setTimeout(r, 0)); });
  expect(btn("证实", card()).getAttribute("aria-pressed")).toBe("false");   // 失败回滚
  const alert = el.querySelector('[aria-label="题卡"] [role="alert"]');
  expect(alert.textContent).toContain("没保存上 · 网络不通");
  markGate = null;
  const n = calls.filter((x) => x[0] === "mark").length;
  await act(async () => { btn("重试", alert).click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(calls.filter((x) => x[0] === "mark").length).toBe(n + 1);
  expect(el.querySelector('[aria-label="题卡"] [role="alert"]')).toBeNull();
});

test("AC-p59-onsite-05：收工确认按检查点分组，Shift+Y 全部认（只含高把握）；认 / 改 / 删、合并可拆开、矛盾并排", async () => {
  await render(<DayConfirm code="BANK-A" session={3} />);
  expect(el.textContent).toContain("今日要点待确认 3");
  expect([...el.querySelectorAll('[role="group"]')].map((g) => g.getAttribute("aria-label"))).toEqual(["检查点 ORG.01", "检查点 RSK.01"]);
  await key("Y", { shiftKey: true });
  expect(calls).toContainEqual(["all", 3]);
  const p1 = el.querySelector('[data-point="I-03-01"]');
  expect(p1.textContent).toContain("合并自 2 条");
  expect(p1.querySelector('a[href="/project/BANK-A/n2-run?tab=sess&s=3"]')).toBeTruthy();   // 每条可回跳来源场次
  await act(async () => { btn("认", p1).click(); });
  expect(calls).toContainEqual(["point", 1, { rev: 0, action: "confirm" }]);
  await act(async () => { btn("拆开", p1).click(); });
  expect(calls).toContainEqual(["point", 1, { rev: 0, action: "split" }]);
  const p2 = el.querySelector('[data-point="I-03-02"]');
  expect(p2.querySelector('[aria-label="矛盾并排"]').textContent).toContain("I-05-01");
  expect(btn("认", p2)).toBeFalsy();
  expect(btn("以本条为准", p2).disabled).toBe(true);    // 以某方为准要写一句理由
  await act(async () => { btn("保留矛盾", p2).click(); });
  expect(calls).toContainEqual(["point", 2, { rev: 0, action: "keep" }]);
});

test("收工确认在场次页签：角标“要点待确认 N”进本场收工确认视图", async () => {
  await render(<SessionsTab code="BANK-A" />, "/project/BANK-A/n2-run?tab=sess&s=3&view=points");
  expect(el.querySelector('[aria-label="今日收工确认"]')).toBeTruthy();
  expect(calls).toContainEqual(["points", 3, "draft"]);
});

test("AC-p59-onsite-ov-01、ov-03 / 自检 11：矩阵五态加形状，待确认虚线框，行状态由格子推出；图例五态", async () => {
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  const said = el.querySelector('[aria-label="取证矩阵"] tbody svg[data-state="said"]');
  expect(said.querySelector("circle").getAttribute("fill")).toBe("none");
  expect(said.querySelector("circle").getAttribute("stroke")).toBe("var(--cyan)");
  expect(el.querySelector('tbody svg[data-state="verified"] path').getAttribute("stroke")).toBe("var(--ok)");
  const x = el.querySelector('tbody svg[data-state="conflict"]');
  expect(x.querySelector("path").getAttribute("stroke")).toBe("var(--crim)");
  expect(x.querySelector('rect[stroke-dasharray]')).toBeTruthy();
  expect(el.textContent).toContain("已答未证");
  expect(el.textContent).toContain("有冲突");
  expect(el.querySelectorAll('[aria-label="图例"] svg').length).toBe(5);
  expect(el.querySelector(".tbl-wrap table")).toBeTruthy();
});

test("矩阵：点矛盾格开抽屉列来源与已派追问，可人改状态", async () => {
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  await act(async () => { el.querySelector('tbody svg[data-state="conflict"]').closest("button").click(); });
  const dr = document.body.textContent;
  expect(dr).toContain("Q-12");
  expect(dr).toContain("A-002");
  expect(dr).toContain("下一场会前");
  const fix = [...document.querySelectorAll('[aria-label="改格子状态"] button')].find((b) => b.textContent === "证实");
  await act(async () => { fix.click(); });
  expect(calls).toContainEqual(["cell", { checkpoint: "RSK.01", source: "interview:信息科技部", state: "verified" }]);
});

test("AC-p59-onsite-ov-04：覆盖率 75% 低于 80% 关口，去处理 → 筛出未达行；计数条点某段筛行", async () => {
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  const cov = el.querySelector('[aria-label="覆盖率条"]');
  expect(cov.textContent).toContain("75%");
  expect(cov.textContent).toContain("关口 80%");
  expect(cov.textContent).toContain("未满足");
  await act(async () => { btn("去处理", cov).click(); });
  expect([...el.querySelectorAll("tbody td.mono")].map((t) => t.textContent.split(" ")[0])).toEqual(["ORG.01", "RSK.01"]);
  await act(async () => { btn("清除筛选").click(); });
  await act(async () => { btn("矛盾 1").click(); });
  expect([...el.querySelectorAll("tbody td.mono")].map((t) => t.textContent.split(" ")[0])).toEqual(["RSK.01"]);
});

test("访谈部门超过 5 个默认折叠为一列，点列头展开", async () => {
  const depts = ["甲", "乙", "丙", "丁", "戊", "己"];
  mx = { ...mx, columns: [mx.columns[0], ...depts.map((d) => ({ key: `interview:${d}`, name: `访谈 · ${d}`, group: "interview" })), ...mx.columns.slice(2)],
    rows: mx.rows.map((r) => ({ ...r, cells: [r.cells[0], ...depts.map((d, i) => ({ source: `interview:${d}`, state: i === 4 ? "evidenced" : "none" })), ...r.cells.slice(2)] })) };
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  const heads = () => [...el.querySelectorAll("thead th")].map((t) => t.textContent);
  expect(heads()).toContain("访谈（6 部门） ▸");
  await act(async () => { btn("访谈（6 部门）").click(); });
  expect(heads()).toContain("访谈 · 己");
});

test("F.2 空态与出错：没有检查点写下一步；矩阵没加载出来给重试，不白屏", async () => {
  mx = { ...mx, rows: [] };
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(el.textContent).toContain("还没有检查点进入取证矩阵");
  act(() => root.unmount()); el.remove(); root = undefined;
  failMatrix = true;
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(btn("重试")).toBeTruthy();
});

test("今日进度摘要：程序出的数字，可复制文本；总览有“今日要点待确认 N”入口", async () => {
  const write = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: write } });
  await render(<DailySummaryCard code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(el.textContent).toContain("要点 认 4 / 改 1 / 删 0");
  expect(el.textContent).toContain("下一调研日 2027-03-10 · 2 场");
  await act(async () => { btn("复制").click(); });
  expect(write).toHaveBeenCalledWith("2027-03-09 场次 3 场；…");
  vi.unstubAllGlobals();
  act(() => root.unmount()); el.remove(); root = undefined;
  await render(<ResearchOverview code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(el.querySelector('a[href="/project/BANK-A/n2-run?tab=sess&view=points"]')).toBeTruthy();
  expect(el.textContent).toContain("今日要点待确认 3");
});

test("A240 陪填入口（总成 5.13.4）：访谈会前“陪填问卷（N 题未答）”，会上“打开陪填”；陪填层里按 1 不触发速记热键", async () => {
  sess.status = "planned"; sess.status_name = "未开始";
  await render(<SessionsTab code="BANK-A" />);
  await act(async () => { btn("会前").click(); });
  expect(btn("陪填问卷（19 题未答）")).toBeTruthy();
  act(() => root.unmount()); el.remove(); root = undefined; fresh();
  await render(<SessionsTab code="BANK-A" />);
  await act(async () => { btn("打开陪填").click(); });
  const layer = el.querySelector(".cf-layer");
  expect(layer).toBeTruthy();
  await act(async () => { layer.dispatchEvent(new KeyboardEvent("keydown", { key: "2", bubbles: true })); });
  expect(el.querySelector('[role="radio"][aria-checked="true"]').textContent).toContain("现状事实");
});

// ---- issue 1595（A238）：场次列表按日期 / 部门分组、类型标识；技术验证筛选；陪填在场次里打开（总成 5.13.3、5.13.4） ----
const S = (o) => ({ ...sess, points_pending: 0, receivables: 0, role_layer: "", ...o });
test("issue 1595：场次列表默认按日期分组，每行类型标识；切按部门重新分组；kind=tech 只留技术验证", async () => {
  sessList = [
    S({ id: 1, seq: 1, day: "2027-03-09", dept: "信息科技部", kind: "interview", kind_name: "访谈", role_layer: "主管" }),
    S({ id: 2, seq: 2, day: "2027-03-09", dept: "风险管理部", kind: "observe", kind_name: "观察" }),
    S({ id: 4, seq: 4, day: "2027-03-10", dept: "信息科技部", kind: "tech", kind_name: "技术验证" }),
  ];
  await render(<SessionsTab code="BANK-A" />, "/project/BANK-A/n2-run?tab=sess");
  const heads = () => [...el.querySelectorAll('[aria-label="场次卡"] [role="group"]')].map((g) => g.getAttribute("aria-label"));
  expect(heads()).toEqual(["03-09", "03-10"]);
  const rows = [...el.querySelectorAll('[aria-label="场次卡"] li')];
  expect(rows.map((r) => r.querySelector(".u-chip")?.textContent)).toEqual(["访谈", "观察", "技术验证"]);
  expect(rows[0].textContent).toContain("主管");
  expect(btn("按日期").getAttribute("aria-pressed")).toBe("true");
  await act(async () => { btn("按部门").click(); });
  expect(heads()).toEqual(["信息科技部", "风险管理部"]);
  root.unmount(); el.remove();
  await render(<SessionsTab code="BANK-A" />, "/project/BANK-A/n2-run?tab=sess&kind=tech");
  expect([...el.querySelectorAll('[aria-label="场次卡"] li')].map((r) => r.querySelector(".u-chip").textContent)).toEqual(["技术验证"]);
  expect(el.textContent).toContain("只看技术验证");
});

test("issue 1595：陪填问卷在场次页签里打开（view=fill），调研准备页不放", async () => {
  await render(<SessionsTab code="BANK-A" />, "/project/BANK-A/n2-run?tab=sess&view=fill");
  expect(el.querySelector('[aria-label="陪填问卷"]')).toBeTruthy();
});

test("issue 1736：本人是主问的进行中场次登记值守，离开场次页（卸载）即撤销", async () => {
  vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);   // Node 自带的未启用；前面用例的 unstubAllGlobals 会清掉
  who.user = { username: "pm1", roles: ["consultant"] };
  await render(<SessionsTab code="BANK-A" />);
  expect(onDuty()).toBe(true);
  await act(async () => { root.unmount(); });
  root = undefined;
  expect(onDuty()).toBe(false);
  who.user = null;
  vi.unstubAllGlobals();
});

// ---- issue 1741：附录 F.2 空态“看示例（BANK-A）”，AC-p59-onsite-ov-07 ----
test("AC-p59-onsite-ov-07：新项目无记录 → 总览空态引导 + 看示例（BANK-A），示例只读带水印、不进计数", async () => {
  mx = { ...mx, rows: [], counts: { none: 0, said: 0, evidenced: 0, verified: 0, conflict: 0 } };
  await render(<ResearchOverview code="GRID-B" />, "/project/GRID-B/n2-run?tab=ov");
  const empty = el.querySelector(".empty");
  expect(empty.textContent).toContain("还没有检查点进入取证矩阵");
  expect(empty.querySelector('a[href="/project/GRID-B/n2-prep"]')).toBeTruthy();
  const summary = () => el.querySelector('[aria-label="今日进度摘要"]').textContent;
  const before = [summary(), JSON.stringify(calls)];
  await act(async () => { btn("看示例（BANK-A）").click(); });
  const box = el.querySelector('[aria-label="只读示例"]');
  expect(box.querySelector(".sample-mark").textContent).toBe("示例");
  expect(el.querySelector("dialog").getAttribute("aria-label")).toContain("BANK-A");
  expect(box.textContent).toContain("OPS.01");
  await act(async () => { box.querySelector("td button").click(); });   // 只读：点格子不开抽屉
  expect(el.querySelectorAll("dialog").length).toBe(1);
  await act(async () => { el.querySelector('button[aria-label="关闭"]').click(); });
  expect(el.querySelector('[aria-label="只读示例"]')).toBeNull();
  expect([summary(), JSON.stringify(calls)]).toEqual(before);
  expect(el.querySelector('[aria-label="五态计数条"]')).toBeNull();   // 示例的计数不留在真实页面上
});

test("issue 1769：旧访谈纪要只读标“v3.5 前纪要”；调研段给一次性按钮“从旧纪要整理要点”，点后进收工确认", async () => {
  legacy = { label: "v3.5 前纪要", can_points: true, items: [
    { code: "I-01", title: "SOC 主管访谈", role: "信息科技部 SOC 主管", day: "2026-11-02", content: "白班 6 人，夜间无人值守。", chars: 12, used_session: null },
    { code: "I-02", title: "运维访谈", role: "运维主管", day: null, content: "有值班表。", chars: 5, used_session: 7 }] };
  await render(<SessionsTab code="BANK-A" />, "/project/BANK-A/n2-run?tab=sess");
  const box = el.querySelector('[aria-label="v3.5 前纪要"]');
  expect(box.textContent).toContain("v3.5 前纪要");
  expect(box.textContent).toContain("白班 6 人，夜间无人值守。");
  expect(box.querySelector("textarea, input")).toBeNull();                 // 只读
  const b = [...box.querySelectorAll("button")].filter((x) => x.textContent.includes("从旧纪要整理要点"));
  expect(b.length).toBe(1);                                                // 用过的那份不再给按钮
  expect(box.textContent).toContain("已整理");
  await act(async () => { b[0].click(); });
  expect(calls).toContainEqual(["legacy", "I-01"]);
});

test("issue 1769：项目已过调研段 → 旧纪要仍只读显示，不给按钮", async () => {
  legacy = { label: "v3.5 前纪要", can_points: false, items: [
    { code: "I-01", title: "SOC 主管访谈", role: "信息科技部 SOC 主管", day: null, content: "白班 6 人。", chars: 5, used_session: null }] };
  await render(<SessionsTab code="BANK-A" />, "/project/BANK-A/n2-run?tab=sess");
  const box = el.querySelector('[aria-label="v3.5 前纪要"]');
  expect(box.textContent).toContain("白班 6 人。");
  expect(btn("从旧纪要整理要点", box)).toBeUndefined();
});

test("issue 1785（总成附录 F.8）：记录台三栏——题卡 / 速记框 / Agent 提示栏同时在；提示栏可收起再展开；严格保护项目关闭提示", async () => {
  await render(<SessionsTab code="BANK-A" />);
  const desk = el.querySelector('[aria-label="记录台"]');
  expect(desk.className).toBe("rec3");
  const cols = [...desk.children];
  expect(cols).toHaveLength(3);
  expect(cols[0].querySelector('[aria-label="题卡"]')).toBeTruthy();
  expect(cols[1].querySelector('input[aria-label="速记"]')).toBeTruthy();
  expect(cols[2].getAttribute("aria-label")).toBe("Agent 提示栏");
  expect(cols[2].textContent).toContain("只出建议，不写记录");
  const t = btn("收起", cols[2]);
  expect(t.getAttribute("aria-expanded")).toBe("true");
  await act(async () => { t.click(); });
  expect(desk.className).toBe("rec3 fold");
  expect(desk.querySelector('[aria-label="Agent 提示栏"]').textContent).not.toContain("只出建议");
  await act(async () => { btn("提示", desk.querySelector('[aria-label="Agent 提示栏"]')).click(); });
  expect(desk.className).toBe("rec3");
  act(() => root.unmount()); el.remove(); root = undefined;
  await render(<SessionsTab code="BANK-A" tier="strict" />);
  expect(el.querySelector('[aria-label="Agent 提示栏"]').textContent).toContain("严格保护项目关闭");
});

test("issue 1785：打印页眉印本场部门（项目代号由项目外框写）", async () => {
  const { setPrintPart } = await import("../printHead.js");
  setPrintPart("code", "BANK-A");
  await render(<SessionsTab code="BANK-A" />);
  expect(document.documentElement.style.getPropertyValue("--print-head")).toBe('"BANK-A · 信息科技部"');
  act(() => root.unmount()); el.remove(); root = undefined;
  expect(document.documentElement.style.getPropertyValue("--print-head")).toBe('"BANK-A"');
  setPrintPart("code", "");
});

// ---- issue 1788：总成附录 F.10 示范一、二补齐（后端条件在 backend/tests/test_f10_acceptance_1788.py） ----
test("AC-p59-onsite-06：场次页会前、会上两段都没有导入（离线记录只从回收页签导入）", async () => {
  await render(<SessionsTab code="BANK-A" />);
  expect(btn("导入")).toBeFalsy();
  await act(async () => { btn("会前").click(); });
  expect(btn("导入")).toBeFalsy();
  expect(el.textContent).not.toContain("导入离线");
});

test("AC-p59-onsite-ov-02：问卷与资料一致 → 两格都“证实”（--ok 勾），行“已证实”，覆盖率条按已证实计", async () => {
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  const row = [...el.querySelectorAll("tbody tr")].find((r) => r.textContent.includes("ORG.02"));
  const ok = [...row.querySelectorAll('svg[data-state="verified"]')];
  expect(ok.length).toBe(2);
  for (const s of ok) expect(s.querySelector("path").getAttribute("stroke")).toBe("var(--ok)");
  expect(row.textContent).toContain("已证实");
  expect(el.querySelector('[aria-label="覆盖率条"]').textContent).toContain("已证实 3 / 4 行");
});

test("AC-p59-onsite-ov-06：标准深度项目总览没有“技术验证”列；深度项目才有", async () => {
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  const heads = () => [...el.querySelectorAll('[aria-label="取证矩阵"] thead th')].map((t) => t.textContent).join("|");
  expect(heads()).not.toContain("技术验证");
  act(() => root.unmount()); el.remove();
  mx.columns = [...mx.columns, { key: "tech", name: "技术验证" }];
  for (const r of mx.rows) r.cells.push({ source: "tech", state: "none", state_name: "", pending: false, manual: false });
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(heads()).toContain("技术验证");
});

// ---- issue 1867：总成 5.13.3“+ 临时加卡”与附录 F.5 记录台键位 ----
const CARD2 = { id: 21, kind: "card", seq: 4, key: "", name: "", label: "备份恢复演练", checkpoint: "RSK.01", rev: 0, locked: false };
const TEMP = { id: 22, kind: "card", seq: 5, key: "", name: "", label: "机房门禁共用", checkpoint: "", rev: 0, locked: false, temp: true, new_find: true };
const pick = async (sel, v) => { await act(async () => { sel.value = v; sel.dispatchEvent(new Event("change", { bubbles: true })); }); };

test("issue 1867：不在输入框按 A 弹出临时加卡；须挂检查点或标新发现，提交带 temp", async () => {
  await render(<SessionsTab code="BANK-A" />);
  await key("a");
  const f = el.querySelector('[aria-label="临时加卡"]');
  expect(f).toBeTruthy();
  const sel = f.querySelector('select[aria-label="临时卡挂点"]');
  expect([...sel.options].map((o) => o.value)).toEqual(["", "ORG.02", "RSK.01", "new"]);   // 本场已有卡的 ORG.01 不再给
  await act(async () => { btn("加卡", f).click(); });
  expect(f.querySelector('[role="alert"]').textContent).toContain("先挂检查点");
  await pick(sel, "new");
  await act(async () => { btn("加卡", f).click(); });
  expect(f.querySelector('[role="alert"]').textContent).toContain("新发现要写一句标题");
  await type(f.querySelector('input[aria-label="临时卡标题"]'), "机房门禁共用");
  await act(async () => { btn("加卡", f).click(); });
  expect(calls).toContainEqual(["mark", { kind: "card", temp: true, new_find: true, label: "机房门禁共用" }]);
  expect(el.querySelector('[aria-label="临时加卡"]')).toBeNull();
  await act(async () => { btn("+ 临时加卡").click(); });
  await pick(el.querySelector('select[aria-label="临时卡挂点"]'), "RSK.01");
  await act(async () => { btn("加卡", el.querySelector('[aria-label="临时加卡"]')).click(); });
  expect(calls).toContainEqual(["mark", { kind: "card", temp: true, checkpoint: "RSK.01", label: "" }]);
});

test("issue 1867（F.5）：W / S、↑ / ↓ 切卡，Shift+1～4 标当前题卡；临时卡标“临时”，按卡编号标", async () => {
  sess.items = [...sess.items, CARD2, TEMP];
  await render(<SessionsTab code="BANK-A" />);
  const cards = el.querySelector('[aria-label="题卡"]');
  expect(cards.querySelector('[aria-current="true"]').textContent).toContain("漏洞扫描频率");
  expect(cards.textContent).toContain("临时");
  expect(cards.textContent).toContain("新发现");
  await key("s");
  expect(cards.querySelector('[aria-current="true"]').textContent).toContain("备份恢复演练");
  await key("!", { shiftKey: true, code: "Digit1" });
  expect(calls).toContainEqual(["mark", { kind: "card", checkpoint: "RSK.01", result: "confirmed", label: "备份恢复演练" }]);
  await key("ArrowDown");
  await key("$", { shiftKey: true, code: "Digit4" });
  expect(calls).toContainEqual(["mark", { kind: "card", item_id: 22, result: "need_evidence" }]);
  await key("w"); await key("ArrowUp"); await key("ArrowUp");
  expect(cards.querySelector('[aria-current="true"]').textContent).toContain("漏洞扫描频率");
  await key("@", { shiftKey: true, code: "Digit2" });
  expect(calls).toContainEqual(["mark", { kind: "card", checkpoint: "ORG.01", result: "refuted", label: "漏洞扫描频率" }]);
  expect(el.querySelector('[role="radio"][aria-checked="true"]').textContent).toContain("现状事实");   // Shift+数字不改速记标签
});

test("issue 1867（F.5）：输入框内不触发记录台键；Alt+1～5 改标签，Alt+C 改挂点；T 转交其他部门", async () => {
  await render(<SessionsTab code="BANK-A" />);
  const box = el.querySelector('input[aria-label="速记"]');
  const inKey = async (k, o = {}) => { await act(async () => { box.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...o })); }); };
  await inKey("a"); await inKey("s"); await inKey("!", { shiftKey: true, code: "Digit1" });
  expect(el.querySelector('[aria-label="临时加卡"]')).toBeNull();
  expect(calls.filter((c) => c[0] === "mark")).toEqual([]);
  await inKey("3", { altKey: true, code: "Digit3" });
  expect(el.querySelector('[role="radio"][aria-checked="true"]').textContent).toContain("疑似差距");
  await inKey("c", { altKey: true, code: "KeyC" });
  await pick(el.querySelector('select[aria-label="本条挂检查点"]'), "RSK.01");
  await type(box, "补丁靠人工");
  await inKey("Enter");
  expect(calls).toContainEqual(["note", { tag: "gap", text: "补丁靠人工", card_id: 11, checkpoint: "RSK.01" }]);
  box.blur();
  await key("t");
  expect(el.querySelector('[role="radio"][aria-checked="true"]').textContent).toContain("待追问");
  await new Promise((r) => setTimeout(r, 0));
  const dept = el.querySelector('input[aria-label="转交部门"]');
  expect(document.activeElement).toBe(dept);
  await type(dept, "运营管理部");
  await type(box, "告警分级由谁定");
  await inKey("Enter");
  expect(calls).toContainEqual(["note", { tag: "ask", text: "告警分级由谁定", card_id: 11, to_dept: "运营管理部" }]);
});

test("issue 1867：收尾后键位锁定、没有临时加卡；严格保护项目加卡不收标题文字", async () => {
  sess = { ...sess, status: "points_pending", status_name: "要点待确认", items: sess.items.map((i) => ({ ...i, locked: true })) };
  await render(<SessionsTab code="BANK-A" />);
  expect(btn("+ 临时加卡")).toBeFalsy();
  await key("a"); await key("!", { shiftKey: true, code: "Digit1" });
  expect(el.querySelector('[aria-label="临时加卡"]')).toBeNull();
  expect(calls.filter((c) => c[0] === "mark")).toEqual([]);
  act(() => root.unmount()); el.remove(); root = undefined; fresh();
  await render(<SessionsTab code="BANK-A" tier="strict" />);
  await key("A");
  const f = el.querySelector('[aria-label="临时加卡"]');
  expect(f.querySelector('input[aria-label="临时卡标题"]')).toBeNull();
  expect(f.textContent).toContain("严格保护项目不记卡片文字");
  await pick(f.querySelector("select"), "new");
  await act(async () => { btn("加卡", f).click(); });
  expect(calls).toContainEqual(["mark", { kind: "card", temp: true, new_find: true }]);
});

// issue 2195（总成 2.7 长列表虚拟化）：检查点超 100 行只渲染可见窗口，分组标题行一起参与切片
test("取证矩阵 300 个检查点只渲染可见窗口，上下占位行撑高", async () => {
  const r0 = mx.rows[0];
  mx = { ...mx, rows: Array.from({ length: 300 }, (_, i) => ({ ...r0, checkpoint: `ORG.${i}` })) };
  await render(<EvidenceMatrix code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const tb = el.querySelector('[aria-label="取证矩阵"] tbody');
  const real = tb.querySelectorAll("tr:not([aria-hidden])");
  expect(real.length).toBeGreaterThan(0);
  expect(real.length).toBeLessThan(60);
  expect(tb.querySelector("tr.vpad[aria-hidden]")).toBeTruthy();
  expect(el.querySelector('[aria-label="取证矩阵"] .tbl-wrap[data-vbox]')).toBeTruthy();
});

test("issue 2526（总成 5.13.3 会前 ④）：场次会前“导出离线包”按本场次导出（提纲与观察表 + 离线记录表）；严格保护置灰写原因", async () => {
  await render(<SessionsTab code="BANK-A" />);
  await act(async () => { btn("会前").click(); });
  await act(async () => { btn("导出离线包").click(); });
  expect(calls.at(-1)?.[0]).toBe("sessionPack");
  expect(calls.at(-1)?.[1]).toBe("BANK-A");
  expect(calls.at(-1)?.[2]).toBeTruthy();
  expect(el.textContent).toContain("已导出本场离线包");
  act(() => root.unmount()); el.remove();
  await render(<SessionsTab code="BANK-A" tier="strict" />);
  await act(async () => { btn("会前").click(); });
  expect(btn("导出离线包").disabled).toBe(true);
  expect(el.textContent).toContain("严格保护资料不出现场");
});
