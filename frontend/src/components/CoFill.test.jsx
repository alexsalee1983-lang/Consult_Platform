// 六期 A240（总成 v3.5 5.13.4）全屏陪填：一屏一题、键盘 1～4 / 5 不清楚 / 6 不适用、有证据会后收、跳题、进度条、
// 断网存本机草稿、提交后清草稿并返回会前。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as R from "../cofill.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => ({})) }),
}));
const { default: CoFill, CoFillEntry } = await import("./CoFill.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);   // Node 自带的 localStorage 未启用，用 jsdom 的
function drop() { if (root) { act(() => root.unmount()); el.remove(); root = null; } }
beforeEach(() => { localStorage.clear(); });
afterEach(() => { drop(); for (const k in stub) delete stub[k]; });

const OPTS = [{ key: "A", label: "没有" }, { key: "B", label: "部分" }, { key: "C", label: "大部分" }, { key: "D", label: "全部" }];
const QS = [
  { qid: "Q-1", checkpoint: "RSK.01", text: "近一年是否做过风险评估？", options: OPTS, roles: ["风险岗"], skip: { A: ["Q-2"] }, answered: "" },
  { qid: "Q-2", checkpoint: "RSK.02", text: "评估结果是否进入整改计划？", options: OPTS, roles: [], skip: {}, answered: "" },
  { qid: "Q-3", checkpoint: "SHR.03", text: "对外提供数据前是否经合规审查？", options: OPTS, roles: ["合规岗"], skip: {}, answered: "" },
];
const SESSION = { id: 16, seq: 16, dept: "信用卡中心" };
const key = async (c, k) => {
  const layer = c.querySelector(".cf-layer");
  await act(async () => { layer.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })); });
};
const click = async (b) => { await act(async () => { b.click(); }); };
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));

test("一屏一题：题干、建议填写角色、四个大按钮带键位，另有不清楚 / 不适用 / 有证据", async () => {
  stub.cofill = async () => ({ questions: QS, unanswered: 3, open: true });
  const c = await render(<CoFill code="BANK-A" session={SESSION} />);
  expect(c.textContent).toContain("陪填 · 信用卡中心问卷");
  expect(c.textContent).toContain("近一年是否做过风险评估？");
  expect(c.textContent).toContain("建议填写：风险岗");
  expect(c.querySelectorAll(".cf-o")).toHaveLength(4);
  expect(c.querySelector(".cf-o em").textContent).toBe("1");
  for (const t of ["不清楚", "不适用", "有证据 · 会后收", "退出（草稿保留）"]) expect(btn(c, t)).toBeTruthy();
  expect(c.textContent).toContain("第 1 / 3 题");
  expect(c.querySelector(".cf-bar")).toBeTruthy();
});

test("键盘 1 选“没有”按跳题条件跳过第 2 题；进度条只算未跳过的题", async () => {
  stub.cofill = async () => ({ questions: QS, unanswered: 3, open: true });
  const c = await render(<CoFill code="BANK-A" session={SESSION} />);
  await key(c, "1");
  expect(c.textContent).toContain("对外提供数据前是否经合规审查？");
  expect(c.textContent).toContain("第 3 / 3 题 · 已答 1 / 2");
  await key(c, "ArrowLeft");
  expect(c.textContent).toContain("近一年是否做过风险评估？");
  expect(c.querySelector(".cf-o.on").textContent).toContain("没有");
});

test("5 不清楚、6 不适用、有证据会后收；提交只交新答的题并清草稿、返回会前", async () => {
  stub.cofill = async () => ({ questions: QS, unanswered: 3, open: true });
  let sent = null;
  stub.submitCofill = async (code, mid, body) => { sent = [code, mid, body]; return { facts: 1, unanswered: 0 }; };
  const onClose = vi.fn();
  const c = await render(<CoFill code="BANK-A" session={SESSION} onClose={onClose} />);
  await key(c, "3");          // Q-1 → C，不跳
  await key(c, "5");          // Q-2 → 不清楚
  await click(btn(c, "有证据"));
  expect(c.textContent).toContain("会后收");
  await key(c, "6");          // Q-3 → 不适用
  expect(R.loadDraft("BANK-A", 16).answers["Q-3"].value).toBe("NA");
  await click(btn(c, "提交"));
  expect(sent).toEqual(["BANK-A", 16, [
    { qid: "Q-1", value: "C", evidence: false }, { qid: "Q-2", value: "X", evidence: false },
    { qid: "Q-3", value: "NA", evidence: true }]]);
  expect(R.loadDraft("BANK-A", 16)).toBeNull();
  expect(onClose).toHaveBeenCalledWith("已进问卷汇总，本场提纲“问卷带来的疑点”已刷新");
});

test("断网：提交失败（网络不通）保留本机草稿并标待提交，重开时接着答", async () => {
  stub.cofill = async () => ({ questions: QS, unanswered: 3, open: true });
  stub.submitCofill = async () => { throw Object.assign(new Error("网络不通"), { status: 0 }); };
  const c = await render(<CoFill code="BANK-A" session={SESSION} />);
  await key(c, "2"); await key(c, "2"); await key(c, "2");
  await click(btn(c, "提交"));
  expect(c.textContent).toContain("离线 · 记录保存在本机");
  const d = R.loadDraft("BANK-A", 16);
  expect(d.pending).toBe(true);
  expect(Object.keys(d.answers)).toEqual(["Q-1", "Q-2", "Q-3"]);
  drop();
  const c2 = await render(<CoFill code="BANK-A" session={SESSION} />);
  expect(c2.textContent).toContain("已答 3 / 3");
});

test("会前入口显示“陪填问卷（N 题未答）”，会上显示“打开陪填”，答完会前不显示", async () => {
  stub.cofill = async () => ({ questions: QS, unanswered: 19, open: true });
  let c = await render(<CoFillEntry code="BANK-A" session={SESSION} />);
  expect(btn(c, "陪填问卷（19 题未答）")).toBeTruthy();
  await click(btn(c, "陪填问卷"));
  expect(c.querySelector(".cf-layer")).toBeTruthy();
  drop();
  c = await render(<CoFillEntry code="BANK-A" session={SESSION} live />);
  expect(btn(c, "打开陪填")).toBeTruthy();
  drop();
  stub.cofill = async () => ({ questions: QS, unanswered: 0, open: true });
  c = await render(<CoFillEntry code="BANK-A" session={SESSION} />);
  expect(c.textContent).toBe("");
});

test("规则：键位映射与跳题", () => {
  expect(R.valueForKey(QS[0], "4")).toBe("D");
  expect(R.valueForKey(QS[0], "5")).toBe("X");
  expect(R.valueForKey(QS[0], "6")).toBe("NA");
  expect(R.valueForKey(QS[0], "7")).toBe("");
  const a = { "Q-1": { value: "A" } };
  expect([...R.skipped(QS, a)]).toEqual(["Q-2"]);
  expect(R.step(QS, a, 0, 1)).toBe(2);
  expect(R.payload(QS, { ...a, "Q-2": { value: "B" } })).toEqual([{ qid: "Q-1", value: "A", evidence: false }]);
});
