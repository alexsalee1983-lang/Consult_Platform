import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { ROLE_NAMES, useAuth } from "../auth.jsx";
import { Loading } from "../components/common.jsx";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { BatchBar, confirmBig, ListBar, PickAll, PickOne, useSelection } from "../components/ListTools.jsx";
import { batchResult, runBatch } from "../listTools.js";
import { fmtTime } from "../localDate.js";

// 网页上能授予的角色：安全审计员由单独任命，只能在服务器命令行授予（三权分立）
const BUSINESS = ["consultant", "project_lead", "knowledge_expert", "knowledge_admin"];
const SYS_ADMIN = "sys_admin";
const AUDITOR = "security_auditor";
const USERNAME_RE = /^[A-Za-z][A-Za-z0-9_.-]{1,63}$/;

function fmt(at) {
  return fmtTime(at, { sec: true, empty: "从未登录" });
}

// 系统管理员与其他角色互斥：勾选系统管理员时清掉业务角色，反之亦然
// #1238（总成 7.1）：授角色出业务负责人审批卡，批准后才生效；批准前旧角色继续生效
export function PendingRoles({ u }) {
  const add = (u.pending_roles || []).filter((r) => !u.roles.includes(r));
  return (
    <span className="u-chip c-a" title={`审批卡 #${u.pending_approval}：批准后角色为 ${(u.pending_roles || []).map((r) => ROLE_NAMES[r] || r).join("、") || "无"}`}>
      待业务负责人审批：{add.map((r) => ROLE_NAMES[r] || r).join("、") || "调整角色"}
    </span>
  );
}

function toggleRole(roles, code) {
  if (roles.includes(code)) return roles.filter((r) => r !== code);
  if (code === SYS_ADMIN) return [SYS_ADMIN];
  return [...roles.filter((r) => r !== SYS_ADMIN), code];
}

function RolePicker({ value, onChange, idPrefix }) {
  return (
    <fieldset className="roles" aria-label="系统角色">
      {[...BUSINESS, SYS_ADMIN].map((code) => (
        <label key={code} className="chk" htmlFor={`${idPrefix}-${code}`}>
          <input id={`${idPrefix}-${code}`} type="checkbox" checked={value.includes(code)} onChange={() => onChange(toggleRole(value, code))} />
          {ROLE_NAMES[code]}
        </label>
      ))}
      <label className="chk op5" title="安全审计员只能在服务器命令行任命">
        <input type="checkbox" disabled checked={false} readOnly aria-label={`${ROLE_NAMES[AUDITOR]}（只能在服务器命令行任命）`} />{ROLE_NAMES[AUDITOR]}（命令行任命）
      </label>
    </fieldset>
  );
}

function Copyable({ label, value }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }
  return (
    <div className="cred-row">
      <span className="sub w-84">{label}</span>
      <span className="mono cred-v">{value}</span>
      <button type="button" className="u-btn sm fn" onClick={copy}>{copied ? "已复制" : "复制"}</button>
    </div>
  );
}

// 建账号、重置口令、重置动态码后显示一次的凭据
function Credentials({ cred, onClose }) {
  const { user, initial_password: pw, totp_secret: secret, totp_uri: uri, kind } = cred;
  const grouped = secret ? secret.match(/.{1,4}/g).join(" ") : "";
  return (
    <section className="pnl pad cred" role="alert" aria-label="一次性凭据">
      <div className="sb">
        <h2 className="h2">{{ create: "账号已创建", password: "口令已重置", totp: "动态码已重置" }[kind]} · {user.display_name}（{user.username}）</h2>
        <span className="u-chip c-a">只显示这一次</span>
      </div>
      <div className="sub">
        请当面或通过公司内部渠道交给本人，不要发到外部聊天工具或邮件；关闭后无法再次查看，只能重新生成。{kind !== "create" && "该账号原来的登录已全部失效。"}
      </div>
      <Copyable label="用户名" value={user.username} />
      {pw && <Copyable label="初始口令" value={pw} />}
      {secret && <Copyable label="动态码密钥" value={grouped} />}
      {uri && <Copyable label="导入链接" value={uri} />}
      <ol className="sub ol-0">
        {secret && <li>本人在手机动态码应用（如 Microsoft Authenticator、Google Authenticator）里选“手动输入密钥”，账户名填用户名，密钥填上面的动态码密钥，类型选“基于时间”。</li>}
        {pw && <li>本人用初始口令和动态码登录后，平台会要求先改口令。</li>}
        {!pw && <li>口令不变，用新的动态码登录。</li>}
      </ol>
      <div className="row"><button type="button" className="u-btn pri" onClick={onClose}>已转交，关闭</button></div>
    </section>
  );
}

