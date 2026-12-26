import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { askConfirm } from "./ConfirmDialog.jsx";

const PROJECT_ROLES = { manager: "项目经理", member: "项目成员" };

// 项目驾驶舱里的成员面板：成员都能看；只有本项目的项目经理能添加、调整、移出
// issue 2035（60-v10 p59-team）：交付设置里叫“我方成员”，页头“添加成员”、每人“换角色 / 转交”定位到本页对应的操作处
const focusSel = (sel) => { const e = document.querySelector(sel); e?.scrollIntoView?.({ behavior: "smooth", block: "center" }); e?.focus?.(); };
export default function Members({ code, title = "项目成员" }) {
  const { user } = useAuth();
  const [members, setMembers] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState([]);
  const [picked, setPicked] = useState(() => new Set());
  const [role, setRole] = useState("member");

  const load = useCallback(() => api.members(code).then(setMembers).catch((e) => setError(e.message)), [code]);
  useEffect(() => { load(); }, [load]);

  const isManager = members.some((m) => m.username === user?.username && m.project_role === "manager");
  // 不输入也列出全部可加入的同事供勾选（负责人 2026-11-26）；输入只用来筛选，停顿 300 毫秒后再查
  useEffect(() => {
    const term = q.trim();
    if (!isManager) { setFound([]); return undefined; }
    const inProject = new Set(members.map((m) => m.username));
    const t = setTimeout(() => {
      api.lookupUsers(term).then((rows) => setFound(rows.filter((r) => !inProject.has(r.username)))).catch(() => setFound([]));
    }, 300);
    return () => clearTimeout(t);
  }, [q, isManager, members]);

  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      setMembers(await fn());
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const toggle = (name) => setPicked((s) => { const n = new Set(s); if (n.has(name)) n.delete(name); else n.add(name); return n; });
  const chosen = found.filter((u) => picked.has(u.username));
  const add = () => run(async () => {
    let r = members;
    for (const u of chosen) r = await api.putMember(code, u.username, role);
    setPicked(new Set()); setQ("");
    return r;
  });
  // 六期 A150（#965 LD22）：项目经理把自己降为成员要先确认（后端另拦最后一名项目经理）
  const change = async (m, r) => {
    if (m.username === user?.username && m.project_role === "manager" && r !== "manager"
      && !(await askConfirm({ title: "把自己改为项目成员？", risk: "改后你将失去成员管理和签署权限，需由其他项目经理改回。", okText: "改为成员" }))) return;
    run(() => api.putMember(code, m.username, r));
  };
  const remove = async (m) => {
    const self = m.username === user?.username;
    if (!(await askConfirm(self ? { title: "把自己移出本项目？", risk: "移出后你将看不到这个项目。", okText: "移出" } : { title: `把 ${m.display_name} 移出本项目？`, okText: "移出" }))) return;
    run(() => api.removeMember(code, m.username));
  };

  return (
    <section className="pnl pad" aria-label="项目成员">
      <div className="sb"><span className="row g6"><h3 className="h3">{title}</h3><span className="mono sub">{members.length}</span></span>
        {isManager && <button type="button" className="u-btn sm" onClick={() => focusSel('[aria-label="筛选同事"]')}>添加成员</button>}</div>
      <ul className="lst">
        {members.map((m) => (
          <li key={m.username} className="sb g6">
            <span className="mw0 ov-e">
              {m.display_name}<span className="sub mono ml6">{m.username}</span>
            </span>
            {isManager ? (
              <span className="row g4 fn">
                <label className="field">
                  <span className="sr">{m.display_name} 的项目身份</span>
                  <select className="sm" id={`role-${m.username}`} value={m.project_role} disabled={busy} onChange={(e) => change(m, e.target.value)}>
                    {Object.entries(PROJECT_ROLES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                </label>
                <button type="button" className="u-btn sm" onClick={() => focusSel(`#role-${CSS.escape(m.username)}`)}>换角色</button>
                <button type="button" className="u-btn sm" onClick={() => focusSel('[aria-label="转交"] select')}>转交</button>
                <button type="button" className="u-btn sm" disabled={busy} onClick={() => remove(m)} aria-label={`移出 ${m.display_name}`}>移出</button>
              </span>
            ) : (
              <span className={`u-chip ${m.project_role === "manager" ? "c-a" : "c-n"}`}>{PROJECT_ROLES[m.project_role] || m.project_role}</span>
            )}
          </li>
        ))}
      </ul>
      {isManager && (
        <div className="col g6">
          <div className="sb mt6"><span className="cap">添加成员</span><span className="sub">勾选同事，选好项目身份后添加</span></div>
          <label className="field">
            <span className="sr">筛选同事（按用户名或姓名）</span>
            <input aria-label="筛选同事" value={q} onChange={(e) => setQ(e.target.value)} maxLength={64} placeholder="输入姓名或用户名筛选（可不填）" />
          </label>
          <ul className="lst pick" aria-label="可添加的同事">
            {found.map((u) => (
              <li key={u.username}>
                <label className="row g8 ptr">
                  <input type="checkbox" checked={picked.has(u.username)} onChange={() => toggle(u.username)} />
                  <span>{u.display_name}<span className="sub mono ml6">{u.username}</span></span>
                </label>
              </li>
            ))}
          </ul>
          {found.length === 0 && <div className="sub">{q.trim() ? "没有找到可添加的同事" : "没有可添加的同事"}（只能添加持业务角色、已启用的账号）</div>}
          <div className="row g6">
            <label className="field">
              <span className="sr">新成员的项目身份</span>
              <select value={role} onChange={(e) => setRole(e.target.value)}>
                {Object.entries(PROJECT_ROLES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <button type="button" className="u-btn pri" disabled={busy || chosen.length === 0} onClick={add}>
              添加选中的 {chosen.length} 人为{PROJECT_ROLES[role]}
            </button>
          </div>
        </div>
      )}
      {!isManager && <div className="sub">成员由本项目的项目经理调整。</div>}
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}
