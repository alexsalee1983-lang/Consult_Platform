// 六期 #1204（#1196 拆单）：项目侧已做后端、前端未接的接口逐条接上——A104 授权签回、A107 交客户 Excel、
// A108 资料清单台账、A109 / C11 现场本场（记录锁、实时打码、结束本场）；下线的五个路由不再有前端封装。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
const calls = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => { calls.push([k, ...a]); return (stub[k] || (async () => null))(...a); } }),
}));
const real = (await vi.importActual("../api.js")).api;
const { SignBack } = await import("../components/Intake.jsx");
const { default: Materials } = await import("../components/Materials.jsx");
const { default: OnsiteSession } = await import("../components/OnsiteSession.jsx");
const { default: Survey } = await import("../components/Survey.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; el = null; for (const k in stub) delete stub[k]; calls.length = 0; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const click = async (b) => { await act(async () => { b.click(); }); await flush(); };
const q = (c, label) => c.querySelector(`[aria-label="${label}"]`);
const setVal = async (input, v) => {
  const proto = input.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value").set.call(input, v);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const setFiles = async (input, files) => {
  Object.defineProperty(input, "files", { value: files, configurable: true });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  await flush();
};
const blur = async (input) => { await act(async () => { input.focus(); input.blur(); }); await flush(); };
const called = (k) => calls.filter((x) => x[0] === k);

test("api：新接的封装都在，下线的五个路由没有封装", () => {
  for (const k of ["verifySignature", "setSignPromise", "materials", "materialsIntake", "markMaterial", "setMaterialDue",
    "chaseMaterials", "sendChase", "clientMaterialsXlsx", "clientQuestionnaireXlsx", "onsiteView", "onsiteMask",
    "onsiteLock", "onsiteUnlock", "onsiteFinish"]) expect(typeof real[k]).toBe("function");
  const src = Object.values(real).map((f) => f.toString()).join("\n");
  for (const gone of ["plan/roadmap", "meeting-events", "control-refs", "/automation", "/stages`"]) expect(src).not.toContain(gone);
});

const LEDGER = [{ kind: "annex3", name: "附件三", required: true, current: null }];

test("A104 授权签回：签字页核验不过给原因；登记承诺日期；已签回不显示", async () => {
  const done = vi.fn(async () => {});
  stub.verifySignature = async () => ({ passed: false, reasons: ["签字页缺少客户盖章"], signed_on: null });
  let c = await render(<SignBack code="BANK-A" st={{ ledger: LEDGER, promise: { due: "2027-01-08", overdue: true } }} onDone={done} />);
  expect(c.textContent).toContain("客户承诺 2027-01-08 前签回 · 已过期");
  expect(btn(c, "上传签字页核验").disabled).toBe(true);
  const f = new File(["x"], "签字页.pdf");
  await setFiles(q(c, "签字页文件"), [f]);
  await click(btn(c, "上传签字页核验"));
  expect(called("verifySignature")[0]).toEqual(["verifySignature", "BANK-A", f]);
  expect(c.querySelector('[role="alert"]').textContent).toContain("签字页缺少客户盖章");
  await setVal(q(c, "承诺签回日期"), "2027-01-12");
  await click(btn(c, "登记承诺日期"));
  expect(called("setSignPromise")[0]).toEqual(["setSignPromise", "BANK-A", "2027-01-12"]);
  expect(done).toHaveBeenCalledTimes(2);
  act(() => root.unmount()); el.remove();
  c = await render(<SignBack code="BANK-A" st={{ ledger: [{ ...LEDGER[0], current: { status: "signed" } }], promise: null }} onDone={done} />);
  expect(q(c, "授权签回")).toBeNull();
});

const ROWS = [
  { code: "M-01", name: "数据安全管理制度", provider: "科技部", required: true, status: "missing", status_name: "未提供",
    evidence_code: "", note: "", due_on: "2027-01-05", overdue: true },
  { code: "M-02", name: "第三方共享协议清单", provider: "风险部", required: false, status: "stored", status_name: "已入库",
    evidence_code: "D-03", note: "", due_on: "", overdue: false },
];
const MAT = { items: ROWS, counts: {}, required_open: 1, unlinked: ["D-07"], overdue: 1, followups: [], refusal: "",
  chases: [{ id: 5, items: ["M-01"], recipient: "客户接口人", body: "您好：请提供数据安全管理制度。", status: "draft", status_name: "待审", sent_by: "" }] };

test("A108 资料台账：逾期标红；替代须写说明；改状态、承诺日期、拖入、催收审过待发都调对接口；A107 下载资料清单", async () => {
  stub.materials = async () => MAT;
  stub.materialsIntake = async () => ({ results: [{ filename: "制度.pdf", item_name: "数据安全管理制度", result: "stored", evidence_code: "D-08" }] });
  const c = await render(<Materials code="BANK-A" />);
  expect(q(c, "资料清单").textContent).toContain("数据安全管理制度");
  expect(c.textContent).toContain("必需未到 1");
  expect(c.textContent).toContain("逾期 1");
  expect(c.textContent).toContain("D-07");
  await click(btn(c, "改状态"));
  await act(async () => { const s = q(c, "改为状态"); s.value = "substitute"; s.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(btn(c, "确定").disabled).toBe(true);
  await setVal(q(c, "说明"), "客户以年度审计报告替代");
  await click(btn(c, "确定"));
  expect(called("markMaterial")[0]).toEqual(["markMaterial", "BANK-A", "M-01", { status: "substitute", note: "客户以年度审计报告替代", evidence_code: "" }]);
  await setVal(q(c, "第三方共享协议清单 承诺提供日期"), "2027-01-09");
  await click(btn(c, "保存"));
  expect(called("setMaterialDue")[0]).toEqual(["setMaterialDue", "BANK-A", "M-02", "2027-01-09"]);
  const f = new File(["x"], "制度.pdf");
  await setFiles(q(c, "选择资料文件"), [f]);
  expect(called("materialsIntake")[0]).toEqual(["materialsIntake", "BANK-A", [f]]);
  expect(q(c, "拖入结果").textContent).toContain("已入库");
  expect(btn(c, "起草催收函").disabled).toBe(true);      // 已有待审的催收函
  await click(btn(c, "审过，标为待发接口人"));
  expect(called("sendChase")[0]).toEqual(["sendChase", "BANK-A", 5, "您好：请提供数据安全管理制度。"]);
  await click(btn(c, "下载给客户的资料清单"));
  expect(called("clientMaterialsXlsx")[0]).toEqual(["clientMaterialsXlsx", "BANK-A"]);
});

test("A108 资料台账：授权未签回时拖入入口灰掉；有到期项且无待审稿可起草催收", async () => {
  stub.materials = async () => ({ ...MAT, chases: [], refusal: "授权未签回：客户资料导入暂不能做" });
  const c = await render(<Materials code="BANK-A" />);
  expect(c.textContent).toContain("授权未签回");
  expect(q(c, "选择资料文件")).toBeNull();
  await click(btn(c, "起草催收函"));
  expect(called("chaseMaterials")[0]).toEqual(["chaseMaterials", "BANK-A"]);
});

const VIEW = { role: "科技部负责人", purpose: "了解数据分类分级现状", minutes: 60, derived_from: null,
  picks: [{ key: "yes", label: "符合" }, { key: "evidence", label: "要证据" }],
  questions: [{ qid: "Q-01", text: "是否有数据分类分级制度", control: "C-1", key_control: true,
    prompts: [{ kind: "conflict", text: "答案池里这题有 2 种不同答案" }], suggestions: { yes: ["请出示制度文件"], evidence: ["约定补证日期"] } }],
  followup: [], observation_points: [{ qid: "Q-01", control: "C-1", text: "现场查看：分级标识" }], counts: {} };

test("A109 / C11 现场本场：取锁后看提纲卡；点选出追问建议；备注离开即打码；结束本场带点选与观察并释放", async () => {
  stub.onsiteLock = async () => ({ role: "科技部负责人", day: "2026-12-11", mine: true, ttl: 300, merge_hint: "" });
  stub.onsiteView = async () => VIEW;
  stub.onsiteMask = async () => ({ text: "【此处已打码】", masked: true, categories: ["口令"] });
  stub.onsiteFinish = async () => ({ interview: "I-04", observations: [{ qid: "Q-01", code: "O-02" }], meeting_id: 9,
    to_collection: ["Q-01"], to_issues: [], masked_categories: [], counts: { questions: 1, to_collection: 1, to_issues: 0 } });
  const c = await render(<OnsiteSession code="BANK-A" />);
  expect(btn(c, "开始本场").disabled).toBe(true);
  await setVal(q(c, "受访角色"), "科技部负责人");
  await click(btn(c, "开始本场"));
  const [, code, role, day, resume] = called("onsiteLock")[0];
  expect([code, role, resume]).toEqual(["BANK-A", "科技部负责人", false]);
  expect(day).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(called("onsiteView")[0]).toEqual(["onsiteView", "BANK-A", "科技部负责人"]);
  expect(c.textContent).toContain("记录锁在你手上");
  expect(c.textContent).toContain("答案池里这题有 2 种不同答案");
  expect(btn(c, "结束本场").disabled).toBe(true);
  await click(btn(c, "要证据"));
  expect(q(c, "追问建议").textContent).toContain("约定补证日期");
  const note = q(c, "备注 Q-01");
  await setVal(note, "口令是 abc");
  await blur(note);
  expect(called("onsiteMask")[0]).toEqual(["onsiteMask", "BANK-A", "口令是 abc"]);
  expect(q(c, "备注 Q-01").value).toBe("【此处已打码】");
  expect(c.textContent).toContain("已打码：口令");
  await setVal(q(c, "观察 Q-01"), "机房门口有分级标识");
  await click(btn(c, "结束本场"));
  const body = called("onsiteFinish")[0][2];
  expect(body.picks).toEqual([{ qid: "Q-01", pick: "evidence", note: "【此处已打码】", conflict: false }]);
  expect(body.observations).toEqual([{ qid: "Q-01", text: "机房门口有分级标识" }]);
  expect(q(c, "本场已结束").textContent).toContain("I-04");
  expect(q(c, "本场已结束").textContent).toContain("O-02");
});

test("C11 记录锁在别人手上：告诉在谁手上，可离线重连接管（resume）；放弃即释放", async () => {
  let n = 0;
  stub.onsiteLock = async () => {
    n += 1;
    if (n === 1) { const e = new Error("本场正由 王工 记录"); e.status = 409; throw e; }
    return { role: "科技部负责人", day: "2026-12-11", mine: true, ttl: 300, merge_hint: "你离线期间 王工 接手记录过本场，以你的记录为准" };
  };
  stub.onsiteView = async () => VIEW;
  const c = await render(<OnsiteSession code="BANK-A" />);
  await setVal(q(c, "受访角色"), "科技部负责人");
  await click(btn(c, "开始本场"));
  expect(c.textContent).toContain("本场正由 王工 记录");
  await click(btn(c, "接管本场"));
  expect(called("onsiteLock")[1][4]).toBe(true);
  expect(c.textContent).toContain("以你的记录为准");
  await click(btn(c, "放弃并释放记录锁"));
  expect(called("onsiteUnlock")[0].slice(0, 3)).toEqual(["onsiteUnlock", "BANK-A", "科技部负责人"]);
});

test("A107 调研助手：已发布的调研包可下载交给客户的问卷 Excel；严格档不给", async () => {
  stub.d2Pack = async () => ({ code: "P-02", pack_hash: "h", tier: "standard", questions: [] });
  stub.surveyPacks = async () => [];
  stub.surveyAgenda = async () => null;
  stub.selfevalPacks = async () => [];
  let c = await render(<Survey code="BANK-A" tier="standard" />);
  await click(btn(c, "下载给客户的问卷"));
  expect(called("clientQuestionnaireXlsx")[0]).toEqual(["clientQuestionnaireXlsx", "BANK-A", "P-02"]);
  act(() => root.unmount()); el.remove();
  c = await render(<Survey code="BANK-A" tier="strict" />);
  expect(btn(c, "下载给客户的问卷")).toBeUndefined();
});
