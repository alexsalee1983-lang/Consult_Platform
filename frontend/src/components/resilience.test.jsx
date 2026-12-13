// 六期 A184（issue 1425）防白屏防丢稿的前端行为测试：错误边界兜底与上报、401 弹层重登后重放、本地草稿恢复、未保存离开提示
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { Link, MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, setUnauthorizedHandler } from "../api.js";
import { AuthProvider } from "../auth.jsx";
import ErrorBoundary from "./ErrorBoundary.jsx";
import LeaveGuard from "./LeaveGuard.jsx";
import { DraftNotice, useDraft } from "./useDraft.jsx";
import { clearDirty, hasDirty } from "../resilience.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await flush();
  return el;
}
const flush = () => act(async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)); });
const btn = (text, scope = document.body) => [...scope.querySelectorAll("button")].find((b) => b.textContent === text);
function type(input, value) {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value").set;
  set.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}
beforeEach(() => { vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage); localStorage.clear(); clearDirty(); HTMLDialogElement.prototype.showModal ||= function () { this.open = true; }; });
afterEach(() => { act(() => root?.unmount()); el?.remove(); document.body.innerHTML = ""; vi.restoreAllMocks(); vi.unstubAllGlobals(); setUnauthorizedHandler(async () => false); });

// ---------- 错误边界 ----------
function Boom({ on }) {
  if (on.current) throw new Error("BANK-A 口令 abc123");
  return <p>正常内容</p>;
}

test("A184 组件抛错不白屏：中文兜底 + 重试 / 回首页，上报只带哈希与路由模板", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const sent = vi.spyOn(api, "reportClientError").mockResolvedValue(null);
  const on = { current: true };
  const c = await render(<ErrorBoundary name="Boom"><Boom on={on} /></ErrorBoundary>);
  expect(c.querySelector('[role="alert"]').textContent).toContain("这一页出错了");
  expect(btn("重试")).toBeTruthy();
  expect(btn("回首页")).toBeTruthy();
  expect(sent).toHaveBeenCalledTimes(1);
  const body = sent.mock.calls[0][0];
  expect(body).toMatchObject({ kind: "render", component: "Boom" });
  expect(body.message_hash).toMatch(/^[0-9a-f]{16}$/);
  expect(JSON.stringify(body)).not.toMatch(/BANK-A|口令|abc123/);
  on.current = false;
  await act(async () => { btn("重试").click(); });
  expect(c.textContent).toContain("正常内容");
});

test("A184 路由级边界：换页（resetKey 变）自动恢复", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(api, "reportClientError").mockResolvedValue(null);
  const on = { current: true };
  const c = await render(<ErrorBoundary resetKey="/a"><Boom on={on} /></ErrorBoundary>);
  expect(c.textContent).toContain("这一页出错了");
  on.current = false;
  await act(async () => { root.render(<ErrorBoundary resetKey="/b"><Boom on={on} /></ErrorBoundary>); });
  expect(c.textContent).toContain("正常内容");
});

// ---------- 401 弹层重登 ----------
function Editor() {
  const [text, setText] = useState("");
  const [out, setOut] = useState("");
  return (
    <div>
      <textarea aria-label="正文" value={text} onChange={(e) => setText(e.target.value)} />
      <button type="button" onClick={() => api.projects().then((r) => setOut(`拿到 ${r.length} 个项目`), (e) => setOut(`失败 ${e.status}`))}>取项目</button>
      <p data-out>{out}</p>
    </div>
  );
}

test("A184 会话过期：弹层重新登录，页面不卸载、编辑内容还在，登录后重放原请求", async () => {
  const me = { username: "consultant01", display_name: "顾问", roles: ["consultant"], csrf_token: "t1" };
  let projectsCalls = 0;
  vi.stubGlobal("fetch", vi.fn(async (url, init) => {
    const json = (status, data) => ({ ok: status < 300, status, json: async () => data });
    if (url === "/api/auth/me") return json(200, me);
    if (url === "/api/health") return json(200, { status: "ok", login_totp_disabled: true });
    if (url === "/api/auth/login") return json(200, { ...me, csrf_token: "t2" });
    if (url.startsWith("/api/projects")) { projectsCalls += 1; return projectsCalls === 1 ? json(401, { detail: "未登录" }) : json(200, [{ code: "BANK-A" }]); }
    throw new Error(`未预期的请求 ${url} ${init?.method}`);
  }));
  const c = await render(<MemoryRouter><AuthProvider><Editor /></AuthProvider></MemoryRouter>);
  const area = c.querySelector('textarea[aria-label="正文"]');
  await act(async () => { type(area, "写了一半的正文"); });
  await act(async () => { btn("取项目").click(); });
  await flush();
  const dlg = document.querySelector('dialog[aria-label="重新登录"]');
  expect(dlg).toBeTruthy();
  expect(dlg.querySelector("input[readonly]").value).toBe("consultant01");
  expect(c.querySelector('textarea[aria-label="正文"]').value).toBe("写了一半的正文");   // 页面没卸载
  await act(async () => { type(dlg.querySelector('input[type="password"]'), "pw"); });
  await act(async () => { dlg.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); });
  await flush();
  expect(document.querySelector('dialog[aria-label="重新登录"]')).toBeNull();
  expect(c.querySelector("[data-out]").textContent).toBe("拿到 1 个项目");   // 原请求已重放
  expect(projectsCalls).toBe(2);
  expect(c.querySelector('textarea[aria-label="正文"]').value).toBe("写了一半的正文");
});