function CreateForm({ onCreated, onCancel }) {
  const [form, setForm] = useState({ username: "", display_name: "", roles: ["consultant"] });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const validName = USERNAME_RE.test(form.username);

  async function submit(e) {
    e.preventDefault();
    if (!validName || busy) return;
    setBusy(true);
    setError("");
    try {
      onCreated(await api.createUser(form.username, form.display_name.trim(), form.roles));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad" aria-label="新建用户">
      <h2 className="h2">新建用户</h2>
      <form onSubmit={submit} className="col g10">
        <div className="row wrap ai-s">
          <label className="field mw-m">
            <span>用户名（字母开头，可含数字 . _ -）</span>
            <input value={form.username} onChange={(e) => setForm((f) => ({ ...f, username: e.target.value.trim() }))} autoFocus required />
            {form.username && !validName && <span className="sub err">用户名格式不对</span>}
          </label>
          <label className="field mw-m">
            <span>姓名</span>
            <input value={form.display_name} maxLength={64} onChange={(e) => setForm((f) => ({ ...f, display_name: e.target.value }))} />
          </label>
        </div>
        <RolePicker value={form.roles} onChange={(roles) => setForm((f) => ({ ...f, roles }))} idPrefix="new" />
        <div className="sub">平台会生成一次性初始口令和动态码密钥，创建后只显示一次。项目成员由各项目的项目经理在项目驾驶舱里添加。</div>
        {error && <div className="err" role="alert">{error}</div>}
        <div className="row">
          <button className="u-btn pri" type="submit" disabled={!validName || busy}>{busy ? "创建中……" : "创建"}</button>
          <button className="u-btn" type="button" onClick={onCancel}>取消</button>
        </div>
      </form>
    </section>
  );
}

function Status({ u }) {
  return (
    <span className="row g4 wrap">
      <span className={`u-chip ${u.is_active ? "c-g" : "c-n"}`}>{u.is_active ? "启用" : "已停用"}</span>
      {u.locked && <span className="u-chip c-r">已锁定</span>}
      {u.must_change_password && <span className="u-chip c-a">待改初始口令</span>}
      {!u.must_change_password && u.password_expired && <span className="u-chip c-a">口令已过期</span>}
      {u.inactive && <span className="u-chip c-a" title="长期没有登录：其他账号由平台每天自动停用，系统管理员账号不自动停用，确认不再使用的请停用">长期未登录</span>}
    </span>
  );
}

// 六期 A158：按状态筛选
const STATUS_FILTER = [
  ["", "全部状态"], ["active", "启用"], ["disabled", "已停用"], ["locked", "已锁定"], ["inactive", "长期未登录"],
];
const STATUS_TEST = {
  active: (u) => u.is_active, disabled: (u) => !u.is_active, locked: (u) => u.locked, inactive: (u) => u.inactive,
};

function matches(u, { q, role, status }) {
  const kw = q.trim().toLowerCase();
  if (kw && !`${u.username} ${u.display_name || ""}`.toLowerCase().includes(kw)) return false;
  if (role && !u.roles.includes(role)) return false;
  return !status || STATUS_TEST[status](u);
}

const CONFIRM = {
  disable: (u) => ({ title: `停用 ${u.display_name}（${u.username}）？`, risk: "该账号会立即退出登录，之后无法登录。" }),
  "reset-password": (u) => ({ title: `为 ${u.display_name}（${u.username}）生成新的初始口令？`, risk: "原口令立即失效，账号会退出登录。" }),
  "reset-totp": (u) => ({ title: `为 ${u.display_name}（${u.username}）重置动态码？`, risk: "原手机上的动态码立即失效，账号会退出登录。" }),
};

const CONFIRM_OK = { disable: "停用", "reset-password": "重置口令", "reset-totp": "重置动态码" };

const FILTER_KEYS = ["q", "role", "status"];   // 六期 A200：筛选进地址，可存成视图

export default function Users() {
  const { user: me } = useAuth();
  const [users, setUsers] = useState(null);   // null = 加载中；[] = 真没有（A158）
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [params, setParams] = useSearchParams();
  const filter = { q: params.get("q") || "", role: params.get("role") || "", status: params.get("status") || "" };
  const setFilter = (k, v) => {      // 改筛选 replace（A187）
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  };
  const [batchMsg, setBatchMsg] = useState("");
  const [creating, setCreating] = useState(false);
  const [cred, setCred] = useState(null);
  const [editing, setEditing] = useState(null);   // { username, roles }
  const [busy, setBusy] = useState("");

  const load = useCallback(() => api.adminUsers()
    .then((rows) => { setUsers(rows); setLoadError(""); })
    .catch((e) => setLoadError(e.message)), []);
  const retry = () => { setLoadError(""); setUsers(null); load(); };
  const shown = (users || []).filter((u) => matches(u, filter));
  const pickable = shown.filter((u) => u.username !== me?.username && !u.roles.includes(AUDITOR)).map((u) => u.username);
  const sel = useSelection(pickable);
  useEffect(() => { load(); }, [load]);

  async function act(u, action) {
    if (CONFIRM[action] && !(await askConfirm({ ...CONFIRM[action](u), okText: CONFIRM_OK[action] }))) return;
    setBusy(`${u.username}:${action}`);
    setError("");
    try {
      const r = await api.userAction(u.username, action);
      if (action === "reset-password") setCred({ ...r, kind: "password" });
      if (action === "reset-totp") setCred({ ...r, kind: "totp" });
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  }

  // 六期 A200 批量停用 / 启用：只对勾选且状态需要变的账号逐个调用，一次确认；自己和审计员不可选
  async function batch(action) {
    const verb = action === "disable" ? "停用" : "启用";
    const todo = (users || []).filter((u) => sel.picked.has(u.username) && u.is_active === (action === "disable"));
    if (!todo.length) { setBatchMsg(`所选账号都已${verb}`); return; }
    if (action === "disable" ? !(await askConfirm({ title: `停用所选 ${todo.length} 个账号？`, risk: "这些账号会立即退出登录，之后无法登录。", okText: "停用" })) : !(await confirmBig(todo.length, verb))) return;
    setBusy(`batch:${action}`);
    setBatchMsg("");
    const res = await runBatch(todo, (u) => api.userAction(u.username, action));
    setBatchMsg(batchResult(verb, res, (u) => u.username));
    setBusy("");
    sel.clear();
    await load();
  }

  async function saveRoles() {
    if (editing.roles.includes(SYS_ADMIN) && !(await askConfirm({ title: "设为系统管理员？", risk: "该账号会退出所有项目，并且看不到任何业务数据。", okText: "设为系统管理员" }))) return;
    setBusy(`${editing.username}:roles`);
    setError("");
    try {
      await api.setRoles(editing.username, editing.roles);
      setEditing(null);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <PageHeader cap="系统 · 系统管理员" title="平台管理" desc="用户与权限 · 账号管理，三权分立">
        {!creating && <button type="button" className="u-btn pri" onClick={() => { setCreating(true); setCred(null); }}>＋ 新建用户</button>}
      </PageHeader>
      {cred && <Credentials cred={cred} onClose={() => setCred(null)} />}
      {creating && (
        <CreateForm onCancel={() => setCreating(false)}
          onCreated={(r) => { setCreating(false); setCred({ ...r, kind: "create" }); load(); }} />
      )}
      <section className="pnl pad" aria-label="用户列表">
        <div className="sub">
          系统管理员只管账号和角色，看不到项目和对话；安全审计员由单独任命，只能在服务器命令行授予，这里不能修改审计员账号。
          你不能修改自己的角色或停用自己。给人加角色（含新建用户时选的角色）会出业务负责人审批卡，批准后才生效；减角色立即生效。所有操作都写入审计日志。
        </div>
        {error && <div className="err" role="alert">{error}</div>}
        <ListBar page="users" keys={FILTER_KEYS} />
        {users?.length > 0 && (
          <div className="row wrap">
            <input aria-label="按姓名或用户名筛选" placeholder="按姓名或用户名筛选" value={filter.q}
              onChange={(e) => setFilter("q", e.target.value)} />
            <select aria-label="按角色筛选" value={filter.role} onChange={(e) => setFilter("role", e.target.value)}>
              <option value="">全部角色</option>
              {[...BUSINESS, SYS_ADMIN, AUDITOR].map((r) => <option key={r} value={r}>{ROLE_NAMES[r]}</option>)}
            </select>
            <select aria-label="按状态筛选" value={filter.status} onChange={(e) => setFilter("status", e.target.value)}>
              {STATUS_FILTER.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select>
            <span className="sub">共 {users.length} 人{shown.length !== users.length && `，筛出 ${shown.length} 人`}</span>
          </div>
        )}
        {loadError && (
          <div className="err row" role="alert">
            用户列表加载失败：{loadError}
            <button type="button" className="u-btn sm" onClick={retry}>重试</button>
          </div>
        )}
        {!users && !loadError && <Loading />}
        {users?.length === 0 && <EmptyState title="还没有用户">点右上角“＋ 新建用户”建第一个账号。</EmptyState>}
        {users?.length > 0 && shown.length === 0 && <EmptyState title="没有符合筛选条件的用户">换个姓名、角色或状态再试。</EmptyState>}
        <BatchBar sel={sel} msg={batchMsg}>
          <button type="button" className="u-btn sm" disabled={busy.startsWith("batch:")} onClick={() => batch("disable")}>批量停用</button>
          <button type="button" className="u-btn sm" disabled={busy.startsWith("batch:")} onClick={() => batch("enable")}>批量启用</button>
        </BatchBar>
        {shown.length > 0 && <div className="tbl-wrap">
          <table className="tbl">
            <thead>
              <tr><th className="pick"><PickAll sel={sel} label="全选可操作的账号" /></th><th>用户名</th><th>姓名</th><th>系统角色</th><th>状态</th><th>最近登录</th><th>操作</th></tr>
            </thead>
            <tbody>
              {shown.map((u) => {
                const self = u.username === me?.username;
                const auditor = u.roles.includes(AUDITOR);
                const locked = self || auditor;
                const why = self ? "不能修改自己的账号" : auditor ? "审计员账号只能在服务器命令行管理" : undefined;
                const isBusy = busy.startsWith(`${u.username}:`);
                const isEditing = editing?.username === u.username;
                return [
                  <tr key={u.username}>
                    <td className="pick">{!locked && <PickOne sel={sel} k={u.username} label={`选择 ${u.username}`} />}</td>
                    <td className="mono">{u.username}{self && <span className="sub">（我）</span>}</td>
                    <td>{u.display_name}</td>
                    <td>
                      <span className="row g4 wrap">
                        {u.roles.map((r) => <span key={r} className={`u-chip ${r === AUDITOR || r === SYS_ADMIN ? "c-n" : "c-c"}`}>{ROLE_NAMES[r] || r}</span>)}
                        {u.roles.length === 0 && !u.pending_roles && <span className="sub">未分配</span>}
                        {u.pending_roles && <PendingRoles u={u} />}
                      </span>
                    </td>
                    <td><Status u={u} /></td>
                    <td className="nw">{fmt(u.last_login_at)}</td>
                    <td>
                      <span className="row g4 wrap" title={why}>
                        <button type="button" className="u-btn sm" disabled={locked || isBusy}
                          onClick={() => setEditing(isEditing ? null : { username: u.username, roles: u.roles })}>角色</button>
                        {u.is_active
                          ? <button type="button" className="u-btn sm" disabled={locked || isBusy} onClick={() => act(u, "disable")}>停用</button>
                          : <button type="button" className="u-btn sm" disabled={locked || isBusy} onClick={() => act(u, "enable")}>启用</button>}
                        {u.locked && <button type="button" className="u-btn sm" disabled={locked || isBusy} onClick={() => act(u, "unlock")}>解锁</button>}
                        <button type="button" className="u-btn sm" disabled={locked || isBusy} onClick={() => act(u, "reset-password")}>重置口令</button>
                        <button type="button" className="u-btn sm" disabled={locked || isBusy} onClick={() => act(u, "reset-totp")}>重置动态码</button>
                      </span>
                    </td>
                  </tr>,
                  isEditing && (
                    <tr key={`${u.username}-roles`}>
                      <td colSpan={7} className="bg-s2">
                        <div className="col g8 py-1">
                          <RolePicker value={editing.roles} onChange={(roles) => setEditing((x) => ({ ...x, roles }))} idPrefix={`edit-${u.username}`} />
                          <div className="row">
                            <button type="button" className="u-btn pri" disabled={isBusy} onClick={saveRoles}>保存角色</button>
                            <button type="button" className="u-btn" onClick={() => setEditing(null)}>取消</button>
                            <span className="sub">去掉全部业务角色后，该账号看不到任何项目。</span>
                          </div>
                        </div>
                      </td>
                    </tr>
                  ),
                ];
              })}
            </tbody>
          </table>
        </div>}
      </section>
    </>
  );
}
