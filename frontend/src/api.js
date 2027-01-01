// 登录后服务端用 HttpOnly Cookie 维持会话；修改类请求另带 CSRF 令牌（登录和 /api/auth/me 返回）。
// 令牌只放在内存里，刷新页面后由 /api/auth/me 重新取回。
import { CONFLICT_EVENT, conflictOf } from "./undo.js";
import { proxyHeader } from "./proxy.js";
import { noteServerDate } from "./localDate.js";

let csrfToken = "";
let csrfUser = "";   // #2000：令牌属于哪个账号；刷新令牌时换了人就不重放
// 401 处理（六期 A184）：返回 Promise<boolean>，true = 弹层重新登录成功，调用方重放原请求一次；页面不卸载
let onUnauthorized = async () => false;

export function setCsrfToken(token, username = "") {
  csrfToken = token || "";
  csrfUser = token ? username || "" : "";
}

// #2000：别的标签页重新登录 / 改口令后服务端会话令牌已换，本页内存令牌过期，修改类请求得 403“CSRF”。
// 取回服务端当前令牌（不走缓存），同一账号且令牌确有变化才返回 true，调用方重放一次。
const CSRF_STALE = "登录状态已变化，请刷新页面后重试";
const csrfRejected = (status, data) => status === 403 && /CSRF/.test(String(data?.detail ?? data ?? ""));
async function refreshCsrf() {
  try {
    const res = await fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" });
    const me = res.ok ? await res.json() : null;
    if (!me?.csrf_token || me.csrf_token === csrfToken) return false;
    if (csrfUser && me.username !== csrfUser) return false;   // 别的账号登录了：不能以他人身份重放
    setCsrfToken(me.csrf_token, me.username);
    return true;
  } catch {
    return false;
  }
}