// ---------- 本地草稿 ----------
function DraftBox({ persist = true, saved = "已保存的正文" }) {
  const [edit, setEdit] = useState(null);
  const d = useDraft("sec:BANK-A:D3:1", edit, saved, persist);
  return (
    <div>
      <DraftNotice draft={d.pending} onRestore={() => setEdit(d.pending.value)} onDiscard={d.clear} />
      {edit === null ? <button type="button" onClick={() => setEdit(saved)}>修改本章</button>
        : <><textarea aria-label="正文" value={edit} onChange={(e) => setEdit(e.target.value)} />
          <button type="button" onClick={() => { d.clear(); setEdit(null); }}>保存</button></>}
    </div>
  );
}

test("A184 编辑中本机暂存，回来提示恢复；保存成功清除", async () => {
  let c = await render(<DraftBox />);
  await act(async () => { btn("修改本章").click(); });
  await act(async () => { type(c.querySelector("textarea"), "改到一半"); });
  expect(hasDirty()).toBe(true);
  expect(localStorage.getItem("cp-draft:sec:BANK-A:D3:1")).toContain("改到一半");
  act(() => root.unmount());   // 关掉页面 / 页面崩了
  expect(hasDirty()).toBe(false);
  el.remove();
  c = await render(<DraftBox />);
  expect(c.querySelector('[aria-label="未保存的草稿"]').textContent).toContain("未保存的");
  await act(async () => { btn("恢复继续编辑").click(); });
  expect(c.querySelector("textarea").value).toBe("改到一半");
  await act(async () => { btn("保存").click(); });
  expect(localStorage.getItem("cp-draft:sec:BANK-A:D3:1")).toBeNull();
  expect(c.querySelector('[aria-label="未保存的草稿"]')).toBeNull();
});

test("A184 严格档不落盘；丢弃草稿后不再提示", async () => {
  let c = await render(<DraftBox persist={false} />);
  await act(async () => { btn("修改本章").click(); });
  await act(async () => { type(c.querySelector("textarea"), "严格档内容"); });
  expect(localStorage.length).toBe(0);
  expect(hasDirty()).toBe(true);   // 仍提示未保存离开
  act(() => root.unmount());
  el.remove();
  localStorage.setItem("cp-draft:sec:BANK-A:D3:1", JSON.stringify({ v: "旧草稿", at: Date.now() }));
  c = await render(<DraftBox />);
  await act(async () => { btn("丢弃").click(); });
  expect(c.querySelector('[aria-label="未保存的草稿"]')).toBeNull();
  expect(localStorage.getItem("cp-draft:sec:BANK-A:D3:1")).toBeNull();
});

// ---------- 未保存离开 ----------
function Page() {
  const [edit, setEdit] = useState("原文");
  useDraft("leave:test", edit, "原文", false);
  return <div><textarea aria-label="正文" value={edit} onChange={(e) => setEdit(e.target.value)} /><Link to="/other">去别处</Link></div>;
}

test("A184 未保存时点站内链接先确认；取消留在原页，确认才跳；关闭标签页有 beforeunload 提示", async () => {
  const c = await render(
    <MemoryRouter initialEntries={["/here"]}><LeaveGuard />
      <Routes><Route path="/here" element={<Page />} /><Route path="/other" element={<p>别处</p>} /></Routes>
    </MemoryRouter>,
  );
  expect(hasDirty()).toBe(false);   // 没改不登记
  await act(async () => { type(c.querySelector("textarea"), "改了"); });
  expect(hasDirty()).toBe(true);
  const ev = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(ev);
  expect(ev.defaultPrevented).toBe(true);
  await act(async () => { c.querySelector("a").dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, button: 0 })); });
  await flush();
  expect(c.querySelector("textarea")).toBeTruthy();   // 还在原页
  expect(document.querySelector("dialog").textContent).toContain("有未保存的修改");
  await act(async () => { btn("取消").click(); });
  await flush();
  expect(c.querySelector("textarea").value).toBe("改了");
  await act(async () => { c.querySelector("a").dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, button: 0 })); });
  await flush();
  await act(async () => { btn("离开").click(); });
  await flush();
  expect(c.querySelector("textarea")).toBeNull();
  expect(c.querySelector("p").textContent).toBe("别处");
});