export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail
      : Array.isArray(detail?.reasons) ? detail.reasons.join("；")   // 门禁不过：{gate, reasons}
      : detail?.summary ? detail.summary                               // 机密级拦截 {blocked, summary, findings}、摘要卡 {summary, problems | duplicates}
      : Array.isArray(detail) ? "提交的内容格式不正确" : `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

// issue 1426（A185 BS03/BS09）：取数请求默认 20 秒超时；可取消（页面卸载时 abort，见 common.jsx useFails）；
// 网络不通、超时都转成中文 ApiError(0)，并广播连接状态（NetBanner 显示断网提示条）。
// 修改类请求不设超时：服务端可能仍在执行，前端超时报错会引来重复提交。
export const GET_TIMEOUT_MS = 20000;
export const NET_EVENT = "api-net";
const netState = (ok) => globalThis.window?.dispatchEvent?.(new CustomEvent(NET_EVENT, { detail: { ok } }));

// 同步作用域里的取消信号：withSignal(signal, () => api.xxx()) 让这一次调用带上 signal（api.xxx 同步进入 request）
let scopeSignal = null;
export function withSignal(signal, fn) {
  const prev = scopeSignal;
  scopeSignal = signal;
  try { return fn(); } finally { scopeSignal = prev; }
}

export function isCancelled(e) {
  return !!e?.cancelled;
}

// A183（issue 1424）：取数请求在通用层共用——同一路径的 GET 在途时只发一次，各调用方拿同一份结果；
// 发出后 GET_SHARE_MS 内再取仍用这份（侧栏、页面、驾驶舱、抽屉同一轮各取一次只发一次）；
// 项目数据（项目、成员、主计划、定制项、分析判断台、变更单、修订指令、全景、健康）共用 PROJECT_SHARE_MS，换页签不重拉。
// 任何修改类请求（含上传、导出类 POST）都作废全部共用结果，下次重取；时长从发出算，3 秒一次的轮询每次都会真取。
export const GET_SHARE_MS = 2500;
export const PROJECT_SHARE_MS = 15000;
export const MY_TASKS_SHARE_MS = GET_SHARE_MS;   // #1403 起的口径，测试沿用
const PROJECT_DATA = /^\/api\/projects\/[^/?]+(\/(members|pm|customizations|analysis-desk|change-orders|revision-instructions|panorama|health|node-states))?(\?|$)/;
const shared = new Map();   // 路径 → { at 发出时刻, p 结果 }

export function dropShared() {
  shared.clear();
}

// 六期 A250（总成 2.7 做法 1，先显示、后刷新）：记下每个 GET 的上次响应（键 = 地址含参数）与 ETag。
// 进页面先用 peek() 渲染，后台再取；再取带 If-None-Match，304 或内容未变时返回上次那份对象（同一引用，React 不重渲染）。
// 只在内存里，退出登录清空（auth.jsx）；最多留 CACHE_MAX 条，先进先出
const CACHE_MAX = 300;
const lastGood = new Map();   // 地址 → { data, etag, text }

export function peek(path) {
  return lastGood.get(path)?.data;
}

export function clearCache() {
  lastGood.clear();
  shared.clear();
}

function remember(path, data, etag) {
  const old = lastGood.get(path);
  let text = "";
  try { text = JSON.stringify(data); } catch { /* 不可序列化：不比对 */ }
  if (old && text && old.text === text) {
    if (etag) old.etag = etag;
    return old.data;
  }
  lastGood.delete(path);
  lastGood.set(path, { data, etag, text });
  if (lastGood.size > CACHE_MAX) lastGood.delete(lastGood.keys().next().value);
  return data;
}

const shareMs = (path) => (PROJECT_DATA.test(path) ? PROJECT_SHARE_MS : GET_SHARE_MS);
const live = (path) => {
  const e = shared.get(path);
  return e && Date.now() - e.at < shareMs(path) ? e : null;
};

// 调用方自己的取消信号只取消它自己的等待；所有等待方都取消（页面卸载）且还没返回时，才真取消这次请求（A185）
function follow(e, signal) {
  const cancelled = () => Object.assign(new ApiError(0, "已取消"), { cancelled: true });
  if (signal?.aborted) return Promise.reject(cancelled());
  e.n += 1;
  if (!signal) return e.p;
  return new Promise((resolve, reject) => {
    const off = () => {
      e.n -= 1;
      if (!e.n && !e.done) { if (shared.get(e.path) === e) shared.delete(e.path); e.ctl.abort(); }
      reject(cancelled());
    };
    signal.addEventListener("abort", off, { once: true });
    e.p.then((d) => { signal.removeEventListener("abort", off); resolve(d); },
      (err) => { signal.removeEventListener("abort", off); reject(err); });
  });
}

export function request(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  if (method !== "GET" || Object.keys(options).some((k) => k !== "signal")) return send(path, options);
  let e = live(path);
  if (!e) {
    const entry = { path, at: Date.now(), n: 0, done: false, ctl: new AbortController() };
    entry.p = send(path, { signal: entry.ctl.signal }).then((d) => { entry.done = true; return d; }, (err) => {
      if (shared.get(path) === entry) shared.delete(path);   // 失败不留，重试时真取
      throw err;
    });
    entry.p.catch(() => {});   // 可忽略：全部等待方已取消时没人接这个拒绝，各等待方自己另接
    shared.set(path, entry);
    e = entry;
  }
  return follow(e, options.signal || scopeSignal);
}

// #1403 计数参数 ?brief=true：左栏角标、顾问抽屉、驾驶舱、返回条只要条目与计数。
// 先让同一轮渲染里的完整版请求登记（子组件、侧栏的 effect 同一轮执行），有完整版就共用，不再另取
function briefMyTasks() {
  const signal = scopeSignal;
  return Promise.resolve().then(() => (live("/api/my-tasks")
    ? follow(live("/api/my-tasks"), signal) : request("/api/my-tasks?brief=true", { signal })));
}

// issue 1462（A183 续）：驾驶舱首屏一次取齐。各段写进上面的共用表（路径同单独取），
// 驾驶舱、项目栏、左栏照常调各自接口即共用这一份；某段出错或整个聚合失败，该段改取原接口（A157 卡片重试口径不变）。
// 聚合请求不随调用方取消：其他组件可能正等着其中的段
const COCKPIT_PARTS = {
  project: "", members: "/members", pm: "/pm", health: "/health", panorama: "/panorama",
  customizations: "/customizations", analysis_desk: "/analysis-desk", change_orders: "/change-orders",
  revision_instructions: "/revision-instructions", kb_line: "/kb-line", kb_precheck: "/kb-precheck",
  gap_judgement: "/gap-judgement?all=true", key_persons: "/key-persons",
};

function prefetchCockpit(code) {
  const base = `/api/projects/${encodeURIComponent(code)}`;
  const parts = Object.entries(COCKPIT_PARTS).filter(([, sub]) => !live(base + sub));
  if (!parts.length || live(`${base}/cockpit`)) return;
  const at = Date.now();
  const all = send(`${base}/cockpit`).catch(() => null);   // 整个失败：各段改取原接口
  shared.set(`${base}/cockpit`, { path: `${base}/cockpit`, at, n: 1, done: false, ctl: new AbortController(), p: all });
  for (const [name, sub] of parts) {
    const path = base + sub;
    const entry = { path, at, n: 0, done: false, ctl: new AbortController() };
    entry.p = all.then((r) => (r?.sections && name in r.sections ? r.sections[name] : send(path, { signal: entry.ctl.signal })))
      .then((d) => { entry.done = true; return d; }, (err) => {
        if (shared.get(path) === entry) shared.delete(path);
        throw err;
      });
    entry.p.catch(() => {});   // 可忽略：各等待方自己另接
    shared.set(path, entry);
  }
}

async function send(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  if (UNSAFE.has(method)) dropShared();
  // 上传文件（FormData）时由浏览器自动设置 multipart 边界，不能写死 JSON
  const isForm = typeof FormData !== "undefined" && options.body instanceof FormData;
  const headers = { ...(isForm ? {} : { "Content-Type": "application/json" }), ...(options.headers || {}) };
  if (UNSAFE.has(method) && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  const pf = UNSAFE.has(method) ? proxyHeader(path) : "";   // 总成 F.7：从代理卡去办，修改类请求声明代谁办
  if (pf) headers["X-Proxy-For"] = pf;
  const prev = method === "GET" ? lastGood.get(path) : null;
  if (prev?.etag) headers["If-None-Match"] = prev.etag;
  const outer = options.signal || scopeSignal;
  const ctl = new AbortController();
  let timedOut = false;
  const ms = options.timeout ?? (method === "GET" ? GET_TIMEOUT_MS : 0);
  const timer = ms ? setTimeout(() => { timedOut = true; ctl.abort(); }, ms) : null;
  const relay = () => ctl.abort();
  if (outer?.aborted) ctl.abort();
  else outer?.addEventListener("abort", relay, { once: true });
  let res;
  try {
    res = await fetch(path, { ...options, method, headers, credentials: "same-origin", signal: ctl.signal });
  } catch (e) {
    if (timedOut) throw new ApiError(0, `网络慢，${ms / 1000} 秒没有响应，请稍后重试`);
    if (ctl.signal.aborted) throw Object.assign(new ApiError(0, "已取消"), { cancelled: true });
    netState(false);
    throw Object.assign(new ApiError(0, "网络不通，连不上平台，请检查网络后重试"), { cause: e });
  } finally {
    if (timer) clearTimeout(timer);
    outer?.removeEventListener("abort", relay);
  }
  noteServerDate(res.headers?.get?.("Date"));   // issue 2311：全局时点按服务器北京时间
  netState(res.status < 502 || res.status > 504);   // 网关 502～504：后端重启中，同样算连接中断
  if (res.status === 304 && prev) return prev.data;   // A250：ETag 未变，用上次那份
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && !options.skipAuthRedirect && !options.replayed && await onUnauthorized()) {
      return send(path, { ...options, replayed: true });
    }
    if (csrfRejected(res.status, data) && !options.csrfReplayed) {
      if (await refreshCsrf()) return send(path, { ...options, csrfReplayed: true });
      throw new ApiError(403, CSRF_STALE);
    }
    const cf = conflictOf(method, headers, res.status, data?.detail ?? data);   // issue 1731：保存冲突出冲突条，不覆盖对方
    if (cf) globalThis.window?.dispatchEvent?.(new CustomEvent(CONFLICT_EVENT, { detail: cf }));
    throw new ApiError(res.status, data?.detail ?? data);
  }
  return method === "GET" ? remember(path, data, res.headers?.get?.("ETag") || "") : data;
}

// 上传文件并回报进度（五期 A23）：fetch 拿不到上传进度，改用 XMLHttpRequest；
// CSRF、401 跳登录、出错抛 ApiError 与 request() 一致；网络中断抛 status 0
function uploadForm(path, fd, onProgress, replayed = false) {
  dropShared();
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.withCredentials = true;
    if (csrfToken) xhr.setRequestHeader("X-CSRF-Token", csrfToken);
    if (onProgress) xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    xhr.onerror = () => reject(new ApiError(0, "网络中断，文件没有传完"));
    xhr.ontimeout = xhr.onerror;
    xhr.onload = () => {
      let data = null;
      try { data = xhr.responseText ? JSON.parse(xhr.responseText) : null; } catch { /* 非 JSON 响应按无 detail 处理 */ }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(data);
      const err = new ApiError(xhr.status, data?.detail ?? data);
      if (xhr.status === 401 && !replayed) {
        onUnauthorized().then((ok) => (ok ? uploadForm(path, fd, onProgress, true).then(resolve, reject) : reject(err)), () => reject(err));
        return;
      }
      reject(err);
    };
    xhr.send(fd);
  });
}

// Agent 对话：发一条消息，流式返回 Server-Sent Events（event: delta / tool / done / error）。
// onDelta(text) 每收到一段调用一次；onTool({tool, name}) 在 Agent 调用工具时调用（二期 A7）；
// 返回 done 事件的数据。拦截（422）、无权限等在开始输出前以 ApiError 抛出。
// page：驾驶舱抽屉的当前页（四期 A41），只拼进本轮发给模型的内容，不存
export function sendMessage(conversationId, message, onDelta, onTool, page) {
  return streamPost(`/api/conversations/${conversationId}/messages`, page ? { message, page } : { message }, onDelta, onTool);
}

// 写稿助手（三期 A15）：侧栏问 / 改，流式返回；signal 为 AbortController.signal，停止即断开连接
export function assistSection(code, dcode, seq, body, onDelta, signal) {
  return streamPost(`${dpath(code, dcode)}/sections/${seq}/assist`, body, onDelta, undefined, signal);
}

async function streamPost(url, body, onDelta, onTool, signal, replayed = false, csrfReplayed = false) {
  const headers = { "Content-Type": "application/json" };
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;   // #2000：令牌为空不发空头，与 send() 一致
  const res = await fetch(url, { method: "POST", signal, credentials: "same-origin", headers, body: JSON.stringify(body) });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    if (res.status === 401 && !replayed && await onUnauthorized()) return streamPost(url, body, onDelta, onTool, signal, true, csrfReplayed);
    if (csrfRejected(res.status, data) && !csrfReplayed) {
      if (await refreshCsrf()) return streamPost(url, body, onDelta, onTool, signal, replayed, true);
      throw new ApiError(403, CSRF_STALE);
    }
    throw new ApiError(res.status, data?.detail ?? data);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buf.indexOf("\n\n")) !== -1) {
      const block = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      const event = /^event: (.*)$/m.exec(block)?.[1];
      const raw = /^data: (.*)$/m.exec(block)?.[1];
      if (!event || raw == null) continue;
      const data = JSON.parse(raw);
      if (event === "delta") onDelta(data.text);
      else if (event === "tool") onTool?.(data);
      else if (event === "done") return data;
      else if (event === "error") throw new ApiError(502, data.detail);
    }
  }
  throw new ApiError(502, "模型输出中断，请重试");
}

function dpath(code, dcode) {
  return `/api/projects/${encodeURIComponent(code)}/deliverables/${encodeURIComponent(dcode)}`;
}

// 下载文件（导出 Word）：出错时按接口的 detail 抛 ApiError，成功时让浏览器保存
// init：POST 导出（五期 A72 澄清清单）时带 JSON 请求体，补 CSRF
async function download(path, init = {}, replayed = false) {
  const method = (init.method || "GET").toUpperCase();
  if (UNSAFE.has(method)) dropShared();
  const headers = init.body ? { "Content-Type": "application/json" } : {};
  if (UNSAFE.has(method) && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  const res = await fetch(path, { ...init, method, headers, credentials: "same-origin" });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    if (res.status === 401 && !replayed && await onUnauthorized()) return download(path, init, true);
    throw new ApiError(res.status, data?.detail ?? data);
  }
  const cd = res.headers.get("Content-Disposition") || "";
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd);
  const name = m ? decodeURIComponent(m[1]) : "export.docx";
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return { name, exportId: res.headers.get("X-Export-Id") || "", version: Number(res.headers.get("X-Export-Version")) || 0 };
}

export const api = {
  login: (username, password, totp) =>
    request("/api/auth/login", { method: "POST", body: JSON.stringify({ username, password, totp }), skipAuthRedirect: true }),
  logout: () => request("/api/auth/logout", { method: "POST", skipAuthRedirect: true }),
  me: () => request("/api/auth/me", { skipAuthRedirect: true }),
  // 六期 #1764（总成附录 F.3）：模型是否不可用、本人已排队等恢复的任务数（只读，不含错误细节）
  modelStatus: () => request("/api/model-status"),
  // 六期 A184：前端错误上报，只带类型、组件名、消息哈希、路由模板；上报本身出错不再弹重登
  reportClientError: (body) => request("/api/client-errors", { method: "POST", body: JSON.stringify(body), skipAuthRedirect: true }),
  reportClientPerf: (rows) => request("/api/client-perf/batch", { method: "POST", body: JSON.stringify({ rows }), skipAuthRedirect: true }),   // 六期 F.11（#1844）
  health: () => request("/api/health"),
  version: () => request("/api/version"),   // 六期 G12 版本自证：后端提交号与构建时间
  projects: () => request("/api/projects"),
  projectHealth: (code) => request(`/api/projects/${encodeURIComponent(code)}/health`),   // 六期 #1149 D13：项目卡五灯与主要问题
  projectsHealth: () => request("/api/projects/health"),   // #1422：我的项目页各卡健康一次取齐 {代号: 健康卡}
  // 网页立项（二期 A3）：可选的产品和模块；业务负责人立项
  catalogProducts: () => request("/api/catalog/products"),
  createProject: (body) => request("/api/projects", { method: "POST", body: JSON.stringify(body) }),
  // 立项与合同要点卡、授权台账、先行启动（四期 A32）
  intake: (code) => request(`/api/projects/${encodeURIComponent(code)}/intake`),
  // 六期 issue 1606 A249：审阅级（签 / 审 / 看 / 免）与按级定稿（签进定稿链、审通过即定稿、看直接定稿、免无定稿）
  reviewTier: (code, dcode) => request(`${dpath(code, dcode)}/review-tier`),
  // issue 2480：项目经理改审阅级（只能升），带所读版本号 rev，别人改过 409
  raiseReviewTier: (code, dcode, level, rev) => request(`${dpath(code, dcode)}/review-tier`, { method: "POST", body: JSON.stringify({ level, rev }) }),
  // #1724：审级逐段通过、批量通过与基线一致的段（返回同 reviewTier 的审阅级视图）
  reviewPass: (code, dcode, seq) => request(`${dpath(code, dcode)}/review/pass`, { method: "POST", body: JSON.stringify({ seq }) }),
  reviewBulkPass: (code, dcode) => request(`${dpath(code, dcode)}/review/bulk-pass`, { method: "POST" }),
  finalize: (code, dcode) => request(`${dpath(code, dcode)}/finalize`, { method: "POST" }),
  // issue 1345（54 v4 f-p-contract）：不一致项逐项定、核对完成并锁定为范围基线
  decideContract: (code, key, choice) => request(`/api/projects/${encodeURIComponent(code)}/intake/decisions`,
    { method: "PUT", body: JSON.stringify({ key, choice }) }),
  lockContract: (code) => request(`/api/projects/${encodeURIComponent(code)}/intake/lock`, { method: "POST" }),
  uploadBasis: (code, file, basisKind, presales) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("basis_kind", basisKind);
    if (presales) fd.append("presales", presales);   // 六期 A100：售前材料选填，只用于背景与目标
    return request(`/api/projects/${encodeURIComponent(code)}/intake/basis`, { method: "POST", body: fd });
  },
  saveContractCard: (code, fields, checked, baseRev) => request(`/api/projects/${encodeURIComponent(code)}/intake/card`,
    { method: "PUT", body: JSON.stringify({ fields, checked, base_rev: baseRev ?? null }) }),   // A199：带修订号防覆盖
  recordAuthorization: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/intake/authorizations`,
    { method: "POST", body: JSON.stringify(body) }),
  // 六期 #1232（收口 #1204 A104）：授权签回——上传签字页（Agent 核验，不过给原因）、登记承诺签回日期
  uploadSignature: (code, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/intake/signature`, { method: "POST", body: fd });
  },
  setSignPromise: (code, due) => request(`/api/projects/${encodeURIComponent(code)}/intake/promise`,
    { method: "PUT", body: JSON.stringify({ due }) }),
  // 五期 A72 需求页第 1 层（四期 A40 接口）：要点卡 → 澄清题；澄清清单 Word；导入会议纪要后台对题回填
  // 五期 A78：后端读库内已核对要点卡，不再随请求传卡
  // 六期 A128：会议四页签（会议模式 / 纪要 / 回收 / 意见），用 A103 客户会议回流接口
  meetings: (code) => request(`/api/projects/${encodeURIComponent(code)}/meetings`),
  openMeeting: (code, kind) => request(`/api/projects/${encodeURIComponent(code)}/meetings`,
    { method: "POST", body: JSON.stringify({ kind }) }),
  meeting: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}`),
  markMeetingItem: (code, mid, iid, result, value = "") => request(
    `/api/projects/${encodeURIComponent(code)}/meetings/${mid}/items/${iid}`,
    { method: "POST", body: JSON.stringify({ result, value }) }),
  meetingReturn: (code, mid, key, returned) => request(   // issue 1342：登记 / 撤销固定回流材料已回流
    `/api/projects/${encodeURIComponent(code)}/meetings/${mid}/returns/${encodeURIComponent(key)}`,
    { method: "POST", body: JSON.stringify({ returned }) }),
  meetingMinutes: (code, mid, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/minutes`, { method: "POST", body: fd });
  },
  meetingNote: (code, mid, text, tag = "") => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/notes`,
    { method: "POST", body: JSON.stringify(tag ? { text, tags: [tag] } : { text }) }),   // issue 1231 会上记录；A228 速记带 5 标签之一
  // 六期 A228（issue 1527）：会上记为变更 / 打标签（A222 meeting_items.tag、as_change）；回流预览与一键提交（单事务分发）
  meetingItemTag: (code, mid, iid, body) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/items/${iid}/tag`,
    { method: "POST", body: JSON.stringify(body) }),
  // issue 1688：会前分工与议题（kind kickoff / midterm / review / closing / monthly）
  meetingPrep: (code, kind) => request(`/api/projects/${encodeURIComponent(code)}/meeting-prep/${kind}`),
  saveMeetingRoles: (code, kind, roles) => request(`/api/projects/${encodeURIComponent(code)}/meeting-prep/${kind}/roles`,
    { method: "POST", body: JSON.stringify(roles) }),
  saveMeetingAgenda: (code, kind, items) => request(`/api/projects/${encodeURIComponent(code)}/meeting-prep/${kind}/agenda`,
    { method: "POST", body: JSON.stringify({ items }) }),
  meetingReflow: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/reflow`),
  meetingReflowCommit: (code, mid, rows) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/reflow/commit`,
    { method: "POST", body: JSON.stringify({ rows }) }),
  meetingMinutesState: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/minutes`),
  meetingPreview: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/preview`),
  // 六期 A167：已开的会只读，纪要只能追加更正（可挂在某一确认项上）
  correctMeeting: (code, mid, text, itemId = null) => request(
    `/api/projects/${encodeURIComponent(code)}/meetings/${mid}/corrections`,
    { method: "POST", body: JSON.stringify({ text, item_id: itemId }) }),
  // 六期 A130：会后离线确认表（已确认会议里仍待定的项）——下载 Excel、导入客户回填（只给建议不落库）、逐项应用
  meetingOffline: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/offline`),
  // 六期 A107 交给客户的资料清单 / 问卷 Excel（#1204 接前端）
  clientMaterialsXlsx: (code) => download(`/api/projects/${encodeURIComponent(code)}/survey/materials/client.xlsx`),
  // 六期 issue 1687：导出项目全景（xlsx 带隐藏编号，经统一导入回来）；观察要点抽屉（按场次列完整要点与知识条目）
  factsXlsx: (code) => download(`/api/projects/${encodeURIComponent(code)}/facts/export.xlsx`),
  // issue 2478：交付管理页头导出交付件总表 / 客户会议表（xlsx，导出即自动登记，审计哈希与件型）
  docsTableExport: (code) => download(`/api/projects/${encodeURIComponent(code)}/docs/export`, { method: "POST" }),
  meetingsTableExport: (code) => download(`/api/projects/${encodeURIComponent(code)}/client-meetings/export`, { method: "POST" }),
  observeGuide: (code, role = "") =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/onsite/observe-guide${role ? `?role=${encodeURIComponent(role)}` : ""}`),
  clientQuestionnaireXlsx: (code, pack) => download(`/api/projects/${encodeURIComponent(code)}/survey/packs/${encodeURIComponent(pack)}/client.xlsx`),
  meetingOfflineExcel: (code, mid) => download(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/offline.xlsx`),
  meetingOfflineImport: (code, mid, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/offline/import`, { method: "POST", body: fd });
  },
  meetingOfflineApply: (code, mid, decisions) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/offline/apply`,
    { method: "POST", body: JSON.stringify({ decisions }) }),
  // 六期 #1232 第三批（收口 #1204 A109/C11）：现场 › 访谈记录 在线记录本场——提纲、记录锁（取锁兼心跳）、打码检查、结束本场
  onsiteView: (code, role) => request(`/api/projects/${encodeURIComponent(code)}/survey/onsite?role=${encodeURIComponent(role)}`),
  onsiteLock: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/survey/onsite/lock`, { method: "POST", body: JSON.stringify(body) }),
  onsiteUnlock: (code, role, day) => request(`/api/projects/${encodeURIComponent(code)}/survey/onsite/lock?role=${encodeURIComponent(role)}&day=${encodeURIComponent(day)}`, { method: "DELETE" }),
  onsiteMask: (code, text) => request(`/api/projects/${encodeURIComponent(code)}/survey/onsite/mask`, { method: "POST", body: JSON.stringify({ text }) }),
  onsiteFinish: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/survey/onsite/finish`, { method: "POST", body: JSON.stringify(body) }),
  // 六期 v3.5 5.15（issue 1587）：现场调研三条——场次两段、速记挂点、收尾、收工确认、取证矩阵、今日进度摘要（后端 /research，#1585）
  research: {
    sessions: (code) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions`),
    // issue 1769（总成附录 F.12 第 3 条）：从旧纪要整理要点（一次性，只在调研段）
    legacyPoints: (code, ev) => request(`/api/projects/${encodeURIComponent(code)}/research/legacy/${encodeURIComponent(ev)}/points`, { method: "POST", body: "{}" }),
    session: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}`),
    step: (code, mid, step) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/${step}`, { method: "POST", body: "{}" }),
    note: (code, mid, body) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/notes`, { method: "POST", body: JSON.stringify(body) }),
    anchor: (code, mid, iid, checkpoint, rev) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/items/${iid}/checkpoint`,
      { method: "POST", body: JSON.stringify({ checkpoint, rev }) }),
    mark: (code, mid, body) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/marks`, { method: "POST", body: JSON.stringify(body) }),
    offlineXlsx: (code, mid) => download(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/offline.xlsx`),   // issue 1789
    sessionPack: (code, mid) => download(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/pack`),   // issue 2526 场次离线包
    writtenXlsx: (code) => download(`/api/projects/${encodeURIComponent(code)}/research/asks/written.xlsx`),   // #1846 书面追问表
    wrapView: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/wrap`),
    wrap: (code, mid, body) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/wrap`, { method: "POST", body: JSON.stringify(body) }),
    points: (code, session, status = "draft") => request(`/api/projects/${encodeURIComponent(code)}/research/points?status=${encodeURIComponent(status)}${session ? `&session=${session}` : ""}`),
    point: (code, pid, body) => request(`/api/projects/${encodeURIComponent(code)}/research/points/${pid}`, { method: "POST", body: JSON.stringify(body) }),
    confirmAll: (code, session) => request(`/api/projects/${encodeURIComponent(code)}/research/points/confirm-all`, { method: "POST", body: JSON.stringify({ session: session || null }) }),
    matrix: (code) => request(`/api/projects/${encodeURIComponent(code)}/research/matrix`),
    cell: (code, checkpoint, source) => request(`/api/projects/${encodeURIComponent(code)}/research/matrix/cell?checkpoint=${encodeURIComponent(checkpoint)}&source=${encodeURIComponent(source)}`),
    setCell: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/research/matrix/cell`, { method: "POST", body: JSON.stringify(body) }),
    asks: (code) => request(`/api/projects/${encodeURIComponent(code)}/research/asks`),
    setCoverage: (code, value) => request(`/api/projects/${encodeURIComponent(code)}/research/coverage-threshold`, { method: "POST", body: JSON.stringify({ value }) }),   // AC-p59-onsite-ov-05：只给项目经理
    // issue 1687：已闭合追问（闭合 + 放弃）、转交其他部门
    asksDone: (code) => request(`/api/projects/${encodeURIComponent(code)}/research/asks?status=done`),
    askTransfer: (code, id, dept, note) =>
      request(`/api/projects/${encodeURIComponent(code)}/research/asks/${id}/transfer`, { method: "POST", body: JSON.stringify({ dept, note }) }),
    daily: (code) => request(`/api/projects/${encodeURIComponent(code)}/research/daily`),
  },
  // 六期 工序 v2 E4（issue 1505）：现场调研 › 回收与汇总——四环、到货曲线、回收完成关口、三类汇总（后端 /collect，PR 1643）
  collect: {
    summary: (code) => request(`/api/projects/${encodeURIComponent(code)}/collect/summary`),
    digests: (code) => request(`/api/projects/${encodeURIComponent(code)}/collect/digests`),
    release: (code) => request(`/api/projects/${encodeURIComponent(code)}/collect/release`, { method: "POST" }),   // issue 1816：放行（回收完成），只给项目经理
  },
  confirmMeeting: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/meetings/${mid}/confirm`,
    { method: "POST", body: "{}" }),
  // #1146：中期汇报回流（A113，发现逐条 接受 / 补证 / 改措辞）、方案评审回流（A117，评审意见逐条处理）各走自己的接口
  midtermReturn: (code) => request(`/api/projects/${encodeURIComponent(code)}/d4/midterm-return`),
  openMidtermReturn: (code) => request(`/api/projects/${encodeURIComponent(code)}/d4/midterm-return`, { method: "POST", body: "{}" }),
  markMidterm: (code, iid, result, value = "") => request(`/api/projects/${encodeURIComponent(code)}/d4/midterm-return/items/${iid}`,
    { method: "POST", body: JSON.stringify({ result, value }) }),
  midtermPreview: (code) => request(`/api/projects/${encodeURIComponent(code)}/d4/midterm-return/preview`),
  confirmMidterm: (code) => request(`/api/projects/${encodeURIComponent(code)}/d4/midterm-return/confirm`, { method: "POST", body: "{}" }),
  midtermPpt: (code, version = "mgmt") => download(`/api/projects/${encodeURIComponent(code)}/d4/midterm.pptx?version=${version}`),   // issue 1361：管理层版 / 部门版
  reviewReturn: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-return`),
  openReviewReturn: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-return`, { method: "POST", body: "{}" }),
  addReviewOpinion: (code, text, target) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-return/opinions`,
    { method: "POST", body: JSON.stringify({ text, target }) }),
  markReview: (code, iid, result, value = "") => request(`/api/projects/${encodeURIComponent(code)}/plan/review-return/items/${iid}`,
    { method: "POST", body: JSON.stringify({ result, value }) }),
  reviewPreview: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-return/preview`),
  confirmReview: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-return/confirm`, { method: "POST", body: "{}" }),
  // 六期 A102：启动包会前版（四件、请您确认 A～G、右栏、签字后一键导出）
  kickoffPack: (code) => request(`/api/projects/${encodeURIComponent(code)}/kickoff-pack`),
  kickoffPackWhere: (code, key, where) => request(`/api/projects/${encodeURIComponent(code)}/kickoff-pack/where/${encodeURIComponent(key)}`,
    { method: "POST", body: JSON.stringify({ where }) }),   // issue 1342：会前改会上 / 会后
  kickoffPackExport: (code) => download(`/api/projects/${encodeURIComponent(code)}/kickoff-pack/export`),
  kickoffPackFile: (code, item) => download(`/api/projects/${encodeURIComponent(code)}/kickoff-pack/${encodeURIComponent(item)}`),
  // 五期 A73 需求页后端：变更单（项目经理 confirm / agreement_signed / reject）、决定记录、修订指令四路
  changeOrders: (code) => request(`/api/projects/${encodeURIComponent(code)}/change-orders`),
  decideChangeOrder: (code, id, decision, comment = "", extra = {}) =>
    request(`/api/projects/${encodeURIComponent(code)}/change-orders/${id}/decide`, { method: "POST", body: JSON.stringify({ decision, comment, ...extra }) }),
  // issue 1688：未关的变更补影响说明（工期天数、交付件增减）
  updateChangeImpact: (code, id, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/change-orders/${id}/impact`, { method: "POST", body: JSON.stringify(body) }),
  // 六期 A125 变更登记册：任意页“记为变更”（kind scope/extra/deliverable/days/time/staff）；正式变更出变更单 Word
  registerChange: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/change-orders`, { method: "POST", body: JSON.stringify(body) }),
  changeImpact: (code, id) => request(`/api/projects/${encodeURIComponent(code)}/changes/${id}/impact`),
  exportChangeOrder: (code, id) => download(`/api/projects/${encodeURIComponent(code)}/change-orders/${id}/export.docx`),
  revisionInstructions: (code) => request(`/api/projects/${encodeURIComponent(code)}/revision-instructions`),
  approveEarlyStart: (code) => request(`/api/projects/${encodeURIComponent(code)}/early-start/approve`, { method: "POST" }),
  earlyStarts: () => request("/api/early-starts"),
  project: (code) => request(`/api/projects/${encodeURIComponent(code)}`),
  assessment: (code) => request(`/api/projects/${encodeURIComponent(code)}/assessment`),
  cockpit: prefetchCockpit,   // issue 1462：驾驶舱首屏聚合，只预取进共用表，不返回数据
  // 六期 A197（#1441）：项目与对象动态时间线；deliverable 给编号只出该交付件的，before 取上一页 next_before
  timeline: (code, { deliverable = "", before = null, limit = 30 } = {}) => {
    const q = new URLSearchParams({ limit: String(limit), ...(deliverable ? { deliverable } : {}), ...(before ? { before: String(before) } : {}) });
    return request(`/api/projects/${encodeURIComponent(code)}/timeline?${q}`);
  },
  // 六期 issue 1498：各工序子项 5 态、需更新、截止日、还缺什么、待我处理数（页头状态行与左栏灯同源）
  nodeStates: (code) => request(`/api/projects/${encodeURIComponent(code)}/node-states`),
  panorama: (code, runs = false) =>   // 四期 A25① 全景；A29 runs = 多出“Agent 运行”一行
    request(`/api/projects/${encodeURIComponent(code)}/panorama${runs ? "?runs=1" : ""}`),
  // 处理确认卡：选一个选项（choice）或写意见（resolution），或两者都有
  resolve: (id, { choice = "", resolution = "" }) =>
    request(`/api/confirmations/${id}/resolve`, { method: "POST", body: JSON.stringify({ choice, resolution }) }),
  projectConfirmations: (code, status = "open") =>
    request(`/api/projects/${encodeURIComponent(code)}/confirmations?status=${status}`),
  // 项目证据（D 资料 / I 访谈 / O 现场观察）
  evidences: (code) => request(`/api/projects/${encodeURIComponent(code)}/evidences`),
  evidence: (code, ev) => request(`/api/projects/${encodeURIComponent(code)}/evidences/${encodeURIComponent(ev)}`),
  // 证据改名、删除：录入人或项目经理；删除后编号保留、内容清空，不可撤销
  renameEvidence: (code, ev, title) =>
    request(`/api/projects/${encodeURIComponent(code)}/evidences/${encodeURIComponent(ev)}`,
      { method: "PATCH", body: JSON.stringify({ title }) }),
  // misfiled：客户误交（#1237 第 7 条），删除后登记“24 小时内告知客户”
  deleteEvidence: (code, ev, misfiled = false) =>
    request(`/api/projects/${encodeURIComponent(code)}/evidences/${encodeURIComponent(ev)}${misfiled ? "?misfiled=true" : ""}`,
      { method: "DELETE" }),
  // 仅现场使用（M4 ③）：项目经理凭客户书面通知标注，平台删除原件和解析结果，不可撤销
  markLocalOnly: (code, ev, request_ref) =>
    request(`/api/projects/${encodeURIComponent(code)}/evidences/${encodeURIComponent(ev)}/local-only`,
      { method: "POST", body: JSON.stringify({ request_ref }) }),
  extractNote: (code, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/notes/extract`, { method: "POST", body: fd });
  },
  uploadDocument: (code, file, title = "", onProgress) => {
    const fd = new FormData();
    fd.append("file", file);
    if (title) fd.append("title", title);
    return uploadForm(`/api/projects/${encodeURIComponent(code)}/documents`, fd, onProgress);
  },
  addNote: (code, note) =>
    request(`/api/projects/${encodeURIComponent(code)}/notes`, { method: "POST", body: JSON.stringify(note) }),
  // 交付链单次运行详情
  run: (code, id) => request(`/api/projects/${encodeURIComponent(code)}/runs/${id}`),
  // #1234 K2 ②：卡住任务卡里停止这次运行
  cancelRun: (code, id) => request(`/api/projects/${encodeURIComponent(code)}/runs/${id}/cancel`, { method: "POST" }),
  regenerateFacts: (code) => request(`/api/projects/${encodeURIComponent(code)}/runs/facts`, { method: "POST" }),   // issue 2301：重新生成 D3
  agents: () => request("/api/agents"),
  conversations: (code) => request(`/api/projects/${encodeURIComponent(code)}/conversations`),
  // 五期 A63：不选 Agent，只带当前页，平台路由
  createConversation: (code, page) =>
    request(`/api/projects/${encodeURIComponent(code)}/conversations`, { method: "POST", body: JSON.stringify(page ? { page } : {}) }),
  decideLanding: (id, lid, decision, summary) =>
    request(`/api/conversations/${id}/landings/${lid}`, { method: "POST", body: JSON.stringify(summary ? { decision, summary } : { decision }) }),
  kbAsk: (question, history = []) => request("/api/kb/ask", { method: "POST", body: JSON.stringify({ question, history }) }),
  conversation: (id) => request(`/api/conversations/${id}`),
  audit: (params) => request(`/api/audit?${new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== "" && v != null))}`),
  // 六期 A152：类别 / 结果 / 中文名、按筛选导出 CSV、最近自动校验与失败红条、备份链头
  auditMeta: () => request("/api/audit/meta"),
  auditTrend: () => request("/api/audit/trend"),
  auditCount: (params) => request(`/api/audit/count?${new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== "" && v != null))}`),   // 六期 #2448 事件表“共 N 条”
  auditExport: (params) => download(`/api/audit/export?${new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== "" && v != null))}`),
  auditStatus: () => request("/api/audit/status"),
  auditHeads: () => request("/api/audit/heads"),
  // 六期 C3 个人设置：通知方式、每日汇总、默认首页（只影响自己），返回新的 me
  savePrefs: (prefs) => request("/api/auth/prefs", { method: "PUT", body: JSON.stringify(prefs) }),
  myProxy: () => request("/api/me/proxy"),   // 总成附录 F.7 代理期（issue 1767/1768）：本人代理期与可选代理人（同项目成员）
  saveProxy: (body) => request("/api/me/proxy", { method: "PUT", body: JSON.stringify(body) }),
  clearProxy: () => request("/api/me/proxy", { method: "DELETE" }),
  changePassword: (old_password, new_password) =>
    request("/api/auth/password", { method: "POST", body: JSON.stringify({ old_password, new_password }) }),
  // 六期 A167：项目主数据按字段可改矩阵；立项后只读的字段后端 409，只能经变更登记改
  fieldMatrix: (code) => request(`/api/projects/${encodeURIComponent(code)}/field-matrix`),
  patchProject: (code, changes) =>
    request(`/api/projects/${encodeURIComponent(code)}`, { method: "PATCH", body: JSON.stringify(changes) }),
  // #1363：交付设置“客户会议”表、团队转交（交接摘要 Agent 草稿 → 项目经理可改 → 确认转交）
  clientMeetings: (code) => request(`/api/projects/${encodeURIComponent(code)}/client-meetings`),
  addClientMeeting: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/client-meetings`, { method: "POST", body: JSON.stringify(body) }),
  changeClientMeeting: (code, name, body) => request(`/api/projects/${encodeURIComponent(code)}/client-meetings/${encodeURIComponent(name)}`,
    { method: "POST", body: JSON.stringify(body) }),
  handovers: (code) => request(`/api/projects/${encodeURIComponent(code)}/handovers`),
  draftHandover: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/handovers`, { method: "POST", body: JSON.stringify(body) }),
  confirmHandover: (code, id, summary) => request(`/api/projects/${encodeURIComponent(code)}/handovers/${id}/confirm`,
    { method: "POST", body: JSON.stringify({ summary }) }),
  // #1237 G2：客户要求与安全事件台账、改严格保护、访问记录摘要导出（只计数，不含原文）
  clientRequests: (code) => request(`/api/projects/${encodeURIComponent(code)}/client-requests`),
  addClientRequest: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/client-requests`, { method: "POST", body: JSON.stringify(body) }),
  doneClientRequest: (code, id, done_ref) => request(`/api/projects/${encodeURIComponent(code)}/client-requests/${id}/done`,
    { method: "POST", body: JSON.stringify({ done_ref }) }),
  toStrict: (code, ref) =>
    request(`/api/projects/${encodeURIComponent(code)}/tier`, { method: "POST", body: JSON.stringify({ tier: "strict", ref }) }),
  accessSummaryCsv: (code) => download(`/api/projects/${encodeURIComponent(code)}/access-summary?format=csv`),
  // 六期 A167：客户关键人；签回过的人不删不改名只标离任 / 换人，授权书签字人姓名只经变更登记改
  keyPersons: (code) => request(`/api/projects/${encodeURIComponent(code)}/key-persons`),
  addKeyPerson: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/key-persons`, { method: "POST", body: JSON.stringify(body) }),
  editKeyPerson: (code, id, changes) =>
    request(`/api/projects/${encodeURIComponent(code)}/key-persons/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
  deleteKeyPerson: (code, id) =>
    request(`/api/projects/${encodeURIComponent(code)}/key-persons/${id}`, { method: "DELETE" }),
  leaveKeyPerson: (code, id, replacement = null) => request(`/api/projects/${encodeURIComponent(code)}/key-persons/${id}/leave`,
    { method: "POST", body: JSON.stringify(replacement ? { replacement } : {}) }),
  // 项目成员（项目经理可调整）与用户目录
  members: (code) => request(`/api/projects/${encodeURIComponent(code)}/members`),
  team: (code) => request(`/api/projects/${encodeURIComponent(code)}/team`),   // issue 1531：成员时间线与每人作业汇总
  putMember: (code, username, project_role) =>
    request(`/api/projects/${encodeURIComponent(code)}/members/${encodeURIComponent(username)}`,
      { method: "PUT", body: JSON.stringify({ project_role }) }),
  removeMember: (code, username) =>
    request(`/api/projects/${encodeURIComponent(code)}/members/${encodeURIComponent(username)}`, { method: "DELETE" }),
  // 验收与保留期（M4 ①）：项目经理登记验收日和保留月数
  setAcceptance: (code, accepted_on, retention_months, reason = "") =>
    request(`/api/projects/${encodeURIComponent(code)}/acceptance`,
      { method: "POST", body: JSON.stringify({ accepted_on, retention_months, reason }) }),
  // 严格保护客户同意与摘要卡（M4 ④）
  consents: (code) => request(`/api/projects/${encodeURIComponent(code)}/consents`),
  recordConsent: (code, doc_ref, signed_on) =>
    request(`/api/projects/${encodeURIComponent(code)}/consents`, { method: "POST", body: JSON.stringify({ doc_ref, signed_on }) }),
  revokeConsent: (code, id, revoke_ref, received_on) =>
    request(`/api/projects/${encodeURIComponent(code)}/consents/${id}/revoke`,
      { method: "POST", body: JSON.stringify({ revoke_ref, received_on }) }),
  summaryCards: (code) => request(`/api/projects/${encodeURIComponent(code)}/summary-cards`),
  cardTemplate: (code) => request(`/api/projects/${encodeURIComponent(code)}/summary-cards/template`),
  // 六期 #1237 G2 第 6 条：sign_ref 为客户签字单编号（整批必填）
  uploadCards: (code, cards, sign_ref) =>
    request(`/api/projects/${encodeURIComponent(code)}/summary-cards`, { method: "POST", body: JSON.stringify({ sign_ref, cards }) }),
  // 四期 E2：调研助手（调研包、回传、事实确认单）
  surveyPacks: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/packs`),
  surveyResults: (code, pack, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/packs/${encodeURIComponent(pack)}/results`, { method: "POST", body: JSON.stringify(body) }),
  surveyFacts: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/facts`),
  // 六期 A241：调研准备 › 问卷页签（页内增删改与增量补发）
  surveyQ: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/q`),
  surveyQEdit: (code, id, body) => request(`/api/projects/${encodeURIComponent(code)}/survey/q/items/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  surveyQOrder: (code, dept, ids) => request(`/api/projects/${encodeURIComponent(code)}/survey/q/order`, { method: "POST", body: JSON.stringify({ dept, ids }) }),
  surveyQBank: (code, dept) => request(`/api/projects/${encodeURIComponent(code)}/survey/q/bank?dept=${encodeURIComponent(dept)}`),
  surveyQAdd: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/survey/q/items`, { method: "POST", body: JSON.stringify(body) }),
  surveyQConfirm: (code, id, accept) => request(`/api/projects/${encodeURIComponent(code)}/survey/q/items/${id}/confirm`, { method: "POST", body: JSON.stringify({ accept }) }),
  surveyQImpact: (code, id) => request(`/api/projects/${encodeURIComponent(code)}/survey/q/items/${id}/impact`),
  surveyQRemove: (code, id, body) => request(`/api/projects/${encodeURIComponent(code)}/survey/q/items/${id}/remove`, { method: "POST", body: JSON.stringify(body) }),
  surveyQIssue: (code, dept, kind) => download(`/api/projects/${encodeURIComponent(code)}/survey/q/issue.xlsx?dept=${encodeURIComponent(dept)}&kind=${kind}`),
  midBasis: (code) => request(`/api/projects/${encodeURIComponent(code)}/mid-basis`),   // 六期 A243 中期材料右栏“依据”
  surveyAgenda: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/agenda`),   // 四期 E3③ 现场议程
  prepMap: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/prep/map`),   // 六期 E5 信息源地图
  prepMapNa: (code, control, reason) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/prep/map/na`, { method: "POST", body: JSON.stringify({ control, reason }) }),
  prepMapNaUndo: (code, control) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/prep/map/na/restore`, { method: "POST", body: JSON.stringify({ control }) }),
  // issue 1687：人改主责 / 印证格、逐格恢复、一键恢复 Agent 版本
  prepMapCell: (code, control, dept, role) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/prep/map/cell`, { method: "POST", body: JSON.stringify({ control, dept, role }) }),
  prepMapCellRestore: (code, control, dept) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/prep/map/cell/restore`, { method: "POST", body: JSON.stringify({ control, dept }) }),
  prepMapReset: (code) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/prep/map/reset`, { method: "POST", body: "{}" }),
  // 六期 A106：访谈提纲与日程（自动排 → 保存 → 发客户接口人确认 → 登记确认回填主计划 → Word）
  interviewOutline: (code, extra = []) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan${extra.length ? "?" + extra.map((e) => `extra=${encodeURIComponent(e)}`).join("&") : ""}`),
  interviewInputs: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/inputs`),
  interviewSchedule: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/schedule`, { method: "POST", body: JSON.stringify(body) }),
  interviewSaved: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/saved`),
  interviewSave: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/saved`, { method: "PUT", body: JSON.stringify(body) }),
  interviewSend: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/saved/send`, { method: "POST" }),
  interviewConfirm: (code, sessions) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/saved/confirm`, { method: "POST", body: JSON.stringify({ sessions }) }),
  interviewPlanEntries: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/plan-entries`),
  interviewExport: (code) => download(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/export`),
  // issue 1825（总成 5.13.2）：下载给客户确认的日程（docx / xlsx，只含时间、部门、议题、参与角色），后端自动外发登记
  interviewDownload: (code, fmt = "docx") =>
    download(`/api/projects/${encodeURIComponent(code)}/survey/interview-plan/saved/download?fmt=${encodeURIComponent(fmt)}`),
  // 六期 D10：对客文件统一工作台——外发登记、导入离线修改 / 客户批注（只出对照，不落库）、验收单与数据处置确认书导出
  // issue 1229：交付管理 › 交付件 › 资料台账（六期 A108 资料清单台账，只读）
  materials: (code) => request(`/api/projects/${encodeURIComponent(code)}/materials`),
  // 六期 #1232（收口 #1204 A108）：回收 › 资料 导入回收（多份拖入）、排催收函、审过发接口人（平台不外发）
  materialsIntake: (code, files) => {
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    return request(`/api/projects/${encodeURIComponent(code)}/materials/intake`, { method: "POST", body: fd });
  },
  markMaterial: (code, item, body) => request(`/api/projects/${encodeURIComponent(code)}/materials/${encodeURIComponent(item)}`,
    { method: "PUT", body: JSON.stringify(body) }),
  setMaterialDue: (code, item, due_on) => request(`/api/projects/${encodeURIComponent(code)}/materials/${encodeURIComponent(item)}/due`,
    { method: "PUT", body: JSON.stringify({ due_on }) }),
  // issue 1345：不属于资料清单的资料标“不入库”（可撤销，不删）
  excludeMaterial: (code, ev) => request(`/api/projects/${encodeURIComponent(code)}/materials/unlinked/${encodeURIComponent(ev)}/exclude`, { method: "POST" }),
  includeMaterial: (code, ev) => request(`/api/projects/${encodeURIComponent(code)}/materials/unlinked/${encodeURIComponent(ev)}/exclude`, { method: "DELETE" }),
  chaseMaterials: (code) => request(`/api/projects/${encodeURIComponent(code)}/materials/chase`, { method: "POST" }),
  nudgeMaterial: (code, item, channel) => request(`/api/projects/${encodeURIComponent(code)}/materials/${encodeURIComponent(item)}/nudge`,
    { method: "POST", body: JSON.stringify({ channel }) }),   // issue 1816：台账行催办，返回通知文本，记已催日期
  sendMaterialChase: (code, id, body) => request(`/api/projects/${encodeURIComponent(code)}/materials/chases/${id}/send`,
    { method: "POST", body: JSON.stringify(body ? { body } : {}) }),
  clientFiles: (code) => request(`/api/projects/${encodeURIComponent(code)}/client-files`),
  clientFileImport: (code, kind, file, { ref = "", base = "" } = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    if (ref) fd.append("ref", String(ref));
    if (base) fd.append("base", base);
    return request(`/api/projects/${encodeURIComponent(code)}/client-files/${kind}/import`, { method: "POST", body: fd });
  },
  acceptanceCheck: (code) => request(`/api/projects/${encodeURIComponent(code)}/acceptance-check`),   // issue 2035：合同验收条款逐条对照（已有接口）
  acceptanceExport: (code) => download(`/api/projects/${encodeURIComponent(code)}/acceptance-check/export`),
  disposalExport: (code) => download(`/api/projects/${encodeURIComponent(code)}/disposal/export`),
  disposal: (code) => request(`/api/projects/${encodeURIComponent(code)}/disposal`),   // issue 1334 处置清单（类别、数量、处置方式）
  disposalConfirm: (code, project_code) =>   // 项目经理确认处置清单（勾选确认删除 + 输代号）
    request(`/api/projects/${encodeURIComponent(code)}/disposal/confirm`, { method: "POST", body: JSON.stringify({ delete_confirmed: true, project_code }) }),
  d2State: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/d2`),   // 五期 A58 D2 调研包页
  d2Pack: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/d2/pack`),   // 五期 A59 调研助手只用已发布 D2
  putD2Basis: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/d2/basis`, { method: "PUT", body: JSON.stringify(body) }),
  confirmSurveyFact: (code, id, confirmed_role) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/facts/${id}/confirm`, { method: "POST", body: JSON.stringify({ confirmed_role }) }),
  needEvidence: (code, id) =>   // 五期 A60 D3 页：事实标待补证
    request(`/api/projects/${encodeURIComponent(code)}/survey/facts/${id}/need-evidence`, { method: "POST" }),
  // 六期 #1186 事实清单工作台：改事实（回写并重算报告受影响段落）、D3 客户确认版导出 / 导入 / 逐条处理
  reviseSurveyFact: (code, id, value, confirmed_role) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/facts/${id}/revise`, { method: "POST", body: JSON.stringify({ value, confirmed_role }) }),
  d3Confirm: (code) => request(`/api/projects/${encodeURIComponent(code)}/d3/client-confirm`),
  d3ConfirmExport: (code) => download(`/api/projects/${encodeURIComponent(code)}/d3/client-confirm/export.xlsx`),
  d3ConfirmImport: (code, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/d3/client-confirm/import`, { method: "POST", body: fd });
  },
  d3ConfirmResolve: (code, iid, action, value = "") =>
    request(`/api/projects/${encodeURIComponent(code)}/d3/client-confirm/items/${iid}`, { method: "POST", body: JSON.stringify({ action, value }) }),
  surveySpotChecks: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/spot-checks`),
  spotCheck: (code, id, passed) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/facts/${id}/spot-check`, { method: "POST", body: JSON.stringify({ passed }) }),
  // 四期 E3②：客户自评包（生成返回口令只这一次；答卷在浏览器本机解密后导入，口令不上传）
  selfevalPacks: (code) => request(`/api/projects/${encodeURIComponent(code)}/survey/selfeval`),
  createSelfeval: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/selfeval`, { method: "POST", body: JSON.stringify(body) }),
  selfevalSent: (code, s) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/selfeval/${encodeURIComponent(s)}/sent`, { method: "POST" }),
  selfevalDispatch: (code, s) => download(`/api/projects/${encodeURIComponent(code)}/survey/selfeval/${encodeURIComponent(s)}/dispatch`, { method: "POST" }),
  selfevalDispatchAll: (code) => download(`/api/projects/${encodeURIComponent(code)}/survey/selfeval/dispatch-all`, { method: "POST" }),
  selfevalTemplate: (code, s) => download(`/api/projects/${encodeURIComponent(code)}/survey/selfeval/${encodeURIComponent(s)}/template.xlsx`),
  selfevalImport: (code, s, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/selfeval/${encodeURIComponent(s)}/import`, { method: "POST", body: JSON.stringify(body) }),
  selfevalImportXlsx: (code, s, file, confirm = false) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("confirm", confirm ? "true" : "false");
    return request(`/api/projects/${encodeURIComponent(code)}/survey/selfeval/${encodeURIComponent(s)}/import-xlsx`, { method: "POST", body: fd });
  },
  selfevalUndo: (code, s) =>
    request(`/api/projects/${encodeURIComponent(code)}/survey/selfeval/${encodeURIComponent(s)}/import`, { method: "DELETE" }),
  withdrawCard: (code, card) =>
    request(`/api/projects/${encodeURIComponent(code)}/summary-cards/${encodeURIComponent(card)}/withdraw`, { method: "POST" }),
  // 项目资料删除（M4 ②）：项目经理发起提前删除、标记客户不同意回流；业务负责人确认
  closeout: (code) => request(`/api/projects/${encodeURIComponent(code)}/closeout`),
  // 五期 A79：结项逐条对照合同验收标准（项目经理勾选）
  revisit: (code, body) =>   // #1230 客户回访固定 5 题
    request(`/api/projects/${encodeURIComponent(code)}/closeout/revisit`, { method: "POST", body: JSON.stringify(body) }),
  tickAcceptance: (code, item, checked) =>
    request(`/api/projects/${encodeURIComponent(code)}/closeout/acceptance`, { method: "POST", body: JSON.stringify({ item, checked }) }),
  terminateProject: (code, reason, kind = "terminate") =>   // 四期 A42：kind = terminate 终止 / early_close 提前结项
    request(`/api/projects/${encodeURIComponent(code)}/terminate`, { method: "POST", body: JSON.stringify({ reason, kind }) }),
  // 四期 A42：暂停 / 恢复（项目经理）、客户签字凭证（只记状态与哈希，文件不保存）
  pauseProject: (code, reason) =>
    request(`/api/projects/${encodeURIComponent(code)}/pause`, { method: "POST", body: JSON.stringify({ reason }) }),
  resumeProject: (code) => request(`/api/projects/${encodeURIComponent(code)}/resume`, { method: "POST" }),
  // 六期 A168：公司模板审批（规则与阈值 › 公司模板）与客户模板（设置 › 对外格式）
  companyTemplates: () => request("/api/settings/templates"),
  // 六期 A218（#1511）：产品模板包（SOC、IRE v1），只读预览
  templatePacks: () => request("/api/settings/template-packs"),
  templatePack: (product) => request(`/api/settings/template-packs/${encodeURIComponent(product)}`),
  templatePackFile: (product, key) =>
    request(`/api/settings/template-packs/${encodeURIComponent(product)}/files/${encodeURIComponent(key)}`),
  uploadCompanyTemplate: (file, note) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("note", note);
    return request("/api/settings/templates", { method: "POST", body: fd });
  },
  companyTemplateTrial: (id) => download(`/api/settings/templates/${id}/trial`),
  companyTemplateCompare: (id) => request(`/api/settings/templates/${id}/compare`),
  // 六期 A209：新版候选、知识管理员审、知识专家认可版式变更
  companyTemplateCandidates: () => request("/api/settings/templates/candidates"),
  companyTemplateKinds: () => request("/api/settings/templates/kinds"),   // 六期 A214 模板库五类文本模板
  reviewCompanyTemplate: (id, approve, reason = "") =>
    request(`/api/settings/templates/${id}/review`, { method: "POST", body: JSON.stringify({ approve, reason }) }),
  expertAckCompanyTemplate: (id) => request(`/api/settings/templates/${id}/expert-ack`, { method: "POST" }),
  approveCompanyTemplate: (id) => request(`/api/settings/templates/${id}/approve`, { method: "POST" }),
  rejectCompanyTemplate: (id, reason) =>
    request(`/api/settings/templates/${id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }),
  clientTemplate: (code) => request(`/api/projects/${encodeURIComponent(code)}/client-template`),
  uploadClientTemplate: (code, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/client-template`, { method: "POST", body: fd });
  },
  deleteClientTemplate: (code) => request(`/api/projects/${encodeURIComponent(code)}/client-template`, { method: "DELETE" }),
  templateUpdates: (code) => request(`/api/projects/${encodeURIComponent(code)}/templates/updates`),   // A213 有新版角标
  rebaseTemplate: (code, dcode = "") => request(`/api/projects/${encodeURIComponent(code)}/templates/rebase`, { method: "POST", body: JSON.stringify({ code: dcode }) }),
  saveClientFormat: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/client-template/format`, { method: "PUT", body: JSON.stringify(body) }),   // issue 1372 / 1373：交付语言、联合署名、术语映射
  addSignProof: (code, kind, signedOn, pages, file) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("kind", kind);
    fd.append("signed_on", signedOn);
    fd.append("pages", String(pages || 0));
    return request(`/api/projects/${encodeURIComponent(code)}/sign-proofs`, { method: "POST", body: fd });
  },
  // 结项复盘（四期 A38）：预览去标识结果 → 提交知识中心；或“本项目无可沉淀”写理由
  retroPreview: (code) => request(`/api/projects/${encodeURIComponent(code)}/retro/preview`, { method: "POST" }),
  retroSubmit: (code, items, note = "") =>
    request(`/api/projects/${encodeURIComponent(code)}/retro/submit`, { method: "POST", body: JSON.stringify({ items, note }) }),
  // issue 1339：复盘 ② 三问 + 团队补充、⑤ 后续机会、归档包（后端 app/api/retro.py）
  retroAnswers: (code) => request(`/api/projects/${encodeURIComponent(code)}/retro/answers`),
  saveRetroAnswers: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/retro/answers`, { method: "PUT", body: JSON.stringify(body) }),
  saveRetroTeam: (code, text) =>
    request(`/api/projects/${encodeURIComponent(code)}/retro/team`, { method: "PUT", body: JSON.stringify({ text }) }),
  opportunities: (code) => request(`/api/projects/${encodeURIComponent(code)}/closeout/opportunities`),
  addOpportunity: (code, name, scale) =>
    request(`/api/projects/${encodeURIComponent(code)}/closeout/opportunities`, { method: "POST", body: JSON.stringify({ name, scale }) }),
  handOverOpportunity: (code, id) =>
    request(`/api/projects/${encodeURIComponent(code)}/closeout/opportunities/${id}/handover`, { method: "POST" }),
  removeOpportunity: (code, id) =>
    request(`/api/projects/${encodeURIComponent(code)}/closeout/opportunities/${id}`, { method: "DELETE" }),
  archiveJobs: (code) => request(`/api/projects/${encodeURIComponent(code)}/closeout/archive`),
  makeArchive: (code) => request(`/api/projects/${encodeURIComponent(code)}/closeout/archive`, { method: "POST" }),
  archiveDownload: (code, jobId) => download(`/api/projects/${encodeURIComponent(code)}/closeout/archive/${jobId}/download`),
  retroSkip: (code, reason) =>
    request(`/api/projects/${encodeURIComponent(code)}/retro/skip`, { method: "POST", body: JSON.stringify({ reason }) }),
  projectDeletions: (code) => request(`/api/projects/${encodeURIComponent(code)}/deletions`),
  requestEarlyDeletion: (code, request_ref, received_on) =>
    request(`/api/projects/${encodeURIComponent(code)}/deletions`,
      { method: "POST", body: JSON.stringify({ request_ref, received_on }) }),
  closingDeletion: (code) => request(`/api/projects/${encodeURIComponent(code)}/deletions/closing`),
  startClosingDeletion: (code, project_code, declared) =>       // 六期 A166 处置节点发起（输代号 + 勾声明）
    request(`/api/projects/${encodeURIComponent(code)}/deletions/closing`,
      { method: "POST", body: JSON.stringify({ project_code, declared }) }),
  setFlowback: (code, allowed) =>
    request(`/api/projects/${encodeURIComponent(code)}/flowback`, { method: "PUT", body: JSON.stringify({ allowed }) }),
  deletions: (status = "open") => request(`/api/deletions?status=${encodeURIComponent(status)}`),
  portfolio: () => request("/api/portfolio"),
  teamLoad: () => request("/api/portfolio/team-load"),   // 六期 #1152 D36
  practice: () => request("/api/practice"),   // 六期 #1251 练习项目
  resetPractice: () => request("/api/practice/reset", { method: "POST", body: "{}" }),
  indicators: (days) => request(`/api/indicators?days=${days}`),
  quarterReview: () => request("/api/indicators/quarter"),   // 六期 A175
  archiveQuarter: () => request("/api/indicators/quarter/archive", { method: "POST", body: "{}" }),
  qualityIncidents: (status = "", level = "") =>
    request(`/api/quality-incidents?status=${encodeURIComponent(status)}&level=${encodeURIComponent(level)}`),
  qualityIncident: (id) => request(`/api/quality-incidents/${id}`),
  addIncidentEvent: (id, body) =>
    request(`/api/quality-incidents/${id}/events`, { method: "POST", body: JSON.stringify(body) }),
  agentMdVersions: (code) => request(`/api/agent-md/${encodeURIComponent(code)}/versions`),
  agentMdUnpin: (code, reason) =>
    request(`/api/agent-md/${encodeURIComponent(code)}/unpin`, { method: "POST", body: JSON.stringify({ reason }) }),
  // #1403：同页共用一次请求；{ brief: true } 只要条目与计数（不带卡内明细），左栏、抽屉、驾驶舱、返回条用
  // issue 1999：我的任务页分页取（brief + offset/limit，计数照旧按全部）
  myTasks: (o) => (o?.limit ? request(`/api/my-tasks?brief=true&offset=${o.offset || 0}&limit=${o.limit}`)
    : o?.brief ? briefMyTasks() : request("/api/my-tasks")),
  myMeetings: () => request("/api/my-tasks/meetings"),  // 六期 A174：本周客户会（跨项目）
  notifications: () => request("/api/notifications"),            // 六期 A198 通知中心：推送给本人的卡与未读数
  readNotifications: (keys) => request("/api/notifications/read", { method: "POST", body: JSON.stringify(keys ? { keys } : {}) }),
  todaySessions: () => request("/api/research/today"),   // 六期 E7：今日场次（驾驶舱、我的任务进调研助手）
  myTasksGroup: () => request("/api/my-tasks/group"),     // 五期 A64③ 全组：知识专家 / 知识管理员
  locateTask: (kind, refId) =>                                   // 六期 F2：不在本人清单里的卡在谁那里
    request(`/api/my-tasks/locate?kind=${encodeURIComponent(kind)}&ref_id=${refId}`),
  benchCards: () => request("/api/expert-bench/cards"),
  benchAnswer: (versionId, body) =>
    request(`/api/expert-bench/cards/${versionId}/answer`, { method: "POST", body: JSON.stringify(body) }),
  benchDeidPreview: (texts) =>
    request("/api/expert-bench/deid-preview", { method: "POST", body: JSON.stringify({ texts }) }),
  // 四期 B44：对照审核、修改后认可、分组成批认可、专家档案
  benchCompare: (versionId) => request(`/api/expert-bench/compare/${versionId}`),
  benchRevise: (versionId, body) =>
    request(`/api/expert-bench/cards/${versionId}/revise`, { method: "POST", body: JSON.stringify(body) }),
  benchGroups: () => request("/api/expert-bench/groups"),
  benchBatchApprove: (body) =>
    request("/api/expert-bench/batch-approve", { method: "POST", body: JSON.stringify(body) }),
  benchProfile: () => request("/api/expert-bench/profile"),
  benchSaveProfile: (body) => request("/api/expert-bench/profile", { method: "PUT", body: JSON.stringify(body) }),
  returnTask: (kind, ref_id, reason) =>
    request("/api/my-tasks/return", { method: "POST", body: JSON.stringify({ kind, ref_id, reason }) }),
  tradeTask: (expert_id, choice) =>       // #791 排不上需取舍：add 加人 / delay 延期 / drop 放弃该章
    request("/api/my-tasks/trade", { method: "POST", body: JSON.stringify({ expert_id, choice }) }),
  deletion: (id) => request(`/api/deletions/${id}`),
  deletionCertificate: (id) => download(`/api/deletions/${id}/certificate`),   // #1170 删除确认书 Word（导出自动登记）
  deletionCertificateExports: (id) => request(`/api/deletions/${id}/certificate/exports`),
  exportDeletions: (project = "") => download(`/api/deletions/export${project ? `?project=${encodeURIComponent(project)}` : ""}`),   // 六期 A151
  auditDeletions: () => request("/api/audit/deletions"),   // 六期 A151 审计员只读
  confirmDeletion: (id, flowback, flowback_refs, project_code = "", declared = false) =>   // A166 终确认再输代号 + 勾声明
    request(`/api/deletions/${id}/confirm`,
      { method: "POST", body: JSON.stringify({ flowback, flowback_refs, project_code, declared }) }),
  cancelDeletion: (id, reason) =>
    request(`/api/deletions/${id}/cancel`, { method: "POST", body: JSON.stringify({ reason }) }),
  lookupUsers: (q) => request(`/api/users/lookup?q=${encodeURIComponent(q)}`),
  // 六期 C2 设置 · 规则与阈值、负责人审批卡（规则改动与运行层敏感项同一种卡）
  settingsRules: () => request("/api/settings/rules"),
  proposeRules: (reason, values) =>
    request("/api/settings/rules", { method: "POST", body: JSON.stringify({ reason, values }) }),
  rollbackRules: (reason, to_version) =>
    request("/api/settings/rules/rollback", { method: "POST", body: JSON.stringify({ reason, to_version }) }),
  setWritableDefault: (reason, combo) =>
    request("/api/settings/rules/writable-default", { method: "POST", body: JSON.stringify({ reason, ...combo }) }),
  // A234（#1534）：全景字段清单提议（产品 × 维度 + 理由），出负责人审批卡
  proposeFieldList: (product, dimension, reason) =>
    request("/api/settings/rules/fieldlist", { method: "POST", body: JSON.stringify({ product, dimension, reason }) }),
  approvals: () => request("/api/settings/approvals"),
  decideApproval: (id, approve) =>
    request(`/api/settings/approvals/${id}/${approve ? "approve" : "reject"}`, { method: "POST" }),
  // 系统管理员：账号与角色
  adminUsers: () => request("/api/admin/users"),
  adminModels: () => request("/api/admin/models"),
  adminJobs: () => request("/api/admin/jobs"),   // #968 平台管理 · 运行状况
  adminAlerts: () => request("/api/admin/alerts"),   // 六期 G12：Prometheus 正在触发的告警
  adminStatusTrend: () => request("/api/admin/status-trend"),   // 六期 A192：运行状况计数与近 7 天小趋势
  adminSelfcheck: () => request("/api/admin/jobs/selfcheck", { method: "POST" }),   // #1152 D39
  adminRetryJob: (id) => request(`/api/admin/jobs/${id}/retry`, { method: "POST" }),
  adminStorage: () => request("/api/admin/storage"),   // #1152 D39 模板文件与备份
  configRegistry: () => request("/api/admin/config-registry"),   // 四期 G3
  evalGate: () => request("/api/admin/config-registry/eval-gate"),   // 五期 F7 回归评测门（#1205 接前端，只读）
  agentGrants: () => request("/api/admin/agent-grants"),   // Agent × 工具授权矩阵（#1205，只读）
  runtimeVersions: () => request("/api/admin/config-registry/runtime/versions"),
  runtimeChange: (reason, values) =>
    request("/api/admin/config-registry/runtime", { method: "POST", body: JSON.stringify({ reason, values }) }),
  runtimeRollback: (reason, to_version) =>
    request("/api/admin/config-registry/runtime/rollback", { method: "POST", body: JSON.stringify({ reason, to_version }) }),
  createUser: (username, display_name, roles) =>
    request("/api/admin/users", { method: "POST", body: JSON.stringify({ username, display_name, roles }) }),
  setRoles: (username, roles) =>
    request(`/api/admin/users/${encodeURIComponent(username)}/roles`, { method: "PUT", body: JSON.stringify({ roles }) }),
  userAction: (username, action) =>   // disable / enable / unlock / reset-password / reset-totp
    request(`/api/admin/users/${encodeURIComponent(username)}/${action}`, { method: "POST" }),
  // ---- 知识服务 ----
  kbMeta: () => request("/api/kb/meta"),
  // 六期 A141 知识全景（替代 kbStats 库存统计、kbUsage 使用统计）：qs 由 kbPanorama.js panoramaQuery 生成
  kbOpsMetrics: () => request("/api/kb/stats"),   // 知识运营 › 运营指标（KbOpsMetrics）复用库存统计接口
  kbPanorama: (qs = "") => request(`/api/kb/panorama?${qs}`),
  kbPanoramaDomain: (key, qs = "") => request(`/api/kb/panorama/domains/${encodeURIComponent(key)}?${qs}`),
  kbPanoramaControl: (cid) => request(`/api/kb/panorama/controls/${encodeURIComponent(cid)}`),
  kbPanoramaFind: (q) => request(`/api/kb/panorama/find?${new URLSearchParams({ q })}`),
  kbProduct: (code) => request(`/api/kb/products/${encodeURIComponent(code)}`),   // 六期 #1751 产品页（总成 6.6）
  kbItemRelations: (docId) => request(`/api/kb/panorama/items/${encodeURIComponent(docId)}/relations`),   // 六期 O9 条目关系
  globalSearch: (q) => request(`/api/search?${new URLSearchParams({ q })}`),   // #1432 交付件、证据、知识条目（只含本人项目）
  kbItem: (docId) => request(`/api/kb/items/${encodeURIComponent(docId)}`),   // #1432 全景条目详情
  // 2036 知识全景条目列表（只读）；#2566 附录 H.2：带 offset/limit 时回 { items, offset, total }，status=active/pending/published/archive_candidate/superseded、layer、q 交服务端
  kbItemList: (q = {}) => request(`/api/kb/items?${new URLSearchParams(q)}`),
  kbBatches: () => request("/api/kb/batches"),
  kbBatchSources: () => request("/api/kb/batches/sources"),
  kbBatchScreen: () => request("/api/kb/batches/screen"),            // #2176：初筛例外小表（总成 6.5）
  kbBatchStart: (body) => request("/api/kb/batches", { method: "POST", body: JSON.stringify(body) }),
  // 六期 A64（含 A98）：健康总览只取 B70 对账结果（docs/知识中心开发计划v3.3.md 第四节）
  kbHealthOverview: (q = {}) => request(`/api/kb/health/overview?${new URLSearchParams(q)}`),
  kbHealthCell: (q) => request(`/api/kb/health/cell?${new URLSearchParams(q)}`),
  // 六期 B72、B73：新增槽位提议、槽位删减 / 降级待认可、规则校准（知识专家处理）
  kbDiscovery: () => request("/api/kb/health/discovery"),
  kbMonthPlan: () => request("/api/kb/health/month-plan"),                  // 六期 B50/B73 月度计划（#1205 接前端）
  kbMonthPlanOutcome: (month) => request(`/api/kb/health/month-plan/outcome?${new URLSearchParams({ month })}`),
  kbMonthPlanPriority: (gap_id, rank, reason) =>
    request("/api/kb/health/month-plan/priority", { method: "POST", body: JSON.stringify({ gap_id, rank, reason }) }),
  kbRevisionMonthly: () => request("/api/kb/health/revision-monthly"),      // 六期 B51 回流学习月度汇总（#1205）
  kbDecideProposal: (id, decision) => request(`/api/kb/health/discovery/proposals/${id}`, { method: "POST", body: JSON.stringify({ decision }) }),
  kbApproveSlotChange: (id, reason) => request(`/api/kb/health/discovery/changes/${id}/approve`, { method: "POST", body: JSON.stringify({ reason }) }),
  kbLinkPool: () => request("/api/kb/health/link-pool"),
  kbLinkPoolItem: (versionId, controlIds) => request(`/api/kb/health/link-pool/items/${versionId}`, { method: "POST", body: JSON.stringify({ control_ids: controlIds }) }),
  // 六期 A138：缺口与补齐页（顶部四数、流向、卡在人身上清单、可写率趋势）
  kbGapBoard: (q = {}) => request(`/api/kb/gaps/board?${new URLSearchParams(q)}`),
  // 六期 #1689：需求定义、批量转派 / 退回（只限知识管理员）；回滚批次与撤销
  kbGapDefine: (id, ask, scoring) => request(`/api/kb/gaps/${encodeURIComponent(id)}/define`, { method: "POST", body: JSON.stringify({ ask, scoring }) }),
  kbGapAssignees: () => request("/api/kb/gaps/assignees"),
  kbGapBatch: (ids, action, extra = {}) => request("/api/kb/gaps/batch", { method: "POST", body: JSON.stringify({ ids, action, ...extra }) }),
  kbBatchRollback: (jobId, reason) => request(`/api/kb/batches/${encodeURIComponent(jobId)}/rollback`, { method: "POST", body: JSON.stringify({ reason }) }),
  kbBatchRollbackUndo: (jobId) => request(`/api/kb/batches/${encodeURIComponent(jobId)}/rollback/undo`, { method: "POST", body: "{}" }),
  kbGapPass: (id) => request(`/api/kb/gaps/${encodeURIComponent(id)}/pass`, { method: "POST", body: "{}" }),   // #1150 D25
  kbArchiveCandidates: () => request("/api/kb/archive/candidates"),                                         // #1150 D24
  kbItemsBatch: (docIds, action, extra = {}) => request("/api/kb/items/batch", { method: "POST", body: JSON.stringify({ doc_ids: docIds, action, ...extra }) }),   // #1704
  kbArchive: (docIds) => request("/api/kb/archive", { method: "POST", body: JSON.stringify({ doc_ids: docIds }) }),
  // #857：槽位认可、12 统一域复核（知识专家）
  kbSignoff: () => request("/api/kb/signoff"),
  kbSignSlots: (id, items) => request(`/api/kb/signoff/cards/${id}`, { method: "POST", body: JSON.stringify({ items }) }),
  kbReviewDomains: (items) => request("/api/kb/signoff/domains", { method: "POST", body: JSON.stringify({ items }) }),
  kbDecideOntologyChange: (id, decision, objective = "") => request(`/api/kb/health/link-pool/cards/${id}`, { method: "POST", body: JSON.stringify({ decision, objective }) }),
  kbCheckOntologyChange: (checkpoint, ok) => request(`/api/kb/health/link-pool/checks/${encodeURIComponent(checkpoint)}`, { method: "POST", body: JSON.stringify({ ok }) }),   // #1238
  kbCalibration: () => request("/api/kb/health/calibration"),
  kbDecideCalibration: (id, decision) => request(`/api/kb/health/calibration/${id}`, { method: "POST", body: JSON.stringify({ decision }) }),
  kbTrialCalibration: () => request("/api/kb/health/trial"),                       // 六期 B57 月度试写校准
  // 六期 A156：负责人审批抽屉，批准 / 驳回都写理由（只许业务负责人）
  kbDecideTrial: (id, decision, reason) => request(`/api/kb/health/trial/${id}`, { method: "POST", body: JSON.stringify({ decision, reason }) }),
  // #1234 K2 ②：决定采购（付费标准拿不到原件；choice buy 同意采购 / skip 暂不采购），只给业务负责人
  kbPurchase: () => request("/api/kb/gaps/purchase"),
  kbDecidePurchase: (id, choice) => request(`/api/kb/gaps/${id}/purchase`, { method: "POST", body: JSON.stringify({ choice }) }),
  kbGolden: () => request("/api/kb/health/golden"),                       // 六期 B61：黄金样例自动提名
  kbDecideGolden: (id, decision) => request(`/api/kb/health/golden/${id}`, { method: "POST", body: JSON.stringify({ decision }) }),
  kbBaselineReview: () => request("/api/kb/baseline-review"),             // 六期 C8：产品基线差异审阅卡
  kbDecideBaselineReview: (id, decision, reason) => request(`/api/kb/baseline-review/${id}`, { method: "POST", body: JSON.stringify({ decision, reason }) }),
  // 知识使用反馈（三期 B29）：target 为 {message_id} 或 {deliverable, seq, version}
  kbFeedback: (code, target) => request(`/api/projects/${encodeURIComponent(code)}/kb-feedback?${new URLSearchParams(target)}`),
  sendKbFeedback: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/kb-feedback`, { method: "POST", body: JSON.stringify(body) }),
  // 六期 A96：opts.client 平台外项目客户代号，opts.gap “补这个”的缺口编号
  kbUpload: (file, opts = {}, onProgress) => {
    const fd = new FormData();
    fd.append("file", file);
    if (opts.client) fd.append("client", opts.client);
    if (opts.project) fd.append("project", opts.project);   // issue 1362：项目内“补一句经验”记来源项目（须是成员）
    if (opts.gap) fd.append("gap", String(opts.gap));
    if (opts.golden) fd.append("golden", "true");   // #922：投料人推荐为黄金样例（只作参考）
    return uploadForm("/api/kb/intake", fd, onProgress);
  },
  kbWanted: () => request("/api/kb/intake/wanted"),
  kbUploads: () => request("/api/kb/intake"),
  kbRouted: () => request("/api/kb/intake/routed"),   // #1869 我投的去向行（误投模板已转候选）
  kbUpload1: (id) => request(`/api/kb/intake/${id}`),
  kbDeidWeekly: () => request("/api/kb/deid/weekly"),   // #922：去标识周汇总（负责人、知识管理员；只有计数）
  kbDeid: (id) => request(`/api/kb/intake/${id}/deid`),
  kbDeidRerun: (id, extra_terms) =>
    request(`/api/kb/intake/${id}/deid/rerun`, { method: "POST", body: JSON.stringify({ extra_terms }) }),
  kbSourceFields: (id, industry, reuse) =>
    request(`/api/kb/intake/${id}/source-fields`, { method: "POST", body: JSON.stringify({ industry, reuse }) }),
  kbDeidDecide: (id, decision, comment) =>
    request(`/api/kb/intake/${id}/deid/decision`, { method: "POST", body: JSON.stringify({ decision, comment }) }),
  kbItemUsage: (docId) => request(`/api/kb/items/${encodeURIComponent(docId)}/usage`),   // #697 发布影响
  kbCreateItem: (body) => request("/api/kb/items", { method: "POST", body: JSON.stringify(body) }),
  kbRevise: (docId, body) =>
    request(`/api/kb/items/${encodeURIComponent(docId)}/versions`, { method: "POST", body: JSON.stringify(body) }),
  kbRetire: (docId, reason) =>
    request(`/api/kb/items/${encodeURIComponent(docId)}/retire`, { method: "POST", body: JSON.stringify({ reason }) }),
  kbReconfirm: (docId) => request(`/api/kb/items/${encodeURIComponent(docId)}/reconfirm`, { method: "POST" }),
  kbVersion: (id) => request(`/api/kb/versions/${id}`),
  kbVersions: (params = {}) => request(`/api/kb/versions?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null))}`),
  kbEditVersion: (id, changes) => request(`/api/kb/versions/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
  kbSubmit: (id) => request(`/api/kb/versions/${id}/submit`, { method: "POST" }),
  kbReview: (id, role, decision, comment) =>
    request(`/api/kb/versions/${id}/review`, { method: "POST", body: JSON.stringify({ role, decision, comment }) }),
  kbQueue: (p = {}) => request(`/api/kb/review-queue?${new URLSearchParams(p)}`),
  kbRecheckQueue: (p = {}) => request(`/api/kb/recheck-queue?${new URLSearchParams(p)}`),
  kbSamples: (p = {}) => request(`/api/kb/samples?${new URLSearchParams(p)}`),
  kbIngestExceptions: () => request("/api/kb/ingest/exceptions"),           // #1249：入库流水线例外清单
  kbIngestRetry: (batch) => request("/api/kb/ingest/exceptions/retry", { method: "POST", body: JSON.stringify({ batch }) }),   // #1860：入库出错的批次重新提交
  kbIngestBatch: (body) => request("/api/kb/ingest/exceptions/batch", { method: "POST", body: JSON.stringify(body) }),   // #2040：例外清单批量 确认 / 退回
  kbIngestResolve: (versionId, body) => request(`/api/kb/ingest/exceptions/${versionId}/resolve`, { method: "POST", body: JSON.stringify(body) }),   // AC-kact-16：逐条补来源 / 撤回 / 放行
  kbConfirmQueue: () => request("/api/kb/sources/confirm-queue"),
  kbConfirmDecide: (gapIds, decision, source = null) => request("/api/kb/sources/confirm-queue/decide", { method: "POST", body: JSON.stringify({ gap_ids: gapIds, decision, ...(source ? { source } : {}) }) }),
  kbManualQueue: () => request("/api/kb/sources/manual-queue"),
  kbManualUpload: (gapId, file, title, url = "") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", title);
    if (url) fd.append("url", url);
    return request(`/api/kb/sources/manual-queue/${encodeURIComponent(gapId)}/upload`, { method: "POST", body: fd });
  },
  kbSample: (versionId, decision, comment = "") => request(`/api/kb/versions/${versionId}/sample`, { method: "POST", body: JSON.stringify({ decision, comment }) }),
  kbSearch: (params) => request(`/api/kb/search?${new URLSearchParams(Object.entries(params).filter(([, v]) => v))}`),
  // 来源登记表（三期 B16）：列表、登记、状态流转、事件记录
  kbSources: (status = "") => request(`/api/kb/sources${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  kbSourceCreate: (body) => request("/api/kb/sources", { method: "POST", body: JSON.stringify(body) }),
  kbSourceStatus: (code, to, reason = "") =>
    request(`/api/kb/sources/${encodeURIComponent(code)}/status`, { method: "POST", body: JSON.stringify({ to, reason }) }),
  kbSourceEvents: (code) => request(`/api/kb/sources/${encodeURIComponent(code)}/events`),
  kbAlarms: () => request("/api/kb/sources/alarms"),
  kbReturns: () => request("/api/kb/sources/returns"),   // #978 最近采集批次
  kbReturnsWeekly: () => request("/api/kb/sources/returns/weekly"),   // #2189 采集量近 8 周
  kbSourceSummary: () => request("/api/kb/sources/summary"),   // #2454 来源与采集汇总（按权威类别）
  // 六期 #1151 D29：导出下发包、导入回传批次（只限知识管理员）
  kbDispatch: () => download("/api/kb/sources/dispatch"),
  kbPacks: () => request("/api/kb/sources/packs"),        // #1815 下发包表（按包号逐行）
  kbPack: (code) => request(`/api/kb/sources/packs/${encodeURIComponent(code)}`),   // #1907 AC-kact-15 下发包详情
  kbReturnUpload: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request("/api/kb/sources/returns", { method: "POST", body: fd });
  },
  kbAlarmResolve: (id) => request(`/api/kb/sources/alarms/${id}/resolve`, { method: "POST" }),
  // 投毒事件处置（四期 B42 接口，五期 #632 页面）
  kbPoisonList: (status = "") => request(`/api/kb/poison${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  kbPoisonDetail: (id) => request(`/api/kb/poison/${id}`),
  kbPoisonPropose: (id, decision, docIds = [], note = "") =>
    request(`/api/kb/poison/${id}/propose`, { method: "POST", body: JSON.stringify({ decision, doc_ids: docIds, note }) }),
  kbPoisonDecide: (id, approve, note = "") =>
    request(`/api/kb/poison/${id}/decide`, { method: "POST", body: JSON.stringify({ approve, note }) }),
  kbPoisonNotice: (id, action) => request(`/api/kb/poison/${id}/notice`, { method: "POST", body: JSON.stringify({ action }) }),
  // #696：报告疑似投毒、确认第二来源；萃取题与候选做法（F4、B46 接口）
  kbPoisonReport: (docId, note) =>
    request("/api/kb/poison/report", { method: "POST", body: JSON.stringify({ doc_id: docId, note }) }),
  kbCorroborate: (versionId) => request(`/api/kb/poison/versions/${versionId}/corroborate`, { method: "POST" }),
  extractionQuestions: () => request("/api/extraction/questions"),
  // 六期 B49：补经验一句话问题（我的任务里作答）与萃取访谈（受访人、知识专家）
  askNowQuestion: (id) => request(`/api/ask-now/${id}`),
  askNowAnswer: (id, choice) => request(`/api/ask-now/${id}/answer`, { method: "POST", body: JSON.stringify({ choice }) }),
  interview: (id) => request(`/api/interviews/${id}`),
  interviewTranscript: (id, text) =>
    request(`/api/interviews/${id}/transcript`, { method: "POST", body: JSON.stringify({ text }) }),
  extractionInterviewConfirm: (id) => request(`/api/interviews/${id}/confirm`, { method: "POST" }),
  interviewReturn: (id) => request(`/api/interviews/${id}/return`, { method: "POST" }),
  extractionAnswer: (id, body) =>
    request(`/api/extraction/questions/${id}/answer`, { method: "POST", body: JSON.stringify({ body }) }),
  extractionSkip: (id) => request(`/api/extraction/questions/${id}/skip`, { method: "POST" }),
  extractionEndorse: (id) => request(`/api/extraction/questions/${id}/endorse`, { method: "POST" }),
  // ---- 交付件（M3）：章节与版本、质量评审、签署、导出 ----
  deliverable: (code, dcode) => request(dpath(code, dcode)),
  // issue 1465：标注 / 取消法定须保留的工作底稿（项目经理或业务负责人）
  statutoryHold: (code, dcode, hold, basis = "") => request(`${dpath(code, dcode)}/statutory-hold`, { method: "POST", body: JSON.stringify({ hold, basis }) }),
  // 四期 A14②：D1、D2 按表单成稿（GET 404 表示该交付件没有表单）
  deliverableForm: (code, dcode) => request(`${dpath(code, dcode)}/form`),
  postDeliverableForm: (code, dcode, values) =>
    request(`${dpath(code, dcode)}/form`, { method: "POST", body: JSON.stringify({ values }) }),
  importContract: (code, dcode, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`${dpath(code, dcode)}/form/import`, { method: "POST", body: fd });
  },
  contractImport: (code, dcode) => request(`${dpath(code, dcode)}/form/import`),
  putOutline: (code, dcode, titles, base_rev) =>
    request(`${dpath(code, dcode)}/outline`, { method: "PUT", body: JSON.stringify({ titles, base_rev }) }),
  section: (code, dcode, seq, version) =>
    request(`${dpath(code, dcode)}/sections/${seq}${version ? `?version=${version}` : ""}`),
  putSection: (code, dcode, seq, body, note, base_version, assist_inserted = []) =>
    request(`${dpath(code, dcode)}/sections/${seq}`, { method: "PUT", body: JSON.stringify({ body, note, base_version, assist_inserted }) }),
  kbWritable: (code, dcode) => request(`${dpath(code, dcode)}/kb-writable`),   // 六期 A90
  errata: (code, dcode) => request(`${dpath(code, dcode)}/errata`),   // 六期 A134：已签件勘误页（只读，原签署版本不改）
  kbSlots: (code, dcode, seq) => request(`${dpath(code, dcode)}/sections/${seq}/kb-slots`),   // 六期 B48①
  kbSlotGap: (code, dcode, seq, slot) =>
    request(`${dpath(code, dcode)}/sections/${seq}/kb-slots/${encodeURIComponent(slot)}/gap`, { method: "POST" }),
  kbLine: (code) => request(`/api/projects/${encodeURIComponent(code)}/kb-line`),   // 六期 A91
  kbPrecheck: (code) => request(`/api/projects/${encodeURIComponent(code)}/kb-precheck`),   // 六期 A101
  kbPrecheckFill: (code) => request(`/api/projects/${encodeURIComponent(code)}/kb-precheck/fill`, { method: "POST" }),
  // #1128：知识取舍卡 to 业务负责人决定、cc 项目经理补充意见；咨询档位与改档（交付管理 › 变更）
  kbTradeoffDecide: (code, choice) => request(`/api/projects/${encodeURIComponent(code)}/kb-precheck/decide`,
    { method: "POST", body: JSON.stringify({ choice }) }),
  kbTradeoffNote: (code, text) => request(`/api/projects/${encodeURIComponent(code)}/kb-precheck/note`,
    { method: "POST", body: JSON.stringify({ text }) }),
  kbTradeoffs: () => request("/api/kb-tradeoffs"),
  carryover: (code) => request(`/api/projects/${encodeURIComponent(code)}/carryover`),   // #1299
  projectDepth: (code) => request(`/api/projects/${encodeURIComponent(code)}/depth`),
  changeDepth: (code, depth, reason) => request(`/api/projects/${encodeURIComponent(code)}/depth`,
    { method: "POST", body: JSON.stringify({ depth, reason }) }),
  sectionDiff: (code, dcode, seq, a, b) => request(`${dpath(code, dcode)}/sections/${seq}/diff?a=${a}&b=${b}`),
  review: (code, dcode, id) => request(`${dpath(code, dcode)}/reviews/${id}`),
  startReview: (code, dcode) => request(`${dpath(code, dcode)}/reviews`, { method: "POST" }),
  waive: (code, dcode, id, issue, reason) =>   // 项目经理驳回评审 Agent 的一条阻断
    request(`${dpath(code, dcode)}/reviews/${id}/waivers`, { method: "POST", body: JSON.stringify({ issue, reason }) }),
  signoff: (code, dcode) => request(`${dpath(code, dcode)}/signoff`),
  // 五期 A54：本交付件待确认卡全部按推荐处理（按默认写法）
  acceptRecommended: (code, dcode) => request(`${dpath(code, dcode)}/cards/accept-recommended`, { method: "POST" }),
  signoffAction: (code, dcode, action, comment = "") =>   // submit / sign / return / resign（issue 1880：已签且需更新时签署人补签）
    request(`${dpath(code, dcode)}/signoff/${action}`, { method: "POST", body: JSON.stringify({ comment }) }),
  // 六期 #1133：深度交付知识专家审阅（approve 通过 / return 驳回回到起草，驳回必须写理由）
  expertReview: (code, dcode, decision, comment = "") =>
    request(`${dpath(code, dcode)}/signoff/expert`, { method: "POST", body: JSON.stringify({ decision, comment }) }),
  // 六期 #1308：标准深度签署后抽检，知识专家事后审阅（pass 通过 / issue 发现问题，登记质量事件）
  sampleReview: (code, dcode, result, comment = "", category = "") =>
    request(`${dpath(code, dcode)}/signoff/sample`, { method: "POST", body: JSON.stringify({ result, comment, category }) }),
  // 五期 A83：项目经理复核某章当前版本（写签分离按章判断）
  reviewSection: (code, dcode, seq, version) =>
    request(`${dpath(code, dcode)}/signoff/review`, { method: "POST", body: JSON.stringify({ seq, version }) }),
  // 四期 A26：D3 核对与签署合并、一键修订、客户意见回路、D3 批量签
  signMerged: (code, dcode) => request(`${dpath(code, dcode)}/signoff/merged`, { method: "POST" }),
  // 五期 A76：按关口合签（同关口一次签完，签署记录仍每份一条；任一份不能签整批不签，409 带各份原因）
  gateSigns: (code) => request(`/api/projects/${encodeURIComponent(code)}/gates/sign`),
  gateSign: (code, phase, comment = "") =>
    request(`/api/projects/${encodeURIComponent(code)}/gates/${phase}/sign`, { method: "POST", body: JSON.stringify({ comment }) }),
  reviseState: (code, dcode) => request(`${dpath(code, dcode)}/revise`),
  // issue 2476：让 Agent 起草（后台任务，完成后写成草稿新版本；seq 空 = 全部章节）
  draftJobState: (code, dcode) => request(`${dpath(code, dcode)}/draft-jobs`),
  draftJobStart: (code, dcode, seq = null) => request(`${dpath(code, dcode)}/draft-jobs`, { method: "POST", body: JSON.stringify({ seq }) }),
  // 五期 A21：签署锁定的依据清单、一键生成更正版 / 增量版、基线交付包
  basis: (code, dcode) => request(`${dpath(code, dcode)}/basis`),
  startCorrection: (code, dcode) => request(`${dpath(code, dcode)}/correction`, { method: "POST" }),
  baseline: (code) => request(`/api/projects/${encodeURIComponent(code)}/baseline`),
  revise: (code, dcode) => request(`${dpath(code, dcode)}/revise`, { method: "POST" }),
  // issue 1233：工序页“重新打开”——已签署的交付件回到起草（v+1 草稿），原因必填，只有项目经理
  reopenDeliverable: (code, dcode, reason) => request(`${dpath(code, dcode)}/reopen`, { method: "POST", body: JSON.stringify({ reason }) }),
  // 四期 A35 改稿：审阅清单、改动意图、不满意刷新（reason 四选一，seq 为 null 指整件）、一键回退
  reviewList: (code, dcode) => request(`${dpath(code, dcode)}/review-list`),
  editIntent: (code, dcode, seq) => request(`${dpath(code, dcode)}/sections/${seq}/intent`, { method: "POST" }),
  refreshDeliverable: (code, dcode, reason, seq = null) =>
    request(`${dpath(code, dcode)}/refresh`, { method: "POST", body: JSON.stringify({ reason, seq }) }),
  rollbackSection: (code, dcode, seq, version) =>
    request(`${dpath(code, dcode)}/sections/${seq}/rollback`, { method: "POST", body: JSON.stringify({ version }) }),
  // 四期 A35③ 按组件改稿：PPT 页（先选页再选元素）、Excel 发现表行（改动同步 Word / PPT）
  slidePages: (code, dcode) => request(`${dpath(code, dcode)}/pages`),
  pageAction: (code, dcode, no, body) =>
    request(`${dpath(code, dcode)}/pages/${no}`, { method: "POST", body: JSON.stringify(body) }),
  findingRows: (code) => request(`/api/projects/${encodeURIComponent(code)}/components/findings`),
  findingAction: (code, fid, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/components/findings/${encodeURIComponent(fid)}`,
      { method: "POST", body: JSON.stringify(body) }),
  // 五期 A74 分析页专家判断台：六类判断 + 签 D3/D4 入口 + 历史；对发现下判断（confirm / exception / wording）
  analysisDesk: (code) => request(`/api/projects/${encodeURIComponent(code)}/analysis-desk`),
  deskAction: (code, fid, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/analysis-desk/findings/${encodeURIComponent(fid)}`,
      { method: "POST", body: JSON.stringify(body) }),
  // 六期 A110 访谈后补充：四类问答（矛盾定案、口径敏感点、低置信确认、启动会待定项），body: {choice, value}
  postInterview: (code) => request(`/api/projects/${encodeURIComponent(code)}/post-interview`),
  postInterviewAnswer: (code, qid, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/post-interview/${encodeURIComponent(qid)}`,
      { method: "POST", body: JSON.stringify(body) }),
  // 六期 A114 方案取舍：已知约束 + 取舍题（选项含利弊与 D5/D6/D7 影响）；Agent 出题走后台任务；body: {choice, reason}
  tradeoffs: (code) => request(`/api/projects/${encodeURIComponent(code)}/tradeoffs`),
  tradeoffsGenerate: (code) =>
    request(`/api/projects/${encodeURIComponent(code)}/tradeoffs/generate`, { method: "POST" }),
  tradeoffChoose: (code, id, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/tradeoffs/${encodeURIComponent(id)}`,
      { method: "POST", body: JSON.stringify(body) }),
  // issue 1273：客户自定义方案提交前 Agent 初评（可行性、人日、是否超出合同范围基线；超出的带“记为变更”预填）
  tradeoffCustomAssess: (code, id, text) =>
    request(`/api/projects/${encodeURIComponent(code)}/tradeoffs/${encodeURIComponent(id)}/custom-assess`,
      { method: "POST", body: JSON.stringify({ text }) }),
  // 六期 A244 取舍决策卡：联动预览（将重写的目标方案章节、路线图任务数、进附录的未选项）；五项行内改；建议项 + 理由；须谁定
  tradeoffPreview: (code, id, choice) =>
    request(`/api/projects/${encodeURIComponent(code)}/tradeoffs/${encodeURIComponent(id)}/preview?choice=${encodeURIComponent(choice)}`),
  tradeoffOption: (code, id, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/tradeoffs/${encodeURIComponent(id)}/option`,
      { method: "POST", body: JSON.stringify(body) }),
  tradeoffRecommend: (code, id, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/tradeoffs/${encodeURIComponent(id)}/recommend`,
      { method: "POST", body: JSON.stringify(body) }),
  tradeoffDecider: (code, id, decider) =>
    request(`/api/projects/${encodeURIComponent(code)}/tradeoffs/${encodeURIComponent(id)}/decider`,
      { method: "POST", body: JSON.stringify({ decider }) }),
  // 六期 A116 制度包清单（#1196 接上前端）：来源/状态/批注数/四件套、从制度库加、删要理由、改名、标注、导入客户批注 Word、冲突批注人定
  policyPack: (code) => request(`/api/projects/${encodeURIComponent(code)}/policy-pack`),
  policyPackAdd: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/policy-pack/add`,
    { method: "POST", body: JSON.stringify(body) }),
  policyPackFile: (code, fid, action, body) =>   // action: remove {reason} / rename {title} / mark {state}
    request(`/api/projects/${encodeURIComponent(code)}/policy-pack/files/${encodeURIComponent(fid)}/${action}`,
      { method: "POST", body: JSON.stringify(body) }),
  policyPackComments: (code, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/policy-pack/comments`, { method: "POST", body: fd });
  },
  policyPackDecide: (code, fid, cid, choice) =>   // choice: client（按客户改）/ keep（保持原文）
    request(`/api/projects/${encodeURIComponent(code)}/policy-pack/files/${encodeURIComponent(fid)}/comments/${encodeURIComponent(cid)}/decide`,
      { method: "POST", body: JSON.stringify({ choice }) }),
  // 六期 A112 / #818 差距判定清单：默认只看“需你看”；人点选判定（judge）或再补证（evidence）；后台补理由
  gapJudgement: (code, all = false) =>
    request(`/api/projects/${encodeURIComponent(code)}/gap-judgement${all ? "?all=true" : ""}`),
  gapJudge: (code, fid, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/gap-judgement/${encodeURIComponent(fid)}`,
      { method: "POST", body: JSON.stringify(body) }),
  gapReasons: (code) =>
    request(`/api/projects/${encodeURIComponent(code)}/gap-judgement/reasons`, { method: "POST" }),
  clientFeedback: (code, dcode, items) =>   // items: [{section: 章号或 null, text}]
    request(`${dpath(code, dcode)}/client-feedback`, { method: "POST", body: JSON.stringify({ items }) }),
  batchCandidates: () => request("/api/deliverables/batch-sign"),
  // 四期 A30 项目定制项：对话入口 {source: "chat", text}；编辑器入口 {source: "editor", text, deliverable, section}
  customizations: (code) => request(`/api/projects/${encodeURIComponent(code)}/customizations`),
  createCustomization: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/customizations`, { method: "POST", body: JSON.stringify(body) }),
  withdrawCustomization: (code, id) =>
    request(`/api/projects/${encodeURIComponent(code)}/customizations/${id}/withdraw`, { method: "POST" }),
  // issue 1530：合同要求交周报的，在定制里开“调研周报”交付件（只项目经理；恢复默认即关）；周报本周进展取每日进度摘要汇总
  openResearchWeekly: (code) => request(`/api/projects/${encodeURIComponent(code)}/customizations/research-weekly`, { method: "POST" }),
  researchWeekly: (code) => request(`/api/projects/${encodeURIComponent(code)}/research/weekly`),
  // 五期 A56 项目画像与“只有你知道的”：dcode 为空 = 立项页的项目画像
  projectProfile: (code, dcode = "") =>
    request(`/api/projects/${encodeURIComponent(code)}/profile${dcode ? `?deliverable=${encodeURIComponent(dcode)}` : ""}`),
  saveProjectProfile: (code, values) =>
    request(`/api/projects/${encodeURIComponent(code)}/profile`, { method: "PUT", body: JSON.stringify({ values }) }),
  // 六期 工序 v2 项目全景（issue 1499）：改一项带 If-Match 修订号，冲突 409
  projectFacts: (code) => request(`/api/projects/${encodeURIComponent(code)}/facts`),
  saveFact: (code, key, body, revision) =>
    request(`/api/projects/${encodeURIComponent(code)}/facts/${encodeURIComponent(key)}`,
      { method: "PUT", body: JSON.stringify(body), headers: { "If-Match": String(revision) } }),
  factRevisions: (code, key) =>
    request(`/api/projects/${encodeURIComponent(code)}/facts/${encodeURIComponent(key)}/revisions`),
  // 六期 A230 信息源地图（issue 1529）：改前看影响、停用部门（停用不删除，带干系人修订号）
  factImpact: (code, key) =>
    request(`/api/projects/${encodeURIComponent(code)}/facts/${encodeURIComponent(key)}/impact`),
  sourceMap: (code) => request(`/api/projects/${encodeURIComponent(code)}/sources`),
  departmentImpact: (code, name) =>
    request(`/api/projects/${encodeURIComponent(code)}/departments/impact?name=${encodeURIComponent(name)}`),
  retireDepartment: (code, name, revision) =>
    request(`/api/projects/${encodeURIComponent(code)}/departments/retire`, { method: "POST", body: JSON.stringify({ name, revision }) }),
  // 六期 工序 v2 关口 0（issue 1502）：清单、缺口去向与 A/B/C 预分类；放行只给项目经理
  gate0: (code) => request(`/api/projects/${encodeURIComponent(code)}/gate0`),
  releaseGate0: (code) => request(`/api/projects/${encodeURIComponent(code)}/gate0/release`, { method: "POST" }),
  // 六期 工序 v2 5.7（issue 1503）：统一三关口 + 合同映射（可选关口、付款按关口）；放行与改映射只给项目经理
  gates: (code) => request(`/api/projects/${encodeURIComponent(code)}/gates`),
  releaseGate: (code, gid) => request(`/api/projects/${encodeURIComponent(code)}/gates/${encodeURIComponent(gid)}/release`, { method: "POST" }),
  setGateMap: (code, entry, gate, revision) => request(`/api/projects/${encodeURIComponent(code)}/gates/map`,
    { method: "PUT", body: JSON.stringify({ entry, gate, revision }) }),
  batchSign: (items) => request("/api/deliverables/batch-sign", { method: "POST", body: JSON.stringify({ items }) }),
  // 六期 issue 1231：edition = "internal" 导出内部版（统一导出框），缺省为客户版
  exportWord: (code, dcode, edition = "") => download(`${dpath(code, dcode)}/export${edition === "internal" ? "?edition=internal" : ""}`),
  exportPrecheck: (code, dcode, edition = "client") => request(`${dpath(code, dcode)}/export/precheck?edition=${edition}`),   // 六期 #1277
  exportPpt: (code, dcode, edition = "") => download(`${dpath(code, dcode)}/export?format=pptx${edition === "internal" ? "&edition=internal" : ""}`),   // 二期 A9
  // 六期 #1149 D14：结项汇报起草（A118）
  closingReport: (code) => request(`/api/projects/${encodeURIComponent(code)}/closing-report`),
  closingReportDraft: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/closing-report/draft`, { method: "POST", body: JSON.stringify(body) }),
  closingReportWrite: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/closing-report/write`, { method: "POST", body: JSON.stringify(body) }),
  // 六期 #1231：中期汇报 / 方案评审材料的预判问答草稿（不落库）
  slidesQa: (code, stage) =>
    request(`/api/projects/${encodeURIComponent(code)}/slides-qa/draft`, { method: "POST", body: JSON.stringify({ stage }) }),
  // 六期 A115：D5 + D7 一个工作页、合成 Word、评审 PPT
  planWorkpage: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/workpage`),
  exportPlanWord: (code) => download(`/api/projects/${encodeURIComponent(code)}/plan/export.docx`),
  exportPlanReview: (code) => download(`/api/projects/${encodeURIComponent(code)}/plan/review.pptx`),
  // 六期 A246 评审 PPT 工作台（总成 5.14.2）：幻灯、改字、批注、需更新处理
  reviewDeck: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-deck`),
  reviewSlideEdit: (code, key, body) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-deck/slides/${encodeURIComponent(key)}`,
    { method: "PUT", body: JSON.stringify(body) }),
  reviewSlideComment: (code, key, text) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-deck/slides/${encodeURIComponent(key)}/comments`,
    { method: "POST", body: JSON.stringify({ text }) }),
  reviewSlideStale: (code, key, action) => request(`/api/projects/${encodeURIComponent(code)}/plan/review-deck/slides/${encodeURIComponent(key)}/stale`,
    { method: "POST", body: JSON.stringify({ action }) }),
  // 六期 A245：路线图表格编辑 + 甘特预览 + 程序排程、恢复 Agent 起草版
  roadmapTable: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/timeline/table`),
  roadmapSave: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/plan/timeline/table`, { method: "POST", body: JSON.stringify(body) }),
  roadmapSchedule: (code, body) =>
    request(`/api/projects/${encodeURIComponent(code)}/plan/timeline/schedule`, { method: "POST", body: JSON.stringify(body) }),
  roadmapRestore: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/timeline/restore`, { method: "POST" }),
  // 五期 A61：多文件交付件的本次文件清单、增减（记定制项）、导出全部（后台 zip）
  deliverableFiles: (code, dcode) => request(`${dpath(code, dcode)}/files`),
  changeDeliverableFiles: (code, dcode, body) =>
    request(`${dpath(code, dcode)}/files/change`, { method: "POST", body: JSON.stringify(body) }),
  exportDeliverableFiles: (code, dcode) => request(`${dpath(code, dcode)}/files/export`, { method: "POST" }),
  deliverableFilesExport: (code, dcode, jid) => request(`${dpath(code, dcode)}/files/export/${jid}`),
  downloadDeliverableFiles: (code, dcode, jid) => download(`${dpath(code, dcode)}/files/export/${jid}/download`),
  // 四期 A33：输出页（按阶段的输出包组件清单）与阶段包一键导出（zip）
  outputs: (code) => request(`/api/projects/${encodeURIComponent(code)}/outputs`),
  // 六期 A122 项目管理横线
  pm: (code) => request(`/api/projects/${encodeURIComponent(code)}/pm`),
  // issue 1229：人日、调整计划、客户侧安排、D4/D5 约定签回日期与拒签
  planVersions: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/versions`),
  adjustPlan: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/plan/versions`, { method: "POST", body: JSON.stringify(body) }),
  // 六期 A217：驾驶舱 › 进度泳道 › 调整计划四步向导（基线虚影、可能延期预警、两方案与影响预览、确认）
  planAdjust: (code) => request(`/api/projects/${encodeURIComponent(code)}/plan/adjust`),
  planAdjustPreview: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/plan/adjust/preview`, { method: "POST", body: JSON.stringify(body) }),
  planAdjustConfirm: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/plan/adjust/confirm`, { method: "POST", body: JSON.stringify(body) }),
  clientSchedule: (code) => request(`/api/projects/${encodeURIComponent(code)}/client-schedule`),
  // issue 1465：客户侧安排的项目经理编辑（采纳建议、每周小时上限、会前预读说明）
  adoptClientSuggestion: (code, task_id, week) => request(`/api/projects/${encodeURIComponent(code)}/client-schedule/adopt`, { method: "POST", body: JSON.stringify({ task_id, week }) }),
  setClientLimit: (code, hours) => request(`/api/projects/${encodeURIComponent(code)}/client-schedule/limit`, { method: "POST", body: JSON.stringify({ hours }) }),
  putClientPreread: (code, body) => request(`/api/projects/${encodeURIComponent(code)}/client-schedule/prereads`, { method: "PUT", body: JSON.stringify(body) }),
  deleteClientPreread: (code, rid) => request(`/api/projects/${encodeURIComponent(code)}/client-schedule/prereads/${rid}`, { method: "DELETE" }),
  setSignoff: (code, dcode, body) => request(`/api/projects/${encodeURIComponent(code)}/gate-signoffs/${encodeURIComponent(dcode)}`, { method: "POST", body: JSON.stringify(body) }),
  signoffReminder: (code, dcode) => request(`/api/projects/${encodeURIComponent(code)}/gate-signoffs/${encodeURIComponent(dcode)}/reminder`),
  pmWeekly: (code) => request(`/api/projects/${encodeURIComponent(code)}/pm/weekly-report`),
  pmWeeklyExport: (code, text) => download(`/api/projects/${encodeURIComponent(code)}/pm/weekly-report/export`, { method: "POST", body: JSON.stringify({ text }) }),
  exportStage: (code, stage) => download(`/api/projects/${encodeURIComponent(code)}/outputs/export?stage=${encodeURIComponent(stage)}`),
  // 四期 A32：Word 回传、编辑器知识侧栏、确认卡证据并排
  clientComments: (code, dcode, file) => {   // 四期 A42：导入客户批注过的 Word，每条批注一张客户意见卡
    const fd = new FormData();
    fd.append("file", file);
    return request(`${dpath(code, dcode)}/client-comments`, { method: "POST", body: fd });
  },
  // 五期 A69：D4、D5 客户确认记录（一般档传确认邮件或纪要，严格保护填摘要卡编号）
  clientAcks: (code, dcode) => request(`${dpath(code, dcode)}/client-acks`),
  addClientAck: (code, dcode, form, file) => {
    const fd = new FormData();
    for (const [k, v] of Object.entries(form)) fd.append(k, v);
    if (file) fd.append("file", file);
    return request(`${dpath(code, dcode)}/client-acks`, { method: "POST", body: fd });
  },
  // 六期 A210（#1497）统一导入：一个入口，按隐藏编号对位出变更集；逐处接受后再带同一份文件写回
  importFile: (code, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/projects/${encodeURIComponent(code)}/import`, { method: "POST", body: fd });
  },
  importApply: (code, batch, file, accept, reject, extra = {}) => {   // #1846 签回件 extra：kind、signed_on、pages
    const fd = new FormData();
    fd.append("file", file);
    fd.append("accept", JSON.stringify(accept));
    fd.append("reject", JSON.stringify(reject));
    for (const [k, v] of Object.entries(extra)) if (v !== "" && v != null) fd.append(k, String(v));
    return request(`/api/projects/${encodeURIComponent(code)}/import/${encodeURIComponent(batch)}/apply`, { method: "POST", body: fd });
  },
  comments: (code, dcode) => request(`${dpath(code, dcode)}/comments`),   // 五期 A22 评审意见挂原文
  disposeComment: (code, dcode, key, decision, reason) =>
    request(`${dpath(code, dcode)}/comments/${encodeURIComponent(key)}`, { method: "POST", body: JSON.stringify({ decision, reason }) }),
  kbSuggest: (code, dcode, seq, q) =>
    request(`${dpath(code, dcode)}/sections/${seq}/kb-suggest${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  cardEvidence: (code) => request(`/api/projects/${encodeURIComponent(code)}/confirmations/evidence`),
  verifyAudit: (expectHead) =>
    request(`/api/audit/verify${expectHead ? `?expect_head=${encodeURIComponent(expectHead)}` : ""}`),
  // 六期 A240（5.13.4）全屏陪填：程序，不调模型
  cofill: (code, mid) => request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/cofill`),
  submitCofill: (code, mid, answers) =>
    request(`/api/projects/${encodeURIComponent(code)}/research/sessions/${mid}/cofill`, { method: "POST", body: JSON.stringify({ answers }) }),
};

export const TIER = {
  standard: { label: "标准保护", cls: "c-c" },
  strict: { label: "严格保护", cls: "c-v" },
};
export const DELIV_STATUS = {
  signed: { label: "已签署", cls: "c-g" },
  review: { label: "待签署", cls: "c-a" },
  drafting: { label: "起草中", cls: "c-c" },
  not_started: { label: "未开始", cls: "c-n" },
};
export const KIND_CLS = { 方案取舍: "c-a", 来源冲突: "c-a", 证据不足: "c-a", 入库确认: "c-a", 范围确认: "c-a", 知识不足: "c-a" };   // A161：确认卡都是“等你确认”，一律琥珀;
export const EVIDENCE_STATUS = {
  received: { label: "待解析", cls: "c-a" }, parsed: { label: "已解析", cls: "c-g" },
  failed: { label: "解析失败", cls: "c-r" }, ready: { label: "已录入", cls: "c-g" },
  local_only: { label: "仅现场使用", cls: "c-v" }, deleted: { label: "已删除", cls: "c-n" },
};
export const RUN_STATUS = {
  queued: { label: "排队中", cls: "c-c" }, running: { label: "运行中", cls: "c-c" },
  waiting: { label: "等你确认", cls: "c-a" }, done: { label: "已完成", cls: "c-g" },
  failed: { label: "失败", cls: "c-r" }, cancelled: { label: "已取消", cls: "c-n" },
};

// 保留期状态（M4 ①）：到期前 30 天提醒，到期后待人工确认删除
export const RETENTION = {
  active: { label: "未验收", cls: "c-n" },
  retained: { label: "保留中", cls: "c-c" },
  due_soon: { label: "即将到期", cls: "c-a" },
  due: { label: "已到期", cls: "c-r" },
};

// 删除申请（M4 ②）
export const DELETION_STATUS = {
  pending: { label: "待终确认", cls: "c-a" },
  confirmed: { label: "删除中", cls: "c-c" },
  done: { label: "已删除", cls: "c-n" },
  cancelled: { label: "已撤销", cls: "c-n" },
};
export const DELETION_KIND = { expiry: "保留期到期", early: "客户书面要求提前删除", closing: "结项处置" };
export const FLOWBACK = { done: "已回流", none: "无可回流内容", client_refused: "客户不同意回流" };
export const DELETION_COUNTS = {
  files: "对象存储文件", evidences: "证据", summary_cards: "摘要卡", consents: "客户同意记录", documents: "资料", deliverables: "交付件",
  signed_deliverables: "其中已签署", section_versions: "章节版本", conversations: "对话", messages: "消息",
  runs: "交付链运行", confirmations: "确认卡", quality_reviews: "质量评审", sign_offs: "签署记录", members: "成员关系",
};
